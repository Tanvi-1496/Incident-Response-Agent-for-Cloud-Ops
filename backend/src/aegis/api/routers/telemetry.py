"""Read-only telemetry explorer for the Metrics and Logs pages.

Only templates from the allowlisted catalogue can run, with parameters validated by the catalogue's patterns:
no free-form PromQL, LogQL or Jaeger query ever reaches a backend from here. Log lines and trace attributes
are untrusted: they are redacted before they leave the API and the UI renders them as plain text.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from aegis.api.deps import Principal, current_principal
from aegis.core.clock import utcnow
from aegis.security.redaction import redact, redact_obj
from aegis.telemetry.backends import TelemetryUnavailable, get_backend
from aegis.telemetry.catalogue import CATALOGUE, TemplateError, get_template

router = APIRouter(prefix="/api/v1/telemetry", tags=["telemetry"])

EXPLORABLE = ("prometheus", "loki", "jaeger")
MAX_MINUTES = 24 * 60
MAX_POINTS = 600


class TemplateOut(BaseModel):
    name: str
    kind: str
    source: str
    description: str
    params: list[str]
    unit: str
    worse_when: str


@router.get("/catalogue", response_model=list[TemplateOut], summary="Queries the explorer may run")
async def catalogue(_: Principal = Depends(current_principal)) -> list[TemplateOut]:
    return [
        TemplateOut(
            name=t.name,
            kind=t.kind,
            source=t.source,
            description=t.description,
            params=list(t.params),
            unit=t.unit,
            worse_when=t.worse_when,
        )
        for t in CATALOGUE.values()
        if t.source in EXPLORABLE and t.params  # parameterless inventory queries are internal
    ]


@router.get("/services", response_model=list[str], summary="Services reporting telemetry")
async def services(_: Principal = Depends(current_principal)) -> list[str]:
    t = get_template("service_inventory")
    now = utcnow()
    try:
        res = await get_backend().fetch(t, t.render({}), {}, now - timedelta(minutes=10), now, 60)
    except TelemetryUnavailable as e:
        raise HTTPException(status_code=503, detail=f"telemetry backend unavailable: {e}") from e
    names = {str(s.get("labels", {}).get("service")) for s in res.get("series", [])}
    return sorted(n for n in names if n and n != "None")


class QueryOut(BaseModel):
    template: str
    kind: str
    source: str
    unit: str
    backend: str
    start: float
    end: float
    step_s: int
    result: dict[str, Any]


@router.get("/query", response_model=QueryOut, summary="Run one catalogue query (read-only)")
async def query(
    template: str,
    service: str,
    text: str | None = Query(default=None, max_length=200),
    minutes: int = Query(default=60, ge=5, le=MAX_MINUTES),
    _: Principal = Depends(current_principal),
) -> QueryOut:
    t = CATALOGUE.get(template)
    if t is None or t.source not in EXPLORABLE or not t.params:
        raise HTTPException(status_code=404, detail="unknown query template")
    params: dict[str, str] = {"service": service}
    if "text" in t.params:
        if not text:
            raise HTTPException(status_code=422, detail="this query needs a search text")
        params["text"] = text
    try:
        rendered = t.render(params)
    except TemplateError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    end = utcnow()
    start = end - timedelta(minutes=minutes)
    step_s = max(15, (minutes * 60) // MAX_POINTS)
    backend = get_backend()
    try:
        res = await backend.fetch(t, rendered, params, start, end, step_s)
    except TelemetryUnavailable as e:
        raise HTTPException(status_code=503, detail=f"telemetry backend unavailable: {e}") from e
    if "lines" in res:
        res["lines"] = [{**ln, "line": redact(str(ln.get("line", "")))} for ln in res["lines"]]
    if "traces" in res:
        res["traces"] = redact_obj(res["traces"])
    kind: Literal["metric", "log", "trace", "change"] = t.kind  # type: ignore[assignment]
    return QueryOut(
        template=t.name,
        kind=kind,
        source=t.source,
        unit=t.unit,
        backend=getattr(backend, "name", "unknown"),
        start=start.timestamp(),
        end=end.timestamp(),
        step_s=step_s,
        result=res,
    )
