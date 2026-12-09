"""Fault state. Loaded from environment at start-up (Kubernetes: a bad deployment *is* an env change)
and adjustable at runtime through the token-protected admin endpoint (Docker Compose scenarios)."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields


@dataclass
class FaultState:
    error_rate: float = 0.0
    error_message: str = ""
    latency_ms: int = 0
    cpu_burn: float = 0.0
    memory_leak_mb_per_min: float = 0.0
    db_pool_leak: float = 0.0
    crash_on_start: str = ""

    def reset(self) -> None:
        for f in fields(self):
            setattr(self, f.name, f.default)


def load_faults_from_env() -> FaultState:
    s = FaultState()
    s.error_rate = float(os.environ.get("FAULT_ERROR_RATE", "0") or 0)
    s.error_message = os.environ.get("FAULT_ERROR_MESSAGE", "")
    s.latency_ms = int(os.environ.get("FAULT_LATENCY_MS", "0") or 0)
    s.cpu_burn = float(os.environ.get("FAULT_CPU_BURN", "0") or 0)
    s.memory_leak_mb_per_min = float(os.environ.get("FAULT_MEMORY_LEAK_MB_PER_MIN", "0") or 0)
    s.db_pool_leak = float(os.environ.get("FAULT_DB_POOL_LEAK", "0") or 0)
    s.crash_on_start = os.environ.get("FAULT_CRASH_ON_START", "")
    return s
