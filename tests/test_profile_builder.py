import copy
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from job_hunt_agent import api
from job_hunt_agent.cv_tailor import llm, profile_builder
from job_hunt_agent.cv_tailor.profile_builder import (
    GitHub, RepoFact, RepoReader, import_github, problem, readable, username_ok,
)


# ---------------------------------------------------------------------------
# a fake GitHub and a scripted model
# ---------------------------------------------------------------------------
class Reply:
    def __init__(self, status=200, body=None, text=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        return self._body


def fake_github(repos, files, shares=None, limit_after=None):
    """GitHub answers for user "me": repos, and files as {repo: {path: text}}."""
    calls = []

    def get(url, headers, timeout):
        calls.append(url)
        if limit_after is not None and len(calls) > limit_after:
            return Reply(403, {}, headers={"x-ratelimit-remaining": "0"})
        path = url.removeprefix(profile_builder.API)
        if path.startswith("/users/me/repos"):
            return Reply(body=repos)
        repo = path.split("/")[3]
        rest = path.split(f"/repos/me/{repo}/", 1)[1]
        if rest == "readme":
            return Reply(text=files[repo].get("README.md", "")) if "README.md" in files[repo] else Reply(404, {})
        if rest.startswith("git/trees/"):
            return Reply(body={"tree": [{"path": p, "type": "blob"} for p in files[repo]]})
        if rest.startswith("contributors"):
            return Reply(body=[{"login": login, "contributions": n} for login, n in (shares or {}).get(repo, {"me": 10}).items()])
        if rest.startswith("contents/"):
            p = rest.removeprefix("contents/")
            return Reply(text=files[repo][p]) if p in files[repo] else Reply(404, {})
        return Reply(404, {})
    return get, calls


DIMS = 32


def vec(**weights):
    """A test embedding: vec(a=0.8, b=0.6) points mostly along a, partly along b."""
    v = [0.0] * DIMS
    for name, w in weights.items():
        v["abcdefgh".index(name)] = w
    return v


class ScriptedModel:
    """Plays Gemini: for each repo, a list of read_file turns, then a JSON answer.
    Embeddings come from a {text: vector} map; any other text gets a direction
    of its own, so it matches nothing."""

    def __init__(self, reads, answers, vectors=None):
        self.reads, self.answers, self.vectors = reads, answers, vectors or {}
        self.own: dict[str, list[float]] = {}

    def generate_content(self, model, contents, config):
        meta = SimpleNamespace(prompt_token_count=100, candidates_token_count=10)
        prompt = contents if isinstance(contents, str) else contents[0].parts[0].text
        repo = prompt.split('<repository name="')[1].split('"')[0]
        if config.tools:
            turns = self.reads.get(repo, [])
            turn = len(contents) // 2
            paths = turns[turn] if turn < len(turns) else []
            if not paths:
                return SimpleNamespace(function_calls=None, text="DONE", usage_metadata=meta,
                                       candidates=[SimpleNamespace(content=types.Content(role="model", parts=[types.Part(text="DONE")]))])
            fcs = [types.FunctionCall(name="read_file", args={"path": p}) for p in paths]
            content = types.Content(role="model", parts=[types.Part(function_call=f) for f in fcs])
            return SimpleNamespace(function_calls=fcs, text=None, usage_metadata=meta, candidates=[SimpleNamespace(content=content)])
        return SimpleNamespace(text=json.dumps(self.answers[repo]), usage_metadata=meta)

    def embed_content(self, model, contents, config=None):
        def vector(text):
            if text not in self.vectors and text not in self.own:
                self.own[text] = [0.0] * DIMS
                self.own[text][10 + len(self.own)] = 1.0
            return self.vectors.get(text) or self.own[text]
        return SimpleNamespace(embeddings=[SimpleNamespace(values=vector(t)) for t in contents])


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(profile_builder, "_cache", {})


def fact(text, source="README.md", ownership="mine", tools=(), metrics=()):
    return {"text": text, "tools": list(tools), "metrics": list(metrics), "source": source, "ownership": ownership}


REPOS = [{"name": "agent", "description": "An agent", "language": "Python", "fork": False, "default_branch": "main"},
         {"name": "forked", "description": "", "language": "Python", "fork": True, "default_branch": "main"}]
FILES = {"agent": {
    "README.md": "A text-to-SQL agent in Python with FastAPI. Accuracy rose from 85% to 96%.",
    "src/agent.py": "import fastapi  # read-only SQL guardrails",
    "pyproject.toml": "dependencies = ['fastapi>=0.1']",
    "node_modules/x/index.js": "nope",
    "logo.png": "binary",
}}


# ---------------------------------------------------------------------------
# what the agent may read
# ---------------------------------------------------------------------------
def test_only_text_files_outside_build_and_data_folders_are_readable():
    assert readable("src/agent.py") and readable("README.md") and readable("Dockerfile")
    assert not readable("node_modules/x/index.js") and not readable("logo.png") and not readable("data/raw.csv")
    assert not readable(".github/workflows/ci.yml")


def test_reads_stay_in_the_file_list_and_under_the_caps():
    get, _ = fake_github(REPOS, FILES)
    budget = {"reads": 0}
    reader = RepoReader(GitHub("me", get=get), "agent", ["src/agent.py", "pyproject.toml"], budget)
    reader.run([types.FunctionCall(name="read_file", args={"path": "src/agent.py"}),
                types.FunctionCall(name="read_file", args={"path": "/etc/passwd"}),
                types.FunctionCall(name="delete_repo", args={})])
    assert list(reader.read) == ["src/agent.py"] and budget["reads"] == 1
    assert [e["result"] for e in reader.log] == ["42 characters", "refused: not in the file list", "refused: unknown tool"]
    budget["reads"] = profile_builder.READS_PER_RUN  # the whole run's reads are used up
    reader.run([types.FunctionCall(name="read_file", args={"path": "pyproject.toml"})])
    assert reader.log[-1]["result"] == "refused: read limit" and "pyproject.toml" not in reader.read


# ---------------------------------------------------------------------------
# the checks on each fact
# ---------------------------------------------------------------------------
SOURCES = {"README.md": FILES["agent"]["README.md"], "pyproject.toml": FILES["agent"]["pyproject.toml"]}


def test_a_fact_must_cite_a_file_that_was_read_with_its_numbers_and_tools():
    ok = RepoFact(**fact("Raised agent accuracy from 85% to 96%", metrics=["85%", "96%"]))
    assert problem(ok, SOURCES) is None
    assert "wasn't read" in problem(RepoFact(**fact("Built guardrails", source="src/other.py")), SOURCES)
    assert "a number not in README.md: 99" in problem(RepoFact(**fact("Cut compute 99%")), SOURCES)
    assert "never mentions: Delta Lake" in problem(RepoFact(**fact("Built Delta Lake tables")), SOURCES)
    # A dependency list says what's installed, not what was built
    assert "list of what's installed" in problem(RepoFact(**fact("Used FastAPI", source="pyproject.toml")), SOURCES)


def test_usernames_are_checked():
    assert username_ok("octocat") and username_ok("a-b-c")
    assert not username_ok("-bad") and not username_ok("a/b") and not username_ok("") and not username_ok("x" * 40)


# ---------------------------------------------------------------------------
# a whole import
# ---------------------------------------------------------------------------
EXISTING = [{"id": 1, "project": "Analyst Agent", "text": "Developed a text-to-SQL agent with read-only guardrails",
             "embedding": vec(a=1.0)}]


def run_import(monkeypatch, answer_facts, vectors=None, shares=None, limit_after=None, reads=None):
    get, calls = fake_github(REPOS, FILES, shares, limit_after)
    model = ScriptedModel(reads if reads is not None else {"agent": [["src/agent.py"]]},
                          {"agent": {"project": "agent", "facts": answer_facts}}, vectors)
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=model))
    logs = []
    result = import_github("me", copy.deepcopy(EXISTING), github=GitHub("me", get=get), on_log=logs.append)
    return result, calls, logs


