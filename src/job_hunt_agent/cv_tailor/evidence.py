"""
evidence.py
-----------
The evidence mapper: for each requirement of a job, the confirmed fact that
proves it best, or an honest gap.

It's the first AGENT in the pipeline. Every earlier step does a fixed amount
of work; here the model decides what to look up, because nobody knows in
advance how many searches a requirement needs ("data pipelines" may match at
once, or only after trying "ETL" and "scheduled jobs"). The loop, written out
by hand so every turn is visible:

    1. The model gets the requirements and two tools: search_facts, get_fact.
    2. It answers with tool calls. Our code runs them (only these two tools,
       read-only, over the user's confirmed facts) and sends back the results.
    3. Repeat until it stops calling tools, or MAX_ROUNDS is reached.
    4. One more call, without tools, turns what was found into the answer
       (EvidenceMap, schema-checked).
    5. Code checks the answer: a cited fact must be one of the user's confirmed
       facts, a "strong" or "partial" with no valid fact becomes a gap, and a
       gap never cites a fact.

map_with_retrieval does the same job without an agent (nearest facts per
requirement, no loop), so the evals can show whether the agent is worth its calls.
"""

from typing import Literal

from google.genai import types
from pydantic import BaseModel

from job_hunt_agent.cv_tailor import llm
from job_hunt_agent.cv_tailor.embeddings import closest, embed_texts

MAX_ROUNDS = 6   # tool-calling turns before the model must answer
SEARCH_K = 5     # facts a search returns, unless the model asks for fewer
MAX_K = 10

# Requirement categories worth mapping to facts. "other" (availability, work
# authorisation...) is the fit check's job, not the CV's.
MAPPED_CATEGORIES = ("skill", "experience", "education")


class RequirementEvidence(BaseModel):
    requirement_id: str                 # "R1", "R2", ... as given in the prompt
    strength: Literal["strong", "partial", "gap"]
    fact_ids: list[int]
    explanation: str
    cover_letter_hint: str | None


class EvidenceMap(BaseModel):
    items: list[RequirementEvidence]


def requirements_to_map(jd_profile) -> list[dict]:
    return [
        {"id": f"R{i}", "text": r.text, "kind": r.kind, "category": r.category}
        for i, r in enumerate((r for r in jd_profile.requirements if r.category in MAPPED_CATEGORIES), 1)
    ]


# ---------------------------------------------------------------------------
# THE TOOLS
# ---------------------------------------------------------------------------
TOOLS = types.Tool(function_declarations=[
    types.FunctionDeclaration(
        name="search_facts",
        description="Finds the candidate's confirmed facts closest in meaning to the query, "
                    "each with a similarity score from 0 to 1.",
        parameters=types.Schema(
            type="OBJECT",
            properties={
                "query": types.Schema(type="STRING", description="What to look for, e.g. 'ETL pipelines'"),
                "k": types.Schema(type="INTEGER", description=f"How many facts to return (1-{MAX_K}, default {SEARCH_K})"),
            },
            required=["query"],
        ),
    ),
    types.FunctionDeclaration(
        name="get_fact",
        description="Returns one fact in full: text, project, tools, numbers and where it came from.",
        parameters=types.Schema(
            type="OBJECT",
            properties={"fact_id": types.Schema(type="INTEGER")},
            required=["fact_id"],
        ),
    ),
])


def public(fact: dict) -> dict:
    """A fact as the model sees it (no embedding)."""
    return {k: fact.get(k) for k in ("id", "project", "text", "tools", "metrics", "sourceRef")}


