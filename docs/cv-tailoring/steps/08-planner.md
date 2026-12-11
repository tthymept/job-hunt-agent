# Step 8: Planner + change list (the MVP)

**Phase:** The pipeline · **Depends on:** step 7 · **Status:** Built (11 Dec 2026). See the [build log](../BUILD_LOG.md#step-8-planner--change-list-the-mvp-11-dec-2026)

## Goal

One structured LLM call that turns (CV, JD profile, evidence, rules, company-type heuristics) into a **change list** with exact replacement text, a reason for each change and a must-fix/optional tag. Code then validates it: the line budget, fact traceability and the rules. The drawer shows the change list. **This is the MVP output.**

## What you'll learn

- **Planning as a single call vs. an agent.** The planner sees everything at once and makes one decision. It doesn't need tools, so it isn't an agent. Making it one would add cost and unpredictability for nothing.
- **Constraints the LLM is bad at, enforced by code**: "adding a bullet means cutting one" is arithmetic, so code checks it and sends the plan back once with the exact problem if it's wrong.
- **Output design for a human reviewer**: short reasons, an explicit "keep as is" list, and no nitpicking of a finished CV.

## Design

```python
class Change(BaseModel):
    change_id: str
    type: Literal["rewrite", "add", "cut", "move", "skills", "header", "section_order"]
    target: str | None          # "cv:<section>/<entry>/<bullet>" (None for add)
    insert_after: str | None    # for add / move
    new_text: str | None
    reason: str                 # one line, tied to a JD requirement
    priority: Literal["must_fix", "optional"]
    fact_ids: list[int]         # evidence for every claim in new_text

class ChangePlan(BaseModel):
    header_line: str | None     # "Focus A · Focus B | Summer YYYY (Mon - Mon)"
    changes: list[Change]
    keep_as_is: list[str]       # targets deliberately left alone, with a short why
```

**Code validation** (`planner.validate`):

1. Every `target` exists in the CV.
2. Every `new_text` passes the user's hard rules (step 4).
3. Every number and tool in `new_text` appears in one of its `fact_ids` (confirmed). Otherwise the change becomes **"confirm first"**: it is shown with a warning and can't be accepted until you add or confirm the fact.
4. **Line budget**: estimated lines after the changes ≤ lines before (or ≤ the user's `max_lines` param). If over, the planner is called once more with "over budget by N lines; cut or shorten". If it's still over, the run is marked must-fix "over one page".
5. **Verdict** (code): no must-fix items gives `ready_to_send` with up to 3 optional items (lowest-priority extras are dropped); otherwise `needs_changes` with must-fix items only, and optional items are hidden behind "show N more".

**Header line**: the CV structure gains an optional top-level `header_line`. Extraction is updated to capture it if the CV has one.

**Prompt inputs are kept small**: only soft rules for this company type, only evidence for requirements that aren't gaps, and the CV with bullet ids.

## Changes

| Where | Change |
| --- | --- |
| `cv_tailor/planner.py`, `cv_tailor/prompts/planner.md` | call + validation + verdict |
| `extract_agent.py` | `header_line` in the extraction prompt (optional field; existing CVs keep working) |
| `pipeline.py` | `plan → verify_plan` nodes replace `legacy_writer` |
| `evals/` | `pipeline_v3`. Map changes onto bullets for the similarity metric, and add "matches your must-fix choices". |
| `Drawer.jsx` | New view: **verdict banner** → **change cards** (type icon, before/after diff with removed words struck through and added words highlighted, reason, tag, fact chips, rule badges, "confirm first" warning) → **Keep as is** (collapsed). Read-only in this step. |

## Tests

`tests/test_planner.py`: a fake plan with a bad target is caught; an invented number becomes confirm-first; the over-budget path re-asks once and then gives a must-fix; the verdict logic (0 must-fix + 5 optional → ready + top 3).

## Done when

- Real jobs show a sensible change list you could act on by hand in your CV file.
- The eval compares `pipeline_v3` vs `single_prompt` vs `current` (in the build log, with token cost).

## Not in this step

Accepting or editing changes (step 9) and the writer agent (step 10). Here the planner writes `new_text` itself.
