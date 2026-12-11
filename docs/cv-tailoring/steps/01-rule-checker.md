# Step 1: Rule checker

**Phase:** Measure first · **Depends on:** nothing · **Status:** Done (11 Dec 2026). See the [build log](../BUILD_LOG.md#step-1-rule-checker-11-dec-2026)

## Goal

A pure-Python module that checks CV bullets against the hard rules and reports every violation with its location. Run it on the current tailor agent's output and show the issues in the drawer, so you can see how often today's rewrites break your rules.

## What you'll learn

- **"Code decides, LLM writes."** Some rules can be checked exactly, for free, every time. An LLM asked "does this follow the rules?" is slower, costs tokens and is sometimes wrong. Knowing which rules fall into which group is a core design skill.
- How to write a checker that later becomes an **agent tool** (step 10) and an **eval metric** (step 2) without changes.

## Design

`src/job_hunt_agent/cv_tailor/rules.py`

```python
@dataclass
class Violation:
    rule_id: str          # "no_colons", "repeated_verb", ...
    severity: str         # "hard" | "soft"
    message: str          # short, for the UI: "Starts with 'Built', also used in bullet 3"
    where: str | None     # "Experience › Acme › bullet 2"

def check_bullet(text: str, ctx: CheckContext) -> list[Violation]
def check_cv(cv: dict, ctx: CheckContext) -> list[Violation]   # cross-bullet rules
```

Each check is a small function registered by id (`CHECKS = {"no_colons": check_no_colons, ...}`). Step 4 stores the ids in the database, so the ids must stay stable.

| Rule (brief §8) | Check in this step | How |
| --- | --- | --- |
| No colons or semicolons inside a bullet | yes | regex |
| No em or en dashes | yes | regex for `—` and `–` |
| Verbs not repeated across bullets | yes | first word, lowercased, compared across the CV |
| At most 2 lines, no short orphan second line | **estimate** | `chars_per_line` setting (default 105). The second line is an orphan if it's under 25% of a line. Step 12 replaces this with real measurement. |
| Every skill backed by a bullet | yes | each item in the skills section must appear (case-insensitive, with simple aliases) in at least one bullet |
| Only the user's own work, no tools not used, no metrics the user can't explain | **not yet** | needs the fact bank (step 3) |
| Academic standing described as current | **not yet** | needs JD and profile context (step 5) |
| One page | **not yet** | needs rendering (step 12) |

Rules marked "not yet" are listed in the module as `NOT_CHECKABLE_YET`, so the eval can report them as unchecked rather than passed.

**Calibrating `chars_per_line`:** take the longest bullet in your CV that fits on one line and use its length. Record the number in the build log.

## Changes

| Where | Change |
| --- | --- |
| `src/job_hunt_agent/cv_tailor/__init__.py`, `rules.py` | new |
| `api.py` → `tailored_groups()` | each line gets `issues: [{ruleId, message}]` from `check_bullet` |
| `Drawer.jsx` → `TailoredTab` | a small badge under each suggested line ("No colons" / "Verb 'Built' used twice") with a tooltip |
| `v2.css` | badge style |

No migration and no new endpoint.

## Tests

`tests/test_rules.py`: one test per check (a passing and a failing example), cross-bullet verb repetition, the orphan-line estimate at the boundary, skills backed by a bullet (with an alias), and `check_cv` on a small fixture CV.

## Done when

- `uv run pytest -q` passes.
- Generating suggestions for a real job shows rule badges where rules are broken.
- The build log records how many of the current agent's rewrites broke at least one hard rule on 3 real jobs. This is the first "before" number.

## Not in this step

Per-user rules (step 4) and fixing violations automatically (step 10).
