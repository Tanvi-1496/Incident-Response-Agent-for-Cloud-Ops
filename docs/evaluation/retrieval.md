# Retrieval evaluation

Measured with `aegis eval retrieval` on 2026-12-09. Reproduce it with:

```powershell
cd backend
$env:AEGIS_KNOWLEDGE_DIR = "..\knowledge"
uv run aegis eval retrieval            # uses Qdrant if it answers, otherwise the in-process store
uv run aegis eval retrieval --in-memory --json ..\retrieval.json
```

## Set-up

- **Corpus:** 14 documents (8 runbooks, 4 synthetic postmortems and 2 architecture references), split into 59 section-aware chunks. All of them are in `knowledge/`.
- **Queries:** 24 hand-labelled queries in `knowledge/eval/retrieval-queries.yaml`. Each query lists its relevant documents in order of usefulness, and graded nDCG uses that order.
- **Unit:** the document. Each document is represented by its best chunk.
- **Metrics:** Recall@1 and Recall@5 (the share of a query's relevant documents found), MRR and nDCG@5.
- **Hardware:** the sandbox CPU used for development, with no GPU. Latency is the p50 per query and includes embedding the query.

## Results

**fastembed, `BAAI/bge-small-en-v1.5` + `Xenova/ms-marco-MiniLM-L-6-v2` reranker, Qdrant 1.14 store**

| Mode | Recall@1 | Recall@5 | MRR | nDCG@5 | p50 latency (ms) |
|---|---|---|---|---|---|
| dense | 0.611 | 0.944 | 0.979 | 0.915 | 11.7 |
| bm25 | 0.583 | 0.944 | 0.951 | 0.903 | 0.1 |
| hybrid (RRF) | 0.604 | 0.944 | 0.979 | 0.908 | 12.2 |
| hybrid + rerank | 0.604 | 0.944 | 0.979 | 0.917 | 475.9 |

The in-process store returned identical ranking metrics; only latency differs.

**Re-measured on 2026-12-10** after typed `aegis-action` blocks were added to six runbooks (Runbook Compiler):
fastembed models, in-process store, 60 chunks. Ranking was unchanged or slightly better.

| Mode | Recall@1 | Recall@5 | MRR | nDCG@5 | p50 latency (ms) |
|---|---|---|---|---|---|
| dense | 0.611 | 0.944 | 0.979 | 0.921 | 15.9 |
| bm25 | 0.583 | 0.944 | 0.958 | 0.920 | 0.1 |
| hybrid (RRF) | 0.625 | 0.958 | 1.000 | 0.936 | 23.0 |
| hybrid + rerank | 0.604 | 0.958 | 0.979 | 0.925 | 614.8 |

**Offline hashing embedder (no model download), in-process store**

| Mode | Recall@1 | Recall@5 | MRR | nDCG@5 | p50 latency (ms) |
|---|---|---|---|---|---|
| dense | 0.507 | 0.840 | 0.859 | 0.773 | 1.8 |
| bm25 | 0.583 | 0.944 | 0.951 | 0.903 | 0.1 |
| hybrid (RRF) | 0.521 | 0.958 | 0.903 | 0.858 | 1.8 |
| hybrid + rerank | skipped (no reranker offline) | | | | |

Recall@1 is capped below 1 because most queries have two or three relevant documents, and Recall@1 can find at most one of them.

## What this does and does not show

- **On this corpus, the three learned modes are within noise of each other.** With 24 queries, a difference of 0.01–0.03 is one query ranking differently. The results do not show that hybrid retrieval beats dense retrieval here.
- **Reranking cost about 0.46 s per query and gained 0.009 nDCG@5, with no gain in recall or MRR.** AEGIS therefore uses `hybrid` by default (`AEGIS_KNOWLEDGE_MODE`). Reranking remains one setting away for a larger corpus, where it is more likely to pay off.
- **Without a model download, BM25 carries the offline mode.** Hybrid retrieval gives the best Recall@5 there, but the weak hashing vectors lower MRR. This is the main reason hybrid is the default: it holds up whichever embedder is available.
- **The numbers are optimistic.** The same author wrote the corpus and labelled the queries, and the corpus is small. Treat this as a regression baseline for future changes, not as evidence about retrieval on a real wiki.
