# ADR-0008: Qdrant for hybrid (dense + sparse) retrieval

**Status:** Accepted

**Context.** Operational queries mix exact tokens (error codes, metric names, `CrashLoopBackOff`) with semantic intent. Pure dense retrieval misses exact tokens; pure BM25 misses paraphrase.

**Decision.** Qdrant collections with named dense vectors (bge-small-en-v1.5) and sparse BM25 vectors, fused server-side, followed by a cross-encoder reranker. Payload filters for document type, service, and freshness.

**Alternatives considered.** pgvector (one less service, but hybrid BM25 needs extra work); Elasticsearch/OpenSearch (strong BM25, heavy footprint); Chroma (simpler, weaker filtering and hybrid support).

**Consequences.** One additional, lightweight service. Retrieval quality will be measured (Recall@K, MRR) before and after reranking.
