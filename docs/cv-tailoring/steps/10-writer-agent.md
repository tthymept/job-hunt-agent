# Step 10: Writer with tools (second agent)

**Phase:** The pipeline · **Depends on:** step 9 · **Status:** Built (11 Dec 2026). See the [build log](../BUILD_LOG.md#step-10-writer-with-tools-second-agent-11-dec-2026)

## Goal

Split writing out of the planner. The planner now decides *what* changes (intent + facts). A writer agent drafts each `new_text` and checks itself with deterministic tools until the text passes or it runs out of rounds. Then compare three designs honestly.

## What you'll learn

- **Self-correction with tools vs. an LLM critic.** A tool that says "line 2 is 12 characters, an orphan" is exact feedback. A critic model saying "this seems a bit long" is not. Which one wins in *your* eval is the interesting result.
- **Per-item agents.** One small agent loop per change (parallel-safe, capped), rather than one big agent for the whole CV.
- **Graceful failure.** A change that still fails after the cap goes to the user as "needs your edit" with the violations, instead of being quietly dropped or passed.

## Design

The planner's `Change` gains `intent: str` (e.g. "lead with the evaluation result, mention FastAPI"). `new_text` becomes optional.

**Writer tools** (all code, from earlier steps):

| Tool | Returns |
| --- | --- |
| `check_rules(text)` | violations (step 4) |
| `count_lines(text)` | estimated lines and last-line fill % (step 1; real measurement from step 12) |
| `lookup_fact(fact_id)` | the fact (only ids in this change's `fact_ids`) |
| `verify_numbers(text, fact_ids)` | numbers and tools in the text that aren't in those facts |

**Loop**: at most `MAX_ROUNDS = 4` per change. It stops early when the last `check_rules` and `verify_numbers` both came back empty for the final text. Code re-runs both checks on the final answer anyway, because the agent saying it's done doesn't prove it.

**Few-shot slot**: the prompt has an `examples` slot, left empty for now and filled in step 13.

**Comparison** (eval):

| Pipeline | Writing |
| --- | --- |
| `pipeline_v3` | planner writes the text directly (step 8) |
| `pipeline_v4_critic` | fixed writer → LLM critic → one rewrite |
| `pipeline_v4_tools` | writer agent with tools |

Report the hard-rule pass rate, hallucinations, similarity, tokens and seconds for each.

## Changes

| Where | Change |
| --- | --- |
| `cv_tailor/writer.py`, `cv_tailor/prompts/writer.md`, `cv_tailor/prompts/critic.md` | new |
| `planner.py` | outputs `intent`; `new_text` is optional |
| `pipeline.py` | `plan → write → verify_plan` |
| `Drawer.jsx` | stepper row "Writing 3/7"; a "needs your edit" state on a card with its violations; the agent's rounds per change visible in **How this was made** |

## Tests

`tests/test_writer.py`: a scripted model fixes a colon after a `check_rules` call; the cap gives "needs your edit"; `lookup_fact` refuses ids outside the change; a final answer that still breaks a rule is caught by the code re-check.

## Done when

- The three-way comparison table is in the build log, with your conclusion even if the tool agent isn't the winner.
- The pipeline uses whichever writer won.

## Not in this step

Real line measurement (step 12).
