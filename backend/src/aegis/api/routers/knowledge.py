"""Knowledge: search the runbook/postmortem corpus and browse validated incident memory. Read-only.

Search uses the same index and mode (``knowledge_mode``) as the Knowledge agent, so the page shows what the
agents see. Documents are content, never instructions: the UI renders them as Markdown with raw HTML disabled.
Memory holds only incidents whose root cause a person confirmed (see ``knowledge/memory.py``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session
from aegis.core.config import get_settings
from aegis.db.models import Incident, MemoryItem, User

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


async def _index() -> Any:
    from aegis.knowledge.retriever import get_index

    try:
        return await get_index()
    except Exception as e:  # corpus missing, embedder or vector store unavailable
        raise HTTPException(status_code=503, detail=f"knowledge index unavailable: {type(e).__name__}") from e


class CitationOut(BaseModel):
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


class SearchOut(BaseModel):
    mode: str
    index: dict[str, Any]
    results: list[CitationOut]


class CompiledStepOut(BaseModel):
    id: str
    order: int
    action: str
    params: dict[str, Any]
    when: list[str]
    services: list[str]
    why: str
    verify: list[str]
    tier: str
    required_role: str | None


class CompiledRunbookOut(BaseModel):
    id: str
    path: str
    title: str
    ok: bool
    fault_classes: list[str]
    services: list[str]
    steps: list[CompiledStepOut]
    errors: list[str]
    notes: list[str]


@router.get(
    "/runbooks/compiled",
    response_model=list[CompiledRunbookOut],
    summary="Runbooks compiled into typed remediation steps, with any validation errors",
)
async def compiled_runbooks(_: Principal = Depends(current_principal)) -> list[CompiledRunbookOut]:
    from aegis.knowledge.runbook_compiler import compiled_runbooks as compile_all

    return [CompiledRunbookOut.model_validate(rb.as_dict()) for rb in compile_all()]


@router.get(
    "/search", response_model=SearchOut, summary="Search runbooks, postmortems and architecture notes"
)
async def search(
    q: str = Query(min_length=2, max_length=300),
    k: int = Query(default=8, ge=1, le=20),
    kind: str | None = Query(default=None, pattern=r"^[a-z_]{1,32}$"),
    _: Principal = Depends(current_principal),
) -> SearchOut:
    idx = await _index()
    mode = get_settings().knowledge_mode
    where = {"kind": [kind]} if kind else None
    cites = await idx.search_docs(q, k=k, mode=mode, where=where)
    return SearchOut(mode=mode, index=idx.describe(), results=[CitationOut(**c.as_dict()) for c in cites])


class DocOut(BaseModel):
    id: str
    path: str
    title: str
    kind: str
    services: list[str]
    fault_classes: list[str]
    actions: list[str]
    synthetic: bool
    body: str


class DocSummary(BaseModel):
    id: str
    title: str
    kind: str
    synthetic: bool
    services: list[str]
    fault_classes: list[str]


@router.get("/documents", response_model=list[DocSummary], summary="Every document in the corpus")
async def documents(_: Principal = Depends(current_principal)) -> list[DocSummary]:
    idx = await _index()
    return sorted(
        (
            DocSummary(
                id=d.id,
                title=d.title,
                kind=d.kind,
                synthetic=d.synthetic,
                services=d.services,
                fault_classes=d.fault_classes,
            )
            for d in idx.docs.values()
        ),
        key=lambda d: (d.kind, d.title),
    )


@router.get("/documents/{doc_id}", response_model=DocOut, summary="One document")
async def document(doc_id: str, _: Principal = Depends(current_principal)) -> DocOut:
    idx = await _index()
    d = idx.docs.get(doc_id)
    if d is None:
        raise HTTPException(status_code=404, detail="no such document")
    return DocOut(
        id=d.id,
        path=d.path,
        title=d.title,
        kind=d.kind,
        services=d.services,
        fault_classes=d.fault_classes,
        actions=d.actions,
        synthetic=d.synthetic,
        body=d.body,
    )


class MemoryOut(BaseModel):
    incident: str
    service: str | None
    fault_class: str
    root_cause: str
    resolution: str
    action_type: str | None
    action_succeeded: bool | None
    confirmed_by: str | None
    created_at: datetime


@router.get("/memory", response_model=list[MemoryOut], summary="Validated incident memory")
async def memory(
    db: AsyncSession = Depends(db_session), _: Principal = Depends(current_principal)
) -> list[MemoryOut]:
    rows = (
        await db.execute(
            select(MemoryItem, Incident.key, User.username)
            .join(Incident, Incident.id == MemoryItem.incident_id)
            .outerjoin(User, User.id == MemoryItem.confirmed_by)
            .order_by(MemoryItem.created_at.desc())
            .limit(200)
        )
    ).all()
    return [
        MemoryOut(
            incident=key,
            service=m.service,
            fault_class=m.fault_class,
            root_cause=m.root_cause,
            resolution=m.resolution,
            action_type=m.action_type,
            action_succeeded=m.action_succeeded,
            confirmed_by=user,
            created_at=m.created_at,
        )
        for m, key, user in rows
    ]


class RecallOut(BaseModel):
    incident: str
    service: str | None
    fault_class: str
    root_cause: str
    resolution: str
    action_type: str | None
    action_succeeded: bool | None
    similarity: float


@router.get(
    "/recall", response_model=list[RecallOut], summary="Past confirmed incidents similar to a description"
)
async def recall_similar(
    q: str = Query(min_length=2, max_length=300), _: Principal = Depends(current_principal)
) -> list[RecallOut]:
    from aegis.knowledge.memory import recall

    try:
        hits = await recall(q, k=5)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"memory recall unavailable: {type(e).__name__}") from e
    return [RecallOut(**h.as_dict()) for h in hits]
