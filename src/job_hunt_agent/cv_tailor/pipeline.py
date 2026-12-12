"""
pipeline.py
-----------
The tailoring pipeline, written as a plain-Python state machine:

    state   TailorState (state.py), passed from step to step
    nodes   functions (state, ctx) -> state, run in order
    trace   what each step did: status, time, AI calls, tokens, a short note
    budget  the most AI calls and tokens a run may use (llm.Budget)

A run ends early when a step sets state.stopped_reason: a job the fit check
blocks (unless the user chose "Tailor anyway"), the budget running out,
Gemini's rate limit not clearing after retries, or an error. The runner never talks to the database: the caller passes
`on_progress` to save the trace as it changes (api.py) or ignores it (evals).

Step 11 rebuilds this with LangGraph (graph.py), behind PIPELINE_ENGINE. Both
engines run each step through run_step, so they record the same trace and end
in the same state. Writing it by hand first shows what such a framework
actually does: hold state, run nodes, decide what's next, record it.
"""

import contextlib
import io
import os
import time
from dataclasses import dataclass, field, replace
from typing import Callable

from job_hunt_agent import tailor_agent
from job_hunt_agent.extract_agent import extract_cv_structure
from job_hunt_agent.cv_tailor.eligibility import check_eligibility
from job_hunt_agent.cv_tailor.embeddings import embed_texts
from job_hunt_agent.cv_tailor.evidence import check_evidence, fit_score, map_with_agent, requirements_to_map
from job_hunt_agent.cv_tailor.jd_parser import parse_jd
from job_hunt_agent.cv_tailor.measure import LayoutError, read_layout
from job_hunt_agent.cv_tailor.llm import Budget, BudgetExceeded, RateLimited, budget_scope
from job_hunt_agent.cv_tailor.default_rules import DEFAULT_RULES
from job_hunt_agent.cv_tailor.planner import (
    MAX_CHANGES, ChangePlan, TextCheck, budget_note, check_change_text, check_plan, draft_plan, is_valid, label,
    line_growth, lines_over, locate, make_verdict,
)
from job_hunt_agent.cv_tailor.writer import write_change
from job_hunt_agent.cv_tailor.rules import CheckContext, page_room, rules_for_prompt
from job_hunt_agent.cv_tailor.state import TailorState
from job_hunt_agent.cv_tailor.suggestions import tailored_groups

# The most a run may use. The classic tailor agent makes about one call per
# relevant CV entry plus two for embeddings (a 13-entry CV took 16 calls and
# ~5,000 tokens), and the evidence mapper up to 2 per round (a search turn and
# its embeddings) plus one answer. The cap is there to stop a runaway loop,
# not a normal run.
MAX_LLM_CALLS = 60
MAX_TOKENS = 150_000

# Which engine runs the pipeline: "plain" (run_pipeline below) or "langgraph"
# (graph.py). Both give the same result; a run remembers the one it started on.
ENGINES = ("plain", "langgraph")
PIPELINE_ENGINE = os.environ.get("PIPELINE_ENGINE", "plain")


@dataclass
class RunContext:
    rules: CheckContext
    # The user's rules as saved (users.rules), for prompts. Empty: the default pack.
    rule_rows: list[dict] = field(default_factory=list)
    budget: Budget = field(default_factory=lambda: Budget(MAX_LLM_CALLS, MAX_TOKENS))
    # Called with (trace, current node name or None) whenever the trace changes
    on_progress: Callable[[list[dict], str | None], None] | None = None
    trace: list[dict] = field(default_factory=list)
    _entry: dict | None = None  # the trace entry of the step that's running

    def note(self, text: str) -> None:
        """A short line about what the running step did, for the trace."""
        if self._entry is not None:
            self._entry["note"] = text

    def log_tool(self, call: dict) -> None:
        """One tool call an agent step made: {tool, args, result}."""
        if self._entry is not None:
            self._entry.setdefault("tools", []).append(call)

    def report(self, current: str | None) -> None:
        if self.on_progress:
            self.on_progress(self.trace, current)


Node = Callable[[TailorState, RunContext], TailorState]


