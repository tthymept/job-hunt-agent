from job_hunt_agent.cv_tailor import pipeline
from job_hunt_agent.cv_tailor.jd_parser import JDProfile
from job_hunt_agent.cv_tailor.pipeline import RunContext, plan_changes, verify_plan
from job_hunt_agent.cv_tailor.planner import (
    Change, ChangePlan, Keep, apply_changes, cards_to_changes, check_plan, is_valid, line_growth, locate,
    make_verdict, same_project, total_lines,
)
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState

CV = {"sections": [
    {"title": "Skills", "entries": [{"heading": "Technical", "bullets": ["Python, SQL"]}]},
    {"title": "Experience", "entries": [
        {"heading": "Data Engineering Intern, EGCO", "bullets": [
            "Built a retry framework cutting retry compute 99%",
            "Merged 10 plant notebooks into one pipeline, cutting runtime 37%",
        ]},
        {"heading": "Hall Council", "bullets": ["Managed a 50,000 THB budget"]},
    ]},
]}
FACTS = [
    {"id": 1, "project": "EGCO", "text": "Built a master data platform for 40+ currencies", "tools": [], "metrics": []},
    {"id": 2, "project": "Analyst Agent", "text": "Raised agent accuracy from 85% to 96%", "tools": [], "metrics": []},
]
CTX = CheckContext(chars_per_line=40)


def change(type, target=None, new_text=None, order=None, priority="optional", fact_ids=()):
    return Change(type=type, target=target, new_text=new_text, order=order, reason="why",
                  priority=priority, fact_ids=list(fact_ids))


# ---------------------------------------------------------------------------
# finding and applying changes
# ---------------------------------------------------------------------------
def test_locate_only_finds_what_exists():
    assert locate(CV, "1.0.1") == (1, 0, 1)
    assert locate(CV, "1.1") == (1, 1)
    assert locate(CV, "1") == (1,)
    for bad in ("1.0.9", "5", "a.b", "", None, "1.0.0.0", "-1"):
        assert locate(CV, bad) is None


def test_what_makes_a_change_unusable():
    assert is_valid(CV, change("rewrite", "1.0.0", "New")) is None
    assert is_valid(CV, change("rewrite", "1.0.9", "New")) == "no bullet 1.0.9"
    assert is_valid(CV, change("rewrite", "1.0.0", "  ")) == "no new text"
    assert is_valid(CV, change("skills", "1.0.0", "Python")) == "1.0.0 isn't a Skills line"
    assert is_valid(CV, change("add", "1", "New")) == "no entry or bullet 1"
    assert is_valid(CV, change("reorder", "1", order=["1.1", "0.0"])) == "the new order must list entries of that section"
    assert is_valid(CV, change("reorder", "1", order=["1.1", "1.0"])) is None


def test_applying_changes_keeps_ids_of_the_original_cv():
    changes = [
        change("cut", "1.0.0"),
        change("add", "1.0.0", "Added after the cut one"),   # ids still mean the original bullets
        change("rewrite", "1.0.1", "Rewritten"),
        change("add", "1.1", "Added at the end"),
        change("header", None, "AI Engineering · Data | Summer 2027 (May - Jul)"),
        change("reorder", "1", order=["1.1", "1.0"]),
    ]
    out = apply_changes(CV, changes)
    assert out["header_line"] == "AI Engineering · Data | Summer 2027 (May - Jul)"
    [hall, egco] = out["sections"][1]["entries"]
    assert hall["bullets"] == ["Managed a 50,000 THB budget", "Added at the end"]
    assert egco["bullets"] == ["Added after the cut one", "Rewritten"]
    assert CV["sections"][1]["entries"][0]["bullets"][0].startswith("Built")  # the original is untouched


def test_line_growth_counts_only_usable_changes():
    assert total_lines(CV, CTX) == 1 + 2 + 2 + 1
    longer = ChangePlan(changes=[change("add", "1.1", "x " * 30), change("rewrite", "9.9.9", "ignored")], keep_as_is=[])
    assert line_growth(CV, longer, CTX) == 2
    shorter = ChangePlan(changes=[change("cut", "1.0.0")], keep_as_is=[])
    assert line_growth(CV, shorter, CTX) == -2


def test_a_new_header_line_never_counts_as_a_longer_cv():
    # The CV was read before header lines were extracted, so it has none on record
    header = ChangePlan(changes=[change("header", None, "AI Engineering · Data | Summer 2027 (May - Jul)")], keep_as_is=[])
    assert line_growth(CV, header, CTX) == 0


# ---------------------------------------------------------------------------
# checks in code
# ---------------------------------------------------------------------------
def cards_for(*changes, keep=()):
    plan = ChangePlan(changes=list(changes), keep_as_is=list(keep))
    return check_plan(plan, CV, FACTS, CTX)


def test_a_bad_target_is_dropped_not_shown():
    cards, _, dropped = cards_for(change("rewrite", "7.0.0", "New"), change("cut", "1.1.0"))
    assert [c["type"] for c in cards] == ["cut"]
    assert dropped[0]["reason"] == "no bullet 7.0.0"


def test_a_number_no_source_backs_means_confirm_first():
    [card], _, _ = cards_for(change("rewrite", "1.0.0", "Built a retry framework cutting retry compute 99% in 2 weeks"))
    assert card["status"] == "confirm_first" and card["unsupported"] == ["2"]


def test_numbers_from_the_bullet_or_a_cited_fact_are_fine():
    [card], _, _ = cards_for(change("rewrite", "1.0.0", "Built a master data platform for 40+ currencies", fact_ids=[1]))
    assert card["status"] == "ok" and card["facts"] == [{"id": 1, "text": FACTS[0]["text"]}]


