import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from job_hunt_agent import api, tailor_agent
from job_hunt_agent.cv_tailor import llm, pipeline
from job_hunt_agent.cv_tailor.jd_parser import JDProfile
from job_hunt_agent.cv_tailor.llm import Budget, MeteredClient, budget_scope
from job_hunt_agent.cv_tailor.pipeline import RunContext, check_fit, initial_trace, read_jd, run_pipeline
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState


def make_state(**fields) -> TailorState:
    return TailorState(**{"run_id": "r1", "tracking_id": 3, "cv": {"sections": []}, "jd_text": "A JD", **fields})


def jd(**fields) -> JDProfile:
    base = {
        "role_title": "Data Intern", "company_type": "bi_analytics", "requirements": [],
        "years_of_study": [], "relative_years": [], "graduation_from": None, "graduation_to": None,
        "min_duration_weeks": None, "start_earliest": None, "start_latest": None,
        "locations": [], "work_mode": "unknown", "work_authorisation": None, "quotes": [],
    }
    return JDProfile(**{**base, **fields})


def step(name, effect=None):
    """A node that records that it ran, then does `effect` to the state."""
    def node(state, ctx):
        state.employer += name
        ctx.note(f"{name} ran")
        if effect:
            effect(state, ctx)
        return state
    node.__name__ = name
    return node


# ---------------------------------------------------------------------------
# the runner
# ---------------------------------------------------------------------------
def test_nodes_run_in_order_and_each_is_traced():
    reports = []
    ctx = RunContext(rules=CheckContext(), on_progress=lambda trace, current: reports.append(current))
    state = run_pipeline(make_state(), [step("a"), step("b")], ctx)
    assert state.employer == "ab" and state.stopped_reason is None
    assert [(e["node"], e["status"], e["note"], e["llmCalls"]) for e in ctx.trace] == [
        ("a", "done", "a ran", 0), ("b", "done", "b ran", 0),
    ]
    # A report as each step starts and as it ends
    assert reports == ["a", None, "b", None]


def test_a_stop_reason_skips_the_rest():
    def block(state, ctx):
        state.stopped_reason = "blocked"
    ctx = RunContext(rules=CheckContext())
    state = run_pipeline(make_state(), [step("a", block), step("b")], ctx)
    assert state.employer == "a" and state.stopped_reason == "blocked"
    assert [e["status"] for e in ctx.trace] == ["done", "skipped"]


def test_an_error_ends_the_run_without_raising():
    def crash(state, ctx):
        raise ValueError("no CV")
    ctx = RunContext(rules=CheckContext())
    state = run_pipeline(make_state(), [step("a", crash), step("b")], ctx)
    assert state.stopped_reason == "error: ValueError: no CV"
    assert [e["status"] for e in ctx.trace] == ["failed", "skipped"]
    assert ctx.trace[0]["note"] == "ValueError: no CV"


class FakeModels:
    def __init__(self):
        self.calls = 0

    def generate_content(self, **kwargs):
        self.calls += 1
        meta = SimpleNamespace(prompt_token_count=100, candidates_token_count=10)
        return SimpleNamespace(text="[]", usage_metadata=meta)

    def embed_content(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(embeddings=[])


def test_the_budget_stops_a_run_before_the_call_that_would_pass_it(monkeypatch):
    fake = FakeModels()
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=fake))

    def three_calls(state, ctx):
        for _ in range(3):
            llm.generate("m", "prompt", None)

    ctx = RunContext(rules=CheckContext(), budget=Budget(max_calls=2, max_tokens=10_000))
    state = run_pipeline(make_state(), [step("a", three_calls), step("b")], ctx)
    assert fake.calls == 2  # the third never reached Gemini
    assert state.stopped_reason.startswith("budget: used all 2 AI calls")
    assert [e["status"] for e in ctx.trace] == ["stopped", "skipped"]
    assert (ctx.trace[0]["llmCalls"], ctx.trace[0]["tokensIn"], ctx.trace[0]["tokensOut"]) == (2, 200, 20)


