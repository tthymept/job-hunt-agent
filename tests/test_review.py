import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from evals.usage_report import summarise
from job_hunt_agent import api
from job_hunt_agent.cv_tailor.review import check_text, decide, event_row, final_cv, finish_review, review_progress
from job_hunt_agent.cv_tailor.rules import CheckContext

CV = {"sections": [
    {"title": "Experience", "entries": [{"heading": "EGCO", "bullets": [
        "Built a retry framework cutting retry compute 99%",
        "Merged 10 notebooks into one pipeline",
    ]}]},
]}
FACTS = [{"id": 1, "project": "EGCO", "text": "Cut runtime 37% by merging 10 notebooks", "tools": [], "metrics": []}]
CTX = CheckContext()


def card(id="c1", type="rewrite", target="0.0.1", new_text="Merged 10 notebooks into one pipeline, cutting runtime 37%",
         status="ok", unsupported=(), warnings=(), **extra):
    return {
        "id": id, "type": type, "priority": "optional", "target": target, "where": "Experience › EGCO › bullet 2",
        "original": "Merged 10 notebooks into one pipeline" if type in ("rewrite", "cut") else None,
        "newText": new_text, "order": None, "orderIds": None, "reason": "why", "facts": [{"id": 1, "text": FACTS[0]["text"]}],
        "issues": [], "unsupported": list(unsupported), "warnings": list(warnings), "status": status, **extra,
    }


# ---------------------------------------------------------------------------
# deciding
# ---------------------------------------------------------------------------
def test_accepting_keeps_the_suggestion():
    d = decide(card(), "accept", None, None, CV, FACTS, CTX)
    assert d["action"] == "accept" and d["finalText"] == card()["newText"] and d["reasonTag"] is None


def test_a_check_first_change_can_be_accepted_once_its_facts_are_confirmed():
    unbacked = card(new_text="Merged 10 notebooks, cutting runtime 37% in 2 weeks", status="confirm_first", unsupported=["2"])
    with pytest.raises(ValueError, match="Not in a confirmed fact yet: 2"):
        decide(unbacked, "accept", None, None, CV, FACTS, CTX)
    # "Add as fact" fills in the whole suggested sentence, so all its numbers share one source
    added = {"id": 2, "project": "EGCO", "text": unbacked["newText"], "tools": [], "metrics": ["2"]}
    confirmed = FACTS + [added]
    assert decide(unbacked, "accept", None, None, CV, confirmed, CTX)["action"] == "accept"


def test_a_change_mixing_works_or_projects_must_be_edited():
    mixed = card(status="confirm_first", warnings=["Mixes numbers from different facts: check each result belongs to this work"])
    with pytest.raises(ValueError, match="Edit this change first"):
        decide(mixed, "accept", None, None, CV, FACTS, CTX)
    assert decide(mixed, "edit", "Merged 10 notebooks into one pipeline", None, CV, FACTS, CTX)["action"] == "edit"


def test_editing_keeps_your_words():
    d = decide(card(), "edit", "  Merged 10 notebooks into one PySpark pipeline  ", None, CV, FACTS, CTX)
    assert d["finalText"] == "Merged 10 notebooks into one PySpark pipeline"
    with pytest.raises(ValueError, match="empty"):
        decide(card(), "edit", "   ", None, CV, FACTS, CTX)
    with pytest.raises(ValueError, match="Only a change with text"):
        decide(card(type="cut", new_text=None), "edit", "x", None, CV, FACTS, CTX)


def test_rejecting_with_or_without_a_reason():
    assert decide(card(), "reject", None, "too_long", CV, FACTS, CTX)["reasonTag"] == "too_long"
    assert decide(card(), "reject", None, None, CV, FACTS, CTX)["finalText"] is None
    with pytest.raises(ValueError, match="Unknown reason"):
        decide(card(), "reject", None, "boring", CV, FACTS, CTX)


def test_the_length_note_isnt_a_change_to_decide():
    with pytest.raises(ValueError, match="note about length"):
        decide(card(id="budget", type="budget", target=None, new_text=None), "accept", None, None, CV, FACTS, CTX)


def test_checking_an_edit_while_typing():
    result = check_text(card(), "Merged 10 notebooks — cutting runtime 37% and cost 40%", CV, FACTS, CTX)
    assert result["unsupported"] == ["40"]
    assert "no_dashes" in [i["ruleId"] for i in result["issues"]]
    assert result["lines"] == 1
    header = check_text(card(type="header", target=None), "AI Engineering | Summer 2027 (May - Jul)", CV, FACTS, CTX)
    assert header == {"issues": [], "lines": 1, "unsupported": [], "measured": False}


