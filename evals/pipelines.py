"""
pipelines.py
------------
Every way of tailoring a CV that the evals compare. Each pipeline takes a case
and a Gemini client and returns (the CV it would send, notes), so all of them
are scored the same way.

    your_final     what you actually sent: the reference (no API calls)
    no_change      the master CV untouched: what "doing nothing" scores (no API calls)
    current        today's tailor_agent.py
    single_prompt  one Gemini call with the whole CV, the JD and the rules: the
                   baseline every multi-step pipeline has to beat
    pipeline_v1    the step-by-step pipeline (step 6), with today's writer inside
    pipeline_v2    + the evidence mapper agent (step 7)
    pipeline_v2_retrieval   the same, with plain retrieval instead of the agent
    pipeline_v3    the planner instead of the classic writer (step 8)
    pipeline_v4_critic   + failing drafts fixed by a critic model and one rewrite (step 10)
    pipeline_v4_tools    + failing drafts fixed by the writer agent with exact tools (step 10)
    pipeline_v4_langgraph   pipeline_v4_tools on the LangGraph engine (step 11): with
                   the eval cache replaying the same answers, it must score the same
"""

import contextlib
import copy
import io
import json
from pathlib import Path

from google.genai import types
from pydantic import BaseModel

from evals.cases import Case
from job_hunt_agent import tailor_agent
from job_hunt_agent.cv_tailor import llm
from job_hunt_agent.cv_tailor.embeddings import embed_texts
from job_hunt_agent.cv_tailor.evidence import fit_score, map_with_retrieval, requirements_to_map
from job_hunt_agent.cv_tailor.pipeline import (
    PIPELINE_V1, PIPELINE_V2, PIPELINE_V3, PIPELINE_V4, RunContext, polish, run_pipeline,
)
from job_hunt_agent.cv_tailor.writer import write_with_critic
from job_hunt_agent.cv_tailor.planner import apply_changes, cards_to_changes
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState

PROMPTS_DIR = Path(__file__).parent / "prompts"


def run_your_final(case: Case, client) -> tuple[dict, dict]:
    return case.final_cv, {}


def run_no_change(case: Case, client) -> tuple[dict, dict]:
    return case.master_cv, {}


def run_current(case: Case, client) -> tuple[dict, dict]:
    old_client, old_cache = tailor_agent.client, tailor_agent._embedding_cache
    tailor_agent.client, tailor_agent._embedding_cache = client, {}
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # tailor_cv prints its progress
            tailored = tailor_agent.tailor_cv(case.master_cv, case.jd)
    finally:
        tailor_agent.client, tailor_agent._embedding_cache = old_client, old_cache
    cv, _ = tailor_agent.apply_rewrites(tailored)
    # Rewrites the agent couldn't pair with a line can't be placed in the CV
    unplaced = sum(
        1
        for section in tailored.get("sections", [])
        for entry in section.get("entries", [])
        for pair in entry.get("tailored_pairs") or []
        if pair.get("original") is None
    )
    return cv, {"unplaced_rewrites": unplaced}


class Entry(BaseModel):
    heading: str = ""
    subheading: str | None = None
    dates: str | None = None
    bullets: list[str] = []


class Section(BaseModel):
    title: str
    entries: list[Entry]


class TailoredCV(BaseModel):
    sections: list[Section]


SINGLE_PROMPT_MODEL = tailor_agent.GEN_MODEL  # same model as today's agent, for a fair comparison


def strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    return text


def run_single_prompt(case: Case, client) -> tuple[dict, dict]:
    prompt = (
        (PROMPTS_DIR / "single_prompt.md").read_text(encoding="utf-8")
        .replace("{{JOB_DESCRIPTION}}", case.jd)
        .replace("{{CV_JSON}}", json.dumps(case.master_cv, ensure_ascii=False))
    )
    response = client.models.generate_content(
        model=SINGLE_PROMPT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2, response_mime_type="application/json"),
    )
    cv = TailoredCV.model_validate_json(strip_fences(response.text or ""))
    return cv.model_dump(), {}


