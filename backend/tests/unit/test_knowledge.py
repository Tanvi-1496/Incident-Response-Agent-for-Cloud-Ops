"""Knowledge: chunking, BM25, stores, hybrid retrieval and the evaluation metrics (offline, hashing embedder)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aegis.knowledge.bm25 import BM25
from aegis.knowledge.chunking import chunk_doc, load_corpus
from aegis.knowledge.embeddings import HashingEmbedder
from aegis.knowledge.evaluate import evaluate, load_queries, ndcg_at, recall_at, reciprocal_rank
from aegis.knowledge.retriever import KnowledgeIndex, corpus_digest
from aegis.knowledge.store import InMemoryStore, point_id

CORPUS = Path(os.environ["AEGIS_KNOWLEDGE_DIR"])


def test_corpus_loads_with_front_matter_and_sections() -> None:
    docs = {d.id: d for d in load_corpus(CORPUS)}
    rb = docs["rb-db-pool-exhaustion"]
    assert rb.kind == "runbook" and "inventory" in rb.services and "rollout_restart" in rb.actions
    chunks = chunk_doc(rb)
    assert chunks and all(c.doc_id == rb.id for c in chunks)
    assert any("Symptoms" in c.section for c in chunks)
    assert all(len(c.text) <= 1100 for c in chunks)
    assert all(d.synthetic for d in docs.values() if d.kind == "postmortem")


def test_bm25_prefers_documents_with_rare_query_terms() -> None:
    bm = BM25(["pool exhausted timeout", "cpu saturated", "memory leak oom"])
    s = bm.scores("pool timeout")
    assert s[0] > 0 and s[1] == 0 and s[2] == 0


def test_point_ids_are_stable_uuids() -> None:
    assert point_id("rb-x#0") == point_id("rb-x#0") != point_id("rb-x#1")


async def test_in_memory_store_filters_by_any_shared_value() -> None:
    st = InMemoryStore()
    await st.ensure("c", 2)
    await st.upsert("c", [("a", [1.0, 0.0], {"kind": "runbook"}), ("b", [1.0, 0.1], {"kind": "postmortem"})])
    hits = await st.search("c", [1.0, 0.0], 5, {"kind": ["postmortem"]})
    assert [h.key for h in hits] == ["b"]


async def test_index_reuses_and_replaces_collections_by_corpus_digest(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("---\nid: a\nkind: runbook\n---\n# A\n\n## Steps\nrestart the pool\n")
    st = InMemoryStore()
    i1 = await KnowledgeIndex.open(tmp_path, store=st, embedder=HashingEmbedder(), reranker=None)
    i2 = await KnowledgeIndex.open(tmp_path, store=st, embedder=HashingEmbedder(), reranker=None)
    assert i1.collection == i2.collection and await st.collections() == [i1.collection]
    (tmp_path / "a.md").write_text("---\nid: a\nkind: runbook\n---\n# A\n\n## Steps\nscale out instead\n")
    i3 = await KnowledgeIndex.open(tmp_path, store=st, embedder=HashingEmbedder(), reranker=None)
    assert i3.collection != i1.collection
    assert await st.collections() == [i3.collection]  # the stale index is gone
    assert corpus_digest(list(i3.chunks.values()))[:12] in i3.collection


async def test_hybrid_retrieval_cites_the_pool_runbook() -> None:
    idx = await KnowledgeIndex.open(CORPUS, store=InMemoryStore(), embedder=HashingEmbedder(), reranker=None)
    res = await idx.search_docs("timeout acquiring database connection from pool", k=3, mode="hybrid")
    assert res[0].doc_id in {"rb-db-pool-exhaustion", "pm-2026-021"}
    assert res[0].path.endswith(".md") and res[0].section and res[0].snippet
    assert len({c.doc_id for c in res}) == len(res)
    only_pm = await idx.search_docs("pool timeout", k=5, mode="hybrid", where={"kind": ["postmortem"]})
    assert only_pm and all(c.kind == "postmortem" for c in only_pm)


def test_metrics() -> None:
    assert recall_at(["a", "b", "c"], ["c", "x"], 2) == 0.0
    assert recall_at(["a", "b", "c"], ["c", "x"], 3) == 0.5
    assert reciprocal_rank(["a", "b", "c"], ["c"]) == pytest.approx(1 / 3)
    assert ndcg_at(["x", "y"], ["x", "y"], 2) == pytest.approx(1.0)
    assert ndcg_at(["y", "x"], ["x", "y"], 2) < 1.0


async def test_evaluation_runs_every_mode_and_skips_rerank_without_a_model() -> None:
    idx = await KnowledgeIndex.open(CORPUS, store=InMemoryStore(), embedder=HashingEmbedder(), reranker=None)
    r = await evaluate(idx, load_queries(CORPUS / "eval" / "retrieval-queries.yaml"), k=5)
    assert r["queries"] >= 20
    assert "skipped" in r["modes"]["hybrid_rerank"]
    for m in ("dense", "bm25", "hybrid"):
        assert 0.0 <= r["modes"][m]["mrr"] <= 1.0


def test_fastembed_indexes_in_small_batches_regression_2026_12_10(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole corpus in one batch peaked at 693 MiB and got the 768 MiB worker OOM-killed after a corpus edit."""
    import fastembed

    from aegis.knowledge import embeddings

    calls: list[int | None] = []

    class Fake:
        def __init__(self, model: str) -> None:
            pass

        def embed(self, texts: list[str], batch_size: int | None = None):  # type: ignore[no-untyped-def]
            calls.append(batch_size)
            return iter([[0.0, 1.0] for _ in texts])

    monkeypatch.setattr(fastembed, "TextEmbedding", Fake)
    e = embeddings.FastEmbedder("BAAI/bge-small-en-v1.5")
    assert len(e.embed([f"chunk {i}" for i in range(60)])) == 60
    assert calls[-1] == embeddings.EMBED_BATCH and embeddings.EMBED_BATCH <= 8
