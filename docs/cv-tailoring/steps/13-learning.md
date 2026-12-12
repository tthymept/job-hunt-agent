# Step 13: Learning: rule proposals + few-shot memory

**Phase:** Rendering and learning · **Depends on:** step 12 (needs feedback events from step 9 and some real usage) · **Status:** Not started. Put off on 12 Dec 2026: there were 3 review decisions (all accepts, no bullets) and no eval cases, so there was nothing to learn from yet. Come back after 5-10 real reviews with edits or rejections.

## Goal

Use the feedback events in two ways. (1) **Rule proposals**: spot repeated patterns in your edits and rejections and propose a rule, which becomes active only once you approve it. (2) **Few-shot memory**: give the writer your past accepted bullets for similar requirements as examples.

## What you'll learn

- **Learning without fine-tuning.** With ~15 CVs there isn't enough data to train anything. Explicit, inspectable memory (rules + examples) works with little data and you can see exactly why the system behaves as it does.
- **Pattern detection in code first, LLM second.** Code counts things ("removed 'leveraged' 3 times"). The LLM only turns a group of similar edits into a readable rule sentence.
- **Measuring a learning curve.**

## Design

**Rule proposals** (`learning.py`, a workflow that runs after each review is finished):

| Detector (code) | Example proposal |
| --- | --- |
| A word or phrase removed in ≥ 3 events across ≥ 2 jobs | hard: "Never use 'leveraged'" (`check_fn: banned_words`, `params.words`) |
| One change type rejected ≥ 70% of the time (min 5) | soft: "Don't suggest moving sections for startups" |
| Edits consistently shorten text (median −20%+) | soft: "Keep bullets shorter than the drafts" |
| Repeated `reason_tag` on similar changes | an LLM call summarises those events into one candidate rule sentence; it's tagged *learned* |

A proposal is a rule in `users.rules` with `source='learned'`, `status='proposed'`, `active=false` and `evidence_event_ids`. Approving sets it active; dismissing sets `status='dismissed'`, and it isn't proposed again unless new evidence doubles.

**Few-shot memory**: accepted or edited `final_text` from feedback events is embedded once and saved in `cv_feedback_events.embedding`. For each change, the writer gets the 3 nearest past final bullets for the same requirement category as style examples. They are examples of *style*; their facts may not be reused. `verify_numbers` already enforces that.

**Learning curve eval**: replay the cases in date order. After each case, add your real final CV's bullets as if they were accepted events. Then plot similarity to your final CV against the number of cases seen, with memory on and off.

## Changes

| Where | Change |
| --- | --- |
| `migrations/015_feedback_embedding.sql` | `cv_feedback_events.embedding` (float8[]), for few-shot search |
| `cv_tailor/learning.py` | detectors, proposal writer, few-shot retrieval |
| `rules.py` | a `banned_words` check |
| `writer.py` | fill the `examples` slot |
| `api.py` | `GET /api/rule-proposals`, `POST /api/rule-proposals/{id}/approve`, `.../dismiss` |
| `CVPage.jsx` (Rules tab) | a **Suggested rules** box at the top: the rule, "why" (links to the events), Approve / Dismiss |
| `Sidebar.jsx` | a small dot on My CV when proposals are pending |
| `evals/learning_curve.py` | the curve, saved as a table in `results/` |

## Tests

`tests/test_learning.py`: each detector at its threshold edge; a dismissed proposal stays dismissed; approving makes the proposed rule active with `source='learned'`; few-shot returns only this user's events.

## Done when

- At least one real proposal has been approved, or the build log explains why none fired.
- The learning curve table is in the build log, with an honest reading of it.

## Not in this step

Cross-user learning (there's one user).
