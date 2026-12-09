"""Okapi BM25 over chunk texts (in-process: the corpus is small and this keeps scoring transparent)."""

from __future__ import annotations

import math
from collections import Counter

from aegis.knowledge.embeddings import tokens

_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "then",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "while",
        "with",
        "do",
        "does",
        "not",
        "no",
    ]
)


def analyse(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in _STOP]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(analyse(d)) for d in docs]
        self.lens = [sum(c.values()) for c in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 0.0
        df: Counter[str] = Counter()
        for c in self.docs:
            df.update(c.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> list[float]:
        q = analyse(query)
        out = []
        for c, ln in zip(self.docs, self.lens, strict=True):
            s = 0.0
            for t in q:
                tf = c.get(t, 0)
                if tf:
                    s += (
                        self.idf.get(t, 0.0)
                        * tf
                        * (self.k1 + 1)
                        / (tf + self.k1 * (1 - self.b + self.b * ln / self.avg))
                    )
            out.append(s)
        return out