# ---------------------------------------------------------------------------
# THE STEPS
# ---------------------------------------------------------------------------
def read_cv(state: TailorState, ctx: RunContext) -> TailorState:
    """The CV to tailor. The master CV and a job's CV read before are already
    in the state; a job's CV not read yet is read here, once (extract_agent).
    Its PDF is then measured (measure.py, all code): from here on, every line
    count in the run uses the CV's real font, width and room on the page."""
    if state.cv:
        note = ("Your master CV" if state.cv_source == "master"
                else f"The CV uploaded for {state.cv_label} (read before)")
    elif state.cv_pdf:
        state.cv = extract_cv_structure(state.cv_pdf)
        state.cv_is_new = True
        bullets = sum(len(e.get("bullets") or []) for s in state.cv.get("sections", []) for e in s.get("entries", []))
        note = f"Read the CV uploaded for {state.cv_label}: {len(state.cv.get('sections', []))} sections, {bullets} lines"
    else:
        raise ValueError("No CV to tailor")

    if not state.cv_pdf:
        note += " · lines estimated (no PDF to measure)"
    else:
        try:
            state.layout = read_layout(state.cv_pdf)
            ctx.rules = replace(ctx.rules, layout=state.layout)
            note += " · " + layout_note(state.layout)
        except LayoutError as e:
            note += f" · lines estimated: {e}"
    state.cv_pdf = None  # read and measured: the file isn't needed again (or kept in a paused run)
    ctx.note(note)
    return state


def layout_note(layout: dict) -> str:
    check = layout["check"]
    room = (f"room for {int(layout['spareLines'])} more line{'s' if int(layout['spareLines']) != 1 else ''}"
            if layout["pages"] == 1 else f"already {layout['pages']} pages")
    return (f"measured from its PDF: {layout['font']} {layout['size']:g} pt, {room}, "
            f"line breaks match on {check['measuredRight']} of {check['bullets']} bullets")


def read_jd(state: TailorState, ctx: RunContext) -> TailorState:
    if state.jd_profile is not None:
        ctx.note("Used the saved reading of this description")
        return state
    state.jd_profile = parse_jd(state.jd_text, state.job_title, state.employer)
    state.jd_profile_is_new = True
    ctx.note(f"{state.jd_profile.company_type}, {len(state.jd_profile.requirements)} requirements")
    return state


def check_fit(state: TailorState, ctx: RunContext) -> TailorState:
    state.eligibility = check_eligibility(state.jd_profile, state.me)
    overall = state.eligibility["overall"]
    if overall == "blocked" and not state.tailor_anyway:
        state.stopped_reason = "blocked"
        ctx.note("Blocked: stopped here. Choose Tailor anyway to go on.")
    else:
        ctx.note(f"{overall}{' (tailoring anyway)' if overall == 'blocked' else ''}")
    return state


def map_evidence(state: TailorState, ctx: RunContext) -> TailorState:
    """The evidence mapper agent (evidence.py): which confirmed fact proves
    each requirement, and the fit score that follows."""
    requirements = requirements_to_map(state.jd_profile)
    if not requirements:
        state.evidence, state.fit = [], None
        ctx.note("No skill or experience requirements to match")
        return state
    if not state.facts:
        state.evidence = check_evidence([], requirements, [])
        state.fit = fit_score(state.evidence)
        ctx.note("No confirmed facts yet: confirm some on My CV → Facts")
        return state

    # Facts confirmed or edited since the last run have no embedding yet
    missing = [f for f in state.facts if not f.get("embedding")]
    if missing:
        for fact, vector in zip(missing, embed_texts([f["text"] for f in missing])):
            fact["embedding"] = vector
            state.new_fact_embeddings[fact["id"]] = vector

    state.evidence, tool_log = map_with_agent(requirements, state.facts)
    # Searched: no later step needs the embeddings (768 numbers per fact), and
    # they made most of a paused run's saved state (graph.py)
    for fact in state.facts:
        fact.pop("embedding", None)
    for entry in tool_log:
        ctx.log_tool(entry)
    state.fit = fit_score(state.evidence)
    counts = {s: sum(e["strength"] == s for e in state.evidence) for s in ("strong", "partial", "gap")}
    ctx.note(f"{counts['strong']} strong, {counts['partial']} partial, {counts['gap']} gaps · "
             f"Tier {state.fit['tier']} ({state.fit['score']:.0%}) · {len(tool_log)} tool calls")
    return state


def plan_once(state: TailorState, ctx: RunContext) -> TailorState:
    """One planner call (planner.py) for a short change list. When there's a
    plan already, it's the second try: the planner is told how many lines too
    long the first one was."""
    rows = ctx.rule_rows or [{**r, "active": True} for r in DEFAULT_RULES]
    rule_texts = rules_for_prompt(rows, state.jd_profile.company_type)
    args = (state.cv, state.jd_profile, state.evidence, state.facts, rule_texts, ctx.rules, state.me)
    if state.plan_draft is None:
        plan = draft_plan(*args)
    else:
        first = ChangePlan.model_validate(state.plan_draft)
        plan = draft_plan(*args, retry_note=budget_note(first, lines_over(state.cv, first, ctx.rules)))
        state.replanned = True
    state.plan_draft = plan.model_dump()
    ctx.note(f"{len(plan.changes)} changes drafted"
             + (" (asked again: the first plan made the CV longer)" if state.replanned else ""))
    return state


