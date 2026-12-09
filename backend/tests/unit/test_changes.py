"""Change Intelligence: version detection from build_info, and AEGIS's own actions kept out of the suspects."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aegis.agents.correlation import correlate
from aegis.changes.service import new_versions
from aegis.telemetry.evidence import Evidence

T0 = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)


def _bi(version: str, start: float, n: int = 10) -> dict[str, object]:
    return {
        "labels": {"service": "inventory", "version": version},
        "points": [[start + 60 * i, 1.0] for i in range(n)],
    }


def test_first_observation_is_not_a_deployment_but_a_later_version_is() -> None:
    assert new_versions([_bi("1.0.0", 0)], set()) == []
    assert new_versions([_bi("1.0.0", 0), _bi("1.1.0", 600)], set()) == [("1.1.0", 600)]
    assert new_versions([_bi("1.0.0", 0), _bi("1.1.0", 600)], {"1.0.0"}) == [("1.1.0", 600)]
    assert new_versions([_bi("1.0.0", 0), _bi("1.1.0", 600)], {"1.0.0", "1.1.0"}) == []
    assert new_versions([{"labels": {"service": "x"}, "points": [[0, 1.0]]}], set()) == []  # no version label


def _ev(key: str, template: str, stats: dict) -> Evidence:  # type: ignore[type-arg]
    return Evidence(
        key, template, "metric", "prometheus", "q", {"service": "inventory"}, T0, T0, "s", stats, "d"
    )


def test_remediation_before_onset_is_context_not_a_suspect_change() -> None:
    onset = T0 + timedelta(minutes=20)
    ev = [
        _ev("EV-1", "error_ratio", {"series": [{"verdict": "degraded", "onset": onset.isoformat()}]}),
        _ev(
            "EV-2",
            "recent_changes",
            {
                "count": 2,
                "changes": [
                    {
                        "ts": (onset - timedelta(minutes=12)).isoformat(),
                        "kind": "remediation",
                        "revision": "ACT-0013",
                        "summary": "AEGIS rollout_restart",
                        "source": "aegis-warden",
                    },
                    {
                        "ts": (onset - timedelta(minutes=8)).isoformat(),
                        "kind": "deployment",
                        "revision": "1.1.0",
                        "summary": "v",
                        "source": "prometheus:build_info",
                    },
                ],
            },
        ),
    ]
    rep = correlate(ev, "inventory")
    assert (
        rep.changes_before_onset == []
    )  # restart is not a code change; build_info row is reported elsewhere
    assert [r.what for r in rep.remediations_before_onset] == ["remediation ACT-0013"]
    assert "AEGIS ran remediation ACT-0013" in rep.summary and "context only" in rep.summary