class FactTools:
    """Runs the model's tool calls over the user's confirmed facts, and keeps
    a log of them (for the trace) and of every fact they returned (for the
    final answer)."""

    def __init__(self, facts: list[dict]):
        self.facts = facts
        self.by_id = {f["id"]: f for f in facts}
        self.log: list[dict] = []
        self.found: dict[int, dict] = {}   # fact id -> {fact, best score, queries}

    def run(self, calls) -> list[types.Part]:
        # All searches in one turn share one embedding call
        searches = [c for c in calls if c.name == "search_facts"]
        vectors = iter(embed_texts([str((c.args or {}).get("query", "")) for c in searches]) if searches else [])
        parts = []
        for call in calls:
            args = dict(call.args or {})
            if call.name == "search_facts":
                k = max(1, min(MAX_K, int(args.get("k") or SEARCH_K)))
                hits = closest(next(vectors), self.facts, k)
                result = [{"fact_id": f["id"], "project": f["project"], "text": f["text"], "score": round(s, 2)} for s, f in hits]
                for score, fact in hits:
                    seen = self.found.setdefault(fact["id"], {"fact": fact, "score": score, "queries": []})
                    seen["score"] = max(seen["score"], score)
                    seen["queries"].append(args.get("query"))
                summary = f"{len(result)} facts, best {result[0]['score']}" if result else "no facts"
            elif call.name == "get_fact":
                fact = self.by_id.get(int(args.get("fact_id") or -1))
                result = public(fact) if fact else {"error": "No confirmed fact with that id."}
                summary = "found" if fact else "no such fact"
            else:
                result = {"error": f"Unknown tool {call.name}. The only tools are search_facts and get_fact."}
                summary = "refused: unknown tool"
            self.log.append({"tool": call.name, "args": args, "result": summary})
            parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        return parts


# ---------------------------------------------------------------------------
# THE AGENT
# ---------------------------------------------------------------------------
SEARCH_PROMPT = """You are matching a job's requirements to a candidate's confirmed facts
(true things they did). Find the evidence with your tools:

- search_facts(query, k): the facts closest in meaning to the query, with a score from 0 to 1.
- get_fact(fact_id): one fact in full.

Search for every requirement. Judge results by what the facts say, not only the
score (good matches often score 0.55-0.70). If none of the facts is about the
requirement, search again with other words: synonyms, the tools involved, the
kind of work. You can make several searches in one turn.
Don't search more than 3 times for one requirement: if nothing fits, it's a gap.
When you've searched enough for every requirement, reply with the single word DONE.

REQUIREMENTS (id, must/nice, category, text):
{requirements}
"""

ANSWER_PROMPT = """Map each job requirement to the candidate's facts found below.

- strong: a fact directly shows the requirement.
- partial: a fact shows something close but not the same (a related tool, a smaller scope).
- gap: no fact shows it. Never stretch a fact to cover a requirement.
- fact_ids: only ids from the list below. Empty for a gap.
- explanation: one short line in plain words saying why, about the candidate's work
  (e.g. "Built PySpark pipelines at EGCO"). Never mention fact ids or "fact 1".
- cover_letter_hint: only for a gap: the closest honest thing from these facts the
  candidate could mention instead (e.g. "Java, as a path to C#"). Null otherwise,
  or if nothing is close.

Answer for every requirement: {ids}.

REQUIREMENTS (id, must/nice, category, text):
{requirements}

FACTS FOUND (id | project | best match score | text):
{facts}
"""


def requirement_lines(requirements: list[dict]) -> str:
    return "\n".join(f"{r['id']} ({r['kind']}, {r['category']}) {r['text']}" for r in requirements)


