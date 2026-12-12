import json
import re
from types import SimpleNamespace

import pytest

from evals import llm_cache
from evals.cases import Case, load_cases
from evals.llm_cache import CachedClient, CacheMiss
from evals.metrics import diff_bullets, hard_pass_rate, score_case, unsupported_claims
from evals.run import aggregate, run_case


def make_cv(bullets, skills=("Python",)):
    return {"sections": [
        {"title": "Skills", "entries": [{"heading": "Technical", "bullets": [", ".join(skills)]}]},
        {"title": "Experience", "entries": [{"heading": "EGCO", "bullets": list(bullets)}]},
    ]}


MASTER = make_cv([
    "Built 3 Python pipelines for 10 plants",
    "Shipped a FastAPI app used by 40 analysts",
])


class FakeModels:
    """Stands in for the real Gemini client: counts calls, answers from a function."""

    def __init__(self, answer=lambda contents: "{}", fail_first=0):
        self.answer = answer
        self.calls = 0
        self.fail_first = fail_first

    def generate_content(self, model, contents, config=None):
        self.calls += 1
        if self.calls <= self.fail_first:
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=20)
        return SimpleNamespace(text=self.answer(contents), usage_metadata=usage)

    def embed_content(self, model, contents, config=None):
        self.calls += 1
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, 0.0]) for _ in contents])


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------
def test_invented_numbers_and_tools_are_unsupported():
    source = "Built 3 Python pipelines for 10 plants, 1,111 rows"
    assert unsupported_claims("Built 3 Python pipelines for 10 plants", source) == []
    assert unsupported_claims("Built 1111 rows", source) == []  # commas don't matter
    assert unsupported_claims("Cut runtime 40% with Airflow and Python", source) == ["40", "Airflow"]


def test_diff_finds_changed_and_new_bullets_with_their_source():
    after = make_cv([
        "Built 3 Python pipelines for 10 power plants",   # rewritten
        "Shipped a FastAPI app used by 40 analysts",      # unchanged
        "Won 1st place at a datathon",                    # new
    ])
    assert diff_bullets(MASTER, after) == [
        {"new": "Built 3 Python pipelines for 10 power plants", "original": "Built 3 Python pipelines for 10 plants"},
        {"new": "Won 1st place at a datathon", "original": None},
    ]


def test_hard_pass_rate_counts_story_bullets_only():
    cv = make_cv(["Built 3 pipelines — fast", "Shipped 2 apps"])
    assert hard_pass_rate(cv) == 0.5
    assert hard_pass_rate(cv, only={"Shipped 2 apps"}) == 1.0


def test_scores_compare_the_output_with_your_final_cv():
    final = make_cv([
        "Built 3 Python pipelines for 10 power plants",
        "Shipped a FastAPI app used by 40 analysts",
    ])
    output = make_cv([
        "Built 3 Python pipelines for 10 power plants",
        "Shipped a FastAPI app used by 45 analysts",      # an edit you didn't make, with a new number
    ])
    scores, details = score_case(MASTER, output, final)
    assert scores["changed"] == 2
    assert scores["similarity_to_final"] == pytest.approx((1.0 + 0.98) / 2, abs=0.02)
    assert scores["your_edits_also_made"] == 1.0
    assert scores["edits_you_did_not_make"] == 0.5
    assert scores["unsupported_rate"] == 0.5
    assert details["unsupported"] == {"Shipped a FastAPI app used by 45 analysts": ["45"]}
    # 40 was replaced by 45, so the original's number is gone too
    assert scores["lost_number_rate"] == 0.5
    assert details["lost_numbers"] == {"Shipped a FastAPI app used by 45 analysts": ["40"]}


def test_doing_nothing_scores_no_changes():
    scores, _ = score_case(MASTER, MASTER, MASTER)
    assert scores["changed"] == 0
    assert scores["similarity_to_final"] == 1.0
    assert scores["hard_pass_changed"] is None and scores["unsupported_rate"] is None


# ---------------------------------------------------------------------------
# record / replay cache
# ---------------------------------------------------------------------------
def test_second_call_is_answered_from_disk(tmp_path):
    fake = FakeModels(lambda contents: "hello")
    client = CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path)

    first = client.models.generate_content(model="m", contents="prompt")
    second = client.models.generate_content(model="m", contents="prompt")
    assert first.text == second.text == "hello"
    assert fake.calls == 1
    assert client.usage.api_calls == 1 and client.usage.cached_calls == 1
    # Tokens are counted on replay too: the run reports what it would have cost
    assert client.usage.tokens_in == 200

    client.models.generate_content(model="m", contents="another prompt")
    assert fake.calls == 2


