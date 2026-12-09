"""Telemetry backends: live HTTP clients and a fixture backend for replay, demos and tests."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from aegis.core.config import Settings, get_settings
from aegis.core.hashing import sha256_of
from aegis.telemetry.catalogue import QueryTemplate

MAX_LOG_LINES = 200
MAX_TRACES = 20


class TelemetryUnavailable(Exception):
    """The backend could not answer (down, timed out, bad response)."""


class TelemetryBackend(Protocol):
    name: str

    async def fetch(
        self,
        t: QueryTemplate,
        query: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        step_s: int,
    ) -> dict[str, Any]: ...


def _series_from_prom(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for r in data.get("data", {}).get("result", []):
        labels = {k: v for k, v in r.get("metric", {}).items() if k != "__name__"}
        pts = [[float(ts), float(v)] for ts, v in r.get("values", [])]
        out.append({"labels": labels, "points": pts})
    return out


class LiveBackend:
    name = "live"

    def __init__(self, settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.s = settings or get_settings()
        self._client = client

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            if self._client is not None:
                r = await self._client.get(url, params=params, timeout=self.s.telemetry_timeout_s)
            else:
                async with httpx.AsyncClient(timeout=self.s.telemetry_timeout_s) as c:
                    r = await c.get(url, params=params)
            r.raise_for_status()
            return dict(r.json())
        except (httpx.HTTPError, ValueError) as e:
            raise TelemetryUnavailable(f"{type(e).__name__} from {url.split('/api')[0]}") from e

    async def fetch(
        self,
        t: QueryTemplate,
        query: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        step_s: int,
    ) -> dict[str, Any]:
        if t.source == "prometheus":
            data = await self._get(
                f"{self.s.prometheus_url}/api/v1/query_range",
                {"query": query, "start": start.timestamp(), "end": end.timestamp(), "step": step_s},
            )
            return {"type": "series", "series": _series_from_prom(data)}
        if t.source == "loki":
            data = await self._get(
                f"{self.s.loki_url}/loki/api/v1/query_range",
                {
                    "query": query,
                    "start": int(start.timestamp() * 1e9),
                    "end": int(end.timestamp() * 1e9),
                    "limit": MAX_LOG_LINES,
                    "step": step_s,
                    "direction": "backward",
                },
            )
            d = data.get("data", {})
            if d.get("resultType") == "matrix":
                # Loki omits steps with zero matching lines; a quiet stream must read as 0, not as missing data.
                series = _series_from_prom({"data": d})
                grid = [
                    start.timestamp() + i * step_s
                    for i in range(int((end - start).total_seconds() // step_s) + 1)
                ]
                if not series:
                    series = [{"labels": {}, "points": []}]
                for s in series:
                    have = {round(p[0]): p[1] for p in s["points"]}
                    s["points"] = [[t, have.get(round(t), 0.0)] for t in grid]
                return {"type": "series", "series": series}
            lines = []
            for stream in d.get("result", []):
                for ts, line in stream.get("values", []):
                    lines.append({"ts": int(ts) / 1e9, "line": line[:2000]})
            lines.sort(key=lambda x: x["ts"])
            return {"type": "logs", "lines": lines[-MAX_LOG_LINES:]}
        if t.source == "jaeger":
            q: dict[str, Any] = {
                "service": params["service"],
                "start": int(start.timestamp() * 1e6),
                "end": int(end.timestamp() * 1e6),
                "limit": MAX_TRACES,
            }
            if t.name == "error_traces":
                # Span error status is not a searchable tag in every Jaeger version: fetch a wider sample and keep
                # the traces that contain an error span.
                q["limit"] = 100
            if t.name == "slow_traces":
                q["minDuration"] = "500ms"
            data = await self._get(f"{self.s.jaeger_url}/api/traces", q)
            traces = [_summarise_trace(tr) for tr in data.get("data") or []]
            if t.name == "error_traces":
                traces = [tr for tr in traces if tr["error_spans"]]
            return {"type": "traces", "traces": traces[:MAX_TRACES]}
        raise TelemetryUnavailable(f"source {t.source} is not served by the live backend")


def _summarise_trace(tr: dict[str, Any]) -> dict[str, Any]:
    procs = {k: v.get("serviceName") for k, v in (tr.get("processes") or {}).items()}
    spans = tr.get("spans") or []
    err = []
    for s in spans:
        tags = {t.get("key"): t.get("value") for t in s.get("tags", [])}
        if tags.get("error") in (True, "true") or str(tags.get("otel.status_code", "")).upper() == "ERROR":
            err.append(
                {
                    "service": procs.get(s.get("processID")),
                    "operation": s.get("operationName"),
                    "status": tags.get("http.response.status_code") or tags.get("http.status_code"),
                }
            )
    root = min(spans, key=lambda s: s.get("startTime", 0)) if spans else {}
    return {
        "trace_id": tr.get("traceID"),
        "root": root.get("operationName"),
        "duration_ms": round(max((s.get("duration", 0) for s in spans), default=0) / 1000, 2),
        "services": sorted({v for v in procs.values() if v}),
        "error_spans": err[:10],
    }


class FixtureBackend:
    """Serves recorded results from ``<dir>/<template>/<service>.json`` or a params-hash file.

    Fixture timestamps are stored relative to the window end (``"rel": true``) so a scenario can be replayed
    at any time. A missing fixture is an empty result, labelled as such, never invented data.
    """

    name = "fixture"

    def __init__(self, directory: str | Path | None = None) -> None:
        self.dir = Path(directory or get_settings().telemetry_fixture_dir)

    def _path(self, t: QueryTemplate, params: dict[str, str]) -> Path | None:
        for p in (
            self.dir / t.name / f"{params.get('service', '_')}.json",
            self.dir / t.name / f"{sha256_of(params)[:16]}.json",
        ):
            if p.exists():
                return p
        return None

    async def fetch(
        self,
        t: QueryTemplate,
        query: str,
        params: dict[str, str],
        start: datetime,
        end: datetime,
        step_s: int,
    ) -> dict[str, Any]:
        path = self._path(t, params)
        if path is None:
            empty: dict[str, Any] = (
                {"series": []} if t.kind == "metric" else {"lines": []} if t.kind == "log" else {"traces": []}
            )
            return {
                "type": {"metric": "series", "log": "logs", "trace": "traces"}.get(t.kind, "series"),
                **empty,
                "note": "no fixture recorded for this query",
            }
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if data.pop("rel", False):
            end_ts = end.timestamp()
            for s in data.get("series", []):
                s["points"] = [
                    [end_ts + p[0], p[1]] for p in s["points"] if start.timestamp() <= end_ts + p[0] <= end_ts
                ]
            for ln in data.get("lines", []):
                ln["ts"] = end_ts + ln["ts"]
        return data


def get_backend(settings: Settings | None = None) -> TelemetryBackend:
    s = settings or get_settings()
    return FixtureBackend(s.telemetry_fixture_dir) if s.telemetry_backend == "fixture" else LiveBackend(s)