# ---------------------------------------------------------------------------
# the final CV
# ---------------------------------------------------------------------------
def test_the_final_cv_has_accepted_and_edited_changes_only():
    accepted = card(id="c1", target="0.0.1", decision={"action": "accept", "finalText": card()["newText"]})
    edited = card(id="c2", target="0.0.0", new_text="AI version", decision={"action": "edit", "finalText": "My version"})
    rejected = card(id="c3", type="add", target="0.0", new_text="Rejected bullet", decision={"action": "reject", "finalText": None})
    undecided = card(id="c4", type="cut", target="0.0.0", new_text=None)
    final = final_cv(CV, [accepted, edited, rejected, undecided])
    assert final["cv"]["sections"][0]["entries"][0]["bullets"] == ["My version", card()["newText"]]
    assert final["changed"] == [card()["newText"], "My version"]
    assert CV["sections"][0]["entries"][0]["bullets"][0].startswith("Built")  # the original is untouched


def test_finishing_checks_the_final_cv_as_a_whole():
    # Accepting both rewrites makes "Built" open 3 bullets: no single card shows that
    cv = copy.deepcopy(CV)
    cv["sections"][0]["entries"][0]["bullets"].append("Built a dashboard for 10 plants")
    cards = [
        card("c1", new_text="Built one pipeline from 10 notebooks", decision={"action": "accept", "finalText": None}),
        card("c2", target="0.0.0", new_text="Built a retry framework, cutting compute 99%",
             decision={"action": "edit", "finalText": "Built a retry framework cutting compute 99%"}),
        card("c3", type="cut", target="0.0.2", new_text=None),
        card("c4", type="budget", target=None, new_text=None),
    ]
    check = finish_review(cv, cards, CTX)
    assert check["status"] == "check" and check["applied"] == 2 and check["undecided"] == 1
    assert {p["rule"] for p in check["problems"]} == {"repeated_verb"}
    assert all(p["new"] for p in check["problems"])  # the starting CV had "Built" twice: not a hard problem
    assert check["lineDelta"] <= 0

    # Nothing accepted: the starting CV, which passes
    assert finish_review(CV, [card()], CTX) == {"status": "ready", "lineDelta": 0, "page": None, "problems": [], "applied": 0,
                                                "undecided": 1}

    # A problem already in the CV you started from is listed but doesn't count
    dashed = copy.deepcopy(cv)
    dashed["sections"][0]["entries"][0]["bullets"][1] = "Merged 10 notebooks — one pipeline"
    check = finish_review(dashed, [card(decision={"action": "reject", "finalText": None})], CTX)
    assert check["status"] == "ready" and [(p["rule"], p["new"]) for p in check["problems"]] == [("no_dashes", False)]


def test_review_progress_counts_changes_not_the_length_note():
    cards = [card(id="budget", type="budget"), card(decision={"action": "accept"}), card(id="c2")]
    assert review_progress(cards) == {"reviewed": 1, "total": 2}


def test_a_decision_becomes_a_feedback_event():
    run = {"runId": "r1", "result": {"companyType": "ai_research"}}
    row = event_row(1, 3, run, card(), {"action": "reject", "finalText": None, "reasonTag": "not_true", "at": "now"})
    assert (row["run_id"], row["change_id"], row["action"], row["reason_tag"]) == ("r1", "c1", "reject", "not_true")
    assert row["original_text"] == "Merged 10 notebooks into one pipeline" and row["company_type"] == "ai_research"


def test_the_usage_report():
    rows = [{"run_id": "a", "change_type": "rewrite", "action": "accept", "reason_tag": None},
            {"run_id": "a", "change_type": "rewrite", "action": "reject", "reason_tag": "too_long"},
            {"run_id": "b", "change_type": "header", "action": "edit", "reason_tag": None}]
    report = summarise(rows)
    assert "3 decisions on 2 runs" in report and "too_long (1)" in report
    assert summarise([]).startswith("No decisions yet")


# ---------------------------------------------------------------------------
# the API
# ---------------------------------------------------------------------------
client = TestClient(api.app)


def a_run(cards):
    return {"runId": "r1", "status": "done", "startedAt": "2026-12-11T10:00:00+00:00", "nodes": [],
            "result": {"cv": CV, "companyType": "bi_analytics", "plan": {"verdict": {}, "changes": cards, "keepAsIs": []}}}


