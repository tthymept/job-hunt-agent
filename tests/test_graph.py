import copy
import json

from langgraph.checkpoint.memory import InMemorySaver

from job_hunt_agent.cv_tailor import pipeline
from job_hunt_agent.cv_tailor.graph import RowSaver, build_graph, finish_with_graph, run_graph
from job_hunt_agent.cv_tailor.jd_parser import JDProfile, Requirement
from job_hunt_agent.cv_tailor.llm import Budget
from job_hunt_agent.cv_tailor.pipeline import PIPELINE_V4, RunContext, run_pipeline
from job_hunt_agent.cv_tailor.planner import Change, ChangePlan, Keep
from job_hunt_agent.cv_tailor.review import finish_review
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState

CV = {"sections": [
    {"title": "Experience", "entries": [
        {"heading": "Data Engineering Intern, EGCO", "bullets": [
            "Built a retry framework cutting retry compute 99%",
            "Merged 10 plant notebooks into one pipeline, cutting runtime 37%",
        ]},
        {"heading": "Hall Council", "bullets": ["Managed a 50,000 THB budget"]},
    ]},
]}
FACTS = [{"id": 1, "project": "EGCO", "text": "Merged 10 notebooks, cutting runtime 37%", "tools": [], "metrics": [],
          "embedding": [1.0, 0.0]}]
RULES = CheckContext(chars_per_line=40)


def jd_profile() -> JDProfile:
    return JDProfile(
        role_title="Data Intern", company_type="bi_analytics",
        requirements=[Requirement(text="Python", kind="must", category="skill")],
        years_of_study=[], relative_years=[], graduation_from=None, graduation_to=None, min_duration_weeks=None,
        start_earliest=None, start_latest=None, locations=[], work_mode="unknown", work_authorisation=None, quotes=[],
    )


def change(type, target=None, new_text=None, priority="optional", fact_ids=()):
    return Change(type=type, target=target, new_text=new_text, order=None, reason="why", priority=priority,
                  fact_ids=list(fact_ids))


def fake_ai(monkeypatch, too_long_twice=False):
    """Every AI part of pipeline v4 faked: the JD reading, the evidence agent,
    the planner (whose first plan is too long) and the writer. Returns the
    planner's calls."""
    planned = []

    def draft(cv, jd, evidence, facts, rule_texts, ctx, me, retry_note=None):
        planned.append(retry_note)
        if retry_note is None or too_long_twice:
            return ChangePlan(changes=[change("add", "0.1", "Added a bullet " + "x " * 40)], keep_as_is=[])
        return ChangePlan(changes=[
            change("rewrite", "0.0.1", "Merged 10 notebooks into one pipeline, cutting runtime 37%", "must_fix", [1]),
            change("rewrite", "0.0.0", "Built a retry framework — cutting retry compute 99%"),
            change("cut", "0.1.0"),
        ], keep_as_is=[Keep(target="0.1", why="fine")])

    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: jd_profile())
    monkeypatch.setattr(pipeline, "map_with_agent", lambda reqs, facts: (
        [{"requirement": "Python", "kind": "must", "category": "skill", "strength": "strong", "factIds": [1],
          "explanation": "shown", "gapHint": None}],
        [{"tool": "search_facts", "args": {"query": "Python"}, "result": "1 fact"}],
    ))
    monkeypatch.setattr(pipeline, "draft_plan", draft)
    # The writer drops the dash on the one draft that fails a check
    monkeypatch.setattr(pipeline, "write_change", lambda change, *a: (
        change.new_text.replace(" — ", ", "), [{"tool": "check_rules", "args": {}, "result": "ok"}], 1))
    return planned


def new_state(**fields) -> TailorState:
    return TailorState(**{"run_id": "run-1", "tracking_id": 3, "cv": copy.deepcopy(CV), "jd_text": "A JD",
                          "tailor_anyway": True, "facts": copy.deepcopy(FACTS), **fields})


def without_timing(trace):
    return [{k: v for k, v in e.items() if k != "seconds"} for e in trace]


def both_engines(state_fields=None, nodes=PIPELINE_V4, **ctx_fields):
    """(plain state, plain trace, graph state, graph trace, paused)"""
    plain_ctx = RunContext(rules=RULES, **ctx_fields)
    plain = run_pipeline(new_state(**(state_fields or {})), nodes, plain_ctx)
    graph_ctx = RunContext(rules=RULES, **ctx_fields)
    graph, paused = run_graph(new_state(**(state_fields or {})), nodes, graph_ctx, InMemorySaver())
    return plain, plain_ctx.trace, graph, graph_ctx.trace, paused


