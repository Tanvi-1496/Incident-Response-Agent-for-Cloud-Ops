"""Client for the Warden execution service. The API and the remediation graph never execute anything
themselves: they ask Warden, which re-validates every request (see aegis.warden.app)."""

from __future__ import annotations

from typing import Any

import httpx

from aegis.core.config import get_settings


class WardenError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"Warden {status}: {detail}")
        self.status = status
        self.detail = detail


_transport: httpx.AsyncBaseTransport | None = None


def set_transport(t: httpx.AsyncBaseTransport | None) -> None:
    """Tests route the client to an in-process Warden (httpx.ASGITransport)."""
    global _transport
    _transport = t


class WardenClient:
    def __init__(self, base_url: str | None = None, timeout_s: float | None = None) -> None:
        s = get_settings()
        self.base_url = base_url or s.warden_url
        self.timeout = timeout_s or s.warden_action_timeout_s + 15
        self._headers = {"Authorization": f"Bearer {s.warden_token.get_secret_value()}"}

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=self.timeout, headers=self._headers, transport=_transport
            ) as c:
                r = await c.post(path, json=body)
        except httpx.HTTPError as e:
            raise WardenError(503, f"Warden unreachable: {type(e).__name__}") from e
        if r.status_code >= 400:
            try:
                detail = str(r.json().get("detail", r.text))
            except ValueError:
                detail = r.text[:300]
            raise WardenError(r.status_code, detail[:500])
        out: dict[str, Any] = r.json()
        return out

    async def health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=5, transport=_transport) as c:
                r = await c.get("/healthz")
                r.raise_for_status()
                out: dict[str, Any] = r.json()
                return out
        except httpx.HTTPError as e:
            raise WardenError(503, f"Warden unreachable: {type(e).__name__}") from e

    async def preflight(self, req: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/v1/preflight", req)

    async def execute(self, req: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/v1/execute", req)

    async def rollback(self, req: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/v1/rollback", req)
