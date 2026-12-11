from types import SimpleNamespace

from google.genai import types

from job_hunt_agent.cv_tailor import llm, pipeline
from job_hunt_agent.cv_tailor.pipeline import RunContext, verify_plan, write_changes
from job_hunt_agent.cv_tailor.planner import Change, ChangePlan
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState
from job_hunt_agent.cv_tailor.writer import MAX_ROUNDS, WriterTools, write_change, write_with_critic

CV = {"sections": [
    {"title": "Experience", "entries": [{"heading": "Data Engineering Intern, EGCO", "bullets": [
        "Built a retry framework cutting retry compute 99%",
    ]}]},
]}
FACTS = {1: {"id": 1, "project": "EGCO", "text": "Merged 10 notebooks, cutting runtime 37%", "tools": [], "metrics": []}}
CTX = CheckContext()  # 113 characters a line, as calibrated
GOOD = "Built a retry framework reloading failed slots, cutting retry compute 99%"
BAD = "Built a retry framework — cutting retry compute 99%"


def change(new_text=BAD, type="rewrite", target="0.0.0", fact_ids=(1,)):
    return Change(type=type, target=target, new_text=new_text, order=None, reason="why",
                  priority="optional", fact_ids=list(fact_ids))


# ---------------------------------------------------------------------------
# the tools
# ---------------------------------------------------------------------------
def tools_for(c=None):
    c = c or change()
    return WriterTools(c, CV, [FACTS[1]], CV["sections"][0]["entries"][0]["bullets"][0], CTX)


def test_check_rules_reports_hard_rules_only():
    t = tools_for()
    assert t.check_rules(BAD) == {"problems": ["Em or en dash: use a plain hyphen"]}
    assert t.check_rules("Retry framework with no number") == {"problems": []}  # "no verb / no number" are style only


def test_count_lines_spots_a_short_last_line():
    t = tools_for()
    # 22 words fit on the first line, leaving "word word word" (14 characters) alone on the second
    assert t.count_lines("word " * 25) == {"lines": 2, "characters_per_line": 113, "last_line_characters": 14,
                                           "short_last_line": True}
    assert t.count_lines(GOOD)["lines"] == 1


def test_verify_numbers_checks_the_current_line_and_cited_facts():
    t = tools_for()
    assert t.verify_numbers(GOOD) == {"not_in_sources": [], "numbers_from_different_facts": False}
    assert t.verify_numbers("Cut retry compute 99% and cost 50%")["not_in_sources"] == ["50"]
    assert t.verify_numbers("Cut retry compute 99% and runtime 37%")["numbers_from_different_facts"]
    header = WriterTools(change(type="header", target=None), CV, [], None, CTX)
    assert header.verify_numbers("AI · Data | Summer 2027 (May - Jul)")["not_in_sources"] == []


def test_lookup_fact_only_gives_this_changes_facts():
    t = tools_for()
    assert t.lookup_fact(1)["project"] == "EGCO"
    assert "error" in t.lookup_fact(2)