# ---------------------------------------------------------------------------
# both engines give the same result
# ---------------------------------------------------------------------------
def test_both_engines_end_in_the_same_state_with_the_same_trace(monkeypatch):
    planned = fake_ai(monkeypatch)
    plain, plain_trace, graph, graph_trace, paused = both_engines()
    assert plain.stopped_reason is None and paused
    assert plain.model_dump() == graph.model_dump()
    assert without_timing(plain_trace) == without_timing(graph_trace)
    # The run really went through every step, the planner's second try included
    assert planned == [None, planned[1]] * 2 and "LONGER" in planned[1]
    assert graph.replanned and graph.plan["verdict"]["mustFix"] == 1
    assert [e["status"] for e in graph_trace] == ["done"] * 7
    assert "asked again" in graph_trace[4]["note"]
    assert graph.writer_notes == {1: {"ran": True, "turns": 1, "problemsBefore": graph.writer_notes[1]["problemsBefore"]}}


def test_the_planner_gets_one_second_try_at_most_in_the_graph(monkeypatch):
    planned = fake_ai(monkeypatch, too_long_twice=True)
    graph, paused = run_graph(new_state(), PIPELINE_V4, RunContext(rules=RULES), InMemorySaver())
    assert len(planned) == 2 and paused
    # Still too long: the Length card says so, as in the plain engine
    assert any(c["type"] == "budget" for c in graph.plan["changes"])


def test_a_blocked_job_ends_after_the_fit_check_in_both(monkeypatch):
    fake_ai(monkeypatch)
    blocked = {"tailor_anyway": False, "me": {"locations": ["Bangkok"]}}
    monkeypatch.setattr(pipeline, "parse_jd", lambda *a: jd_profile().model_copy(update={"locations": ["Singapore"]}))
    plain, plain_trace, graph, graph_trace, paused = both_engines(blocked)
    assert graph.stopped_reason == "blocked" and not paused
    assert plain.model_dump() == graph.model_dump()
    assert [e["status"] for e in graph_trace] == ["done", "done", "done"] + ["skipped"] * 4
    assert without_timing(plain_trace) == without_timing(graph_trace)


def test_an_error_or_the_budget_stops_both_the_same_way(monkeypatch):
    fake_ai(monkeypatch)

    def broken(*a, **k):
        raise ValueError("planner broke")

    monkeypatch.setattr(pipeline, "draft_plan", broken)
    plain, plain_trace, graph, graph_trace, paused = both_engines()
    assert graph.stopped_reason == "error: ValueError: planner broke" and not paused
    assert without_timing(plain_trace) == without_timing(graph_trace)
    assert [e["status"] for e in graph_trace][4:] == ["failed", "skipped", "skipped"]


def test_progress_is_reported_as_each_step_starts_and_ends(monkeypatch):
    fake_ai(monkeypatch)
    reports = []
    ctx = RunContext(rules=RULES, on_progress=lambda trace, current: reports.append(current))
    run_graph(new_state(), PIPELINE_V4, ctx, InMemorySaver())
    starts = [r for r in reports if r]
    # The planner shows twice: its second try is a second visit to the same step
    assert starts == ["read_cv", "read_jd", "check_fit", "map_evidence", "plan_changes", "plan_changes",
                      "write_changes", "verify_plan"]


def test_a_run_without_a_plan_ends_instead_of_waiting_for_review(monkeypatch):
    fake_ai(monkeypatch)
    nodes = [pipeline.read_cv, pipeline.read_jd, pipeline.check_fit]
    graph, paused = run_graph(new_state(), nodes, RunContext(rules=RULES), InMemorySaver())
    assert not paused and graph.plan is None


# ---------------------------------------------------------------------------
# pausing for review and resuming
# ---------------------------------------------------------------------------
def json_saver():
    """A RowSaver whose row goes through JSON, as it would through the database."""
    store = {"row": None, "saves": 0}

    def save(row):
        store["row"] = json.loads(json.dumps(row)) if row is not None else None
        store["saves"] += 1
    return store, lambda: RowSaver(lambda: copy.deepcopy(store["row"]), save)


def decisions_for(cards):
    accept = {"action": "accept", "finalText": None, "reasonTag": None, "at": "now"}
    reject = {"action": "reject", "finalText": None, "reasonTag": "too_long", "at": "now"}
    return {cards[0]["id"]: accept, cards[1]["id"]: reject}


