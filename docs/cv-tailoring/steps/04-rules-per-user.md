# Step 4: Rules per user

**Phase:** Truth and gates · **Depends on:** step 3 · **Status:** Built (11 Dec 2026). Run migration 010. See the [build log](../BUILD_LOG.md#step-4-rules-per-user-11-dec-2026)

## Goal

Move the rules from code into the database (a JSON list in `users.rules`), seed it with the default rule pack, and add a **Rules** tab where you can turn rules on or off and edit soft rules.

## What you'll learn

- **Rules as data.** A rule has two faces: its *text*, which goes into prompts, and an optional *check function*, which code runs. Hard rules need both. Soft rules (style preferences) are text only and are guidance for the LLM.
- How a default config plus per-user overrides makes the app multi-user ready without onboarding.

## Design

```text
users.rules = [{id, rule_key, kind 'hard'|'soft', scope 'all'|'company_type:<type>',
               rule_text, check_fn, params, source 'default'|'user'|'learned', active}, ...]
```

- `check_fn` names a function in `rules.CHECKS` (from step 1). A hard rule with no `check_fn` can't be enforced, so the API rejects it.
- `params` holds the check's settings, named like `CheckContext`'s fields: `{"chars_per_line": 113}`, `{"inflated_words": [...]}`, `{"skill_aliases": {...}}`.
- **Seeding** happens on read: any default rule (`cv_tailor/default_rules.py`, built from [cv-revision-behavior.md](../cv-revision-behavior.md)) the user doesn't have yet is added to their list. It works the same way as `load_tabs()` creating the first tab.
- `rules.context_from_rules(rules)` turns the list into the checker's settings (which checks run, with which params), and `rules.rules_for_prompt(rules, company_type)` gives the text for LLM prompts.
- Company-type heuristics (brief §8, "lead/demote") are soft rules scoped to `company_type:<type>`, so the planner only gets the ones that match.

## Changes

| Where | Change |
| --- | --- |
| `migrations/010_user_rules.sql` | adds the `users.rules` column (JSONB) |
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