def test_replay_mode_never_calls_the_api(tmp_path):
    CachedClient(SimpleNamespace(models=FakeModels()), cache_dir=tmp_path).models.generate_content(model="m", contents="p")
    replay = CachedClient(None, mode="replay", cache_dir=tmp_path)
    assert replay.models.generate_content(model="m", contents="p").text == "{}"
    with pytest.raises(CacheMiss):
        replay.models.generate_content(model="m", contents="not cached")


def test_refresh_mode_calls_again(tmp_path):
    fake = FakeModels()
    CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path).models.generate_content(model="m", contents="p")
    CachedClient(SimpleNamespace(models=fake), mode="refresh", cache_dir=tmp_path).models.generate_content(model="m", contents="p")
    assert fake.calls == 2


def test_rate_limits_are_retried(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(llm_cache.time, "sleep", waits.append)
    fake = FakeModels(fail_first=2)
    client = CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path)
    assert client.models.generate_content(model="m", contents="p").text == "{}"
    assert waits == llm_cache.RETRY_WAITS[:2]


def test_embeddings_are_cached_too(tmp_path):
    fake = FakeModels()
    client = CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path)
    client.models.embed_content(model="e", contents=["a", "b"])
    replayed = client.models.embed_content(model="e", contents=["a", "b"])
    assert fake.calls == 1
    assert [e.values for e in replayed.embeddings] == [[1.0, 0.0], [1.0, 0.0]]


# ---------------------------------------------------------------------------
# cases and whole runs
# ---------------------------------------------------------------------------
def test_cases_load_and_skip_incomplete_folders(tmp_path):
    good = tmp_path / "acme-data"
    good.mkdir()
    (good / "master_cv.json").write_text(json.dumps(MASTER))
    (good / "final_cv.json").write_text(json.dumps(MASTER))
    (good / "meta.json").write_text(json.dumps({"role": "Data Engineer", "company_type": "bank"}))
    (tmp_path / "half-done").mkdir()

    [case] = load_cases(cases_dir=tmp_path)
    assert case.name == "acme-data"
    # No JD file: the role from meta.json stands in for it
    assert case.jd == "Role: Data Engineer\nCompany type: bank"


def single_prompt_answer(contents):
    tailored = make_cv([
        "Built 3 Python pipelines for 10 power plants",
        "Shipped a FastAPI app used by 40 analysts",
    ])
    return json.dumps(tailored)


def test_single_prompt_run_scores_and_replays_with_zero_calls(tmp_path):
    case = Case("acme", "Data engineer, Python", MASTER, MASTER)
    fake = FakeModels(single_prompt_answer)

    scores, details = run_case("single_prompt", case, CachedClient(SimpleNamespace(models=fake), cache_dir=tmp_path))
    assert scores["changed"] == 1 and scores["api_calls"] == 1
    assert details["changes"][0]["original"] == "Built 3 Python pipelines for 10 plants"

    replayed, _ = run_case("single_prompt", case, CachedClient(None, mode="replay", cache_dir=tmp_path))
    assert replayed["api_calls"] == 0 and replayed["cached_calls"] == 1
    assert replayed["changed"] == scores["changed"]
    assert replayed["tokens_in"] == scores["tokens_in"] == 100


def test_a_failed_pipeline_counts_as_failed(tmp_path):
    case = Case("acme", "jd", MASTER, MASTER)
    scores, _ = run_case("single_prompt", case, CachedClient(SimpleNamespace(models=FakeModels(lambda c: "not json")), cache_dir=tmp_path))
    assert "error" in scores
    assert aggregate({"acme": scores})["failed"] == 1