# ---------------------------------------------------------------------------
# the agent loop
# ---------------------------------------------------------------------------
class FakeGemini:
    """Plays the writer: each turn is a list of tool calls, or "FINAL: ..." text."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        meta = SimpleNamespace(prompt_token_count=10, candidates_token_count=5)
        turn = self.turns.pop(0) if self.turns else [("check_rules", {"text": BAD})]
        if isinstance(turn, str):
            return SimpleNamespace(function_calls=None, text=turn, usage_metadata=meta,
                                   candidates=[SimpleNamespace(content=types.Content(role="model", parts=[types.Part(text=turn)]))])
        fcs = [types.FunctionCall(name=n, args=a) for n, a in turn]
        content = types.Content(role="model", parts=[types.Part(function_call=f) for f in fcs])
        return SimpleNamespace(function_calls=fcs, text=None, usage_metadata=meta, candidates=[SimpleNamespace(content=content)])


def use_fake(monkeypatch, turns):
    fake = FakeGemini(turns)
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=fake))
    return fake


def checks(text):
    return [("check_rules", {"text": text}), ("count_lines", {"text": text}), ("verify_numbers", {"text": text})]


def test_the_loop_stops_in_code_once_a_checked_version_passes(monkeypatch):
    fake = use_fake(monkeypatch, [checks(BAD), checks(GOOD), "FINAL: never asked for"])
    text, log, turns = write_change(change(), CV, FACTS, ["No dashes"], CTX, "EGCO bullet 1")
    assert text == GOOD and turns == 2 and fake.calls == 2
    assert [entry["result"] for entry in log[:3]] == ["Em or en dash: use a plain hyphen", "1 lines", "all backed"]


def test_a_final_answer_is_used_when_the_model_gives_one(monkeypatch):
    use_fake(monkeypatch, [f"FINAL: {GOOD}"])
    text, log, turns = write_change(change(), CV, FACTS, [], CTX, "x")
    assert text == GOOD and log == [] and turns == 1


def test_out_of_turns_it_gives_its_best_version(monkeypatch):
    fake = use_fake(monkeypatch, [checks(BAD)] * MAX_ROUNDS + [f"FINAL: {BAD} again"])
    text, _, turns = write_change(change(), CV, FACTS, [], CTX, "x")
    assert text == f"{BAD} again" and turns == MAX_ROUNDS + 1 and fake.calls == MAX_ROUNDS + 1


def test_the_critic_variant(monkeypatch):
    fake = use_fake(monkeypatch, ["NO PROBLEMS"])
    assert write_with_critic(change(), CV, FACTS, [], CTX, "x")[0] == BAD and fake.calls == 1
    fake = use_fake(monkeypatch, ["- uses an em dash", f"FINAL: {GOOD}"])
    text, log, turns = write_with_critic(change(), CV, FACTS, [], CTX, "x")
    assert text == GOOD and turns == 2 and log[0]["tool"] == "critic"


# ---------------------------------------------------------------------------
# the pipeline step
# ---------------------------------------------------------------------------
def make_state(*changes):
    plan = ChangePlan(changes=list(changes), keep_as_is=[])
    return TailorState(run_id="r", tracking_id=1, cv=CV, jd_text="jd", facts=list(FACTS.values()), plan_draft=plan.model_dump())


def run_ctx():
    ctx = RunContext(rules=CTX)
    ctx.trace = [{"node": "write_changes"}]
    ctx._entry = ctx.trace[0]
    return ctx


def test_drafts_that_pass_are_left_alone_for_free(monkeypatch):
    monkeypatch.setattr(pipeline, "write_change", lambda *a: (_ for _ in ()).throw(AssertionError("called")))
    ctx = run_ctx()
    state = write_changes(make_state(change(GOOD), change(type="cut", new_text=None)), ctx)
    assert state.writer_notes == {} and "nothing to rewrite" in ctx.trace[0]["note"]


def test_a_failing_draft_is_rewritten_and_the_card_says_so(monkeypatch):
    monkeypatch.setattr(pipeline, "write_change", lambda c, cv, facts, rules, ctx, where: (
        GOOD, [{"tool": "check_rules", "args": {}, "result": "passes"}], 2))
    ctx = run_ctx()
    state = write_changes(make_state(change(BAD)), ctx)
    assert state.plan_draft["changes"][0]["new_text"] == GOOD
    assert state.writer_notes[0]["problemsBefore"] == ["Em or en dash: use a plain hyphen"]
    assert ctx.trace[0]["tools"][0]["change"] == "c1"
    assert "1 fixed · 0 need your edit" in ctx.trace[0]["note"]

    state = verify_plan(state, ctx)
    card = next(c for c in state.plan["changes"] if c["id"] == "c1")
    assert card["newText"] == GOOD and card["writer"]["passed"] and card["writer"]["turns"] == 2


def test_a_rewrite_that_makes_things_worse_is_not_kept(monkeypatch):
    worse = "Built a retry framework, cutting retry compute 99% and cost 50% — fast"
    monkeypatch.setattr(pipeline, "write_change", lambda *a: (worse, [], MAX_ROUNDS + 1))
    ctx = run_ctx()
    state = write_changes(make_state(change(BAD)), ctx)
    assert state.plan_draft["changes"][0]["new_text"] == BAD
    assert "0 fixed · 1 need your edit" in ctx.trace[0]["note"]
    card = next(c for c in verify_plan(state, ctx).plan["changes"] if c["id"] == "c1")
    assert card["writer"]["passed"] is False
