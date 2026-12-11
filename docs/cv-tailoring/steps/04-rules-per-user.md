# Step 4: Rules per user

**Phase:** Truth and gates · **Depends on:** step 3 · **Status:** Not started

## Goal

Move the rules from code into a `user_rules` table, seed it with the default rule pack, and add a **Rules** tab where you can turn rules on or off and edit soft rules.

## What you'll learn

- **Rules as data.** A rule has two faces: its *text*, which goes into prompts, and an optional *check function*, which code runs. Hard rules need both. Soft rules (style preferences) are text only and are guidance for the LLM.
- How a default config plus per-user overrides makes the app multi-user ready without onboarding.

## Design

```sql
user_rules(rule_id, user_id, kind 'hard'|'soft', scope 'bullet'|'cv'|'header'|'section_order'|'company_type:<type>',
           rule_text, check_fn NULL, params JSONB, source 'default'|'user'|'learned', active bool, created_at)
```

- `check_fn` names a function in `rules.CHECKS` (from step 1). A hard rule with no `check_fn` can't be enforced, so the API rejects it.
- `params` holds settings like `{"chars_per_line": 105}` and `{"aliases": {...}}`.
- **Seeding** happens on first read: if a user has no rules, the default pack (`cv_tailor/default_rules.yaml`, built from [cv-revision-behavior.md](../cv-revision-behavior.md)) is inserted. It works the same way as `load_tabs()` creating the first tab (`api.py:275`).
- `rules.load_for_user(uid)` returns `(hard_checks, soft_rule_texts)`. Step 1's `check_bullet` now takes the user's rules instead of the module defaults.
- Company-type heuristics (brief §8, "lead/demote") are soft rules scoped to `company_type:<type>`, so the planner only gets the ones that match.

## Changes

| Where | Change |
| --- | --- |
| `migrations/010_user_rules.sql` | table + RLS |
| `cv_tailor/default_rules.yaml`, `cv_tailor/rules.py` | loading, seeding, user-aware checks |
| `api.py` | `GET /api/rules` (empty for guests), `POST /api/rules` (soft only), `PATCH /api/rules/{id}` (active, text, params), `DELETE /api/rules/{id}` (user rules only; default rules can only be turned off), `POST /api/rules/check` (`{text}` → violations, used by step 9's live check) |
| `CVPage.jsx` | **Rules** sub-tab: hard and soft lists, toggles, inline editing for soft rules, *+ Add rule*, and a "default / mine / learned" tag on each |

## Tests

`tests/test_user_rules.py`: seeding happens once, a disabled hard rule isn't checked, a hard rule without a `check_fn` is rejected, company-type scoping works, and guests get an empty list.

## Done when

- The rules from your behaviour spec are visible and editable on the Rules tab.
- Turning off "No colons" removes that badge from the drawer.

## Not in this step

Learned rules and proposals (step 13).