def test_an_import_proposes_checked_facts_named_after_the_users_project(monkeypatch):
    facts = [
        fact("Raised agent accuracy from 85% to 96%", metrics=["85%", "96%", "0.1"]),  # 0.1: not in the fact
        fact("Added read-only SQL guardrails", source="src/agent.py"),
        fact("Cut costs 50%"),                                           # a number not in the README
        fact("Developed a text-to-SQL agent with read-only guardrails"),  # one the user has
    ]
    # Each is close to the user's fact (0.8), but not to each other (0.64)
    near = {"Raised agent accuracy from 85% to 96%": vec(a=0.8, b=0.6), "Added read-only SQL guardrails": vec(a=0.8, c=0.6)}
    result, calls, logs = run_import(monkeypatch, facts, vectors=near)
    assert [f["text"] for f in result["facts"]] == ["Raised agent accuracy from 85% to 96%", "Added read-only SQL guardrails"]
    # Both are close to the user's Analyst Agent facts, so they join that project
    assert {f["project"] for f in result["facts"]} == {"Analyst Agent"}
    assert result["facts"][1]["sourceRef"] == "agent/src/agent.py" and all(f["embedding"] for f in result["facts"])
    assert result["facts"][0]["metrics"] == ["85%", "96%"]  # only numbers the fact states
    assert [d["reason"] for d in result["dropped"]] == ["a number not in README.md: 50"]
    assert [d["text"] for d in result["duplicates"]] == ["Developed a text-to-SQL agent with read-only guardrails"]
    # Forks are skipped, and nothing asks about a repo with only the user's commits
    assert not any("forked" in c for c in calls) and not any(f["question"] for f in result["facts"])
    assert "Read agent/src/agent.py" in logs


