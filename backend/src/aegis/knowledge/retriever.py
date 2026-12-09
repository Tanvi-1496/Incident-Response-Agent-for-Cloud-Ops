"""Hybrid retrieval over the knowledge corpus: dense + BM25, fused with RRF, reranked by a cross-encoder.

Every result is a citation back to a document path and section, so an agent can quote where advice came from.
The corpus is small (tens of documents), so BM25 runs in-process; dense vectors live in the vector store.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from aegis.core.config import get_settings
from aegis.core.logging import get_logger
from aegis.knowledge.bm25 import BM25
from aegis.knowledge.chunking import Chunk, Doc, chunk_doc, load_corpus
from aegis.knowledge.embeddings import Embedder, get_embedder
from aegis.knowledge.store import VectorStore, _matches, get_store

log = get_logger(__name__)
Mode = Literal["dense", "bm25", "hybrid", "hybrid_rerank"]
MODES: tuple[Mode, ...] = ("dense", "bm25", "hybrid", "hybrid_rerank")
RRF_K = 60
CANDIDATES = 20
COLLECTION_PREFIX = "aegis_kb"


@dataclass
class Citation:
    doc_id: str
    chunk_id: str
    title: str
    section: str
    path: str
    kind: str
    score: float
    snippet: str
    synthetic: bool
    actions: list[str]

    def ref(self) -> str:
        return f"{self.path} § {self.section}"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class Reranker(Protocol):
    name: str

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._m = TextCrossEncoder(model)
        self.name = model

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(x) for x in self._m.rerank(query, texts)]


@lru_cache(maxsize=1)
def get_reranker() -> Reranker | None:
    s = get_settings()
    if s.embedding_backend != "fastembed":
        return None
    try:
        return CrossEncoderReranker(s.reranker_model)
    except Exception as e:  # model download or ONNX runtime unavailable
        log.warning("knowledge.reranker_unavailable", error=f"{type(e).__name__}: {e}"[:300])
        return None


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def corpus_digest(chunks: list[Chunk]) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(f"{c.id}\x00{c.section}\x00{c.text}\x00".encode())
    return h.hexdigest()


class KnowledgeIndex:
    def __init__(
        self,
        docs: list[Doc],
        chunks: list[Chunk],
        embedder: Embedder,
        store: VectorStore,
        collection: str,
        reranker: Reranker | Literal["default"] | None,
    ) -> None:
        self.docs = {d.id: d for d in docs}
        self.chunks = {c.id: c for c in chunks}
        self._order = [c.id for c in chunks]
        self.embedder, self.store, self.collection = embedder, store, collection
        self._reranker = reranker
        self._bm25 = BM25([c.embed_text() for c in chunks])

    # ------------------------------------------------------------------ building
    @classmethod
    async def open(
        cls,
        root: str | Path | None = None,
        *,
        store: VectorStore | None = None,
        embedder: Embedder | None = None,
        reranker: Reranker | Literal["default"] | None = "default",
    ) -> KnowledgeIndex:
        """Load the corpus and make sure the vector store holds an index for exactly this corpus and embedder.

        The collection name carries the corpus digest, so an edited runbook produces a new collection and the
        stale one is dropped: the index can never silently serve text that is no longer in the corpus.
        """
        s = get_settings()
        docs = load_corpus(root or s.knowledge_dir)
        chunks = [c for d in docs for c in chunk_doc(d)]
        emb = embedder or get_embedder()
        st = store or await get_store()
        prefix = f"{COLLECTION_PREFIX}__{_slug(emb.name)}__"
        collection = prefix + corpus_digest(chunks)[:12]
        existed = await st.ensure(collection, emb.dim)
        if not existed or await st.count(collection) != len(chunks):
            vecs = emb.embed([c.embed_text() for c in chunks])
            await st.upsert(
                collection,
                [
                    (
                        c.id,
                        v,
                        {
                            "doc_id": c.doc_id,
                            "kind": c.kind,
                            "services": c.services,
                            "fault_classes": c.fault_classes,
                        },
                    )
                    for c, v in zip(chunks, vecs, strict=True)
                ],
            )
            log.info("knowledge.indexed", collection=collection, chunks=len(chunks), store=st.name)
        for old in await st.collections():
            if old.startswith(prefix) and old != collection:
                await st.drop(old)
        return cls(docs, chunks, emb, st, collection, reranker)

    @property
    def reranker(self) -> Reranker | None:
        """Loaded on first use: most deployments never rerank, so they never pay for the model."""
        if self._reranker == "default":
            self._reranker = get_reranker()
        return self._reranker

    # ------------------------------------------------------------------ querying
    def _bm25_ranked(self, query: str, where: dict[str, list[str]] | None) -> list[tuple[str, float]]:
        scores = self._bm25.scores(query)
        ranked = [
            (cid, sc)
            for cid, sc in zip(self._order, scores, strict=True)
            if sc > 0 and _matches(self._payload(cid), where)
        ]
        ranked.sort(key=lambda x: (-x[1], x[0]))
        return ranked[:CANDIDATES]

    def _payload(self, cid: str) -> dict[str, Any]:
        c = self.chunks[cid]
        return {"doc_id": c.doc_id, "kind": c.kind, "services": c.services, "fault_classes": c.fault_classes}

    async def _dense_ranked(self, query: str, where: dict[str, list[str]] | None) -> list[tuple[str, float]]:
        hits = await self.store.search(self.collection, self.embedder.embed_query(query), CANDIDATES, where)
        return [(h.key, h.score) for h in hits if h.key in self.chunks]

    async def search(
        self,
        query: str,
        k: int = 5,
        mode: Mode = "hybrid_rerank",
        where: dict[str, list[str]] | None = None,
    ) -> list[Citation]:
        """Chunk-level results, best first."""
        if mode == "bm25":
            ranked = self._bm25_ranked(query, where)
        elif mode == "dense":
            ranked = await self._dense_ranked(query, where)
        else:
            fused: dict[str, float] = {}
            for lst in (await self._dense_ranked(query, where), self._bm25_ranked(query, where)):
                for rank, (cid, _) in enumerate(lst):
                    fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
            ranked = sorted(fused.items(), key=lambda x: (-x[1], x[0]))[:CANDIDATES]
            if mode == "hybrid_rerank" and self.reranker and ranked:
                texts = [self.chunks[cid].embed_text() for cid, _ in ranked]
                scores = self.reranker.score(query, texts)
                ranked = sorted(
                    zip([cid for cid, _ in ranked], scores, strict=True), key=lambda x: (-x[1], x[0])
                )
        return [self._cite(cid, sc) for cid, sc in ranked[:k]]

    async def search_docs(
        self,
        query: str,
        k: int = 5,
        mode: Mode = "hybrid_rerank",
        where: dict[str, list[str]] | None = None,
    ) -> list[Citation]:
        """Document-level results: the best chunk of each document, best document first."""
        seen: set[str] = set()
        out: list[Citation] = []
        for c in await self.search(query, CANDIDATES, mode, where):
            if c.doc_id not in seen:
                seen.add(c.doc_id)
                out.append(c)
            if len(out) == k:
                break
        return out

    def _cite(self, cid: str, score: float) -> Citation:
        c = self.chunks[cid]
        d = self.docs[c.doc_id]
        snippet = " ".join(c.text.split())
        return Citation(
            doc_id=c.doc_id,
            chunk_id=cid,
            title=c.title,
            section=c.section,
            path=c.path,
            kind=c.kind,
            score=round(float(score), 6),
            snippet=snippet[:400] + ("…" if len(snippet) > 400 else ""),
            synthetic=d.synthetic,
            actions=list(d.actions),
        )

    def describe(self) -> dict[str, Any]:
        return {
            "documents": len(self.docs),
            "chunks": len(self.chunks),
            "embedder": self.embedder.name,
            "reranker": (
                f"{get_settings().reranker_model} (loaded on first use)"
                if self._reranker == "default"
                else self._reranker.name
                if self._reranker
                else None
            ),
            "store": self.store.name,
            "collection": self.collection,
        }


_INDEX: KnowledgeIndex | None = None


async def get_index() -> KnowledgeIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = await KnowledgeIndex.open()
    return _INDEX


def reset_index() -> None:
    global _INDEX
    _INDEX = None
