# ADR-0008: Qdrant for hybrid (dense + sparse) retrieval

**Status:** Accepted. Amended in Phase 7; see "Amendment".

**Context.** Operational queries mix exact tokens with semantic intent. The exact tokens are things like error codes, metric names and `CrashLoopBackOff`. Pure dense retrieval misses exact tokens, and pure BM25 misses paraphrase.

**Decision.** Use Qdrant collections with dense vectors (bge-small-en-v1.5), combine them with BM25 and fuse the results, followed by an optional cross-encoder reranker. Payload filters cover document type, service and fault class.

**Alternatives considered.**
- pgvector: one less service, but hybrid BM25 needs extra work.
- Elasticsearch/OpenSearch: strong BM25, but a heavy footprint.
- Chroma: simpler, but weaker filtering and hybrid support.

**Consequences.** One additional, lightweight service. Retrieval quality is measured (Recall@k, MRR and nDCG) with and without reranking.

## Amendment (Phase 7, 2026-12-09)

**BM25 runs in-process instead of as Qdrant sparse vectors, and fusion is reciprocal-rank fusion in AEGIS.**
- With a corpus of tens of documents, BM25 costs about 0.1 ms in-process.
- Keeping it in-process means scoring is transparent and testable.
- The same code path works when Qdrant is down, through the in-process vector store.

**Reranking is off by default.** In the [measurement](../evaluation/retrieval.md) it added about 0.46 s per query and gave no recall or MRR gain on this corpus. It can be switched back on with `AEGIS_KNOWLEDGE_MODE=hybrid_rerank`.

**Collection names carry the corpus digest,** so a stale index is never served.