def fake_db(monkeypatch, run):
    db = SimpleNamespace(run=run, events=[], deleted=[])

    class Table:
        def __init__(self, name):
            self.name, self.op = name, None

        def __getattr__(self, method):
            return lambda *a, **k: self

        def update(self, changes):
            if self.name == "user_job_tracking" and "tailor_run" in changes:
                db.run = copy.deepcopy(changes["tailor_run"])
            return self

        def upsert(self, row, on_conflict=None):
            db.events.append((row, on_conflict))
            return self

        def delete(self):
            db.deleted.append(self.name)
            return self

        def execute(self):
            if self.name == "user_job_tracking":
                return SimpleNamespace(data=[{"tracking_id": 3, "tailor_run": copy.deepcopy(db.run)}])
            return SimpleNamespace(data=[])

    monkeypatch.setattr(api.supabase, "table", Table)
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    monkeypatch.setattr(api, "load_run_facts", lambda uid: FACTS)
    monkeypatch.setattr(api, "rule_context", lambda uid: CTX)
    return db


def test_a_decision_is_saved_on_the_run_and_as_an_event(monkeypatch):
    db = fake_db(monkeypatch, a_run([card()]))
    res = client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "r1", "action": "accept"}).json()["run"]
    assert db.run["result"]["plan"]["changes"][0]["decision"]["action"] == "accept"
    [(event, conflict)] = db.events
    assert event["action"] == "accept" and conflict == "run_id,change_id"
    assert res["review"] == {"reviewed": 1, "total": 1}
    assert res["finalCv"]["changed"] == [card()["newText"]]


def test_undo_removes_the_decision_and_its_event(monkeypatch):
    db = fake_db(monkeypatch, a_run([card(decision={"action": "accept", "finalText": "x"})]))
    client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "r1", "action": "undo"})
    assert "decision" not in db.run["result"]["plan"]["changes"][0]
    assert db.deleted == ["cv_feedback_events"]


def test_review_refuses_a_stale_run_or_a_bad_decision(monkeypatch):
    fake_db(monkeypatch, a_run([card(status="confirm_first", warnings=["Uses facts from X, not this entry's project"])]))
    assert client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "old", "action": "accept"}).status_code == 409
    assert client.put("/api/tracker/3/tailor-run/changes/c9", json={"runId": "r1", "action": "accept"}).status_code == 404
    res = client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "r1", "action": "accept"})
    assert res.status_code == 400 and "Edit this change first" in res.json()["detail"]


def test_checking_an_edit_through_the_api(monkeypatch):
    fake_db(monkeypatch, a_run([card()]))
    res = client.post("/api/tracker/3/tailor-run/changes/c1/check", json={"runId": "r1", "text": "Merged 10 notebooks, cutting cost 40%"})
    assert res.json()["unsupported"] == ["40"]


def test_a_run_from_before_review_existed_has_nothing_to_review(monkeypatch):
    old = a_run([card()])
    del old["result"]["cv"]
    fake_db(monkeypatch, old)
    assert client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "r1", "action": "accept"}).status_code == 400


def test_guests_cannot_review(monkeypatch):
    fake_db(monkeypatch, a_run([card()]))
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "secret")
    assert client.put("/api/tracker/3/tailor-run/changes/c1", headers={"X-Guest": "1"},
                      json={"runId": "r1", "action": "accept"}).status_code == 403


def test_finish_review_saves_the_final_check_and_locks_the_decisions(monkeypatch):
    db = fake_db(monkeypatch, a_run([card(decision={"action": "accept", "finalText": None})]))
    res = client.post("/api/tracker/3/tailor-run/finish", json={"runId": "r1"})
    assert res.status_code == 200
    check = res.json()["run"]["finalCheck"]
    assert check["status"] == "ready" and check["applied"] == 1 and check["resumedGraph"] is False
    assert db.run["finalCheck"]["at"]
    # Locked: no more decisions, and finishing twice is refused
    assert client.put("/api/tracker/3/tailor-run/changes/c1", json={"runId": "r1", "action": "undo"}).status_code == 409
    assert client.post("/api/tracker/3/tailor-run/finish", json={"runId": "r1"}).status_code == 409


def test_finish_review_refuses_a_replaced_run_or_one_with_nothing_to_review(monkeypatch):
    fake_db(monkeypatch, a_run([card()]))
    assert client.post("/api/tracker/3/tailor-run/finish", json={"runId": "old"}).status_code == 409
    old = a_run([card()])
    del old["result"]["cv"]
    fake_db(monkeypatch, old)
    assert client.post("/api/tracker/3/tailor-run/finish", json={"runId": "r1"}).status_code == 400
