"""
state.py
--------
TailorState: everything one tailoring run knows. It's passed from step to step
in pipeline.py: each step reads what it needs and fills in its own part.
Later steps add their fields here (evidence, plan, ...).
"""

from pydantic import BaseModel

from job_hunt_agent.cv_tailor.jd_parser import JDProfile


class TailorState(BaseModel):
    run_id: str
    tracking_id: int
    cv: dict                                # the CV to tailor (sections -> entries -> bullets)
    cv_source: str = "master"               # "master" (My CV) or "job" (a tracked job's uploaded CV)
    cv_label: str = ""                      # which job, e.g. "Agoda · AI Engineer Intern"
    cv_pdf: bytes | None = None             # the CV's PDF: read if the CV hasn't been, and measured
    jd_text: str
    job_title: str = ""
    employer: str = ""
    me: dict = {}                           # the About me details, for the fit check
    tailor_anyway: bool = False             # the user chose to go on past a blocked fit check
    # The user's confirmed facts: {id, project, text, tools, metrics, sourceRef, embedding}
    facts: list[dict] = []

    # Filled in by the steps
    cv_is_new: bool = False                 # read_cv: read from cv_pdf in this run, so it should be saved
    layout: dict | None = None              # read_cv: the CV's measured layout (measure.py), if its PDF could be read
    jd_profile: JDProfile | None = None     # read_jd (or a saved reading passed in)
    jd_profile_is_new: bool = False         # read in this run, so it should be saved
    eligibility: dict | None = None         # check_fit
    evidence: list[dict] | None = None      # map_evidence: one entry per requirement
    fit: dict | None = None                 # map_evidence: score, tier, must-have gaps
    # map_evidence: embeddings made in this run for facts that had none, so they can be saved
    new_fact_embeddings: dict[int, list[float]] = {}
    plan_draft: dict | None = None          # plan_changes: the planner's ChangePlan, before checks
    replanned: bool = False                 # plan_changes: asked again because of the line budget
    # write_changes: what the writer agent did, by change index: {ran, turns, problemsBefore}
    writer_notes: dict[int, dict] = {}
    plan: dict | None = None                # verify_plan: verdict, change cards, keep as is
    tailored: dict | None = None            # write_suggestions: the tailor agent's output
    suggestions: list[dict] | None = None   # check_rules: what the drawer shows
    # LangGraph engine only (graph.py): the user's decisions, {change id: decision},
    # handed in when they finish reviewing, and the final check that follows
    review_decisions: dict[str, dict] = {}
    final_check: dict | None = None

    # Set by a step to end the run early: "blocked", "budget: ...", or "error: ..."
    stopped_reason: str | None = None