def test_numbers_from_two_different_works_are_flagged():
    # 40 is from fact 1, 99 from the bullet being rewritten: one bullet, two pieces of work
    [card], _, _ = cards_for(change("rewrite", "1.0.0", "Built a platform for 40+ currencies, cutting compute 99%", fact_ids=[1]))
    assert card["unsupported"] == [] and card["status"] == "confirm_first"
    assert "Mixes numbers" in card["warnings"][0]


def test_a_fact_from_another_project_is_flagged():
    [card], _, _ = cards_for(change("add", "1.1", "Raised agent accuracy from 85% to 96%", fact_ids=[2]))
    assert card["status"] == "confirm_first"
    assert card["warnings"] == ["Uses facts from Analyst Agent, not this entry's project"]


def test_new_text_is_checked_against_the_rules():
    [card], _, _ = cards_for(change("rewrite", "1.0.0", "Built a retry framework — fast, cutting compute 99%"))
    assert "no_dashes" in [i["ruleId"] for i in card["issues"]]
    [header], _, _ = cards_for(change("header", None, "Data Intern at EGCO"))
    assert [i["ruleId"] for i in header["issues"]] == ["header_format"]


def test_keep_as_is_only_names_real_places():
    _, keep, _ = cards_for(keep=[Keep(target="1.1", why="fine"), Keep(target="8", why="?")])
    assert keep == [{"where": "Experience › Hall Council", "why": "fine"}]


def test_same_project_matching():
    assert same_project("EGCO", "Data Engineering Intern, EGCO")
    assert same_project("Data Engineering Intern, EGCO, Thailand", "Data Engineering Intern, EGCO, Thailand ")
    assert not same_project("Analyst Agent", "Rabbit Start Quickathon #2")
    assert not same_project("Data Engineering Intern", "Data Analytics Intern")  # only common words shared


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------
def card(priority):
    return {"priority": priority, "type": "rewrite"}


def test_ready_to_send_shows_at_most_three_optional():
    verdict = make_verdict([card("optional")] * 5, over_by=0)
    assert verdict == {"status": "ready", "mustFix": 0, "optional": 5, "optionalShown": 3}


def test_any_must_fix_means_needs_changes():
    verdict = make_verdict([card("must_fix"), card("optional")], over_by=0)
    assert verdict["status"] == "needs_changes" and verdict["optionalShown"] == 0


def test_a_plan_still_too_long_becomes_a_must_fix():
    cards = [card("optional")]
    verdict = make_verdict(cards, over_by=2)
    assert cards[0]["id"] == "budget" and "2 lines longer" in cards[0]["reason"]
    assert verdict["status"] == "needs_changes" and verdict["mustFix"] == 1


def test_cards_turn_back_into_changes():
    cards, _, _ = cards_for(change("rewrite", "1.0.0", "Built a retry framework cutting retry compute 99%"))
    make_verdict(cards, over_by=1)  # adds the budget card, which isn't a change
    [back] = cards_to_changes(cards)
    assert (back.type, back.target, back.new_text) == ("rewrite", "1.0.0", "Built a retry framework cutting retry compute 99%")


# ---------------------------------------------------------------------------
# the pipeline steps
# ---------------------------------------------------------------------------
def make_state(**fields):
    profile = JDProfile(
        role_title="Data Intern", company_type="ai_research", requirements=[], years_of_study=[], relative_years=[],
        graduation_from=None, graduation_to=None, min_duration_weeks=None, start_earliest=None, start_latest=None,
        locations=[], work_mode="unknown", work_authorisation=None, quotes=[],
    )
    return TailorState(run_id="r", tracking_id=1, cv=CV, jd_text="jd", jd_profile=profile, facts=FACTS,
                       evidence=[], me={"availableFrom": "2027-05-25", "availableTo": "2027-07-31"}, **fields)


def test_a_plan_that_makes_the_cv_longer_is_asked_for_again(monkeypatch):
    asked = []

    def fake_draft(cv, jd, evidence, facts, rule_texts, ctx, me, retry_note=None):
        asked.append((rule_texts, me, retry_note))
        if retry_note is None:
            return ChangePlan(changes=[change("add", "1.1", "x " * 60)], keep_as_is=[])
        return ChangePlan(changes=[change("cut", "1.1.0")], keep_as_is=[])

    monkeypatch.setattr(pipeline, "draft_plan", fake_draft)
    ctx = RunContext(rules=CTX)
    state = plan_changes(make_state(), ctx)
    assert len(asked) == 2 and "LONGER" in asked[1][2] and state.replanned
    # No saved rules: the default pack, with this company type's rule included
    assert any("evaluation rigour" in r for r in asked[0][0])
    assert asked[0][1]["availableFrom"] == "2027-05-25"
    assert state.plan_draft["changes"][0]["type"] == "cut"


def test_verify_plan_builds_the_cards_and_verdict():
    draft = ChangePlan(
        changes=[change("rewrite", "1.0.0", "Built a retry framework cutting retry compute 99%", priority="must_fix"),
                 change("rewrite", "4.0.0", "lost")],
        keep_as_is=[Keep(target="0.0", why="fine")],
    )
    ctx = RunContext(rules=CTX)
    ctx.trace = [{"node": "verify_plan"}]
    ctx._entry = ctx.trace[0]
    state = verify_plan(make_state(plan_draft=draft.model_dump()), ctx)
    plan = state.plan
    assert plan["verdict"]["status"] == "needs_changes"
    assert len(plan["changes"]) == 1 and len(plan["dropped"]) == 1
    assert plan["keepAsIs"] == [{"where": "Skills › Technical", "why": "fine"}]
    assert "1 must-fix" in ctx.trace[0]["note"] and "1 dropped" in ctx.trace[0]["note"]
