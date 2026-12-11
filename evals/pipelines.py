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
"""

import contextlib
import io
import json
from pathlib import Path

from google.genai import types
from pydantic import BaseModel

from evals.cases import Case
from job_hunt_agent import tailor_agent
from job_hunt_agent.cv_tailor import llm
from job_hunt_agent.cv_tailor.pipeline import PIPELINE_V1, RunContext, run_pipeline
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


def run_pipeline_v1(case: Case, client) -> tuple[dict, dict]:
    """The step-by-step pipeline (cv_tailor/pipeline.py), with every Gemini call
    going through the eval cache. It uses the same writer as `current`, so the
    two should score the same: this checks the plumbing, not the writing."""
    old = tailor_agent.client, tailor_agent._embedding_cache, llm.client
    tailor_agent.client, tailor_agent._embedding_cache, llm.client = client, {}, client
    try:
        ctx = RunContext(rules=CheckContext())
        state = TailorState(run_id="eval", tracking_id=0, cv=case.master_cv, jd_text=case.jd, tailor_anyway=True)
        state = run_pipeline(state, PIPELINE_V1, ctx)
    finally:
        tailor_agent.client, tailor_agent._embedding_cache, llm.client = old
    if state.stopped_reason:
        raise RuntimeError(state.stopped_reason)
    cv, _ = tailor_agent.apply_rewrites(state.tailored)
    return cv, {"steps": [f"{e['node']}:{e['status']}" for e in ctx.trace]}


PIPELINES = {
    "your_final": run_your_final,
    "no_change": run_no_change,
    "current": run_current,
    "single_prompt": run_single_prompt,
    "pipeline_v1": run_pipeline_v1,
}
# Free to run, so they're always included in the summary for reference
REFERENCE_PIPELINES = ("your_final", "no_change")
