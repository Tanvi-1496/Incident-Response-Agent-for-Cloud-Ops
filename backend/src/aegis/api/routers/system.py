"""System status: data mode, LLM provider, dependency health. Drives the UI mode banner."""

from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from aegis import __version__
from aegis.api.deps import Principal, current_principal
from aegis.core.config import get_settings
from aegis.llm.router import LLMRouter

router = APIRouter(prefix="/api/v1/system", tags=["system"])


class Dependency(BaseModel):
    name: str
    url: str
    status: str  # up | down | disabled
    detail: str | None = None


class SystemStatus(BaseModel):
    version: str
    mode: str
    llm_provider: str
    # What answers in practice: differs from llm_provider when its key is missing (then usually "heuristic").
    llm_effective_provider: str
    llm_fallback: list[str]
    llm_models: dict[str, str]
    telemetry_backend: str
    kube_enabled: bool
    dependencies: list[Dependency]


async def _probe(client: httpx.AsyncClient, name: str, url: str, path: str) -> Dependency:
    try:
        r = await client.get(url.rstrip("/") + path)
        return Dependency(
            name=name, url=url, status="up" if r.status_code < 500 else "down", detail=f"HTTP {r.status_code}"
        )
    except httpx.HTTPError as e:
        return Dependency(name=name, url=url, status="down", detail=type(e).__name__)


@router.get("/status", response_model=SystemStatus, summary="Mode, providers and dependency health")
async def status(_: Principal = Depends(current_principal)) -> SystemStatus:
    s = get_settings()
    async with httpx.AsyncClient(timeout=2.0) as c:
        deps = await asyncio.gather(
            _probe(c, "prometheus", s.prometheus_url, "/-/ready"),
            _probe(c, "loki", s.loki_url, "/ready"),
            _probe(c, "jaeger", s.jaeger_url, "/"),
            _probe(c, "alertmanager", s.alertmanager_url, "/-/ready"),
            _probe(c, "qdrant", s.qdrant_url, "/readyz"),
            _probe(c, "warden", s.warden_url, "/healthz"),
        )
    effective = LLMRouter(s).effective_provider()
    mode = "offline" if effective == "heuristic" and s.data_mode.value == "live" else s.data_mode.value
    return SystemStatus(
        version=__version__,
        mode=mode,
        llm_provider=s.llm_provider.value,
        llm_effective_provider=effective,
        llm_fallback=[p.value for p in s.llm_fallback],
        llm_models={"fast": s.llm_model_fast, "strong": s.llm_model_strong},
        telemetry_backend=s.telemetry_backend,
        kube_enabled=s.kube_enabled,
        dependencies=list(deps),
    )
