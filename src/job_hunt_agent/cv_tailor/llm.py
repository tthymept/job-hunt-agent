"""
llm.py
------
The one way cv_tailor calls Gemini.

    parsed, usage = call_structured("fact_seed", prompt, MySchema)

- Each pipeline step ("node") names itself, and MODELS says which model it
  uses. Swapping the model for one node is a one-line change.
- The answer is parsed into the Pydantic schema you pass. That gives a
  checked object, not text to pick apart.
- A rate limit (429) or an overloaded Gemini (503) is retried after a wait;
  if it never clears, RateLimited is raised. An answer that doesn't fit the
  schema is retried once, then the call fails with a clear error.
- Inside a pipeline run (budget_scope), every call counts against the run's
  Budget, and a call past it raises BudgetExceeded instead of reaching Gemini.
  MeteredClient gives code that calls Gemini directly (the classic tailor
  agent) the same retries and budget.
"""

import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# node -> model. Nodes not listed use DEFAULT_MODEL.
MODELS = {
    "fact_seed": DEFAULT_MODEL,
    "jd_parse": DEFAULT_MODEL,
    "evidence_search": DEFAULT_MODEL,   # the evidence mapper's tool-calling loop
    "evidence_answer": DEFAULT_MODEL,   # ...and its final answer
    "planner": DEFAULT_MODEL,
    "writer": DEFAULT_MODEL,           # the writer agent (and its critic variant, in the evals)
    "profile_explore": DEFAULT_MODEL,  # the GitHub profile builder's reading loop
    "profile_answer": DEFAULT_MODEL,   # ...and the facts it writes per repo
}

# Seconds to wait before each retry when Gemini says "too many requests" (429)
# or "overloaded" (503). Long enough to get past a per-minute limit; a daily
# limit still fails after the last one, with a clear RateLimited error.
RETRY_WAITS = [5, 15, 30, 60]


class LLMError(Exception):
    pass


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class BudgetExceeded(Exception):
    pass


@dataclass
class Budget:
    """The most AI calls and tokens one pipeline run may use."""
    max_calls: int
    max_tokens: int
    used: Usage = field(default_factory=Usage)

    def check(self) -> None:
        if self.used.calls >= self.max_calls:
            raise BudgetExceeded(f"used all {self.max_calls} AI calls this run allows")
        if self.used.tokens_in + self.used.tokens_out >= self.max_tokens:
            raise BudgetExceeded(f"used all {self.max_tokens:,} tokens this run allows")

    def record(self, response) -> None:
        meta = getattr(response, "usage_metadata", None)
        self.used.calls += 1
        self.used.tokens_in += getattr(meta, "prompt_token_count", 0) or 0
        self.used.tokens_out += getattr(meta, "candidates_token_count", 0) or 0


# The budget of the run this thread is working on, if any
_run_budget: ContextVar[Budget | None] = ContextVar("run_budget", default=None)


@contextmanager
def budget_scope(budget: Budget):
    """Every Gemini call made inside counts against this budget."""
    token = _run_budget.set(budget)
    try:
        yield budget
    finally:
        _run_budget.reset(token)


def before_call() -> None:
    budget = _run_budget.get()
    if budget:
        budget.check()


def after_call(response) -> None:
    budget = _run_budget.get()
    if budget:
        budget.record(response)


class RateLimited(Exception):
    """Gemini kept saying "too many requests" or "overloaded" after every retry."""


def is_retryable(error: Exception) -> bool:
    """A rate limit (429) or Gemini being overloaded (503): worth waiting for."""
    code = getattr(error, "code", None)
    text = str(error)
    return code in (429, 503) or "RESOURCE_EXHAUSTED" in text or "UNAVAILABLE" in text


def with_retries(call):
    """Runs call() as one budgeted Gemini call: checked against the run's
    budget first, retried after a wait while Gemini is rate limited or
    overloaded, and counted once it succeeds."""
    before_call()
    for wait in RETRY_WAITS + [None]:
        try:
            response = call()
        except Exception as e:
            if not is_retryable(e):
                raise
            if wait is None:
                raise RateLimited(f"Gemini is rate limited or busy: {e}") from e
            time.sleep(wait)
            continue
        after_call(response)
        return response


class _MeteredModels:
    def __init__(self, real):
        self.real = real

    def generate_content(self, **kwargs):
        return with_retries(lambda: self.real.generate_content(**kwargs))

    def embed_content(self, **kwargs):
        return with_retries(lambda: self.real.embed_content(**kwargs))


class MeteredClient:
    """Wraps a genai client (the classic tailor agent's) so its calls get the
    same retries as generate() and count against the current run's budget.
    Outside a run, nothing is counted."""

    def __init__(self, real):
        self.real = real
        self.models = _MeteredModels(real.models)


def generate(model: str, prompt: str, config) -> object:
    """One Gemini call, with retries and budget (see with_retries)."""
    return with_retries(lambda: client.models.generate_content(model=model, contents=prompt, config=config))


def call_structured(node: str, prompt, schema: type[BaseModel], temperature: float = 0.0):
    """Asks the node's model for JSON matching the schema. Returns (parsed, Usage).
    prompt is a string, or a whole conversation (a list of types.Content)."""
    model = MODELS.get(node, DEFAULT_MODEL)
    config = types.GenerateContentConfig(
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=schema,
    )
    usage = Usage()
    last_error = None
    for _ in range(2):  # one retry for an answer that doesn't fit the schema
        response = generate(model, prompt, config)
        meta = response.usage_metadata
        usage.calls += 1
        usage.tokens_in += getattr(meta, "prompt_token_count", 0) or 0
        usage.tokens_out += getattr(meta, "candidates_token_count", 0) or 0
        try:
            return schema.model_validate_json(response.text or ""), usage
        except ValidationError as e:
            last_error = e
    raise LLMError(f"{node}: the model's answer didn't match {schema.__name__} twice. Last error: {last_error}")
