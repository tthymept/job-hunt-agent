import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import types

from evals.llm_cache import CachedClient
from job_hunt_agent import api
from job_hunt_agent.cv_tailor import evidence, llm
from job_hunt_agent.cv_tailor.evidence import (
    MAX_ROUNDS, FactTools, RequirementEvidence, check_evidence, fit_score, map_with_agent,
    map_with_retrieval, requirements_to_map,
)
from job_hunt_agent.cv_tailor.jd_parser import JDProfile, Requirement
from job_hunt_agent.cv_tailor.llm import Budget, budget_scope
from job_hunt_agent.cv_tailor.pipeline import RunContext, map_evidence
from job_hunt_agent.cv_tailor.rules import CheckContext
from job_hunt_agent.cv_tailor.state import TailorState

# Two facts on different axes, so cosine similarity picks them apart
FACTS = [
    {"id": 1, "project": "Analyst Agent", "text": "Built PySpark pipelines", "tools": [], "metrics": [],
     "sourceRef": "cv", "embedding": [1.0, 0.0]},
    {"id": 2, "project": "Uni-Copilot", "text": "Built hybrid RAG search", "tools": [], "metrics": [],
     "sourceRef": "cv", "embedding": [0.0, 1.0]},
]
REQS = [
    {"id": "R1", "text": "Spark pipelines", "kind": "must", "category": "skill"},
    {"id": "R2", "text": "LangGraph", "kind": "nice", "category": "skill"},
]


def item(rid, strength, ids, hint=None):
    return RequirementEvidence(requirement_id=rid, strength=strength, fact_ids=ids, explanation="why", cover_letter_hint=hint)


# ---------------------------------------------------------------------------
# checks in code
# ---------------------------------------------------------------------------
def test_unknown_fact_ids_are_dropped_and_an_unbacked_claim_becomes_a_gap():
    result = check_evidence([item("R1", "strong", [1, 99]), item("R2", "partial", [42])], REQS, FACTS)
    assert result[0]["strength"] == "strong" and [f["id"] for f in result[0]["facts"]] == [1]
    assert result[0]["droppedFactIds"] == [99]
    assert result[1]["strength"] == "gap" and result[1]["facts"] == []
    assert result[1]["explanation"] == "No confirmed fact backs this."


def test_a_gap_cites_nothing_and_only_a_gap_gets_a_hint():
    result = check_evidence([item("R1", "strong", [1], hint="x"), item("R2", "gap", [2], hint="MCP servers")], REQS, FACTS)
    assert result[0]["coverLetterHint"] is None
    assert result[1]["facts"] == [] and result[1]["coverLetterHint"] == "MCP servers"


def test_every_requirement_gets_an_answer():
    [one, two] = check_evidence([item("R1", "strong", [1])], REQS, FACTS)
    assert two["requirement"] == "LangGraph" and two["strength"] == "gap"


def test_fit_score_counts_must_haves_double():
    evidence = check_evidence([item("R1", "strong", [1]), item("R2", "gap", [])], REQS, FACTS)
    assert fit_score(evidence) == {"score": 0.67, "tier": "B", "mustGaps": 0}
    evidence = check_evidence([item("R1", "gap", []), item("R2", "strong", [2])], REQS, FACTS)
    assert fit_score(evidence) == {"score": 0.33, "tier": "C", "mustGaps": 1}
    assert fit_score([]) is None


def test_only_skill_experience_and_education_requirements_are_mapped():
    profile = JDProfile(
        role_title="x", company_type="other", years_of_study=[], relative_years=[], graduation_from=None,
        graduation_to=None, min_duration_weeks=None, start_earliest=None, start_latest=None, locations=[],
        work_mode="unknown", work_authorisation=None, quotes=[],
        requirements=[Requirement(text="SQL", kind="must", category="skill"),
                      Requirement(text="Available 12 weeks", kind="must", category="other"),
                      Requirement(text="CS degree", kind="nice", category="education")],
    )
    assert [(r["id"], r["text"]) for r in requirements_to_map(profile)] == [("R1", "SQL"), ("R2", "CS degree")]


