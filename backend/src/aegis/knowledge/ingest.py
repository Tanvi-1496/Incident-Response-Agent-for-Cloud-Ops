"""Ingest the knowledge corpus: index chunks in the vector store and keep a document register in Postgres."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from aegis.db.models import KnowledgeDocument
from aegis.db.session import session_scope
from aegis.knowledge.chunking import chunk_doc, load_corpus
from aegis.knowledge.retriever import KnowledgeIndex, reset_index


async def ingest(root: str | Path | None = None) -> dict[str, Any]:
    """Idempotent: unchanged documents are left alone, changed ones updated, removed ones deleted."""
    reset_index()
    index = await KnowledgeIndex.open(root)
    docs = list(index.docs.values())
    added = updated = unchanged = 0
    async with session_scope() as db:
        existing = {d.path: d for d in (await db.execute(select(KnowledgeDocument))).scalars()}
        for d in docs:
            n = len(chunk_doc(d))
            row = existing.get(d.path)
            if row is None:
                db.add(
                    KnowledgeDocument(
                        path=d.path,
                        title=d.title[:256],
                        kind=d.kind,
                        services=d.services,
                        source_url=d.meta.get("source_url"),
                        licence=d.meta.get("licence"),
                        checksum=d.checksum,
                        chunk_count=n,
                    )
                )
                added += 1
            elif row.checksum != d.checksum or row.chunk_count != n:
                row.title, row.kind, row.services = d.title[:256], d.kind, d.services
                row.checksum, row.chunk_count = d.checksum, n
                updated += 1
            else:
                unchanged += 1
        gone = set(existing) - {d.path for d in docs}
        if gone:
            await db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.path.in_(gone)))
    return {
        **index.describe(),
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "removed": len(gone),
    }


def corpus_stats(root: str | Path) -> dict[str, int]:
    docs = load_corpus(root)
    kinds: dict[str, int] = {}
    for d in docs:
        kinds[d.kind] = kinds.get(d.kind, 0) + 1
    return kinds
