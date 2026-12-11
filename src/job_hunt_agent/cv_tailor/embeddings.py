"""
embeddings.py
-------------
Search facts by meaning. An embedding is a list of numbers that places a text
in "meaning space": texts about the same thing end up close together, even
with different words ("ETL pipelines" and "automated daily data loading").
Closeness is measured with cosine similarity (1.0 = same direction).

Every call goes through llm.with_retries, so it's retried when Gemini is
rate limited and counts against the run's budget.
"""

import numpy as np
from google.genai import types

from job_hunt_agent.cv_tailor import llm

EMBED_MODEL = "gemini-embedding-001"
# 768 numbers per text instead of the full 3072: plenty for short facts, and a
# quarter of the storage in fact_bank.embedding
DIMENSIONS = 768
BATCH_SIZE = 100  # texts per call (the API's limit)


def embed_texts(texts: list[str]) -> list[list[float]]:
    """One embedding per text, in as few calls as possible."""
    vectors = []
    config = types.EmbedContentConfig(output_dimensionality=DIMENSIONS)
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i:i + BATCH_SIZE]
        response = llm.with_retries(
            lambda: llm.client.models.embed_content(model=EMBED_MODEL, contents=batch, config=config)
        )
        vectors += [list(e.values) for e in response.embeddings]
    return vectors


def cosine(a, b) -> float:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / norm) if norm else 0.0


def closest(query_vector, facts: list[dict], k: int = 5) -> list[tuple[float, dict]]:
    """The k facts closest in meaning to the query, closest first. Facts
    without an embedding are skipped."""
    scored = [(cosine(query_vector, f["embedding"]), f) for f in facts if f.get("embedding")]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[:k]
