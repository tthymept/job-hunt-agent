"""
llm.py
------
The one way cv_tailor calls Gemini.

    parsed, usage = call_structured("fact_seed", prompt, MySchema)

- Each pipeline step ("node") names itself, and MODELS says which model it
  uses. Swapping the model for one node is a one-line change.
- The answer is parsed into the Pydantic schema you pass. That gives a
  checked object, not text to pick apart.
- A rate limit (429) is retried after a wait. An answer that doesn't fit the
  schema is retried once, then the call fails with a clear error.

Step 6 adds a per-run budget and tracing on top of this.
"""

import os
import time
from dataclasses import dataclass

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
}

RATE_LIMIT_WAITS = [5, 15, 30]  # seconds to wait after each 429 before trying again


class LLMError(Exception):
    pass


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


def is_rate_limit(error: Exception) -> bool:
    return getattr(error, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(error)


def generate(model: str, prompt: str, config) -> object:
    """One Gemini call, retried while rate limited."""
    for wait in RATE_LIMIT_WAITS + [None]:
        try:
            return client.models.generate_content(model=model, contents=prompt, config=config)
        except Exception as e:
            if wait is None or not is_rate_limit(e):
                raise
            time.sleep(wait)


def call_structured(node: str, prompt: str, schema: type[BaseModel], temperature: float = 0.0):
    """Asks the node's model for JSON matching the schema. Returns (parsed, Usage)."""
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