def needs_replan(state: TailorState, ctx: RunContext) -> bool:
    """The plan doesn't fit the page (or makes the CV longer, when the page
    isn't measured) and the planner hasn't had its second try."""
    if state.replanned or state.plan_draft is None:
        return False
    return lines_over(state.cv, ChangePlan.model_validate(state.plan_draft), ctx.rules) > 0


def plan_changes(state: TailorState, ctx: RunContext) -> TailorState:
    """The planner, asked once more if its plan would make the CV longer. (The
    LangGraph engine runs plan_once and draws the second try as an edge.)"""
    state = plan_once(state, ctx)
    if needs_replan(state, ctx):
        state = plan_once(state, ctx)
    return state


# Changes with text the writer can work on
WRITABLE = ("rewrite", "add", "skills", "header")


def problems(checked: TextCheck) -> list[str]:
    """What a text fails, in words, for the trace and the card."""
    found = [i["message"] for i in checked.hard_issues]
    if checked.unsupported:
        found.append("not backed by a fact: " + ", ".join(checked.unsupported))
    if checked.mixed_sources:
        found.append("numbers from different facts")
    return found


def badness(checked: TextCheck) -> tuple[int, int, int]:
    return (len(checked.unsupported), int(checked.mixed_sources), len(checked.hard_issues))


def polish(state: TailorState, ctx: RunContext, write) -> TailorState:
    """Sends every draft that fails a check to `write` (the writer agent, or
    another way of rewriting, in the evals) and keeps its text if it's no worse.
    A draft that passes is left alone, at no cost."""
    plan = ChangePlan.model_validate(state.plan_draft)
    by_id = {f["id"]: f for f in state.facts}
    rows = ctx.rule_rows or [{**r, "active": True} for r in DEFAULT_RULES]
    hard_rules = [r["rule_text"] for r in rows if r.get("active") and r["kind"] == "hard"]
    fixed = failed = 0
    for i, change in enumerate(plan.changes[:MAX_CHANGES]):
        if change.type not in WRITABLE or is_valid(state.cv, change):
            continue
        before = check_change_text(change, change.new_text, state.cv, by_id, ctx.rules)
        if before.passes:
            continue
        where = "Header line" if change.type == "header" else label(state.cv, locate(state.cv, change.target))
        text, log, turns = write(change, state.cv, by_id, hard_rules, ctx.rules, where)
        for entry in log:
            ctx.log_tool({**entry, "change": f"c{i + 1}"})
        after = check_change_text(change, text, state.cv, by_id, ctx.rules)
        if badness(after) <= badness(before):
            change.new_text = text
        state.writer_notes[i] = {"ran": True, "turns": turns, "problemsBefore": problems(before)}
        fixed += after.passes
        failed += not after.passes
    state.plan_draft = plan.model_dump()
    ran = fixed + failed
    ctx.note("Every draft passed the checks: nothing to rewrite" if not ran
             else f"{ran} draft{'s' if ran != 1 else ''} failed a check · {fixed} fixed · {failed} need your edit")
    return state


def write_changes(state: TailorState, ctx: RunContext) -> TailorState:
    """The writer agent (writer.py) on every draft that fails a check."""
    return polish(state, ctx, write_change)


def verify_plan(state: TailorState, ctx: RunContext) -> TailorState:
    """Code checks every change (planner.check_plan), then gives the verdict."""
    plan = ChangePlan.model_validate(state.plan_draft)
    cards, keep, dropped = check_plan(plan, state.cv, state.facts, ctx.rules, state.writer_notes)
    growth = line_growth(state.cv, plan, ctx.rules)
    verdict = make_verdict(cards, growth - page_room(ctx.rules), measured=bool(ctx.rules.layout))
    state.plan = {"verdict": verdict, "changes": cards, "keepAsIs": keep,
                  "lineDelta": growth, "pageRoom": page_room(ctx.rules), "dropped": dropped}
    confirm = sum(c["status"] == "confirm_first" for c in cards)
    breaking = sum(any(i["severity"] == "hard" for i in c["issues"]) for c in cards)
    ctx.note(("Ready to send" if verdict["status"] == "ready" else f"{verdict['mustFix']} must-fix")
             + f" · {len(cards)} changes · {confirm} confirm first · {breaking} break a hard rule"
             + f" · {len(dropped)} dropped (bad target) · lines {growth:+d}"
             + (f" (room for {page_room(ctx.rules)})" if ctx.rules.layout else ""))
    return state