# ---------------------------------------------------------------------------
# the tools
# ---------------------------------------------------------------------------
class FakeGemini:
    """Plays the model: a script of turns for the tool-calling loop, one JSON
    answer for the final call, and fixed embeddings for searches."""

    def __init__(self, turns, answer=None, query_vectors=None):
        self.turns = list(turns)
        self.answer = answer
        self.query_vectors = query_vectors or {}
        self.generate_calls = 0
        self.embed_calls = []

    def generate_content(self, model, contents, config):
        self.generate_calls += 1
        meta = SimpleNamespace(prompt_token_count=100, candidates_token_count=10)
        if config.tools:  # a turn of the loop
            calls = self.turns.pop(0) if self.turns else [("search_facts", {"query": "again"})]
            if not calls:
                return SimpleNamespace(function_calls=None, text="DONE", usage_metadata=meta,
                                       candidates=[SimpleNamespace(content=types.Content(role="model", parts=[types.Part(text="DONE")]))])
            fcs = [types.FunctionCall(name=n, args=a) for n, a in calls]
            content = types.Content(role="model", parts=[types.Part(function_call=f) for f in fcs])
            return SimpleNamespace(function_calls=fcs, text=None, usage_metadata=meta, candidates=[SimpleNamespace(content=content)])
        return SimpleNamespace(text=json.dumps(self.answer), usage_metadata=meta)

    def embed_content(self, model, contents, config=None):
        self.embed_calls.append(list(contents))
        return SimpleNamespace(embeddings=[SimpleNamespace(values=self.query_vectors.get(t, [1.0, 0.0])) for t in contents])


def use_fake(monkeypatch, fake):
    monkeypatch.setattr(llm, "client", SimpleNamespace(models=fake))


def test_searches_in_one_turn_share_one_embedding_call(monkeypatch):
    fake = FakeGemini([], query_vectors={"spark": [1.0, 0.0], "rag": [0.0, 1.0]})
    use_fake(monkeypatch, fake)
    tools = FactTools(FACTS)
    calls = [types.FunctionCall(name="search_facts", args={"query": "spark", "k": 1}),
             types.FunctionCall(name="search_facts", args={"query": "rag", "k": 50})]
    parts = tools.run(calls)
    assert fake.embed_calls == [["spark", "rag"]]
    first = parts[0].function_response.response["result"]
    assert [r["fact_id"] for r in first] == [1]          # k=1
    assert len(parts[1].function_response.response["result"]) == 2  # k capped, only 2 facts exist
    # What each fact was found by, for the final answer's list
    assert tools.found[1]["queries"] == ["spark", "rag"] and tools.found[2]["queries"] == ["rag"]


def test_get_fact_and_unknown_tools(monkeypatch):
    use_fake(monkeypatch, FakeGemini([]))
    tools = FactTools(FACTS)
    parts = tools.run([types.FunctionCall(name="get_fact", args={"fact_id": 2.0}),
                       types.FunctionCall(name="get_fact", args={"fact_id": 7}),
                       types.FunctionCall(name="delete_fact", args={"fact_id": 1})])
    results = [p.function_response.response["result"] for p in parts]
    assert results[0]["text"] == "Built hybrid RAG search" and "embedding" not in results[0]
    assert "error" in results[1]
    assert "only tools" in results[2]["error"]
    assert [entry["result"] for entry in tools.log] == ["found", "no such fact", "refused: unknown tool"]


# ---------------------------------------------------------------------------
# the agent loop
# ---------------------------------------------------------------------------
ANSWER = {"items": [
    {"requirement_id": "R1", "strength": "strong", "fact_ids": [1, 77], "explanation": "PySpark pipelines", "cover_letter_hint": None},
    {"requirement_id": "R2", "strength": "gap", "fact_ids": [], "explanation": "no LangGraph", "cover_letter_hint": "RAG search, as agent experience"},
]}


def test_the_agent_searches_then_answers_and_code_checks_it(monkeypatch):
    fake = FakeGemini(
        turns=[[("search_facts", {"query": "spark"}), ("search_facts", {"query": "langgraph"})], []],
        answer=ANSWER,
    )
    use_fake(monkeypatch, fake)
    budget = Budget(60, 100_000)
    with budget_scope(budget):
        result, log = map_with_agent(REQS, FACTS)

    assert [e["strength"] for e in result] == ["strong", "gap"]
    assert result[0]["droppedFactIds"] == [77]        # the model cited a fact that doesn't exist
    assert result[1]["coverLetterHint"] == "RAG search, as agent experience"
    assert [entry["tool"] for entry in log] == ["search_facts", "search_facts"]
    # 2 loop turns + 1 answer, and 1 embedding call for the turn with searches: all counted
    assert fake.generate_calls == 3 and len(fake.embed_calls) == 1
    assert budget.used.calls == 4


