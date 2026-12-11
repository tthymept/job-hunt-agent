import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from evals.metrics import score_case
from job_hunt_agent import api
from job_hunt_agent.cv_tailor import facts, llm
from job_hunt_agent.cv_tailor.facts import CandidateFact, check_candidates, source_lines

CV = {"sections": [
    {"title": "Skills", "entries": [{"heading": "Technical", "bullets": ["Python, SQL"]}]},
    {"title": "Experience", "entries": [{
        "heading": "Data Engineering Intern, EGCO",
        "subheading": "Microsoft Fabric · PySpark",
        "bullets": [
            "Consolidated 10 plant notebooks into one pipeline, cutting Fabric capacity 86% and runtime 37%.",
            "Built a retry framework reloading only failed slots.",
        ],
    }]},
]}


def candidate(line_id="L1", text="Cut Microsoft Fabric capacity 86% by merging 10 plant notebooks into one pipeline.",
              tools=("Microsoft Fabric",), metrics=("86%",)):
    return CandidateFact(line_id=line_id, text=text, tools=list(tools), metrics=list(metrics))


# ---------------------------------------------------------------------------
# reading facts from the CV
# ---------------------------------------------------------------------------
def test_source_lines_skip_skills_and_lines_read_before():
    lines = source_lines(CV)
    assert [l.id for l in lines] == ["L1", "L2"]
    assert lines[0].where == "Experience › Data Engineering Intern, EGCO › bullet 1"
    assert lines[0].entry == "Data Engineering Intern, EGCO | Microsoft Fabric · PySpark"

    [line] = source_lines(CV, skip_texts={CV["sections"][1]["entries"][0]["bullets"][0]})
    assert line.text.startswith("Built a retry framework")


def test_a_fact_true_to_its_line_is_kept_unconfirmed():
    [kept], dropped = check_candidates([candidate()], source_lines(CV))
    assert dropped == []
    assert kept["confirmed"] is False and kept["source_type"] == "cv"
    assert kept["source_text"] == CV["sections"][1]["entries"][0]["bullets"][0]
    # Backed by the entry's tech-stack line, and named by the fact itself
    assert kept["tools"] == ["Microsoft Fabric"]
    # The project comes from the entry, not the LLM
    assert kept["project_or_role"] == "Data Engineering Intern, EGCO"


def test_only_tools_the_fact_names_are_kept():
    # PySpark is in the job's tech stack, but this piece of work doesn't name it
    tagged = candidate(tools=["Microsoft Fabric", "PySpark"])
    [kept], _ = check_candidates([tagged], source_lines(CV))
    assert kept["tools"] == ["Microsoft Fabric"]


def test_a_fact_with_a_number_its_line_lacks_is_dropped():
    kept, [dropped] = check_candidates([candidate(text="Cut Fabric capacity 90%.", metrics=["90%"])], source_lines(CV))
    assert kept == []
    assert "90" in dropped["reason"]


def test_a_fact_naming_a_tool_its_line_lacks_is_dropped():
    invented = candidate(line_id="L2", text="Built an Airflow retry framework.", tools=["Airflow"], metrics=[])
    kept, [dropped] = check_candidates([invented], source_lines(CV))
    assert kept == [] and "Airflow" in dropped["reason"]


def test_a_stray_tool_tag_is_removed_but_the_fact_kept():
    tagged = candidate(line_id="L2", text="Built a retry framework reloading only failed slots.", tools=["Airflow"], metrics=[])
    [kept], dropped = check_candidates([tagged], source_lines(CV))
    assert kept["tools"] == [] and dropped == []


def test_unknown_lines_and_repeats_are_skipped():
    kept, dropped = check_candidates([candidate(), candidate(), candidate(line_id="L9")], source_lines(CV))
    assert len(kept) == 1
    assert dropped == [{"text": candidate().text, "reason": "unknown line L9"}]


