"""Sentinel detection settings in the MLflow model registry: register, gate, promote, load.

The Sentinel has no trained weights to ship: what is deployed is its detection configuration (alarm threshold in
robust sigma and persistence in points) for a given version of the detector code. So the registered "model" is that
configuration, stored with the evaluation that justifies it:

* ``register_and_promote`` logs a complete ``aegis eval anomaly`` result as an MLflow run with the configuration as
  an artifact, registers it as a new version of ``aegis-sentinel-config`` and moves the ``champion`` alias to it only
  when ``gate`` passes against the current champion. Every version is tagged with the verdict and its reasons.
* ``load_champion`` fetches the champion's configuration and accepts it only if it is within bounds and was
  evaluated with the detector code now running (``code`` in the config key); anything else is refused and the
  process keeps its environment settings.
* ``detection_config`` is what the Sentinel and the remediation verifier read: the champion when one was applied
  at start-up (opt-in, ``AEGIS_SENTINEL_USE_REGISTRY``), otherwise ``AEGIS_SENTINEL_THRESHOLD`` /
  ``AEGIS_SENTINEL_PERSISTENCE``.

The registry can only choose between evaluated, bounded configurations; it cannot change what the detectors do.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aegis.core.config import Settings
from aegis.core.logging import get_logger

log = get_logger(__name__)

MODEL_NAME = "aegis-sentinel-config"
ALIAS = "champion"
CONFIG_FILE = "sentinel-config.json"
GATE_DETECTOR = "ensemble"  # what the Sentinel runs on every signal
MAX_FALSE_ALARM_INCREASE = 0.05  # relative
THRESHOLD_BOUNDS = (2.0, 10.0)
PERSISTENCE_BOUNDS = (1, 10)


@dataclass(frozen=True)
class DetectionConfig:
    threshold: float
    persistence: int
    source: str  # "settings" or "registry:<model>/<version>"


_applied: DetectionConfig | None = None


def detection_config(s: Settings) -> DetectionConfig:
    """The detection settings in force in this process."""
    return _applied or DetectionConfig(s.sentinel_threshold, s.sentinel_persistence, "settings")


def _reset_for_tests() -> None:
    global _applied
    _applied = None


def code_version() -> str:
    """Hash of the detector code; part of every evaluation's config key."""
    from aegis.sentinel.evaluate import _config_key

    return _config_key(0, 0).split(":", 1)[0]


