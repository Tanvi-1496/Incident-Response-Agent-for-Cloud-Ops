"""Labelled series for evaluating detectors.

* ``synthetic()``: seeded series with injected faults of the kinds AEGIS cares about (level shift, spike,
  slow ramp such as a leak, variance burst), with and without daily seasonality, plus clean series with no
  anomaly at all so false alarms are measured too. Fully reproducible, no download.
* ``nab()``: a subset of the Numenta Anomaly Benchmark (https://github.com/numenta/NAB, AGPL-3.0), the
  ``realKnownCause`` and ``realAWSCloudwatch`` series with their official anomaly windows. Downloaded on demand
  into a local cache and never redistributed with AEGIS.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from aegis.core.logging import get_logger

log = get_logger(__name__)
NAB_BASE = "https://raw.githubusercontent.com/numenta/NAB/master"
NAB_FILES = [
    "realKnownCause/ambient_temperature_system_failure.csv",
    "realKnownCause/cpu_utilization_asg_misconfiguration.csv",
    "realKnownCause/ec2_request_latency_system_failure.csv",
    "realKnownCause/machine_temperature_system_failure.csv",
    "realKnownCause/nyc_taxi.csv",
    "realKnownCause/rogue_agent_key_hold.csv",
    "realKnownCause/rogue_agent_key_updown.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_24ae8d.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_53ea38.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_5f5533.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_77c1ca.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_825cc2.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_ac20cd.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_c6585a.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_fe7f93.csv",
    "realAWSCloudwatch/ec2_disk_write_bytes_1ef3de.csv",
    "realAWSCloudwatch/ec2_disk_write_bytes_c0d644.csv",
    "realAWSCloudwatch/ec2_network_in_257a54.csv",
    "realAWSCloudwatch/ec2_network_in_5abac7.csv",
    "realAWSCloudwatch/elb_request_count_8c0756.csv",
    "realAWSCloudwatch/grok_asg_anomaly.csv",
    "realAWSCloudwatch/iio_us-east-1_i-a2eb1cd9_NetworkIn.csv",
    "realAWSCloudwatch/rds_cpu_utilization_cc0c53.csv",
    "realAWSCloudwatch/rds_cpu_utilization_e47b3b.csv",
]

# Representative subset: one series per failure type (system failure, misconfiguration, latency, seasonal
# demand, sensor glitch) and the common CloudWatch metric families. Chosen for coverage, not for scores.
NAB_SUBSET = [
    "realKnownCause/ec2_request_latency_system_failure.csv",
    "realKnownCause/cpu_utilization_asg_misconfiguration.csv",
    "realKnownCause/machine_temperature_system_failure.csv",
    "realKnownCause/nyc_taxi.csv",
    "realKnownCause/rogue_agent_key_hold.csv",
    "realAWSCloudwatch/ec2_cpu_utilization_825cc2.csv",
    "realAWSCloudwatch/ec2_network_in_257a54.csv",
    "realAWSCloudwatch/elb_request_count_8c0756.csv",
    "realAWSCloudwatch/rds_cpu_utilization_e47b3b.csv",
]


@dataclass
class LabelledSeries:
    name: str
    values: np.ndarray
    windows: list[tuple[int, int]]  # inclusive index ranges that count as "the anomaly"
    onsets: list[int] = field(default_factory=list)  # true fault start, when known (synthetic only)
    period: int | None = None
    kind: str = ""


def _base(rng: np.random.Generator, n: int, seasonal: bool, period: int) -> np.ndarray:
    level = rng.uniform(50, 200)
    noise = rng.normal(0, level * rng.uniform(0.01, 0.04), n)
    x = level + noise
    if seasonal:
        t = np.arange(n)
        x += level * 0.15 * np.sin(2 * np.pi * t / period) + level * 0.05 * np.sin(4 * np.pi * t / period)
    return x


def synthetic(seed: int = 42, per_kind: int = 6, n: int = 1200, period: int = 120) -> list[LabelledSeries]:
    rng = np.random.default_rng(seed)
    kinds = ["level_shift", "spike", "ramp", "variance", "clean"]
    out: list[LabelledSeries] = []
    for kind in kinds:
        for j in range(per_kind):
            seasonal = j % 2 == 1
            x = _base(rng, n, seasonal, period)
            sd = float(np.std(np.diff(x[: period // 2]))) / np.sqrt(2) or 1.0
            onset = int(rng.integers(int(n * 0.45), int(n * 0.8)))
            windows: list[tuple[int, int]] = []
            if kind == "level_shift":
                x[onset:] += rng.uniform(6, 12) * sd
                windows = [(onset - 5, onset + 40)]
            elif kind == "spike":
                width = int(rng.integers(3, 7))
                x[onset : onset + width] += rng.uniform(8, 15) * sd
                windows = [(onset - 5, onset + width + 10)]
            elif kind == "ramp":
                # A leak: slow, steady growth that becomes obvious only after a while.
                length = n - onset
                x[onset:] += np.linspace(0, rng.uniform(10, 20) * sd, length)
                windows = [(onset - 5, onset + min(length - 1, 200))]
            elif kind == "variance":
                width = int(rng.integers(40, 80))
                x[onset : onset + width] += rng.normal(0, rng.uniform(5, 8) * sd, width)
                windows = [(onset - 5, onset + width)]
            out.append(
                LabelledSeries(
                    name=f"synthetic/{kind}-{j}{'-seasonal' if seasonal else ''}",
                    values=x,
                    windows=windows,
                    onsets=[onset] if windows else [],
                    period=period if seasonal else None,
                    kind=kind,
                )
            )
    return out


def _cache_dir() -> Path:
    root = Path(os.environ.get("AEGIS_CACHE_DIR", Path.home() / ".cache" / "aegis")) / "nab"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _fetch(rel: str) -> Path:
    import httpx

    dest = _cache_dir() / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = httpx.get(f"{NAB_BASE}/{rel}", timeout=30.0, follow_redirects=True)
        r.raise_for_status()
        dest.write_bytes(r.content)
    return dest


def nab(files: list[str] | None = None) -> list[LabelledSeries]:
    """Download (once) and load NAB series with their official windows. Raises if the download fails."""
    import pandas as pd

    labels = json.loads(_fetch("labels/combined_windows.json").read_text())
    out = []
    for rel in files or NAB_FILES:
        df = pd.read_csv(_fetch(f"data/{rel}"), parse_dates=["timestamp"])
        ts = df["timestamp"]
        windows = []
        for start, end in labels.get(rel, []):
            s = int(np.searchsorted(ts.values, np.datetime64(pd.Timestamp(start))))
            e = int(np.searchsorted(ts.values, np.datetime64(pd.Timestamp(end))))
            windows.append((s, min(e, len(df) - 1)))
        step = float(np.median(np.diff(ts.values).astype("timedelta64[s]").astype(float)))
        period = round(86400 / step) if step > 0 and 86400 / step <= len(df) / 3 else None
        out.append(
            LabelledSeries(
                name=f"nab/{rel}",
                values=df["value"].to_numpy(dtype=float),
                windows=windows,
                period=period,
                kind=rel.split("/")[0],
            )
        )
    return out
