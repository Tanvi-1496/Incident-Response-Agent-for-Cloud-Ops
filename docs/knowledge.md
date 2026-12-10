# Knowledge and validated memory

AEGIS attaches operational knowledge to an investigation after the Hypothesis Tribunal has run. This knowledge is runbooks, postmortems and past incidents that a human confirmed. It informs the remediation plan and the report. **It never changes a hypothesis's confidence**: a runbook that describes a failure mode is not evidence that the failure happened here.

## Corpus

The corpus is a set of Markdown files under `knowledge/`, each with YAML front matter: `id`, `title`, `kind`, `services`, `fault_classes` and `actions`. The postmortems carry `synthetic: true`; they are written for the Meridian demo and say so.
- **Chunking** (`backend/src/aegis/knowledge/chunking.py`): chunks are section-aware. Each chunk keeps its heading path (for example `Runbook > Diagnosis`), so a citation can point to a section rather than a whole file. Chunks hold at most 900 characters, and long sections are split on paragraph boundaries with a 120-character overlap.
- **Ingest:** run `uv run aegis knowledge ingest`. It indexes the chunks and keeps a register of the documents in Postgres (`knowledge_documents`: checksum, chunk count, kind and services). Running it again leaves unchanged documents alone, updates edited ones and deletes removed ones.

## Retrieval (`backend/src/aegis/knowledge/retriever.py`)

| Stage | Implementation |
|---|---|
| Dense | `BAAI/bge-small-en-v1.5` through fastembed (ONNX, CPU), with BGE's query prefix. Offline fallback: a deterministic feature-hashing embedder, labelled as such. |
| Sparse | Okapi BM25 run in-process, because the corpus is tens of documents. |
| Fusion | Reciprocal-rank fusion (k = 60) over the top 20 results from each. |
| Rerank | Optional: the `Xenova/ms-marco-MiniLM-L-6-v2` cross-encoder. It is off by default; see the [evaluation](evaluation/retrieval.md). |
| Filters | `kind`, `services` and `fault_classes`. A result matches if it shares any value with the filter. Filters apply identically to the dense and sparse stages. |

**Stores.** Qdrant is used when it answers; otherwise AEGIS uses an in-process store with the same interface. The choice is made once per process and logged.
- **Collection names:** each name carries the embedder and the corpus digest (`aegis_kb__<embedder>__<sha256[:12]>`). Editing a runbook therefore produces a new collection, and the stale one is dropped, so the index cannot serve text that is no longer in the corpus.
- **Citations:** every result is a citation with the document id, path, section, score, snippet, the `synthetic` flag and the runbook's allowlisted actions.

## In the investigation

The `knowledge` node runs between `tribunal` and `conclude`.
1. It takes the two leading hypotheses that were not refuted and retrieves three documents for each.
2. It records each retrieval as evidence of kind `knowledge` (template `kb:retrieval`). That evidence includes the collection name, which pins the corpus digest.
3. Knowledge evidence cannot be re-queried by the replay endpoint. It is pinned to the corpus it was retrieved from.
4. If retrieval is unavailable, the investigation continues and records a `degraded` note.

## Runbook Compiler (`backend/src/aegis/knowledge/runbook_compiler.py`)

Blueprint feature F13. A runbook stays Markdown, for people and for retrieval. It can also carry its remediation
steps as fenced `aegis-action` blocks of YAML:

````markdown
```aegis-action
id: restart-leaking-service
when: [db_pool_exhaustion]
action: rollout_restart
why: A rolling restart releases leaked connections at once. It is a mitigation; the leak returns until the code is fixed.
verify: [db_pool_utilisation, latency_p95]
```
````

| Field | Meaning | Checked against |
|---|---|---|
| `id` | unique within the runbook | lower-case letters, digits and dashes; no duplicates |
| `when` | the fault classes the step addresses (default: all of the runbook's) | the runbook's front-matter `fault_classes`, which must be known fault classes |
| `action`, `params` | what to do | the action catalogue and its strict parameter models; the action must also be listed in the front-matter `actions` |
| `why` | the rationale the approver reads | 10 to 600 characters |
| `verify` | signals that must recover (default: the catalogue's `fixes`) | the allowlisted telemetry templates |

**How the compiler checks a runbook**

- **YAML.** Blocks are parsed with `yaml.safe_load`, and an unknown key is an error.
- **No targets.** A runbook never names a target. A step acts on the root-cause component, and it applies only
  when that component is one of the runbook's `services` and inside the remediation scope.
- **Policy.** Each step is evaluated against the remediation policy in dry run, which records its risk tier and the
  role that must approve it.
- **All or nothing.** A runbook with any error yields no steps at all: a half-valid plan is not a plan.

**How the planner uses compiled steps**

- **Ordering.** The deterministic planner (and the LLM prompt, as untrusted data) takes compiled steps first.
  Runbooks written for the fault class come first; within a runbook, steps keep the order they are written in.
- **Citations.** Each proposal cites its runbook and step.
- **Fallback.** Where no compiled step matches, the fixed fault→action baseline still applies. A test checks that
  the shipped runbooks agree with that baseline.
- **No new authority.** Compiling grants nothing: every proposal still goes through sanitising, pre-flight, OPA
  policy, human approval and verification.

**Where to see the results**

- `aegis knowledge compile [--dir ../knowledge] [--json]` prints each runbook's typed steps, tier and gate, and
  exits non-zero on any error.
- `GET /api/v1/knowledge/runbooks/compiled` serves the same data.
- On the Knowledge page, the **Runbook steps** tab shows it.

The shipped corpus compiles to 10 typed steps in 6 runbooks. The latency-regression and high-error-rate runbooks
stay prose only: they direct the responder to the runbook for the mechanism found.

## Validated SRE memory (`backend/src/aegis/knowledge/memory.py`)

AEGIS remembers only incidents whose root cause a human confirmed. That confirmation is `POST /api/v1/incidents/{key}/feedback` with `verdict: confirm_root_cause`, which queues a `memorise` job. This means the agents never learn from their own unverified conclusions.
- **Each memory item holds:** a fingerprint text (service, fault class, alert names, hypothesis title and statement), the root cause, the resolution (the last remediation action and its outcome, when there was one) and who confirmed it.
- **Source of truth:** Postgres. The vector index of the memory is rebuilt from Postgres whenever the two disagree, so losing the in-process store, or a Qdrant volume, loses nothing.
- **Recall:** returns past incidents with cosine similarity ≥ 0.35 and excludes the incident under investigation.

## Models and offline use

fastembed downloads models into `FASTEMBED_CACHE_PATH`, which is `/data/models` in the images and the `models` volume in Compose. The download happens once. The reranker is loaded only when `AEGIS_KNOWLEDGE_MODE=hybrid_rerank`.

If the download fails (no network, or a TLS-intercepting proxy), AEGIS falls back to the hashing embedder and logs `embeddings.fastembed_unavailable`. To pre-seed an offline machine, copy a populated cache into the volume:

```powershell
docker cp $env:TEMP\fastembed_cache\. aegis-worker-1:/data/models/
docker restart aegis-worker-1
```

Verified live on 2026-12-09 (Qdrant store, bge-small) for the inventory pool leak, INC-0003. The leading hypothesis's knowledge evidence cited `PM-2026-021 § Summary`, `db-pool-exhaustion.md § Symptoms` and `high-error-rate.md § Diagnosis`.