def test_pipeline_v1_scores_like_current_and_caches_every_call(tmp_path):
    def answer(contents):
        if "eligibility check" in contents:  # the JD parser's prompt
            return json.dumps({
                "role_title": "Data Intern", "company_type": "bi_analytics", "requirements": [],
                "years_of_study": [], "relative_years": [], "graduation_from": None, "graduation_to": None,
                "min_duration_weeks": None, "start_earliest": None, "start_latest": None,
                "locations": [], "work_mode": "unknown", "work_authorisation": None, "quotes": [],
            })
        lines = re.findall(r"^\d+\. (.*)$", contents, re.MULTILINE)
        return json.dumps([f"{line} in Python" for line in lines])

    case = Case("acme", "Data engineer", MASTER, MASTER)
    cache = CachedClient(SimpleNamespace(models=FakeModels(answer)), cache_dir=tmp_path)
    v1, _ = run_case("pipeline_v1", case, cache)
    current, _ = run_case("current", case, CachedClient(SimpleNamespace(models=FakeModels(answer)), cache_dir=tmp_path))
    assert "error" not in v1
    assert v1["changed"] == current["changed"] == 2
    assert v1["steps"] == ["read_jd:done", "check_fit:done", "write_suggestions:done", "check_rules:done"]

    replayed, _ = run_case("pipeline_v1", case, CachedClient(None, mode="replay", cache_dir=tmp_path))
    assert replayed["api_calls"] == 0 and replayed["changed"] == 2


def test_current_pipeline_puts_rewrites_back_into_the_cv(tmp_path):
    def rewrite_each_line(contents):
        # Like a real rewrite, each new line stays close to the line it came from
        lines = re.findall(r"^\d+\. (.*)$", contents, re.MULTILINE)
        return json.dumps([f"{line} in Python" for line in lines])

    case = Case("acme", "Data engineer", MASTER, MASTER)
    scores, details = run_case("current", case, CachedClient(SimpleNamespace(models=FakeModels(rewrite_each_line)), cache_dir=tmp_path))
    assert scores["changed"] == 2 and scores["unplaced_rewrites"] == 0
    # Every rewrite sits where its original was
    assert {c["original"] for c in details["changes"]} == set(MASTER["sections"][1]["entries"][0]["bullets"])


def test_both_engines_score_the_same_on_replay(tmp_path):
    # Step 11's check: record pipeline v4 once, then replay the same answers into
    # the LangGraph engine. Every call must come from the recording, and the scores match.
    def answer(contents):
        if "eligibility check" in contents:  # the JD parser
            return json.dumps({
                "role_title": "Data Intern", "company_type": "bi_analytics", "requirements": [],
                "years_of_study": [], "relative_years": [], "graduation_from": None, "graduation_to": None,
                "min_duration_weeks": None, "start_earliest": None, "start_latest": None,
                "locations": [], "work_mode": "unknown", "work_authorisation": None, "quotes": [],
            })
        if "proposing a short, prioritised change list" in contents:  # the planner
            return json.dumps({"changes": [{
                "type": "rewrite", "target": "1.0.0", "new_text": "Built 3 Python pipelines for 10 power plants",
                "order": None, "reason": "closer to the JD", "priority": "optional", "fact_ids": [],
            }], "keep_as_is": []})
        raise AssertionError("unexpected prompt")

    case = Case("acme", "Data engineer", MASTER, MASTER)
    plain, _ = run_case("pipeline_v4_tools", case, CachedClient(SimpleNamespace(models=FakeModels(answer)), cache_dir=tmp_path))
    graph, _ = run_case("pipeline_v4_langgraph", case, CachedClient(None, mode="replay", cache_dir=tmp_path))
    assert "error" not in plain and "error" not in graph
    assert plain["api_calls"] == 2 and graph["api_calls"] == 0 and graph["cached_calls"] == 2
    timing = ("api_calls", "cached_calls", "api_seconds", "wall_seconds")
    assert {k: v for k, v in plain.items() if k not in timing} == {k: v for k, v in graph.items() if k not in timing}
    assert plain["changed"] == 1


def test_a_tool_call_turn_is_replayed_with_its_thought_signature(tmp_path):
    # Gemini refuses a tool call sent back in the next turn without the
    # signature it came with, so the cache keeps the model's whole turn
    from google.genai import types

    turn = types.Content(role="model", parts=[types.Part(
        function_call=types.FunctionCall(name="search_facts", args={"query": "SQL"}), thought_signature=b"sig-123")])

    class ToolModels(FakeModels):
        def generate_content(self, model, contents, config=None):
            self.calls += 1
            return SimpleNamespace(
                text=None, function_calls=[turn.parts[0].function_call], candidates=[SimpleNamespace(content=turn)],
                usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2))

    CachedClient(SimpleNamespace(models=ToolModels()), cache_dir=tmp_path).models.generate_content(model="m", contents="p")
    replayed = CachedClient(None, mode="replay", cache_dir=tmp_path).models.generate_content(model="m", contents="p")
    part = replayed.candidates[0].content.parts[0]
    assert part.thought_signature == b"sig-123" and part.function_call.args == {"query": "SQL"}
    assert replayed.function_calls[0].name == "search_facts"
