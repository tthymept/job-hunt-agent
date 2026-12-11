# Step 6: Pipeline skeleton + runs

**Phase:** The pipeline · **Depends on:** step 5 · **Status:** Built (11 Dec 2026). Run migration 012. See the [build log](../BUILD_LOG.md#step-6-pipeline-skeleton--runs-11-dec-2026)

## Goal

A plain-Python orchestrator that runs nodes in order over a shared Pydantic state. It runs in the background, saves a trace of every node, and the drawer shows its progress live. The first pipeline is `parse_jd → eligibility → legacy_writer (today's tailor_cv) → rule_check`. Later steps replace nodes, not the runner.

## What you'll learn

- **What an orchestrator actually is**: a state object, a list of nodes (`state -> state`), rules for which node runs next, and a log of what happened. This is the core of LangGraph, written by hand, so step 11 has something to compare against.
- **Tracing**: recording the inputs, outputs, tokens and time of each node is what makes an LLM system debuggable.
- **Budgets**: a run that can loop needs a hard stop.
- **Long-running work in a web app**: start → return an id → poll.

## Design

```python
class TailorState(BaseModel):
    run_id: str
    user_id: int
    tracking_id: int
    cv: dict
    jd_text: str
    jd_profile: JDProfile | None = None
    eligibility: Eligibility | None = None
    tailor_anyway: bool = False
    evidence: list[RequirementEvidence] | None = None   # step 7
    plan: ChangePlan | None = None                       # step 8
    violations: list[Violation] = []
    stopped_reason: str | None = None                    # "blocked", "budget", "error: ..."

Node = Callable[[TailorState, RunContext], TailorState]

def run_pipeline(state, nodes, ctx):
    for node in nodes:
        if state.stopped_reason: break
        with ctx.trace(node.__name__):          # start/end time, tokens, short output summary
            state = node(state, ctx)
        ctx.save_progress(state, current=node.__name__)
    return state
```

- `RunContext` holds the user's rules, the LLM wrapper bound to this run (so every call adds to the run's token count and call count) and the budget (`MAX_LLM_CALLS = 25`, `MAX_TOKENS` in config). When the budget runs out it raises `BudgetExceeded`, and the runner turns that into `stopped_reason="budget"`.
- **Branching**: if `eligibility.overall == "blocked"` and not `tailor_anyway`, the node sets `stopped_reason="blocked"`. The UI then offers **Tailor anyway**, which starts a new run with the flag set.
- `llm.py` gains `ctx`-aware calls: it counts tokens and calls and records each prompt's hash and length in the trace (not the full prompt, to keep the trace small; the full prompt is kept in dev mode only).

## Changes

| Where | Change |
| --- | --- |
| `migrations/012_tailor_run.sql` | `user_job_tracking.tailor_run` (JSONB): the latest run for the job: `{run_id, status 'queued'|'running'|'done'|'stopped'|'failed', current_node, state, trace, llm_calls, tokens_in, tokens_out, started_at, finished_at}`. A new run replaces the last one; your review decisions are kept separately from step 9, so nothing learned is lost. |
| `cv_tailor/state.py`, `cv_tailor/pipeline.py`, `cv_tailor/llm.py` | as above |
| `api.py` | `POST /api/tracker/{id}/tailor-run` (body `{tailorAnyway}`; starts with `BackgroundTasks`), `GET /api/tracker/{id}/tailor-run` (status, current node, result; trace only for the owner) |
| `evals/pipelines.py` | `pipeline_v1` calls `run_pipeline` directly (no API, no DB) |
| `Drawer.jsx` | a **Classic / New (beta)** switch on the CV tab. New shows a **Tailor my CV** button and a stepper with one row per node (pending / spinner / ✓ / ✗ with the time taken), polling every 2 s. The result reuses the current bullet view plus rule badges for now. |
| `Drawer.jsx` | **How this was made** collapsible: the node table from the trace |

**Background runs and Render**: a free instance that restarts mid-run would leave a run stuck in `running`. On startup, any run still `running` after 10 minutes is marked `failed: interrupted`.

## Tests

`tests/test_pipeline.py`: with fake nodes, check node order, that a stop reason halts the run, that the budget stops the run cleanly, that the trace has one entry per node, and that the blocked → tailor-anyway path works. A test with the fake LLM checks that `pipeline_v1` produces the same bullets as `tailor_cv`.

## Done when

- In the drawer, clicking **Tailor my CV** shows each step completing, then the result.
- Closing and reopening the drawer during a run picks the progress back up.
- The eval shows `pipeline_v1` ≈ `current` (it's the same writer; the point is the plumbing).

## Not in this step

Any new intelligence. This step is plumbing only.
