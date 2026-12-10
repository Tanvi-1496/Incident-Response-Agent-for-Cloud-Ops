"""SLOs: burn rates, remaining error budget and the exhaustion forecast (blueprint F15). Read-only."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from aegis.api.deps import Principal, current_principal
from aegis.core.clock import utcnow
from aegis.slo.forecast import SLOS, WINDOWS, evaluate_all
from aegis.telemetry.backends import TelemetryUnavailable

router = APIRouter(prefix="/api/v1", tags=["slo"])


class SLOOut(BaseModel):
    slo: str
    service: str
    objective: float
    period_days: int
    burn: dict[str, float | None]
    level: str
    budget_remaining: float | None
    exhaustion_s: float | None
    coverage_s: float
    reason: str
    description: str = ""


@router.get(
    "/slo", response_model=list[SLOOut], summary="SLO burn rates, error budget and exhaustion forecast"
)
async def slo(_: Principal = Depends(current_principal)) -> list[SLOOut]:
    try:
        rows: list[dict[str, Any]] = await evaluate_all(utcnow())
    except TelemetryUnavailable as e:
        raise HTTPException(status_code=503, detail=f"telemetry backend unavailable: {e}") from e
    desc = {s.name: s.description for s in SLOS}
    return [SLOOut(**r, description=desc.get(r["slo"], "")) for r in rows]


@router.get("/slo/windows", response_model=list[str], summary="Burn-rate windows, shortest first")
async def windows(_: Principal = Depends(current_principal)) -> list[str]:
    return list(WINDOWS)
