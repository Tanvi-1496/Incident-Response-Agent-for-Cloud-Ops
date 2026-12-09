"""Demo fault control for the Meridian shop (Docker Compose only; labelled local simulation).

Runs inside the Compose network (``docker compose exec api aegis demo ...``). Faults are injected through
Meridian's token-protected admin API; AEGIS itself never calls this: detection must come from telemetry.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from aegis.core.config import get_settings

FAULTS: dict[str, dict[str, Any]] = {
    "db_pool_leak": {"db_pool_leak": 0.05},
    "error_burst": {"error_rate": 0.3, "error_message": "RuntimeError: upstream contract violated"},
    "latency": {"latency_ms": 900},
    "cpu": {"cpu_burn": 0.8},
    "memory_leak": {"memory_leak_mb_per_min": 40},
}
SERVICES = ("gateway", "catalog", "orders", "inventory", "payments")


def _post(service: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    if service not in SERVICES:
        raise SystemExit(f"unknown service {service!r}; one of {', '.join(SERVICES)}")
    # Fixed in-network URL; the service name comes from an allowlist.
    req = urllib.request.Request(
        f"http://{service}:{s.warden_meridian_port}/admin/{path}",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {s.warden_meridian_token.get_secret_value()}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
        out: dict[str, Any] = json.loads(r.read())
        return out


def inject(service: str, fault: str) -> dict[str, Any]:
    if fault not in FAULTS:
        raise SystemExit(f"unknown fault {fault!r}; one of {', '.join(FAULTS)}")
    return _post(service, "faults", FAULTS[fault])


def reset(service: str) -> dict[str, Any]:
    return {"faults": _post(service, "faults", {"reset": True}), "restart": _post(service, "restart", {})}