def test_someone_elses_commits_or_the_repos_words_raise_a_question(monkeypatch):
    facts = [fact("Raised agent accuracy from 85% to 96%"), fact("Added read-only SQL guardrails", source="src/agent.py",
                                                                 ownership="unclear")]
    result, _, _ = run_import(monkeypatch, facts, shares={"agent": {"me": 4, "friend": 6}})
    assert [f["question"] for f in result["facts"]] == ["You made 40% of the commits in agent"] * 2
    monkeypatch.setattr(profile_builder, "_cache", {})  # else GitHub's earlier answer is reused
    result, _, _ = run_import(monkeypatch, facts)
    assert [f["question"] for f in result["facts"]] == [None, "agent suggests someone else may have done this"]


def test_githubs_limit_stops_the_import_cleanly(monkeypatch):
    result, _, logs = run_import(monkeypatch, [fact("Raised agent accuracy from 85% to 96%")], limit_after=1)
    assert result["stopped"].startswith("GitHub's hourly limit") and result["facts"] == []
    assert logs[-1].startswith("Stopped:")


def test_answers_are_cached_so_a_second_import_costs_no_requests(monkeypatch):
    _, first, _ = run_import(monkeypatch, [fact("Raised agent accuracy from 85% to 96%")])
    _, second, _ = run_import(monkeypatch, [fact("Raised agent accuracy from 85% to 96%")])
    assert len(first) > 0 and len(second) == 0


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)


def fake_db(monkeypatch, run=None, facts=()):
    db = SimpleNamespace(run=run, facts=[dict(f) for f in facts], next_id=100)

    class Table:
        def __init__(self, name):
            self.name, self.filters, self.op, self.row = name, {}, None, None

        def __getattr__(self, method):
            return lambda *a, **k: self

        def eq(self, column, value):
            self.filters[column] = value
            return self

        def update(self, changes):
            self.op, self.row = "update", changes
            return self

        def insert(self, row):
            self.op, self.row = "insert", row
            return self

        def delete(self):
            self.op = "delete"
            return self

        def execute(self):
            if self.name == "users":
                if self.op == "update":
                    db.run = copy.deepcopy(self.row["profile_run"])
                return SimpleNamespace(data=[{"profile_run": copy.deepcopy(db.run)}])
            if self.op == "insert":
                db.next_id += 1
                db.facts.append({**self.row, "fact_id": db.next_id})
                return SimpleNamespace(data=[{"fact_id": db.next_id}])
            if self.op == "delete":
                db.facts = [f for f in db.facts if f["fact_id"] != self.filters["fact_id"]]
            return SimpleNamespace(data=db.facts)

    monkeypatch.setattr(api.supabase, "table", Table)
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    return db


