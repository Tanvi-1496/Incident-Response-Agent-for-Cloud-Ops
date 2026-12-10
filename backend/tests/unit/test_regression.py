"""Postmortem-to-Regression: pure parts of freezing a confirmed incident."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aegis.proving.regression import EvidenceRow, fixture_payload, latest_per_query, scenario_id
from aegis.proving.runner import _fixture_dir


def test_fixture_payload_is_relative_drops_the_future_and_stats() -> None:
    res = {
        "type": "series",
        "stats": {"verdict": "degraded"},
        "series": [{"labels": {"service": "orders"}, "points": [[100.0, 0.1], [160.0, 0.5], [220.0, 0.9]]}],
    }
    out = fixture_payload(res, anchor=160.0)
    assert out["rel"] is True and "stats" not in out
    assert out["series"][0]["points"] == [[-60.0, 0.1], [0.0, 0.5]]


def test_fixture_payload_logs_are_relative_and_redacted() -> None:
    res = {
        "type": "logs",
        "lines": [{"ts": 50.0, "line": "password=hunter2 failed"}, {"ts": 500.0, "line": "x"}],
    }
    out = fixture_payload(res, anchor=100.0)
    assert [ln["ts"] for ln in out["lines"]] == [-50.0]
    assert "hunter2" not in out["lines"][0]["line"]


def test_latest_result_per_query_wins() -> None:
    t0 = datetime(2026, 12, 10, tzinfo=UTC)
    rows = [
        EvidenceRow("error_ratio", "orders", t0, {"n": 1}),
        EvidenceRow("error_ratio", "orders", t0 + timedelta(minutes=5), {"n": 2}),
        EvidenceRow("latency_p95", "orders", t0, {"n": 3}),
    ]
    best = latest_per_query(rows)
    assert best[("error_ratio", "orders")].result == {"n": 2} and len(best) == 2


def test_scenario_id_and_fixture_paths_stay_inside_the_catalogue(tmp_path: Path) -> None:
    assert scenario_id("INC-0028") == "regression-inc-0028"
    (tmp_path / "fixtures").mkdir()
    assert _fixture_dir(tmp_path, "fixtures") == (tmp_path / "fixtures").resolve()
    with pytest.raises(ValueError, match="leaves"):
        _fixture_dir(tmp_path, "../..")
    with pytest.raises(ValueError, match="does not exist"):
        _fixture_dir(tmp_path, "missing")