def test_find_facts_makes_one_call_for_the_whole_cv(monkeypatch):
    calls = []

    def fake_call(node, prompt, schema):
        calls.append((node, prompt))
        return facts.CandidateFacts(facts=[candidate()]), llm.Usage(calls=1)

    monkeypatch.setattr(facts, "call_structured", fake_call)
    kept, dropped, usage = facts.find_facts(CV)
    assert len(calls) == 1 and calls[0][0] == "fact_seed"
    assert "L1 [Data Engineering Intern, EGCO | Microsoft Fabric · PySpark] Consolidated" in calls[0][1]
    assert len(kept) == 1 and usage.calls == 1

    # Nothing new to read: no call at all
    all_lines = set(CV["sections"][1]["entries"][0]["bullets"])
    assert facts.find_facts(CV, skip_texts=all_lines) == ([], [], llm.Usage())
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# the LLM wrapper
# ---------------------------------------------------------------------------
class FakeGemini:
    def __init__(self, answers):
        self.answers = list(answers)
        self.models_used = []

    def generate_content(self, model, contents, config):
        self.models_used.append(model)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        meta = SimpleNamespace(prompt_token_count=10, candidates_token_count=5)
        return SimpleNamespace(text=answer, usage_metadata=meta)


def use_fake_gemini(monkeypatch, answers):
    fake = FakeGemini(answers)
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=fake))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return fake


def test_call_structured_parses_into_the_schema(monkeypatch):
    fake = use_fake_gemini(monkeypatch, ['{"facts": []}'])
    parsed, usage = llm.call_structured("fact_seed", "prompt", facts.CandidateFacts)
    assert parsed == facts.CandidateFacts(facts=[])
    assert (usage.calls, usage.tokens_in, usage.tokens_out) == (1, 10, 5)
    assert fake.models_used == [llm.MODELS["fact_seed"]]


def test_a_bad_answer_is_retried_once_then_fails(monkeypatch):
    use_fake_gemini(monkeypatch, ["not json", '{"facts": []}'])
    _, usage = llm.call_structured("fact_seed", "prompt", facts.CandidateFacts)
    assert usage.calls == 2

    use_fake_gemini(monkeypatch, ["not json", '{"nope": 1}'])
    with pytest.raises(llm.LLMError):
        llm.call_structured("fact_seed", "prompt", facts.CandidateFacts)


def test_rate_limits_wait_and_retry(monkeypatch):
    fake = use_fake_gemini(monkeypatch, [RuntimeError("429 RESOURCE_EXHAUSTED"), '{"facts": []}'])
    llm.call_structured("some_other_node", "prompt", facts.CandidateFacts)
    assert fake.models_used == [llm.DEFAULT_MODEL] * 2


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)


class FakeTable:
    """Answers every query on one table with fixed rows, and records what was asked."""

    def __init__(self, rows, log, name):
        self.rows, self.log, self.name = rows, log, name

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.log.append((self.name, method, args))
            return self
        return call

    def execute(self):
        if any(m == "insert" and t == self.name for t, m, _ in self.log[-1:]):
            if isinstance(self.rows, Exception):
                raise self.rows
        return SimpleNamespace(data=self.rows)


def fake_db(monkeypatch, tables):
    log = []
    monkeypatch.setattr(api.supabase, "table", lambda name: FakeTable(tables.get(name, []), log, name))
    return log


FACT_ROW = {
    "fact_id": 1, "project_or_role": "EGCO", "text": "Cut capacity 86%.", "tools": [], "metrics": ["86%"],
    "source_type": "cv", "source_ref": "Experience › EGCO › bullet 1", "source_text": "line one", "confirmed": False,
}