class FlakyModels(FakeModels):
    """Says "too many requests" (or "overloaded") a few times, then answers."""

    def __init__(self, failures):
        super().__init__()
        self.failures = list(failures)

    def generate_content(self, **kwargs):
        if self.failures:
            self.calls += 1
            raise self.failures.pop(0)
        return super().generate_content(**kwargs)


def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    return waits


def test_rate_limits_and_overloads_are_waited_out(monkeypatch):
    waits = no_waiting(monkeypatch)
    flaky = FlakyModels([RuntimeError("429 RESOURCE_EXHAUSTED"), RuntimeError("503 UNAVAILABLE")])
    metered = MeteredClient(SimpleNamespace(models=flaky))
    budget = Budget(max_calls=5, max_tokens=10_000)
    with budget_scope(budget):
        metered.models.generate_content(model="m", contents="p")
    assert waits == llm.RETRY_WAITS[:2]
    assert budget.used.calls == 1  # only the answer counts, not the refused tries


def test_a_limit_that_never_clears_stops_the_run_clearly(monkeypatch):
    no_waiting(monkeypatch)
    flaky = FlakyModels([RuntimeError("429 RESOURCE_EXHAUSTED")] * 10)
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=flaky))

    def call(state, ctx):
        llm.generate("m", "prompt", None)

    ctx = RunContext(rules=CheckContext())
    state = run_pipeline(make_state(), [step("a", call), step("b")], ctx)
    assert state.stopped_reason == "rate_limited"
    assert [e["status"] for e in ctx.trace] == ["stopped", "skipped"]
    assert flaky.calls == len(llm.RETRY_WAITS) + 1


def test_other_errors_are_not_retried(monkeypatch):
    waits = no_waiting(monkeypatch)
    metered = MeteredClient(SimpleNamespace(models=FlakyModels([ValueError("bad request")])))
    with pytest.raises(ValueError):
        metered.models.generate_content(model="m", contents="p")
    assert waits == []


def test_the_classic_agent_is_metered_from_the_start():
    # So the Classic button gets the retries too, not only pipeline runs
    assert isinstance(tailor_agent.client, MeteredClient)


def test_the_metered_client_counts_only_inside_a_run():
    fake = FakeModels()
    metered = MeteredClient(SimpleNamespace(models=fake))
    metered.models.embed_content(model="e", contents=["a"])  # outside a run: just passes through
    budget = Budget(max_calls=5, max_tokens=10_000)
    with budget_scope(budget):
        metered.models.generate_content(model="m", contents="p")
        metered.models.embed_content(model="e", contents=["a"])
    assert fake.calls == 3
    assert (budget.used.calls, budget.used.tokens_in) == (2, 100)


# ---------------------------------------------------------------------------
# the steps
# ---------------------------------------------------------------------------
def test_read_jd_reuses_a_saved_reading(monkeypatch):
    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: pytest.fail("should reuse the saved reading"))
    state = read_jd(make_state(jd_profile=jd()), RunContext(rules=CheckContext()))
    assert state.jd_profile_is_new is False

    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: jd(role_title="Read now"))
    state = read_jd(make_state(), RunContext(rules=CheckContext()))
    assert state.jd_profile.role_title == "Read now" and state.jd_profile_is_new is True


def test_check_fit_stops_a_blocked_job_unless_told_to_go_on():
    blocked = jd(locations=["Singapore"])
    me = {"locations": ["Bangkok"]}
    ctx = RunContext(rules=CheckContext())
    assert check_fit(make_state(jd_profile=blocked, me=me), ctx).stopped_reason == "blocked"
    state = check_fit(make_state(jd_profile=blocked, me=me, tailor_anyway=True), ctx)
    assert state.stopped_reason is None and state.eligibility["overall"] == "blocked"


