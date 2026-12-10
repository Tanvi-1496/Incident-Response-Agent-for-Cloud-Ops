"""Sentinel config registry: the promotion gate (pure), loading guards, and register/promote against a real local
MLflow store (file backend in a temp dir; no server, no network)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aegis.core.config import Settings
from aegis.sentinel import registry as reg


def _result(
    f1: float = 0.6, fa: float = 1.0, *, complete: bool = True, t: float = 4.0, p: int = 2
) -> dict[str, Any]:
    code = reg.code_version()
    return {
        "threshold": t,
        "persistence": p,
        "config": f"{code}:t={t}:p={p}",
        "complete": complete,
        "datasets": {
            "synthetic": {
                "series": 10,
                "detectors": {
                    "ensemble": {"f1": f1, "false_alarms_per_1k_points": fa, "series_scored": 10},
                    "robust_z": {"f1": 0.9, "false_alarms_per_1k_points": 9.0, "series_scored": 10},
                },
            }
        },
    }


CHAMP = {"synthetic": {"f1": 0.6, "fa_per_1k": 1.0}}


def test_gate_promotes_first_complete_evaluation() -> None:
    ok, why = reg.gate(_result(), None)
    assert ok and why == ["no current champion"]


@pytest.mark.parametrize(
    ("cand", "champion", "expect", "fragment"),
    [
        (_result(complete=False), None, False, "partial"),
        (_result(t=1.0), None, False, "bounds"),
        (_result(p=50), None, False, "bounds"),
        (_result(f1=0.59), CHAMP, False, "below champion"),
        (_result(f1=0.7, fa=1.2), CHAMP, False, "false alarms"),
        (_result(f1=0.6, fa=1.04), CHAMP, True, "vs champion"),  # equal F1, within +5 % false alarms
        (_result(f1=0.7, fa=0.5), CHAMP, True, "vs champion"),
        (_result(), {"nab": {"f1": 0.1, "fa_per_1k": 1}}, False, "not comparable"),
    ],
)
def test_gate(cand: dict[str, Any], champion: Any, expect: bool, fragment: str) -> None:
    ok, why = reg.gate(cand, champion)
    assert ok is expect
    assert any(fragment in w for w in why), why


def test_gate_judges_the_ensemble_not_the_best_single_detector() -> None:
    # robust_z has F1 0.9 in the fixture; only the ensemble (what the Sentinel runs) counts.
    ok, _ = reg.gate(_result(f1=0.5), CHAMP)
    assert not ok


def test_detection_config_defaults_to_settings() -> None:
    reg._reset_for_tests()
    c = reg.detection_config(Settings(sentinel_threshold=5.0, sentinel_persistence=4))
    assert (c.threshold, c.persistence, c.source) == (5.0, 4, "settings")


class _FakeClient:
    def __init__(self, cfg: dict[str, Any] | None, tmp: Path) -> None:
        self.cfg, self.tmp = cfg, tmp

    def get_model_version_by_alias(self, name: str, alias: str) -> Any:
        if self.cfg is None:
            raise RuntimeError("RESOURCE_DOES_NOT_EXIST")
        return SimpleNamespace(version="7", run_id="r1", tags={})

    def download_artifacts(self, run_id: str, path: str, dst: str) -> str:
        out = Path(dst) / "c.json"
        out.write_text(json.dumps(self.cfg), encoding="utf-8")
        return str(out)


def test_load_champion_accepts_a_valid_config(tmp_path: Path) -> None:
    c = reg.load_champion(
        _FakeClient({"threshold": 4.5, "persistence": 3, "code": reg.code_version()}, tmp_path)
    )
    assert c is not None and (c.threshold, c.persistence) == (4.5, 3)
    assert c.source == f"registry:{reg.MODEL_NAME}/7"


@pytest.mark.parametrize(
    "cfg",
    [
        None,  # no champion
        {"threshold": 4.5, "persistence": 3, "code": "000000000000"},  # evaluated with other detector code
        {"threshold": 0.5, "persistence": 3},  # out of bounds
        {"persistence": 3},  # malformed
    ],
)
def test_load_champion_refuses_unusable_configs(tmp_path: Path, cfg: dict[str, Any] | None) -> None:
    if cfg is not None and "threshold" in cfg and "code" not in cfg:
        cfg["code"] = reg.code_version()
    assert reg.load_champion(_FakeClient(cfg, tmp_path)) is None


def test_apply_champion_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    reg._reset_for_tests()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:9")
    called: list[bool] = []
    monkeypatch.setattr(reg, "load_champion", lambda client=None: called.append(True))
    c = reg.apply_champion(Settings(sentinel_use_registry=False))
    assert c.source == "settings" and not called


def test_register_and_promote_against_a_real_local_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"file://{tmp_path}")
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    monkeypatch.setenv("MLFLOW_DISABLE_TELEMETRY", "true")
    import mlflow

    mlflow.set_tracking_uri(f"file://{tmp_path}")
    try:
        first = reg.register_and_promote(_result(f1=0.6, fa=1.0))
        assert first["promoted"] and first["previous_champion"] is None
        worse = reg.register_and_promote(_result(f1=0.5, fa=1.0, t=5.0))
        assert worse["registered"] and not worse["promoted"]
        assert any("below champion" in r for r in worse["reasons"])
        better = reg.register_and_promote(_result(f1=0.7, fa=0.9, t=4.5, p=3))
        assert better["promoted"] and better["previous_champion"] == first["version"]

        c = reg.load_champion()
        assert c is not None and (c.threshold, c.persistence) == (4.5, 3)
        assert c.source.endswith(f"/{better['version']}")

        client = mlflow.MlflowClient()
        refused = client.get_model_version(reg.MODEL_NAME, worse["version"])
        assert refused.tags["promotion"] == "refused"
        assert reg.register_and_promote(_result(complete=False))["registered"] is False
    finally:
        mlflow.set_tracking_uri(None)  # type: ignore[arg-type]
