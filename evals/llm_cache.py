"""
llm_cache.py
------------
Record/replay for Gemini calls made during evals.

CachedClient stands in for genai.Client. Each call is keyed by a hash of
(model, contents, config). The first time, the call goes to Gemini and the
answer is saved under evals/.cache/. After that, the same call is answered
from disk. So re-scoring costs nothing, results can be reproduced exactly, and
the free-tier quota is only spent on calls that haven't been made before.

Modes:
    record   use the cache, call Gemini on a miss (default)
    replay   cache only: a miss is an error, so a run makes zero API calls
    refresh  always call Gemini and overwrite the cache

Token counts and API time are saved with each answer and added up on replay
too, so a replayed run still reports what it would have cost.
"""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from google.genai import types
from pydantic import BaseModel

CACHE_DIR = Path(__file__).parent / ".cache"
RETRY_WAITS = [5, 15, 30, 60]  # seconds to wait after each 429 before trying again
MODES = ("record", "replay", "refresh")


class CacheMiss(Exception):
    pass


@dataclass
class Usage:
    api_calls: int = 0       # calls that reached Gemini
    cached_calls: int = 0    # calls answered from disk
    tokens_in: int = 0
    tokens_out: int = 0
    api_seconds: float = 0.0  # time Gemini took, as recorded


def _jsonable(obj):
    if isinstance(obj, bytes):
        return hashlib.sha256(obj).hexdigest()
    if isinstance(obj, BaseModel):
        try:
            return obj.model_dump(mode="json", exclude_none=True)
        except Exception:
            # e.g. a config holding a Pydantic class as its response_schema
            return repr(obj)
    return repr(obj)


def cache_key(kind: str, model: str, contents, config) -> str:
    payload = json.dumps(
        {"kind": kind, "model": model, "contents": contents, "config": config},
        default=_jsonable, sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_rate_limit(error: Exception) -> bool:
    return getattr(error, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(error)


class CachedModels:
    """The `client.models` part of genai.Client, with the cache in front."""

    def __init__(self, real_models, cache_dir: Path, mode: str, min_interval: float):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.real = real_models
        self.cache_dir = cache_dir
        self.mode = mode
        self.min_interval = min_interval  # seconds between real calls, to stay under the rate limit
        self.usage = Usage()
        self._last_call = 0.0

    def generate_content(self, model, contents, config=None):
        def call():
            response = self.real.generate_content(model=model, contents=contents, config=config)
            usage = response.usage_metadata
            calls = getattr(response, "function_calls", None) or []
            content = response.candidates[0].content if getattr(response, "candidates", None) else None
            return {
                # A tool-calling turn has no text, only function calls
                "text": None if calls else response.text,
                "function_calls": [{"name": c.name, "args": dict(c.args or {})} for c in calls],
                # The model's turn exactly as sent, for an agent to send back. Gemini
                # rejects a tool call sent back without its thought signature.
                "content": content.model_dump(mode="json", exclude_none=True) if content else None,
                "tokens_in": getattr(usage, "prompt_token_count", 0) or 0,
                "tokens_out": getattr(usage, "candidates_token_count", 0) or 0,
            }

        record = self._get(cache_key("generate", model, contents, config), call)
        calls = [types.FunctionCall(name=c["name"], args=c["args"]) for c in record.get("function_calls") or []]
        if record.get("content"):
            content = types.Content.model_validate(record["content"])
        else:  # recorded before the whole turn was kept
            parts = [types.Part(function_call=c) for c in calls] or [types.Part(text=record["text"] or "")]
            content = types.Content(role="model", parts=parts)
        return SimpleNamespace(
            text=record["text"],
            function_calls=calls or None,
            candidates=[SimpleNamespace(content=content)],
            usage_metadata=SimpleNamespace(
                prompt_token_count=record["tokens_in"], candidates_token_count=record["tokens_out"]
            ),
        )

    def embed_content(self, model, contents, config=None):
        def call():
            kwargs = {"config": config} if config is not None else {}
            response = self.real.embed_content(model=model, contents=contents, **kwargs)
            # Rounded so the stored file stays small. Replays get the same rounded values.
            return {"vectors": [[round(v, 6) for v in e.values] for e in response.embeddings]}

        record = self._get(cache_key("embed", model, contents, config), call)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=v) for v in record["vectors"]])

    def _get(self, key: str, call) -> dict:
        path = self.cache_dir / f"{key}.json"
        if self.mode != "refresh" and path.exists():
            record = json.loads(path.read_text(encoding="utf-8"))
            self.usage.cached_calls += 1
        else:
            if self.mode == "replay":
                raise CacheMiss("Not in the cache. Run without --replay to call Gemini.")
            record = self._call(call)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(record), encoding="utf-8")
            self.usage.api_calls += 1

        self.usage.tokens_in += record.get("tokens_in", 0)
        self.usage.tokens_out += record.get("tokens_out", 0)
        self.usage.api_seconds += record.get("seconds", 0.0)
        return record

    def _call(self, call) -> dict:
        for wait in RETRY_WAITS + [None]:
            pause = self.min_interval - (time.monotonic() - self._last_call)
            if pause > 0:
                time.sleep(pause)
            started = time.monotonic()
            self._last_call = started
            try:
                record = call()
            except Exception as e:
                if wait is None or not is_rate_limit(e):
                    raise
                print(f"  rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            record["seconds"] = round(time.monotonic() - started, 3)
            return record


class CachedClient:
    """Drop-in for genai.Client wherever only `.models` is used."""

    def __init__(self, real_client=None, mode: str = "record", cache_dir: Path = CACHE_DIR, min_interval: float = 0.0):
        self.models = CachedModels(real_client.models if real_client else None, cache_dir, mode, min_interval)

    @property
    def usage(self) -> Usage:
        return self.models.usage

    def reset_usage(self) -> Usage:
        """Starts a fresh count and returns the old one."""
        old, self.models.usage = self.models.usage, Usage()
        return old