def test_the_whole_first_pipeline_with_a_fake_gemini(monkeypatch):
    cv = {"sections": [{"title": "Experience", "entries": [{"heading": "EGCO", "bullets": ["Built 3 pipelines"]}]}]}

    class FakeTailorModels:
        def embed_content(self, model, contents):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, 0.0]) for _ in contents])

        def generate_content(self, model, contents, config):
            meta = SimpleNamespace(prompt_token_count=50, candidates_token_count=5)
            return SimpleNamespace(text='["Built 3 data pipelines — fast"]', usage_metadata=meta)

    # Wrapped like the real client, so its calls count against the run
    monkeypatch.setattr(tailor_agent, "client", MeteredClient(SimpleNamespace(models=FakeTailorModels())))
    monkeypatch.setattr(tailor_agent, "_embedding_cache", {})
    ctx = RunContext(rules=CheckContext())
    state = run_pipeline(make_state(cv=cv, jd_profile=jd()), pipeline.PIPELINE_V1, ctx)

    assert state.stopped_reason is None
    [group] = state.suggestions
    [line] = group["lines"]
    assert line["original"] == "Built 3 pipelines"
    assert [i["ruleId"] for i in line["issues"]] == ["no_dashes"]
    assert [e["status"] for e in ctx.trace] == ["done"] * 4
    # The classic agent's 3 calls were counted: embed the JD, embed the bullets, write
    assert ctx.budget.used.calls == 3
    assert "1 rewrites across 1 of 1 CV entries" in ctx.trace[2]["note"]


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class FakeTable:
    def __init__(self, db, name):
        self.db, self.name, self.updating, self.filters = db, name, None, {}

    def __getattr__(self, method):
        return lambda *args, **kwargs: self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def update(self, changes):
        self.updating = changes
        return self

    def execute(self):
        if self.updating is not None:
            # A snapshot, like the real database: the run dict keeps changing after a save
            self.db.updates.append((self.name, copy.deepcopy(self.updating)))
            self.db.update_filters.append(dict(self.filters))
            if self.name == "user_job_tracking":
                self.db.tables[self.name][0].update(self.updating)
        return SimpleNamespace(data=self.db.tables.get(self.name, []))


def fake_db(monkeypatch, run=None, cv=True, description="A JD", upload_path=None, upload_structure=None):
    db = SimpleNamespace(updates=[], update_filters=[], downloads=[], tables={
        "user_job_tracking": [{
            "tracking_id": 3, "tailor_run": run, "jd_profile": None, "overrides": {},
            "my_upload_path": upload_path, "upload_cv_structure": upload_structure,
            "jobs": {"job_title": "Data Intern", "employer_name": "Acme", "job_description": description},
        }],
        "users": [{"cv_structure": {"sections": []} if cv else None, "eligibility_profile": {}}],
    })
    monkeypatch.setattr(api.supabase, "table", lambda name: FakeTable(db, name))
    bucket = SimpleNamespace(download=lambda path: db.downloads.append(path) or b"%PDF job cv",
                             upload=lambda *a, **k: None, remove=lambda *a, **k: None)
    monkeypatch.setattr(api.supabase.storage, "from_", lambda name: bucket)
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    return db


