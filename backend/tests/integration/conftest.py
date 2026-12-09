from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from aegis.core.config import get_settings


@pytest.fixture
def fixtures_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("AEGIS_TELEMETRY_BACKEND", "fixture")
    monkeypatch.setenv("AEGIS_TELEMETRY_FIXTURE_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()