def write_suggestions(state: TailorState, ctx: RunContext) -> TailorState:
    # The classic agent calls Gemini through its own MeteredClient, so its
    # calls get retries and count against this run's budget too
    with contextlib.redirect_stdout(io.StringIO()):  # tailor_cv prints its progress
        state.tailored = tailor_agent.tailor_cv(state.cv, state.jd_text)
    entries = [e for s in state.tailored.get("sections", []) for e in s.get("entries", [])]
    tailored = [e for e in entries if e.get("status") == "tailored"]
    rewrites = sum(len(e.get("tailored_pairs") or []) for e in tailored)
    ctx.note(f"{rewrites} rewrites across {len(tailored)} of {len(entries)} CV entries")
    return state


def check_rules(state: TailorState, ctx: RunContext) -> TailorState:
    state.suggestions = tailored_groups(state.tailored, ctx.rules)
    lines = [line for group in state.suggestions for line in group["lines"]]
    hard = sum(any(i["severity"] == "hard" for i in line["issues"]) for line in lines)
    ctx.note(f"{hard} of {len(lines)} rewrites break a hard rule")
    return state


LABELS = {
    "read_cv": "Reading your CV",
    "read_jd": "Reading the job description",
    "check_fit": "Checking eligibility",
    "map_evidence": "Matching your facts",
    "plan_changes": "Planning changes",
    "write_changes": "Polishing the wording",
    "verify_plan": "Checking the plan",
    "write_suggestions": "Writing suggestions",
    "check_rules": "Checking your rules",
}

# Version 1 (step 6): the classic tailor agent, inside the new pipeline.
PIPELINE_V1: list[Node] = [read_jd, check_fit, write_suggestions, check_rules]
# Version 2 (step 7): adds the evidence mapper agent. Later steps replace
# nodes; the runner stays the same.
PIPELINE_V2: list[Node] = [read_jd, check_fit, map_evidence, write_suggestions, check_rules]
# Version 3 (step 8): the planner replaces the classic writer. About 1 call
# instead of one per CV entry.
PIPELINE_V3: list[Node] = [read_cv, read_jd, check_fit, map_evidence, plan_changes, verify_plan]
# Version 4 (step 10): the writer agent fixes drafts that fail a check
PIPELINE_V4: list[Node] = [read_cv, read_jd, check_fit, map_evidence, plan_changes, write_changes, verify_plan]
# What the app runs
PIPELINE = PIPELINE_V4


# ---------------------------------------------------------------------------
# THE RUNNER
# ---------------------------------------------------------------------------
def initial_trace(nodes: list[Node]) -> list[dict]:
    return [{"node": n.__name__, "label": LABELS.get(n.__name__, n.__name__), "status": "pending"} for n in nodes]


def run_step(node: Node, state: TailorState, ctx: RunContext, entry: dict) -> TailorState:
    """Runs one step and records it in its trace entry: status, time, AI calls,
    tokens. Never raises: an error ends the run with stopped_reason
    "error: ...". A step run twice (the planner's second try, in the LangGraph
    engine) adds to the same entry."""
    used = ctx.budget.used
    entry["status"] = "running"
    ctx._entry = entry
    ctx.report(entry["node"])
    calls, tokens_in, tokens_out = used.calls, used.tokens_in, used.tokens_out
    started = time.monotonic()
    try:
        with budget_scope(ctx.budget):
            state = node(state, ctx)
        entry["status"] = "done"
    except BudgetExceeded as e:
        state.stopped_reason = f"budget: {e}"
        entry["status"] = "stopped"
        entry["note"] = f"Stopped: {e}"
    except RateLimited:
        # Still limited after every retry: most likely the daily limit
        state.stopped_reason = "rate_limited"
        entry["status"] = "stopped"
        entry["note"] = "Stopped: Gemini's rate limit didn't clear after several retries"
    except Exception as e:
        state.stopped_reason = f"error: {type(e).__name__}: {e}"
        entry["status"] = "failed"
        entry["note"] = f"{type(e).__name__}: {e}"[:300]
    entry["seconds"] = round(entry.get("seconds", 0) + time.monotonic() - started, 2)
    entry["llmCalls"] = entry.get("llmCalls", 0) + used.calls - calls
    entry["tokensIn"] = entry.get("tokensIn", 0) + used.tokens_in - tokens_in
    entry["tokensOut"] = entry.get("tokensOut", 0) + used.tokens_out - tokens_out
    ctx._entry = None
    ctx.report(None)
    return state


def run_pipeline(state: TailorState, nodes: list[Node], ctx: RunContext) -> TailorState:
    """Runs the nodes in order, recording each in ctx.trace, until they're all
    done or one sets state.stopped_reason. Never raises."""
    ctx.trace = initial_trace(nodes)
    for entry, node in zip(ctx.trace, nodes):
        if state.stopped_reason:
            entry["status"] = "skipped"
            continue
        state = run_step(node, state, ctx, entry)
    return state
