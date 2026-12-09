"""Retrieval evaluation: Recall@k, MRR and nDCG@k for each retrieval mode over hand-labelled queries."""

from __future__ import annotations

import math
import statistics
import time
from pathlib import Path
from typing import Any

import yaml

from aegis.knowledge.retriever import MODES, KnowledgeIndex, Mode


def load_queries(path: str | Path) -> list[dict[str, Any]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [q for q in data["queries"] if q.get("relevant")]


def recall_at(ranked: list[str], relevant: list[str], k: int) -> float:
    return len(set(ranked[:k]) & set(relevant)) / len(relevant)


def reciprocal_rank(ranked: list[str], relevant: list[str]) -> float:
    return next((1.0 / (i + 1) for i, d in enumerate(ranked) if d in relevant), 0.0)


def ndcg_at(ranked: list[str], relevant: list[str], k: int) -> float:
    """Graded: the first listed relevant document has the highest gain."""
    gain = {d: len(relevant) - i for i, d in enumerate(relevant)}
    dcg = sum(gain.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:k]))
    ideal = sum(g / math.log2(i + 2) for i, g in enumerate(sorted(gain.values(), reverse=True)[:k]))
    return dcg / ideal if ideal else 0.0


async def evaluate(
    index: KnowledgeIndex, queries: list[dict[str, Any]], k: int = 5, modes: tuple[Mode, ...] = MODES
) -> dict[str, Any]:
    out: dict[str, Any] = {"k": k, "queries": len(queries), "index": index.describe(), "modes": {}}
    for mode in modes:
        if mode == "hybrid_rerank" and index.reranker is None:
            out["modes"][mode] = {"skipped": "no reranker available (offline or hashing backend)"}
            continue
        r1, rk, rr, nd, lat = [], [], [], [], []
        misses = []
        for q in queries:
            t0 = time.perf_counter()
            ranked = [c.doc_id for c in await index.search_docs(q["q"], k=max(k, 10), mode=mode)]
            lat.append((time.perf_counter() - t0) * 1000)
            rel = list(q["relevant"])
            r1.append(recall_at(ranked, rel, 1))
            rk.append(recall_at(ranked, rel, k))
            rr.append(reciprocal_rank(ranked, rel))
            nd.append(ndcg_at(ranked, rel, k))
            if rr[-1] == 0:
                misses.append(q["q"])
        out["modes"][mode] = {
            "recall@1": round(statistics.fmean(r1), 4),
            f"recall@{k}": round(statistics.fmean(rk), 4),
            "mrr": round(statistics.fmean(rr), 4),
            f"ndcg@{k}": round(statistics.fmean(nd), 4),
            "latency_ms_p50": round(statistics.median(lat), 2),
            "no_relevant_in_top10": misses,
        }
    return out


def to_markdown(r: dict[str, Any]) -> str:
    k = r["k"]
    idx = r["index"]
    lines = [
        f"Corpus: {idx['documents']} documents, {idx['chunks']} chunks. Embedder `{idx['embedder']}`, "
        f"reranker `{idx['reranker']}`, store `{idx['store']}`. {r['queries']} labelled queries.",
        "",
        f"| Mode | Recall@1 | Recall@{k} | MRR | nDCG@{k} | p50 latency (ms) |",
        "|---|---|---|---|---|---|",
    ]
    for mode, m in r["modes"].items():
        if "skipped" in m:
            lines.append(f"| {mode} | skipped: {m['skipped']} | | | | |")
            continue
        lines.append(
            f"| {mode} | {m['recall@1']:.3f} | {m[f'recall@{k}']:.3f} | {m['mrr']:.3f} | "
            f"{m[f'ndcg@{k}']:.3f} | {m['latency_ms_p50']:.1f} |"
        )
    return "\n".join(lines)
