# Step 15: Cutover + results write-up

**Phase:** Wrap-up · **Depends on:** step 14 · **Status:** Write-up done (12 Dec 2026): [RESULTS.md](../RESULTS.md) and the main README. **The cutover waits**: the eval cases aren't in, so the Classic flow stays until the eval decides, and the LangGraph engine is kept behind `PIPELINE_ENGINE` (off by default) instead of deleted.

## Goal

Retire the old tailor flow (if the eval says the new one is better), remove the unused orchestration engine, update the main README, and write up the results honestly for your portfolio.

## What you'll learn

- **Retiring a feature safely**: data migration, keeping old saved results readable, removing dead code.
- **Writing results as a report you can defend in an interview**: what was tried, what won, what didn't, the cost, and the limits.

## Design

**Cutover** (only if `pipeline_v4+` beats `current` on hard-rule pass rate and hallucination, with similarity no worse):

- The drawer drops the Classic/New switch; New becomes the only view.
- `POST /api/tracker/{id}/generate-bullets` is removed. Old `tailored_cv` values are still shown read-only as "Earlier suggestions" for jobs that have them.
- `tailor_agent.py` keeps only what `cv_tailor` still imports (embeddings moved in step 7), or is deleted, and its tests are moved over.
- The engine not chosen in step 11 is deleted.

If the new pipeline does **not** win, record that, keep both, and write down why.

**Write-up** (`docs/cv-tailoring/RESULTS.md`):

1. The problem, and why one prompt wasn't enough (or was).
2. The final architecture diagram, labelling which nodes are agents and why.
3. Results tables from every step's eval, in order, including the losers.
4. Agent vs. workflow comparisons (step 7 retrieval vs. agent; step 10 planner vs. critic vs. tools; step 11 plain vs. LangGraph).
5. Learning curve (step 13).
6. Cost and latency per run on the free tier.
7. Limitations and what you'd do next (e.g. real auth, generic onboarding questionnaire, stronger writer model if the eval justified it).

**Main README**: add the feature to *Features*, the new tables to *Prerequisites*, the new endpoints to *API overview*, `cv_tailor/` to the project tree, and a link to `RESULTS.md`.

**Optional, if time allows**: a generic onboarding questionnaire for new users (the "generic onboarding" option you chose to postpone).

## Done when

- One tailoring flow is in the app, or there's a written reason for keeping two.
- `RESULTS.md` exists, and the main README links to it.
- The build log's final entry summarises the whole upgrade.