def a_run(status, minutes_ago=1):
    return {"runId": "old", "status": status, "startedAt": (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()}


def test_starting_a_run_saves_it_queued_and_runs_it_in_the_background(monkeypatch):
    fake_db(monkeypatch)
    started = []
    monkeypatch.setattr(api, "execute_run", lambda uid, tid, run: started.append((tid, run["runId"])))
    res = client.post("/api/tracker/3/tailor-run", json={"tailorAnyway": True}).json()["run"]
    assert res["status"] == "queued" and res["tailorAnyway"] is True
    assert [n["node"] for n in res["nodes"]] == ["read_cv", "read_jd", "check_fit", "map_evidence", "plan_changes", "write_changes", "verify_plan"]
    assert {n["status"] for n in res["nodes"]} == {"pending"}
    assert started == [(3, res["runId"])]


def test_a_job_already_running_is_not_started_twice(monkeypatch):
    fake_db(monkeypatch, run=a_run("running"))
    monkeypatch.setattr(api, "execute_run", lambda *a: pytest.fail("should not start"))
    assert client.post("/api/tracker/3/tailor-run", json={}).status_code == 409


def test_a_run_cut_off_long_ago_shows_as_failed_and_can_start_again(monkeypatch):
    fake_db(monkeypatch, run=a_run("running", minutes_ago=30))
    run = client.get("/api/tracker/3/tailor-run").json()["run"]
    assert run["status"] == "failed" and run["stoppedReason"].startswith("interrupted")
    monkeypatch.setattr(api, "execute_run", lambda *a: None)
    assert client.post("/api/tracker/3/tailor-run", json={}).status_code == 200


def test_a_run_needs_a_cv_and_a_description(monkeypatch):
    fake_db(monkeypatch, cv=False)
    assert client.post("/api/tracker/3/tailor-run", json={}).status_code == 400
    fake_db(monkeypatch, description="  ")
    assert client.post("/api/tracker/3/tailor-run", json={}).status_code == 400


def test_guests_cannot_see_or_start_runs(monkeypatch):
    fake_db(monkeypatch, run=a_run("done"))
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    guest = {"X-Guest": "1"}
    assert client.get("/api/tracker/3/tailor-run", headers=guest).json() == {"locked": True}
    assert client.post("/api/tracker/3/tailor-run", headers=guest, json={}).status_code == 403


def test_execute_run_saves_progress_then_the_result(monkeypatch):
    db = fake_db(monkeypatch)
    monkeypatch.setattr(api, "run_rules", lambda uid: (CheckContext(), []))
    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: jd())

    def suggest(state, ctx):
        state.suggestions = [{"label": "EGCO", "lines": []}]

    nodes = [pipeline.read_jd, step("write", suggest)]
    monkeypatch.setattr(api, "TAILOR_PIPELINE", nodes)
    run = {"runId": "r9", "status": "queued", "tailorAnyway": False, "startedAt": NOW.isoformat(), "nodes": initial_trace(nodes)}
    api.execute_run(1, 3, run)

    saved_runs = [u["tailor_run"] for t, u in db.updates if "tailor_run" in u]
    # running (read_jd), running, running (write), running, then the final save
    assert [r["status"] for r in saved_runs] == ["running"] * 4 + ["done"]
    final = saved_runs[-1]
    assert final["result"]["suggestions"] == [{"label": "EGCO", "lines": []}]
    assert final["finishedAt"] and final["currentNode"] is None
    # The description was read in this run, so its reading was saved for next time
    assert any("jd_profile" in u for t, u in db.updates)


def test_execute_run_saves_a_failure_instead_of_raising(monkeypatch):
    db = fake_db(monkeypatch)

    def broken(uid):
        raise RuntimeError("database down")

    monkeypatch.setattr(api, "run_rules", broken)
    run = {"runId": "r9", "status": "queued", "tailorAnyway": False, "startedAt": NOW.isoformat(), "nodes": []}
    api.execute_run(1, 3, run)
    final = [u["tailor_run"] for t, u in db.updates if "tailor_run" in u][-1]
    assert final["status"] == "failed" and "database down" in final["stoppedReason"]


# ---------------------------------------------------------------------------
# starting from this job's uploaded CV
# ---------------------------------------------------------------------------
JOB_CV = {"sections": [{"title": "Experience", "entries": [{"heading": "Job CV", "bullets": ["Built 3 things"]}]}]}


def test_read_cv_uses_the_cv_it_has_or_reads_the_file_once(monkeypatch):
    ctx = RunContext(rules=CheckContext())
    ctx.trace = [{"node": "read_cv"}]
    ctx._entry = ctx.trace[0]
    state = pipeline.read_cv(make_state(cv=JOB_CV), ctx)
    assert state.cv_is_new is False and ctx.trace[0]["note"] == "Your master CV · lines estimated (no PDF to measure)"

    read = []
    monkeypatch.setattr(pipeline, "extract_cv_structure", lambda pdf: read.append(pdf) or JOB_CV)
    state = pipeline.read_cv(make_state(cv={}, cv_source="job", cv_label="Agoda · AI Engineer", cv_pdf=b"%PDF"), ctx)
    assert read == [b"%PDF"] and state.cv == JOB_CV and state.cv_is_new and state.cv_pdf is None
    # A file that can't be measured still gets tailored, with lines estimated
    assert ctx.trace[0]["note"] == ("Read the CV uploaded for Agoda · AI Engineer: 1 sections, 1 lines · "
                                    "lines estimated: the PDF couldn't be read (PDFSyntaxError)")
    assert state.layout is None and ctx.rules.layout is None

    with pytest.raises(ValueError):
        pipeline.read_cv(make_state(cv={}), ctx)