def run_engine(case: Case, client, nodes, engine: str = "plain") -> tuple[dict, dict]:
    """Runs the step-by-step pipeline (cv_tailor/pipeline.py, or graph.py for
    the LangGraph engine) with these nodes, every Gemini call going through the
    eval cache."""
    old = tailor_agent.client, tailor_agent._embedding_cache, llm.client
    tailor_agent.client, tailor_agent._embedding_cache, llm.client = client, {}, client
    try:
        ctx = RunContext(rules=CheckContext())
        state = TailorState(run_id="eval", tracking_id=0, cv=case.master_cv, jd_text=case.jd,
                            tailor_anyway=True, facts=copy.deepcopy(case.facts))
        if engine == "langgraph":
            from langgraph.checkpoint.memory import InMemorySaver
            from job_hunt_agent.cv_tailor.graph import run_graph
            # Ends paused for a review nobody gives here: the plan is what's scored
            state, _ = run_graph(state, nodes, ctx, InMemorySaver())
        else:
            state = run_pipeline(state, nodes, ctx)
    finally:
        tailor_agent.client, tailor_agent._embedding_cache, llm.client = old
    if state.stopped_reason:
        raise RuntimeError(state.stopped_reason)
    notes = {"steps": [f"{e['node']}:{e['status']}" for e in ctx.trace]}
    if state.plan is not None:
        # The planner's changes that passed every check (not "confirm first")
        usable = [c for c in state.plan["changes"] if c["status"] == "ok"]
        cv = apply_changes(case.master_cv, cards_to_changes(usable))
        notes["plan_changes"] = len(state.plan["changes"])
        notes["plan_confirm_first"] = len(state.plan["changes"]) - len(usable)
        rewritten = [c for c in state.plan["changes"] if c.get("writer")]
        notes["writer_rewrites"] = len(rewritten)
        notes["writer_fixed"] = sum(c["writer"]["passed"] for c in rewritten)
    else:
        cv, _ = tailor_agent.apply_rewrites(state.tailored)
    if state.evidence:
        notes["evidence_coverage"] = sum(e["strength"] != "gap" for e in state.evidence) / len(state.evidence)
        notes["evidence_tool_calls"] = sum(len(e.get("tools", [])) for e in ctx.trace)
    return cv, notes


def run_pipeline_v1(case: Case, client) -> tuple[dict, dict]:
    """Step 6: the classic writer inside the pipeline. It should score the same
    as `current`: this checks the plumbing, not the writing."""
    return run_engine(case, client, PIPELINE_V1)


def run_pipeline_v2(case: Case, client) -> tuple[dict, dict]:
    """Step 7: adds the evidence mapper agent (the writer doesn't use its
    evidence yet, so the CV scores match v1; compare evidence coverage and cost)."""
    return run_engine(case, client, PIPELINE_V2)


def run_pipeline_v3(case: Case, client) -> tuple[dict, dict]:
    """Step 8: the planner replaces the classic writer. The CV scored is the
    master CV with the changes that passed every check."""
    return run_engine(case, client, PIPELINE_V3)


def run_pipeline_v4_tools(case: Case, client) -> tuple[dict, dict]:
    """Step 10: the writer agent fixes drafts that fail a check, with exact tools."""
    return run_engine(case, client, PIPELINE_V4)


def run_pipeline_v4_langgraph(case: Case, client) -> tuple[dict, dict]:
    """Step 11: the same pipeline on the LangGraph engine."""
    return run_engine(case, client, PIPELINE_V4, engine="langgraph")


def write_changes_critic(state: TailorState, ctx: RunContext) -> TailorState:
    """write_changes with a critic model instead of tools: problems in words, one rewrite."""
    return polish(state, ctx, write_with_critic)


def run_pipeline_v4_critic(case: Case, client) -> tuple[dict, dict]:
    """Step 10's comparison: the same drafts fixed by a critic + one rewrite."""
    nodes = [n if n.__name__ != "write_changes" else write_changes_critic for n in PIPELINE_V4]
    return run_engine(case, client, nodes)


def map_evidence_retrieval(state: TailorState, ctx: RunContext) -> TailorState:
    """map_evidence without the agent: the nearest facts by similarity alone."""
    requirements = requirements_to_map(state.jd_profile)
    missing = [f for f in state.facts if not f.get("embedding")]
    for fact, vector in zip(missing, embed_texts([f["text"] for f in missing]) if missing else []):
        fact["embedding"] = vector
    state.evidence = map_with_retrieval(requirements, state.facts)
    state.fit = fit_score(state.evidence)
    return state


def run_pipeline_v2_retrieval(case: Case, client) -> tuple[dict, dict]:
    """Step 7's comparison: v2 with the agent swapped for plain retrieval."""
    nodes = [n if n.__name__ != "map_evidence" else map_evidence_retrieval for n in PIPELINE_V2]
    return run_engine(case, client, nodes)


PIPELINES = {
    "your_final": run_your_final,
    "no_change": run_no_change,
    "current": run_current,
    "single_prompt": run_single_prompt,
    "pipeline_v1": run_pipeline_v1,
    "pipeline_v2": run_pipeline_v2,
    "pipeline_v2_retrieval": run_pipeline_v2_retrieval,
    "pipeline_v3": run_pipeline_v3,
    "pipeline_v4_critic": run_pipeline_v4_critic,
    "pipeline_v4_tools": run_pipeline_v4_tools,
    "pipeline_v4_langgraph": run_pipeline_v4_langgraph,
}
# Free to run, so they're always included in the summary for reference
REFERENCE_PIPELINES = ("your_final", "no_change")
