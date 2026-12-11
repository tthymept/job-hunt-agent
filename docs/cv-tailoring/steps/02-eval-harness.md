# Step 2: Eval harness + baseline

**Phase:** Measure first · **Depends on:** step 1 · **Status:** Built (11 Dec 2026), waiting for your eval cases. See the [build log](../BUILD_LOG.md#step-2-eval-harness--baseline-11-dec-2026)

## Goal

A command that runs a tailoring pipeline over your ~15 real cases and prints a table of scores. Two pipelines exist at the end of this step: `current` (today's `tailor_agent.py`) and `single_prompt` (one Gemini call with the whole CV, the JD and the rules). Every later step adds its pipeline to the same table.

## What you'll learn

- **Why evals come first.** Without a number from before the change, "the multi-agent version is better" is a feeling. With one, it's a result, even if the result is "it isn't".
- **Baselines.** The simplest thing that could work (one prompt) is what the complex system has to beat.
- **Record/replay caching.** LLM responses are cached by a hash of (model, prompt, config), so re-scoring doesn't spend the free-tier quota again and results can be reproduced.
- Choosing **metrics you can compute** rather than ones that sound good.

## Test set

`evals/cases/<company-role>/` (gitignored, since it holds your real CVs):

```
job_description.txt
master_cv.json      # the CV you started from (extract_agent output)
final_cv.pdf        # what you actually sent
final_cv.json       # made once from final_cv.pdf by extract_agent, then checked by hand
meta.json           # {"company_type": "...", "notes": "..."}
```

`evals/prepare.py` creates `final_cv.json` from each PDF and caches it. Check each one by hand once, since extraction errors would skew every score.

## Metrics

| Metric | How it's computed (all code, no LLM judge) |
| --- | --- |
| Hard-rule pass rate | share of output bullets with no hard violations (step 1 checker), plus a list of rules that couldn't be checked |
| Hallucination rate | share of output bullets containing a number or tool name that isn't in `master_cv.json`. This is a proxy until step 3, after which claims are checked against the fact bank. |
| Similarity to your final CV | for each bullet you sent, the best `difflib.SequenceMatcher` ratio against the pipeline's bullets, averaged. Also reported: how many of your rewritten bullets the pipeline touched at all. |
| Cost | input and output tokens from Gemini's `usage_metadata` |
| Latency | seconds per case (with replay off) |

Acceptance rate and the learning curve need the review UI (step 9) and are added in step 13.

## Design

```
evals/
├── run.py          # uv run python -m evals.run --pipeline current [--case acme-ds] [--no-cache]
├── prepare.py
├── pipelines.py    # name -> function(master_cv, jd, rules) -> tailored CV in a common shape
├── metrics.py
├── llm_cache.py    # wraps the Gemini client: hash key -> stored response (evals/.cache/, gitignored)
├── cases/          # gitignored
└── results/        # 2026-12-15-current.json + summary.md (tracked: numbers only, no CV text)
```

The common output shape is a list of `{where, original, new}` bullets, so every pipeline can be scored the same way. A small adapter converts today's `tailored_pairs` into it.

## Changes

| Where | Change |
| --- | --- |
| `evals/` | new, as above |
| `.gitignore` | `evals/cases/`, `evals/.cache/` |
| `src/job_hunt_agent/cv_tailor/prompts/single_prompt.md` | the baseline prompt (rules from brief §8, no fact bank yet) |

## Tests

`tests/test_eval_metrics.py`: each metric on tiny hand-made examples (e.g. a bullet with an invented "40%" counts as a hallucination, and identical text scores similarity 1.0). The runner itself isn't unit-tested.

## Done when

- `uv run python -m evals.run --pipeline current` and `--pipeline single_prompt` both finish on all cases.
- `evals/results/summary.md` has the first comparison table, and it is copied into the build log.
- A second run with replay on makes zero API calls.

## Not in this step

An LLM-as-judge score. If it's added later, it's reported separately and never replaces the code metrics.
