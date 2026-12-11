# Step 3: Fact bank

**Phase:** Truth and gates · **Depends on:** step 2 · **Status:** Built (11 Dec 2026). Run migration 009, then confirm your facts. See the [build log](../BUILD_LOG.md#step-3-fact-bank-11-dec-2026)

## Goal

A per-user list of atomic, user-confirmed facts ("Built a FastAPI backend with 30+ endpoints for job-hunt-agent"), seeded from the master CV and managed on a new **Facts** tab of the My CV page. From this step on, a fact must be confirmed before anything is allowed to claim it.

## What you'll learn

- **Grounding and provenance.** The LLM only writes from facts it is given, and every fact records where it came from (`cv:Experience/Acme/2`, later `github:repo/path`).
- **Structured output with a schema.** Pass a Pydantic model as `response_schema` and read `response.parsed`, instead of the current approach of stripping ```json fences (`extract_agent.py:158`).
- Why a **human confirmation step** matters more than a better prompt.

## Design

**Seeding** (`facts.py`): one structured call per CV entry splits each bullet into atomic facts.

```python
class CandidateFact(BaseModel):
    project_or_role: str
    text: str                 # one claim, written plainly
    tools: list[str]
    metrics: list[str]        # "30+ endpoints", "40%"
    source_ref: str           # "cv:<section>/<entry>/<bullet index>"
```

The facts are saved with `confirmed = false`. Seeding again after a new CV upload adds only facts whose text changed and never deletes confirmed ones.

**Checks in code**: every `metrics` item must appear in the source bullet's text. If not, the fact is dropped and logged, because a seeded fact can't introduce a number.

**Eval update**: the hallucination metric switches from "in the master CV" to "in a confirmed fact".

## Changes

| Where | Change |
| --- | --- |
| `migrations/009_fact_bank.sql` | `fact_bank(fact_id, user_id FK, project_or_role, text, tools text[], metrics text[], source_type, source_ref, confirmed bool, created_at, updated_at)`, RLS on, as in `007` |
| `cv_tailor/llm.py` | the first version of the shared LLM wrapper: `call_structured(node, prompt, schema)` reads the node's model from `MODELS = {"fact_seed": "gemini-3.5-flash-lite", ...}`, retries a 429 or an invalid schema once with backoff, and returns `(parsed, usage)`. Every new LLM call goes through it. Step 6 adds budgets and tracing. |
| `cv_tailor/facts.py` | seed, list, confirm, edit, delete |
| `api.py` | `GET /api/facts` (empty for guests), `POST /api/facts/seed`, `POST /api/facts`, `PATCH /api/facts/{id}`, `DELETE /api/facts/{id}` |
| `api.py` → `upload_master_cv` | after extraction, return `factsSeeded: n` |
| `CVPage.jsx` | sub-tabs **CV · Facts**. The Facts tab groups facts by project; each has Confirm / Edit / Delete, plus *Confirm all in this project*, a filter for unconfirmed facts, and *+ Add fact*. |
| `CVPage.jsx` | banner after upload: "14 facts found. Review them." |

## How you'll use it

Upload your CV → open Facts → read each fact → confirm it, fix wording or delete it. A fact added by hand is confirmed as soon as you save it.

## Tests

`tests/test_facts.py`: seeding with a fake Gemini response, dropping a fact with an invented metric, re-seeding keeping confirmed facts, guests getting an empty list, and every query filtering by `user_id`.

## Done when

- All your CV's facts are confirmed in the UI.
- The eval re-run uses the fact bank for hallucinations. The build log notes any metric that changed.

## Not in this step

Embeddings and search over facts (step 7), and GitHub import (step 14).
