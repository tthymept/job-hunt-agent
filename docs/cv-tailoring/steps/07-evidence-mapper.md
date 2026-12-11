# Step 7: Evidence mapper (first agent)

**Phase:** The pipeline · **Depends on:** step 6 · **Status:** Not started

## Goal

For each JD requirement, find the strongest confirmed fact that supports it, or mark it as a **gap** with the nearest honest equivalent for the cover letter. This node is an **agent**: the LLM chooses which searches to run, in a loop, with a cap.

## What you'll learn

- **Tool calling**, written out by hand: declare tools → the model returns `function_calls` → your code runs them → you send back `function_response` parts → repeat. Turn off google-genai's automatic function calling so you can see every turn.
- **When a node should be an agent.** The number of searches depends on the JD (some requirements match in one search, others need rephrasing, e.g. "data pipelines" → "ETL", "Airflow", "scheduled jobs"). A fixed workflow can't know that in advance.
- **Validating agent output in code.** The model can claim a fact supports a requirement. Code checks that the fact exists, is confirmed and belongs to this user.
- **Agent vs. plain retrieval**: the eval compares it against a non-agent version (top-3 facts by embedding per requirement).

## Design

**Tools** (allowlist, read-only):

| Tool | Does |
| --- | --- |
| `search_facts(query: str, k: int = 5)` | embeds the query, returns the top-k confirmed facts by cosine similarity: `[{fact_id, text, project, score}]` |
| `get_fact(fact_id: int)` | full fact including tools and metrics |

**Loop** (`evidence.py`): system prompt + JD requirements + tool declarations. At most `MAX_ROUNDS = 8` rounds. The final answer must match:

```python
class RequirementEvidence(BaseModel):
    requirement: str
    strength: Literal["strong", "partial", "gap"]
    fact_ids: list[int]
    explanation: str            # one line, shown in the UI
    cover_letter_hint: str | None   # gaps only: the nearest honest equivalent
```

**Code checks after the loop**: drop unknown, unconfirmed or other-user `fact_ids`; a `strong` or `partial` with no valid fact becomes `gap`. If the round cap is hit, the agent gets one last turn with tools disabled and must answer.

**Fit score** (code): weighted coverage, with must = 2 and nice = 1, strong = 1, partial = 0.5, gap = 0. The tier is A/B/C by threshold. It's shown in the Fit check card.

**Embedding cache**: `embedding_cache(text_hash, model, vector float8[])`. Fact vectors are computed when a fact is confirmed or edited, so search only embeds the query. `tailor_agent.embed_many` also moves to this cache, which fixes the "re-embeds after every restart" problem from the [overview](../overview.md) table.

## Changes

| Where | Change |
| --- | --- |
| `migrations/013_embedding_cache.sql` | table |
| `cv_tailor/embeddings.py` | persistent cache (moved out of `tailor_agent.py`; the old module keeps a thin wrapper) |
| `cv_tailor/evidence.py` | agent + validation + fit score |
| `pipeline.py` | node `map_evidence` after `eligibility` |
| `evals/` | `pipeline_v2` (with the agent) and `pipeline_v2_retrieval` (no agent). New metrics: requirement coverage and invalid fact ids caught. |
| `Drawer.jsx` | **Requirements match** section: ✓ / ~ / ✗ per requirement, the fact text on hover, and a cover-letter hint under each gap with a copy button. The fit tier goes in the Fit check card. |
| Trace | each tool call (name, args, number of results) is logged as a child of the node |

## Tests

`tests/test_evidence.py`: a scripted fake model that makes 2 tool calls and then answers; the round cap forces a final answer; invalid fact ids are removed; strength drops to gap when nothing is valid; fit-score arithmetic; and `search_facts` never returns unconfirmed or other users' facts.

## Done when

- For 3 real jobs, the Requirements match section looks right to you (notes in the build log).
- The eval has numbers for agent vs. retrieval. **Write down honestly which one won and at what token cost.**

## Not in this step

Using the evidence to change the CV (step 8).
