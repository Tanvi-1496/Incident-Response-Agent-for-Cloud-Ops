"""Liveness for processes without an HTTP server (worker, sentinel): touch a file each loop; the container
health check fails when it goes stale (``aegis healthcheck --heartbeat <seconds>``)."""

from __future__ import annotations

import contextlib
import os
import tempfile
import time
from pathlib import Path

PATH = Path(os.environ.get("AEGIS_HEARTBEAT_FILE", Path(tempfile.gettempdir()) / "aegis-heartbeat"))


def beat() -> None:
    with contextlib.suppress(OSError):  # liveness is best effort; never crash the loop over it
        PATH.touch()


def age_s() -> float | None:
    try:
        return time.time() - PATH.stat().st_mtime
    except OSError:
        return None
