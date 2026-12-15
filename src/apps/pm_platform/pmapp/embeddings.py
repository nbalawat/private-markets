"""Sentence embeddings for semantic search: one encoder, used to build the index and to embed queries.

The index (gold.search_documents.embedding) and the query must come from the same model; the table records the
model in ``embedding_model`` and search compares it with the encoder's ``name`` before using vectors (a
mismatch falls back to keyword + knowledge-graph search, reported in the response, never silently).

* default: ``BAAI/bge-small-en-v1.5`` (384 dimensions, MIT licence) run with fastembed / ONNX Runtime on CPU:
  the same weights locally, in Docker / CI and on Databricks (index build notebook and the App), so the vectors
  are identical everywhere;
* ``PM_EMBEDDING_ENDPOINT=<serving endpoint>`` uses a Databricks Model Serving embedding endpoint instead
  (for example ``databricks-gte-large-en``); rebuild the index with the same setting.
"""

from __future__ import annotations

import os
from functools import lru_cache

import numpy as np

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class Encoder:
    name: str

    def passages(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError

    def query(self, text: str) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError


def _norm(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(n == 0, 1, n)


class LocalEncoder(Encoder):
    def __init__(self, model: str = DEFAULT_MODEL):
        from fastembed import TextEmbedding

        self.name = model
        self._m = TextEmbedding(model, cache_dir=os.getenv("FASTEMBED_CACHE_PATH") or None)

    def passages(self, texts: list[str]) -> np.ndarray:
        return _norm(np.array(list(self._m.passage_embed(texts, batch_size=64))))

    def query(self, text: str) -> np.ndarray:
        # bge: queries carry the retrieval instruction, passages do not (fastembed's query_embed adds it)
        return _norm(np.array(list(self._m.query_embed(text)))[0])


class ServingEncoder(Encoder):  # pragma: no cover - needs a Databricks workspace
    def __init__(self, endpoint: str):
        from databricks.sdk import WorkspaceClient

        self.name = f"serving:{endpoint}"
        self._endpoint = endpoint
        self._w = WorkspaceClient()

    def _embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 64):
            r = self._w.serving_endpoints.query(name=self._endpoint, input=texts[i:i + 64])
            out.extend(d.embedding for d in r.data)
        return _norm(np.array(out))

    def passages(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


@lru_cache(maxsize=1)
def get_encoder() -> Encoder | None:
    """The configured encoder, or None when no embedding runtime is available (search then runs on keywords,
    vocabulary and the knowledge graph, and says so)."""
    endpoint = os.getenv("PM_EMBEDDING_ENDPOINT")
    try:
        return ServingEncoder(endpoint) if endpoint else LocalEncoder(os.getenv("PM_EMBEDDING_MODEL", DEFAULT_MODEL))
    except Exception:  # noqa: BLE001 - missing package / model download blocked
        return None