def test_a_paused_run_resumes_from_the_saved_row_with_the_decisions(monkeypatch):
    fake_ai(monkeypatch)
    store, new_saver = json_saver()
    state, paused = run_graph(new_state(), PIPELINE_V4, RunContext(rules=RULES), new_saver())
    assert paused
    # Saved once, when the graph paused (durability="exit"), not after every step
    assert store["saves"] <= 2 and store["row"]["threadId"] == "run-1"
    assert [w["channel"] for w in store["row"]["writes"]] == ["__interrupt__"]

    # A fresh saver and graph, as after a server restart
    cards = state.plan["changes"]
    decisions = decisions_for(cards)
    check = finish_with_graph("run-1", decisions, RunContext(rules=RULES), new_saver(), PIPELINE_V4)
    with_decisions = [{**c, "decision": decisions[c["id"]]} if c["id"] in decisions else c for c in cards]
    assert check == finish_review(state.cv, with_decisions, RULES)
    assert check["applied"] == 1 and check["undecided"] == len([c for c in cards if c["type"] != "budget"]) - 2

    # Finished: nothing left to resume
    assert finish_with_graph("run-1", decisions, RunContext(rules=RULES), new_saver(), PIPELINE_V4) is None


def test_finishing_needs_the_runs_own_paused_graph(monkeypatch):
    fake_ai(monkeypatch)
    store, new_saver = json_saver()
    run_graph(new_state(), PIPELINE_V4, RunContext(rules=RULES), new_saver())
    assert finish_with_graph("another-run", {}, RunContext(rules=RULES), new_saver(), PIPELINE_V4) is None
    store["row"] = None
    assert finish_with_graph("run-1", {}, RunContext(rules=RULES), new_saver(), PIPELINE_V4) is None


def test_the_saved_row_has_no_cv_file_in_it(monkeypatch):
    fake_ai(monkeypatch)
    monkeypatch.setattr(pipeline, "extract_cv_structure", lambda pdf: copy.deepcopy(CV))
    store, new_saver = json_saver()
    state, _ = run_graph(new_state(cv={}, cv_source="job", cv_pdf=b"%PDF big file"), PIPELINE_V4,
                         RunContext(rules=RULES), new_saver())
    assert state.cv_is_new and state.cv_pdf is None


def test_the_budget_counts_across_graph_steps(monkeypatch):
    fake_ai(monkeypatch)
    from job_hunt_agent.cv_tailor import llm

    def one_call(*a, **k):
        llm.before_call()
        raise AssertionError("budget should stop this first")

    monkeypatch.setattr(pipeline, "parse_jd", one_call)
    ctx = RunContext(rules=RULES, budget=Budget(max_calls=0, max_tokens=10))
    state, paused = run_graph(new_state(), PIPELINE_V4, ctx, InMemorySaver())
    assert state.stopped_reason.startswith("budget:") and ctx.trace[1]["status"] == "stopped"


# ---------------------------------------------------------------------------
# the drawing
# ---------------------------------------------------------------------------
def test_the_graph_draws_its_branches_and_the_planner_loop():
    mermaid = build_graph(PIPELINE_V4).get_graph().draw_mermaid()
    assert "plan_changes -.-> plan_changes" in mermaid
    assert "check_fit -.-> __end__" in mermaid
    assert "verify_plan -.-> human_review" in mermaid and "human_review --> finish_review" in mermaid


# ---------------------------------------------------------------------------
# finishing through the API
# ---------------------------------------------------------------------------
def test_finish_review_resumes_the_paused_graph(monkeypatch):
    from fastapi.testclient import TestClient
    from job_hunt_agent import api
    from test_review import fake_db

    fake_ai(monkeypatch)
    store, new_saver = json_saver()
    state, _ = run_graph(new_state(), PIPELINE_V4, RunContext(rules=RULES), new_saver())
    cards = copy.deepcopy(state.plan["changes"])
    for card_id, decision in decisions_for(cards).items():
        next(c for c in cards if c["id"] == card_id)["decision"] = decision
    run = {"runId": "run-1", "status": "done", "engine": "langgraph", "startedAt": "2026-12-12T10:00:00+00:00",
           "nodes": [], "result": {"cv": state.cv, "plan": {**state.plan, "changes": cards}}}
    db = fake_db(monkeypatch, run)
    monkeypatch.setattr(api, "rule_context", lambda uid: RULES)
    monkeypatch.setattr(api, "checkpoint_saver", lambda uid, tid: new_saver())

    check = TestClient(api.app).post("/api/tracker/3/tailor-run/finish", json={"runId": "run-1"}).json()["run"]["finalCheck"]
    assert check["resumedGraph"] is True and check["applied"] == 1
    assert store["row"] is None  # finished: the paused graph is no longer kept
    assert db.run["finalCheck"]["status"] == check["status"]