def map_with_agent(requirements: list[dict], facts: list[dict]) -> tuple[list[dict], list[dict]]:
    """(evidence, tool log). See the module docstring for the loop."""
    tools = FactTools(facts)
    contents = [types.Content(role="user", parts=[types.Part(text=SEARCH_PROMPT.format(
        requirements=requirement_lines(requirements)))])]
    config = types.GenerateContentConfig(
        temperature=0.0,
        tools=[TOOLS],
        # We run the tools ourselves, so every turn of the loop is visible
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    model = llm.MODELS["evidence_search"]
    for _ in range(MAX_ROUNDS):
        response = llm.generate(model, contents, config)
        calls = response.function_calls or []
        if not calls:
            break
        contents.append(response.candidates[0].content)
        contents.append(types.Content(role="user", parts=tools.run(calls)))

    if not tools.found:
        return check_evidence([], requirements, facts), tools.log
    found = sorted(tools.found.values(), key=lambda s: s["score"], reverse=True)
    prompt = ANSWER_PROMPT.format(
        ids=", ".join(r["id"] for r in requirements),
        requirements=requirement_lines(requirements),
        facts="\n".join(f"{s['fact']['id']} | {s['fact']['project']} | {s['score']:.2f} | {s['fact']['text']}" for s in found),
    )
    answer, _ = llm.call_structured("evidence_answer", prompt, EvidenceMap)
    return check_evidence(answer.items, requirements, facts), tools.log


# ---------------------------------------------------------------------------
# WITHOUT AN AGENT -- for comparison in the evals
# ---------------------------------------------------------------------------
# Similarity thresholds for the no-agent version (gemini-embedding-001, 768
# dimensions). Set from a real run: requirement-to-fact scores were 0.49-0.69,
# with real matches from 0.56 and non-matches up to 0.53, so similarity alone
# barely separates them. That's what the agent's judgement is for.
STRONG_SCORE = 0.65
PARTIAL_SCORE = 0.55


def map_with_retrieval(requirements: list[dict], facts: list[dict]) -> list[dict]:
    """The nearest facts for each requirement, judged by similarity alone: one
    embedding call, no loop, no LLM judgement."""
    vectors = embed_texts([r["text"] for r in requirements]) if requirements and facts else []
    items = []
    for req, vector in zip(requirements, vectors):
        hits = [(s, f) for s, f in closest(vector, facts, 3) if s >= PARTIAL_SCORE]
        best = hits[0][0] if hits else 0.0
        strength = "strong" if best >= STRONG_SCORE else "partial" if hits else "gap"
        items.append(RequirementEvidence(
            requirement_id=req["id"], strength=strength, fact_ids=[f["id"] for _, f in hits],
            explanation=f"closest fact scores {best:.2f}", cover_letter_hint=None,
        ))
    return check_evidence(items, requirements, facts)


# ---------------------------------------------------------------------------
# CHECKS IN CODE
# ---------------------------------------------------------------------------
def check_evidence(items: list[RequirementEvidence], requirements: list[dict], facts: list[dict]) -> list[dict]:
    """One entry per requirement, whatever the model answered. A fact id the
    user doesn't have (or hasn't confirmed) is dropped, and a claim with no
    valid fact left becomes a gap."""
    by_id = {f["id"]: f for f in facts}
    given = {item.requirement_id: item for item in items}
    evidence = []
    for req in requirements:
        item = given.get(req["id"])
        if item is None:
            strength, valid, dropped, explanation, hint = "gap", [], [], "No evidence found.", None
        else:
            valid = [i for i in item.fact_ids if i in by_id]
            dropped = [i for i in item.fact_ids if i not in by_id]
            strength, explanation, hint = item.strength, item.explanation, item.cover_letter_hint
            if strength != "gap" and not valid:
                strength, explanation = "gap", "No confirmed fact backs this."
            if strength == "gap":
                valid = []
            else:
                hint = None
        evidence.append({
            "requirement": req["text"],
            "kind": req["kind"],
            "strength": strength,
            "facts": [{"id": i, "project": by_id[i]["project"], "text": by_id[i]["text"]} for i in valid],
            "explanation": explanation,
            "coverLetterHint": hint,
            "droppedFactIds": dropped,
        })
    return evidence


STRENGTH_POINTS = {"strong": 1.0, "partial": 0.5, "gap": 0.0}
KIND_WEIGHT = {"must": 2, "nice": 1}


def fit_score(evidence: list[dict]) -> dict | None:
    """How much of the job the facts cover, with must-haves counting double.
    Tier A from 75%, B from 50%, else C."""
    if not evidence:
        return None
    total = sum(KIND_WEIGHT[e["kind"]] for e in evidence)
    got = sum(KIND_WEIGHT[e["kind"]] * STRENGTH_POINTS[e["strength"]] for e in evidence)
    score = got / total
    return {
        "score": round(score, 2),
        "tier": "A" if score >= 0.75 else "B" if score >= 0.5 else "C",
        "mustGaps": sum(e["kind"] == "must" and e["strength"] == "gap" for e in evidence),
    }