def test_starting_an_import_checks_the_username_and_runs_it_in_the_background(monkeypatch):
    fake_db(monkeypatch)
    started = []
    monkeypatch.setattr(api, "execute_github_import", lambda uid, run: started.append(run["username"]))
    assert client.post("/api/facts/import-github", json={"username": "a/b"}).status_code == 400
    run = client.post("/api/facts/import-github", json={"username": "@octocat"}).json()["run"]
    assert run["status"] == "queued" and started == ["octocat"]


def test_an_import_already_running_is_not_started_twice(monkeypatch):
    from datetime import datetime, timezone
    fake_db(monkeypatch, run={"runId": "r", "status": "running", "startedAt": datetime.now(timezone.utc).isoformat()})
    monkeypatch.setattr(api, "execute_github_import", lambda *a: pytest.fail("should not start"))
    assert client.post("/api/facts/import-github", json={"username": "me"}).status_code == 409


def test_an_import_adds_facts_unconfirmed_and_saves_its_questions(monkeypatch):
    db = fake_db(monkeypatch)
    found = {"facts": [
        {"repo": "agent", "project": "Analyst Agent", "text": "Added guardrails", "tools": [], "metrics": [],
         "sourceRef": "agent/src/agent.py", "embedding": [1.0], "question": "You made 40% of the commits in agent"},
        {"repo": "agent", "project": "Analyst Agent", "text": "Raised accuracy to 96%", "tools": [], "metrics": ["96%"],
         "sourceRef": "agent/README.md", "embedding": [0.5], "question": None},
    ], "duplicates": [], "dropped": [], "repos": [], "requests": 5, "stopped": None}
    monkeypatch.setattr(api, "import_github", lambda *a, **k: found)
    run = {"runId": "r", "status": "queued", "username": "me", "log": [], "questions": [], "startedAt": "2026-12-12T10:00:00+00:00"}
    api.execute_github_import(1, run)
    assert db.run["status"] == "done" and db.run["result"]["added"] == 2
    assert {(f["source_type"], f["confirmed"]) for f in db.facts} == {("github", False)}
    [q] = db.run["questions"]
    assert q["fact"] == "Added guardrails" and q["factId"] == db.facts[0]["fact_id"] and q["answer"] is None


def test_teammates_work_is_deleted_and_mine_is_kept(monkeypatch):
    questions = [{"id": "q1", "factId": 7, "repo": "agent", "fact": "A", "why": "...", "answer": None},
                 {"id": "q2", "factId": 8, "repo": "agent", "fact": "B", "why": "...", "answer": None}]
    db = fake_db(monkeypatch, run={"runId": "r", "status": "done", "questions": questions}, facts=[
        {"fact_id": 7, "project_or_role": "P", "text": "A", "source_type": "github", "confirmed": False},
        {"fact_id": 8, "project_or_role": "P", "text": "B", "source_type": "github", "confirmed": False}])
    res = client.post("/api/facts/import-github/answers/q1", json={"answer": "teammate"}).json()
    assert [f["id"] for f in res["facts"]] == [8] and res["run"]["questions"][0]["answer"] == "teammate"
    client.post("/api/facts/import-github/answers/q2", json={"answer": "mine"})
    assert [f["fact_id"] for f in db.facts] == [8] and db.run["questions"][1]["answer"] == "mine"
    assert client.post("/api/facts/import-github/answers/q9", json={"answer": "mine"}).status_code == 404


def test_guests_see_nothing_and_cant_start_an_import(monkeypatch):
    fake_db(monkeypatch, run={"runId": "r", "status": "done"})
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    guest = {"X-Guest": "1"}
    assert client.get("/api/facts/import-github", headers=guest).json() == {"locked": True}
    assert client.post("/api/facts/import-github", headers=guest, json={"username": "me"}).status_code == 403