def test_the_loop_stops_at_max_rounds(monkeypatch):
    fake = FakeGemini(turns=[], answer=ANSWER)  # asks for a search every turn, forever
    use_fake(monkeypatch, fake)
    _, log = map_with_agent(REQS, FACTS)
    assert len(log) == MAX_ROUNDS
    assert fake.generate_calls == MAX_ROUNDS + 1  # then one answer


def test_nothing_found_means_all_gaps_without_an_answer_call(monkeypatch):
    fake = FakeGemini(turns=[[]], answer=ANSWER)  # answers DONE straight away
    use_fake(monkeypatch, fake)
    result, log = map_with_agent(REQS, FACTS)
    assert {e["strength"] for e in result} == {"gap"} and log == []
    assert fake.generate_calls == 1


def test_retrieval_judges_by_similarity_alone(monkeypatch):
    use_fake(monkeypatch, FakeGemini([], query_vectors={"Spark pipelines": [1.0, 0.0], "LangGraph": [0.5, -0.8]}))
    result = map_with_retrieval(REQS, FACTS)
    assert [e["strength"] for e in result] == ["strong", "gap"]


# ---------------------------------------------------------------------------
# the pipeline step
# ---------------------------------------------------------------------------
def state_with(facts, requirements=(("Spark pipelines", "must"),)):
    profile = JDProfile(
        role_title="x", company_type="other", years_of_study=[], relative_years=[], graduation_from=None,
        graduation_to=None, min_duration_weeks=None, start_earliest=None, start_latest=None, locations=[],
        work_mode="unknown", work_authorisation=None, quotes=[],
        requirements=[Requirement(text=t, kind=k, category="skill") for t, k in requirements],
    )
    return TailorState(run_id="r", tracking_id=1, cv={}, jd_text="jd", jd_profile=profile, facts=facts)


def test_without_confirmed_facts_everything_is_a_gap_and_no_ai_is_called(monkeypatch):
    use_fake(monkeypatch, FakeGemini([]))
    ctx = RunContext(rules=CheckContext())
    state = map_evidence(state_with([]), ctx)
    assert [e["strength"] for e in state.evidence] == ["gap"]
    assert ctx.budget.used.calls == 0


def test_facts_without_an_embedding_get_one_and_it_is_kept(monkeypatch):
    fake = FakeGemini(turns=[[("search_facts", {"query": "spark"})], []], answer={"items": [ANSWER["items"][0]]})
    use_fake(monkeypatch, fake)
    facts = [{**FACTS[0], "embedding": None}, FACTS[1]]
    ctx = RunContext(rules=CheckContext())
    ctx.trace = [{"node": "map_evidence"}]
    ctx._entry = ctx.trace[0]
    state = map_evidence(state_with(facts), ctx)
    assert list(state.new_fact_embeddings) == [1]
    assert fake.embed_calls[0] == ["Built PySpark pipelines"]
    assert state.fit["tier"] == "A"
    assert [t["tool"] for t in ctx.trace[0]["tools"]] == ["search_facts"]
    assert "1 strong" in ctx.trace[0]["note"]


# ---------------------------------------------------------------------------
# the API and the eval cache
# ---------------------------------------------------------------------------
def test_editing_a_fact_clears_its_embedding(monkeypatch):
    updates = []

    class FakeTable:
        def __getattr__(self, name):
            return lambda *a, **k: self

        def update(self, changes):
            updates.append(changes)
            return self

        def execute(self):
            return SimpleNamespace(data=[{"fact_id": 1, "project_or_role": "p", "text": "new", "source_type": "cv", "confirmed": True}])

    monkeypatch.setattr(api.supabase, "table", lambda name: FakeTable())
    monkeypatch.setattr(api, "APP_ACCESS_KEY", "")
    TestClient(api.app).patch("/api/facts/1", json={"text": "new"})
    assert updates[0]["embedding"] is None
    TestClient(api.app).patch("/api/facts/1", json={"confirmed": True})
    assert "embedding" not in updates[1]


def test_the_eval_cache_replays_tool_calls(tmp_path, monkeypatch):
    fake = FakeGemini(turns=[[("search_facts", {"query": "spark"})], []], answer=ANSWER)
    monkeypatch.setattr(llm, "client", CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path))
    first, _ = map_with_agent(REQS, FACTS)

    monkeypatch.setattr(llm, "client", CachedClient(None, mode="replay", cache_dir=tmp_path))
    replayed, log = map_with_agent(REQS, FACTS)
    assert replayed == first and [entry["tool"] for entry in log] == ["search_facts"]