def test_starting_from_a_job_cv_needs_a_pdf(monkeypatch):
    monkeypatch.setattr(api, "execute_run", lambda *a: None)
    fake_db(monkeypatch)
    assert client.post("/api/tracker/3/tailor-run", json={"startFrom": "job"}).status_code == 400
    fake_db(monkeypatch, upload_path="1/tailored/job.docx")
    res = client.post("/api/tracker/3/tailor-run", json={"startFrom": "job"})
    assert res.status_code == 400 and "PDF" in res.json()["detail"]
    # No master CV needed when starting from a job's CV; this job's is the default
    fake_db(monkeypatch, cv=False, upload_path="1/tailored/job.pdf")
    run = client.post("/api/tracker/3/tailor-run", json={"startFrom": "job"}).json()["run"]
    assert (run["startFrom"], run["sourceTrackingId"], run["sourceLabel"]) == ("job", 3, "Acme · Data Intern")


def test_another_jobs_cv_can_be_the_starting_point(monkeypatch):
    # e.g. last month's Agoda CV, to tailor for Shopee
    monkeypatch.setattr(api, "execute_run", lambda *a: None)
    fake_db(monkeypatch, upload_path="1/tailored/agoda.pdf")
    run = client.post("/api/tracker/3/tailor-run", json={"startFrom": "job", "sourceTrackingId": 7}).json()["run"]
    assert run["sourceTrackingId"] == 7


def run_from_upload(monkeypatch, db, source_id=3):
    seen = {}

    def capture(state, ctx):
        seen.update(cv=state.cv, pdf=state.cv_pdf, source=state.cv_source)
        if not state.cv:
            state.cv, state.cv_is_new = JOB_CV, True

    monkeypatch.setattr(api, "run_rules", lambda uid: (CheckContext(), []))
    monkeypatch.setattr(api, "TAILOR_PIPELINE", [step("read_cv", capture)])
    run = {"runId": "r", "status": "queued", "tailorAnyway": False, "startFrom": "job", "sourceTrackingId": source_id,
           "sourceLabel": "Agoda · AI Engineer", "startedAt": NOW.isoformat(), "nodes": []}
    api.execute_run(1, 3, run)
    return seen


def test_a_job_cv_not_read_yet_is_downloaded_then_saved(monkeypatch):
    db = fake_db(monkeypatch, upload_path="1/tailored/job.pdf")
    seen = run_from_upload(monkeypatch, db, source_id=7)
    assert db.downloads == ["1/tailored/job.pdf"] and seen["pdf"] == b"%PDF job cv" and seen["source"] == "job"
    # Saved on the job the CV belongs to, not the one being tailored
    [saved_on] = [f for (t, u), f in zip(db.updates, db.update_filters) if u.get("upload_cv_structure") == JOB_CV]
    assert saved_on["tracking_id"] == 7


def test_a_job_cv_read_before_is_not_read_again_only_measured(monkeypatch):
    db = fake_db(monkeypatch, upload_path="1/tailored/job.pdf", upload_structure=JOB_CV)
    seen = run_from_upload(monkeypatch, db)
    # The file comes along to be measured, but what was read from it is reused
    assert db.downloads == ["1/tailored/job.pdf"] and seen["cv"] == JOB_CV and seen["pdf"] == b"%PDF job cv"
    assert not any("upload_cv_structure" in u for t, u in db.updates)