def gate_metrics(result: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Per dataset: the ensemble's F1 and false alarms per 1k points."""
    out: dict[str, dict[str, float]] = {}
    for ds, r in result.get("datasets", {}).items():
        m = r.get("detectors", {}).get(GATE_DETECTOR)
        if m and m.get("series_scored"):
            out[ds] = {"f1": float(m["f1"]), "fa_per_1k": float(m["false_alarms_per_1k_points"])}
    return out


def gate(candidate: dict[str, Any], champion: dict[str, dict[str, float]] | None) -> tuple[bool, list[str]]:
    """May ``candidate`` (an evaluation result) replace ``champion`` (its gate metrics)? Pure; reasons either way."""
    reasons: list[str] = []
    if not candidate.get("complete"):
        return False, ["evaluation is partial (budget reached); only complete evaluations can be promoted"]
    t, p = float(candidate["threshold"]), int(candidate["persistence"])
    if not (
        THRESHOLD_BOUNDS[0] <= t <= THRESHOLD_BOUNDS[1]
        and PERSISTENCE_BOUNDS[0] <= p <= PERSISTENCE_BOUNDS[1]
    ):
        return False, [f"threshold {t} / persistence {p} outside the allowed bounds"]
    cand = gate_metrics(candidate)
    if not cand:
        return False, [f"no {GATE_DETECTOR} results to judge"]
    if champion is None:
        return True, ["no current champion"]
    shared = sorted(set(cand) & set(champion))
    if not shared:
        return False, ["no dataset in common with the champion's evaluation; not comparable"]
    ok = True
    for ds in shared:
        c, ch = cand[ds], champion[ds]
        if c["f1"] < ch["f1"]:
            ok = False
            reasons.append(f"{ds}: F1 {c['f1']:.4f} below champion {ch['f1']:.4f}")
        else:
            reasons.append(f"{ds}: F1 {c['f1']:.4f} vs champion {ch['f1']:.4f}")
        limit = ch["fa_per_1k"] * (1 + MAX_FALSE_ALARM_INCREASE)
        if c["fa_per_1k"] > limit + 1e-9:
            ok = False
            reasons.append(
                f"{ds}: false alarms {c['fa_per_1k']:.3f}/1k above champion {ch['fa_per_1k']:.3f}/1k +5%"
            )
    return ok, reasons


def _client() -> Any:
    from mlflow import MlflowClient

    return MlflowClient()


def _champion_version(client: Any) -> Any | None:
    try:
        return client.get_model_version_by_alias(MODEL_NAME, ALIAS)
    except Exception:  # no registered model or no alias yet
        return None


def register_and_promote(result: dict[str, Any], client: Any | None = None) -> dict[str, Any]:
    """Register a complete evaluation as a new config version; promote it if the gate passes."""
    import mlflow

    client = client or _client()
    if not result.get("complete"):
        return {
            "registered": False,
            "promoted": False,
            "reasons": ["evaluation is partial; nothing registered"],
        }
    config = {
        "threshold": float(result["threshold"]),
        "persistence": int(result["persistence"]),
        "config_key": result["config"],
        "code": result["config"].split(":", 1)[0],
        "gate": gate_metrics(result),
    }
    mlflow.set_experiment("aegis-sentinel")
    with mlflow.start_run(run_name=f"config t={config['threshold']} p={config['persistence']}") as run:
        mlflow.log_params({k: config[k] for k in ("threshold", "persistence", "code")})
        for ds, m in config["gate"].items():
            mlflow.log_metrics({f"{ds}.{k}": v for k, v in m.items()})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / CONFIG_FILE
            path.write_text(json.dumps(config, indent=2), encoding="utf-8")
            mlflow.log_artifact(str(path), artifact_path="config")
        run_id = run.info.run_id
    if not client.search_registered_models(filter_string=f"name='{MODEL_NAME}'"):
        client.create_registered_model(
            MODEL_NAME, description="Sentinel detection configuration (see aegis/sentinel/registry.py)"
        )
    current = _champion_version(client)
    champion_gate: dict[str, dict[str, float]] | None = None
    if current is not None:
        champion_gate = json.loads(current.tags.get("gate", "null"))
    ok, reasons = gate(result, champion_gate)
    mv = client.create_model_version(MODEL_NAME, f"runs:/{run_id}/config", run_id=run_id)
    client.set_model_version_tag(MODEL_NAME, mv.version, "gate", json.dumps(config["gate"]))
    client.set_model_version_tag(MODEL_NAME, mv.version, "code", config["code"])
    client.set_model_version_tag(MODEL_NAME, mv.version, "promotion", "promoted" if ok else "refused")
    client.set_model_version_tag(MODEL_NAME, mv.version, "promotion_reasons", "; ".join(reasons)[:4000])
    if ok:
        client.set_registered_model_alias(MODEL_NAME, ALIAS, mv.version)
    log.info("sentinel.registry", version=mv.version, promoted=ok, reasons=reasons)
    return {
        "registered": True,
        "version": str(mv.version),
        "promoted": ok,
        "previous_champion": str(current.version) if current is not None else None,
        "reasons": reasons,
        "run_id": run_id,
    }


def load_champion(client: Any | None = None) -> DetectionConfig | None:
    """The champion's configuration if it is usable here; None (with a logged reason) otherwise."""
    try:
        client = client or _client()
        mv = _champion_version(client)
        if mv is None:
            log.info("sentinel.registry_no_champion", model=MODEL_NAME)
            return None
        with tempfile.TemporaryDirectory() as d:
            local = client.download_artifacts(mv.run_id, f"config/{CONFIG_FILE}", d)
            cfg = json.loads(Path(local).read_text(encoding="utf-8"))
        t, p = float(cfg["threshold"]), int(cfg["persistence"])
    except Exception as e:  # registry down or malformed: keep the environment settings
        log.warning("sentinel.registry_unavailable", error=f"{type(e).__name__}: {e}"[:300])
        return None
    if not (
        THRESHOLD_BOUNDS[0] <= t <= THRESHOLD_BOUNDS[1]
        and PERSISTENCE_BOUNDS[0] <= p <= PERSISTENCE_BOUNDS[1]
    ):
        log.warning("sentinel.registry_refused", version=mv.version, reason="out of bounds")
        return None
    if cfg.get("code") != code_version():
        log.warning(
            "sentinel.registry_refused",
            version=mv.version,
            reason="evaluated with different detector code; re-evaluate and promote again",
        )
        return None
    return DetectionConfig(t, p, f"registry:{MODEL_NAME}/{mv.version}")


def apply_champion(s: Settings) -> DetectionConfig:
    """At process start: use the registry champion if enabled and usable. Returns what is in force."""
    global _applied
    if s.sentinel_use_registry and os.environ.get("MLFLOW_TRACKING_URI"):
        _applied = load_champion()
    cfg = detection_config(s)
    log.info(
        "sentinel.detection_config", threshold=cfg.threshold, persistence=cfg.persistence, source=cfg.source
    )
    return cfg
