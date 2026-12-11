# Step 5: JD parser + eligibility gate

**Phase:** Truth and gates · **Depends on:** step 4 · **Status:** Built (11 Dec 2026). Run migration 011. See the [build log](../BUILD_LOG.md#step-5-jd-parser--eligibility-gate-11-dec-2026)

## Goal

Turn a job description into a structured `JDProfile` (one cached LLM call), then decide eligibility **in code** against your eligibility profile. The result is shown as a **Fit check** card at the top of the drawer's tailoring tab.

## What you'll learn

- **"LLM extracts, code decides"** in practice. The LLM reads messy text ("open to penultimate-year students") into fields; a plain `if` decides pass or fail. The decision is reproducible, testable and explainable.
- **Caching by content hash.** The same JD text always gives the same profile, so it's parsed once and reused by every user who tracks that job.
- Designing an enum (`company_type`) that later chooses which prompt heuristics to use.

## Design

```python
class Requirement(BaseModel):
    text: str
    kind: Literal["must", "nice"]
    category: Literal["skill", "experience", "education", "other"]

class JDProfile(BaseModel):
    role_title: str
    company_type: Literal["tech_ai", "bi_analytics", "ai_research", "finance", "telecom_hardware", "energy_industrial", "it_consulting", "other"]
    requirements: list[Requirement]
    duration_months_min: int | None
    start_window: str | None          # raw text plus parsed ISO dates if possible
    start_date: date | None
    end_date: date | None
    locations: list[str]
    work_mode: Literal["onsite", "hybrid", "remote", "unknown"]
    year_of_study: list[int] | None   # e.g. [3, 4]; None = not stated
    graduation_between: tuple[date | None, date | None] | None
    work_authorisation: str | None
    evidence: dict[str, str]          # field -> quote from the JD, so you can see why
```

`company_type` values are the keys of `COMPANY_TYPES` in `cv_tailor/default_rules.py` (from behaviour spec §5, set in step 4), plus `other`. Rules scoped `company_type:<key>` apply only to jobs of that type.

**Eligibility** (`eligibility.py`, no LLM): compares `JDProfile` with `users.eligibility_profile`. Each check returns `pass`, `warn` (unknown or ambiguous) or `block`, with a reason that quotes the JD evidence. The overall result is `eligible` / `check` / `blocked`, plus advice text from templates (e.g. a duration shortfall gives "Ask if a 3-month placement is possible; mention your availability in the cover letter").

**Caching**: the profile is saved in `user_job_tracking.jd_profile` as `{desc_hash, model, profile}`. The hash is taken over the *merged* description (job plus your edits from `overrides`), so editing the JD re-parses it.

The fit score and tier are computed in step 7, once evidence exists.

## Changes

| Where | Change |
| --- | --- |
| `migrations/011_jd_profile_eligibility.sql` | `user_job_tracking.jd_profile` + `users.eligibility_profile` (two JSONB columns) |
| `cv_tailor/jd_parser.py`, `cv_tailor/eligibility.py` | new |
| `api.py` | `GET /api/tracker/{id}/fit` (parses if needed, returns the profile and eligibility; guests get eligibility only), `GET/PUT /api/me/eligibility` |
| `CVPage.jsx` | **About me** sub-tab: year of study, graduation month, available from/to, locations, work authorisation |
| `Drawer.jsx` | **Fit check** card on the CV tab: a status pill, a list of checks with reasons and JD quotes, advice. It loads when the tab opens. |

## How you'll use it

Fill in About me once. Opening any job's CV tab shows within a second or two whether you're eligible and why.

## Tests

`tests/test_eligibility.py`: a table of cases, one per check: year mismatch blocks, unknown year warns, duration shortfall blocks with advice, location matching (city vs country) and graduation-window edges. `tests/test_jd_parser.py`: the fake Gemini output is validated against the schema, the cache is hit on the same hash and missed after an edit.

## Done when

- The Fit check card is correct on 5 real jobs you know the answer for (results in the build log).
- The eval's cases each have a cached `JDProfile`.

## Not in this step

Company web research (optional in the brief; it may be added to the JD parser later with a cap and a cache).