def test_a_cv_file_that_cant_be_loaded_only_means_estimated_lines(monkeypatch):
    def broken(path):
        raise RuntimeError("storage down")

    monkeypatch.setattr(api.supabase.storage, "from_", lambda name: SimpleNamespace(download=broken))
    assert api.cv_file("1/cv.pdf") is None and api.cv_file("1/cv.docx") is None and api.cv_file(None) is None
    # ...unless the CV still has to be read from it
    with pytest.raises(RuntimeError):
        api.cv_file("1/cv.pdf", required=True)


def test_a_new_cv_upload_or_delete_forgets_what_was_read(monkeypatch):
    db = fake_db(monkeypatch, upload_path="1/tailored/job.pdf", upload_structure=JOB_CV)
    db.tables["user_job_tracking"][0]["job_id"] = "job"
    files = {"file": ("cv.pdf", b"%PDF-1.4 new", "application/pdf")}
    assert client.post("/api/tracker/3/upload?kind=cv", files=files).status_code == 200
    assert client.delete("/api/tracker/3/upload?kind=cv").status_code == 200
    assert client.post("/api/tracker/3/upload?kind=cover_letter", files=files).status_code == 200
    cleared = [u for t, u in db.updates if "upload_cv_structure" in u]
    assert len(cleared) == 2 and all(u["upload_cv_structure"] is None for u in cleared)


# ---------------------------------------------------------------------------
# the LangGraph engine through the API (cv_tailor/graph.py)
# ---------------------------------------------------------------------------
def test_a_run_remembers_its_engine(monkeypatch):
    fake_db(monkeypatch)
    monkeypatch.setattr(api, "execute_run", lambda *a: None)
    monkeypatch.setattr(api, "PIPELINE_ENGINE", "langgraph")
    assert client.post("/api/tracker/3/tailor-run", json={}).json()["run"]["engine"] == "langgraph"


def test_langgraph_without_its_migration_says_so(monkeypatch):
    def missing_column(name):
        raise RuntimeError("column user_job_tracking.tailor_checkpoint does not exist")
    monkeypatch.setattr(api.supabase, "table", missing_column)
    with pytest.raises(RuntimeError, match="016_tailor_checkpoint"):
        api.checkpoint_saver(1, 3).save(None)


def langgraph_run(monkeypatch, plan):
    db = fake_db(monkeypatch)
    saved = []
    from job_hunt_agent.cv_tailor.graph import RowSaver
    monkeypatch.setattr(api, "checkpoint_saver", lambda uid, tid: RowSaver(lambda: None, saved.append))
    monkeypatch.setattr(api, "run_rules", lambda uid: (CheckContext(), []))
    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: jd())

    def make_plan(state, ctx):
        state.plan = plan

    nodes = [pipeline.read_jd, step("verify_plan", make_plan)]
    monkeypatch.setattr(api, "TAILOR_PIPELINE", nodes)
    run = {"runId": "r9", "status": "queued", "tailorAnyway": False, "engine": "langgraph",
           "startedAt": NOW.isoformat(), "nodes": initial_trace(nodes)}
    api.execute_run(1, 3, run)
    return [u["tailor_run"] for t, u in db.updates if "tailor_run" in u][-1], saved


def test_a_langgraph_run_keeps_its_paused_graph_until_review_is_finished(monkeypatch):
    final, saved = langgraph_run(monkeypatch, {"changes": [{"id": "c1", "type": "cut"}], "verdict": {}})
    assert final["status"] == "done" and [n["status"] for n in final["nodes"]] == ["done", "done"]
    # Saved where it paused, waiting for the review
    assert saved[-1]["threadId"] == "r9" and saved[-1]["writes"][0]["channel"] == "__interrupt__"


def test_a_langgraph_run_with_nothing_to_review_keeps_nothing(monkeypatch):
    final, saved = langgraph_run(monkeypatch, None)
    assert final["status"] == "done" and saved[-1] is None


def test_the_plain_engine_never_loads_langgraph():
    # Loading LangGraph takes ~6 s and ~55 MB: the server only pays that for a LangGraph run
    import subprocess
    import sys
    code = "import sys; import job_hunt_agent.api; print('langgraph' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=api.__file__.rsplit("src", 1)[0] + "src")
    assert out.stdout.strip().endswith("False"), out.stderr[-500:]
