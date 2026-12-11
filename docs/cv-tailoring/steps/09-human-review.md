# Step 9: Human review + feedback capture

**Phase:** The pipeline · **Depends on:** step 8 · **Status:** Built (11 Dec 2026). Run migration 015. See the [build log](../BUILD_LOG.md#step-9-human-review--feedback-capture-11-dec-2026)

## Goal

Make the change list interactive: **Accept / Edit / Reject** each change, with a live rule check while editing, then assemble the **final tailored CV** (as text for now). Every decision is saved as a feedback event, which is the raw material for learning in step 13.

## What you'll learn

- **Human in the loop as a pipeline stage.** The run ends in `awaiting_review`, and the user's decisions are its final input.
- **Capturing signal at the moment it's cheapest**: a reason chip costs one click now, while working out *why* from a diff later is guesswork.
- How the acceptance rate becomes an eval metric.

## Design

- The run status gains `awaiting_review` → `reviewed`.
- Decisions are saved per change as you click (no single save button that could lose work).
- **Edit**: inline textarea. While typing (debounced), `POST /api/rules/check` returns violations and the estimated line count. Numbers and tools that don't match the change's facts are underlined with "not in your facts".
- **Reject** asks for an optional reason chip: *too long · not my wording · not true · not relevant · other*.
- **Confirm-first changes**: the card has an **Add as fact** button that opens the fact form pre-filled. Once the fact is confirmed, the change can be accepted.
- **Final CV**: the master CV with accepted and edited changes applied, shown as sections → bullets, with **Copy all** and **Copy changed bullets only**.
- `cv_feedback_events(event_id, user_id, tracking_id, run_id, change_id, change_type, generated_text, final_text, action 'accept'|'edit'|'reject', reason_tag, created_at)`: one of the 2 new tables, because it keeps growing and must outlive the run it came from. Changing a decision updates its row; nothing is duplicated.

## Changes

| Where | Change |
| --- | --- |
| `migrations/015_cv_feedback_events.sql` | table + RLS |
| `api.py` | `PUT /api/tracker/{id}/tailor-run/changes/{change_id}` (`{action, finalText, reasonTag}`), `GET /api/tracker/{id}/tailor-run/final-cv` |
| `cv_tailor/review.py` | apply decisions to the CV and save events |
| `Drawer.jsx` | buttons on the change cards, edit mode with live checks, reason chips, an "x of y reviewed" counter, and a **Final CV** section |
| `evals/` | acceptance rate, reported from real usage (not from cases) in `evals/usage_report.py` |

## How you'll use it

Run → go through the cards (must-fix first) → accept, tweak or reject → copy the final bullets into your CV file. The tracker row's CV tab shows "Reviewed ✓" afterwards.

## Tests

`tests/test_review.py`: applying rewrite / add / cut / move in any order gives the expected CV; editing a decision updates the event rather than adding one; a confirm-first change can't be accepted; guests can't read the final CV.

## Done when

- You've used it on at least 3 real applications, and the build log records how many changes you accepted, edited and rejected.

## Not in this step

PDF output (step 12) and learning from the events (step 13).