def test_guests_get_no_facts(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    fake_db(monkeypatch, {"fact_bank": [FACT_ROW]})
    assert client.get("/api/facts", headers={"X-Guest": "1"}).json() == {"facts": [], "locked": True}
    [fact] = client.get("/api/facts", headers={"X-Access-Key": "secret"}).json()["facts"]
    assert fact == {
        "id": 1, "project": "EGCO", "text": "Cut capacity 86%.", "tools": [], "metrics": ["86%"],
        "source": "cv", "sourceRef": "Experience › EGCO › bullet 1", "confirmed": False,
    }


def test_seeding_skips_lines_and_facts_already_there(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    log = fake_db(monkeypatch, {"users": [{"cv_structure": CV}], "fact_bank": [FACT_ROW]})
    asked = {}

    def fake_find(cv, skip_texts):
        asked["skip"] = skip_texts
        new = {**FACT_ROW, "text": "Cut runtime 37%.", "source_text": "line two"}
        same = {**FACT_ROW, "text": "cut capacity 86%."}  # already there, apart from case
        return [{k: v for k, v in f.items() if k != "fact_id"} for f in (new, same)], [], llm.Usage()

    monkeypatch.setattr(api, "find_facts", fake_find)
    res = client.post("/api/facts/seed").json()
    assert asked["skip"] == {"line one"}
    assert res["added"] == 1
    [insert] = [args for table, method, args in log if method == "insert"]
    assert [row["text"] for row in insert[0]] == ["Cut runtime 37%."]
    assert insert[0][0]["user_id"] == api.get_current_user_id()


def test_seeding_needs_a_cv(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    fake_db(monkeypatch, {"users": [{"cv_structure": None}]})
    assert client.post("/api/facts/seed").status_code == 400


def test_a_fact_added_by_hand_is_confirmed(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    log = fake_db(monkeypatch, {"fact_bank": [{**FACT_ROW, "source_type": "manual", "confirmed": True}]})
    res = client.post("/api/facts", json={"project": " EGCO ", "text": " Cut capacity 86%. ", "tools": ["", " Fabric "]})
    assert res.status_code == 200
    [(row,)] = [args for _, method, args in log if method == "insert"]
    assert row["confirmed"] is True and row["source_type"] == "manual"
    assert row["project_or_role"] == "EGCO" and row["tools"] == ["Fabric"]


def test_empty_and_duplicate_facts_are_refused(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    fake_db(monkeypatch, {"fact_bank": RuntimeError("duplicate key value (23505)")})
    assert client.post("/api/facts", json={"project": "EGCO", "text": "  "}).status_code == 400
    assert client.post("/api/facts", json={"project": "EGCO", "text": "Same fact"}).status_code == 409
    assert client.patch("/api/facts/1", json={"text": ""}).status_code == 400


def test_editing_or_deleting_someone_elses_fact_is_not_found(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    log = fake_db(monkeypatch, {"fact_bank": []})  # no row matched this user's id
    assert client.patch("/api/facts/5", json={"confirmed": True}).status_code == 404
    assert client.delete("/api/facts/5").status_code == 404
    # Every query is limited to the current user
    assert ("fact_bank", "eq", ("user_id", api.get_current_user_id())) in log


def test_guests_cannot_change_facts(monkeypatch):
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    guest = {"X-Guest": "1"}
    assert client.post("/api/facts/seed", headers=guest).status_code == 403
    assert client.patch("/api/facts/1", headers=guest, json={"confirmed": True}).status_code == 403


# ---------------------------------------------------------------------------
# evals: confirmed facts count as support
# ---------------------------------------------------------------------------
def test_a_claim_backed_by_a_confirmed_fact_is_supported():
    output = json.loads(json.dumps(CV))
    output["sections"][1]["entries"][0]["bullets"][1] = "Built a retry framework that cut retry compute 99%."
    scores, _ = score_case(CV, output, CV)
    assert scores["unsupported_rate"] == 1.0
    scores, _ = score_case(CV, output, CV, facts_text="Cut retry compute by 99% with a retry framework.")
    assert scores["unsupported_rate"] == 0.0
