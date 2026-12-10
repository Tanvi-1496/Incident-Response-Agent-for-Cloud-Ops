"""Dense embeddings: fastembed (ONNX, CPU) or a deterministic hashing fallback that needs no download."""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from functools import lru_cache
from typing import Protocol

from aegis.core.config import get_settings
from aegis.core.logging import get_logger

log = get_logger(__name__)
_TOKEN = re.compile(r"[a-z0-9_]+")


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class HashingEmbedder:
    """Feature hashing of unigrams and bigrams into a fixed space, L2-normalised. Deterministic and offline.

    Much weaker than a learned model; it exists so AEGIS works without downloads, and it is labelled as such.
    """

    name = "hashing-384"
    dim = 384

    def _vec(self, text: str) -> list[float]:
        toks = tokens(text)
        feats = toks + [f"{a}_{b}" for a, b in itertools.pairwise(toks)]
        v = [0.0] * self.dim
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


EMBED_BATCH = 8


class FastEmbedder:
    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding

        self._m = TextEmbedding(model)
        self.name = model
        self.dim = len(next(iter(self._m.embed(["probe"]))))

    def embed(self, texts: list[str]) -> list[list[float]]:
        # Small batches: ONNX Runtime's activation memory grows with the batch, padded to its longest text. One
        # batch of the whole corpus (60 chunks) peaked at 693 MiB against 298 MiB in batches of 8 (measured
        # 2026-12-10) and got the 768 MiB worker OOM-killed on every retry after the corpus changed.
        return [list(map(float, v)) for v in self._m.embed(texts, batch_size=EMBED_BATCH)]

    def embed_query(self, text: str) -> list[float]:
        # BGE models expect this prefix on queries for retrieval.
        q = (
            f"Represent this sentence for searching relevant passages: {text}"
            if "bge" in self.name.lower()
            else text
        )
        return list(map(float, next(iter(self._m.embed([q])))))


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_backend == "fastembed":
        try:
            return FastEmbedder(s.embedding_model)
        except Exception as e:  # model download or ONNX runtime unavailable
            log.warning("embeddings.fastembed_unavailable", error=f"{type(e).__name__}: {e}"[:300])
    return HashingEmbedder()
