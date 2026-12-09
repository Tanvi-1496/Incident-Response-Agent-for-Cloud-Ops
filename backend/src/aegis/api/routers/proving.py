"""Proving Ground results: batches published by ``aegis prove --publish`` (read-only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session
from aegis.core.errors import NotFoundError
from aegis.db.models import ProvingRun
from aegis.proving.runner import summarise

router = APIRouter(prefix="/api/v1/proving", tags=["proving"])


class BatchOut(BaseModel):
    batch: str
    finished_at: datetime | None
    scenarios: int
    providers: list[str]
    summary: dict[str, Any]


class RunOut(BaseModel):
    scenario: str
    variant: str
    status: str
    ground_truth: dict[str, Any]
    scores: dict[str, Any]
    provider: str | None


def _rows(runs: list[ProvingRun]) -> list[dict[str, Any]]:
    return [
        {
            "scenario": r.scenario_id,
            "variant": r.variant,
            "status": r.status,
            "ground_truth": r.ground_truth,
            "scores": r.scores,
            "duration_s": (r.scores or {}).get("duration_s"),
        }
        for r in runs
    ]


def _batch(name: str, runs: list[ProvingRun]) -> BatchOut:
    providers = sorted({p for r in runs for p in (r.provider or "").split(",") if p})
    return BatchOut(
        batch=name,
        finished_at=max((r.finished_at for r in runs if r.finished_at), default=None),
        scenarios=len({r.scenario_id for r in runs}),
        providers=providers,
        summary=summarise(_rows(runs)),
    )


@router.get(
    "/batches", response_model=list[BatchOut], summary="Published Proving Ground batches, newest first"
)
async def batches(
    limit: int = Query(10, ge=1, le=50),
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[BatchOut]:
    names = (
        (
            await session.execute(
                select(ProvingRun.batch)
                .where(ProvingRun.batch.is_not(None))
                .group_by(ProvingRun.batch)
                .order_by(func.max(ProvingRun.finished_at).desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for n in names:
        runs = list((await session.execute(select(ProvingRun).where(ProvingRun.batch == n))).scalars())
        out.append(_batch(str(n), runs))
    return out


@router.get("/batches/{batch}", response_model=list[RunOut], summary="Every scenario result in a batch")
async def batch_runs(
    batch: str,
    session: AsyncSession = Depends(db_session),
    _: Principal = Depends(current_principal),
) -> list[RunOut]:
    runs = list(
        (
            await session.execute(
                select(ProvingRun)
                .where(ProvingRun.batch == batch)
                .order_by(ProvingRun.scenario_id, ProvingRun.variant)
            )
        ).scalars()
    )
    if not runs:
        raise NotFoundError(f"no Proving Ground batch {batch!r}")
    return [
        RunOut(
            scenario=r.scenario_id,
            variant=r.variant,
            status=r.status,
            ground_truth=r.ground_truth,
            scores=r.scores,
            provider=r.provider,
        )
        for r in runs
    ]
