# Step 11: Port to LangGraph

**Phase:** The pipeline · **Depends on:** step 10 · **Status:** Built (12 Dec 2026). Chose **plain** as the default; LangGraph stays behind `PIPELINE_ENGINE` until step 15. See the [build log](../BUILD_LOG.md#step-11-port-to-langgraph-12-dec-2026) for what changed from this plan.

## Goal

Rebuild the same pipeline as a LangGraph `StateGraph`, with identical nodes and identical eval results, and use what the framework adds: conditional edges, an interrupt for human review, and checkpointing. Keep the plain-Python runner for one more step so the two can be compared.

## What you'll learn

- **What a framework actually gives you** compared to your step 6 runner: declared edges instead of `if` statements, resuming after a pause (interrupt + checkpointer), built-in streaming of node updates, and a graph you can draw.
- **What it costs**: a dependency, new concepts, and debugging through someone else's abstractions. You'll be able to say from experience, not from a blog post, when it's worth it.

## Design

- Nodes stay the same functions. A small adapter turns `(state, ctx) -> state` into LangGraph's `state -> partial update`.
- **Edges**: `parse_jd → eligibility →(blocked & !tailor_anyway)→ END`, otherwise `→ map_evidence → plan → write → verify_plan`. `verify_plan` loops back to `plan` once if the line budget fails (this replaces the hand-written re-ask in step 8).
- **Interrupt**: `interrupt_before=["human_review"]`. Review decisions resume the graph, which then runs `apply_review` and saves the feedback.
- **Checkpointer**: LangGraph's own Postgres checkpointer creates 3 tables of its own. To keep to the 2-table design, write a small checkpointer that saves the graph state in `user_job_tracking.tailor_run`, so a paused run still survives a Render restart. (Comparing that with the built-in one is part of what this step teaches.)
- **Tracing**: map LangGraph's streamed updates into the existing `trace` JSON so the UI doesn't change.
- Write the graph out as Mermaid into `docs/cv-tailoring/graph.md`.

## Changes

| Where | Change |
| --- | --- |
| `pyproject.toml` | `langgraph` |
| `cv_tailor/graph.py` | the graph |
| `pipeline.py` | `PIPELINE_ENGINE = "plain" | "langgraph"` switch in config |
| `api.py` | review decisions resume the graph (when the engine is langgraph) |
| `evals/` | run `pipeline_v4` on both engines; the numbers must match apart from LLM non-determinism (replay cache makes them equal) |

## Tests

`tests/test_graph.py`: both engines give the same final state with the fake LLM; the blocked path ends early; the budget loop runs at most once; resume after interrupt applies the decisions.

## Done when

- Both engines give the same eval numbers with replay on.
- The build log has a short honest comparison: lines of code, what got simpler, what got harder, and which you'd pick for this project and why.
- The default engine is switched to whichever you chose. The other is deleted in step 15.

## Not in this step

New behaviour. This step is a port.
