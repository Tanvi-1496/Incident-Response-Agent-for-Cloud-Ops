"""Deterministic summaries of telemetry results: what changed, by how much, since when.

These numbers, not model prose, are what hypotheses cite. The LLM interprets them; it does not produce them.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from scipy.stats import mannwhitneyu

from aegis.logs.drain import Drain, message_of
from aegis.telemetry.backends import MAX_LOG_LINES
from aegis.telemetry.catalogue import QueryTemplate


def _fmt(v: float | None, unit: str) -> str:
    if v is None or math.isnan(v):
        return "n/a"
    if unit == "ratio":
        return f"{v * 100:.1f}%"
    if unit == "bytes":
        return f"{v / 1e6:.0f} MB"
    if unit == "s":
        return f"{v * 1000:.0f} ms"
    return f"{v:.3g}"


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


MIN_BASELINE_POINTS = 4
# Smallest change worth calling a shift, per unit: guards against huge z-scores on flat, near-zero baselines.
ABS_FLOOR = {
    "ratio": 0.01,
    "s": 0.05,
    "bytes": 20e6,
    "cores": 0.05,
    "req/s": 0.2,
    "err/s": 0.1,
    "lines/s": 0.2,
}


PEAK_SEGMENT_S = 120


def _worst_segment(pts: list[tuple[float, float]], worse_when: str) -> list[float]:
    """Values of the PEAK_SEGMENT_S-long run with the worst mean (empty if the window is too short)."""
    best: list[float] = []
    best_mean = 0.0
    j = 0
    for i in range(len(pts)):
        while j < len(pts) and pts[j][0] - pts[i][0] < PEAK_SEGMENT_S:
            j += 1
        if pts[j - 1][0] - pts[i][0] < PEAK_SEGMENT_S * 0.8 or j - i < MIN_BASELINE_POINTS:
            break
        seg = [v for _, v in pts[i:j]]
        m = statistics.fmean(seg)
        if not best or (m > best_mean if worse_when == "higher" else m < best_mean):
            best, best_mean = seg, m
    return best


SATURATED_MIN_FRACTION = 0.25  # at capacity for at least a quarter of the current window …
SATURATED_MIN_INCREASE = 0.20  # … and at least 20 points more often than in the baseline


def series_stats(
    points: list[list[float]],
    anchor: float,
    worse_when: str = "higher",
    unit: str = "",
    saturation: float | None = None,
) -> dict[str, Any]:
    """Compare the window before ``anchor`` (baseline) with the window from ``anchor`` on (current)."""
    base = [v for t, v in points if t < anchor and not math.isnan(v)]
    cur = [v for t, v in points if t >= anchor and not math.isnan(v)]
    out: dict[str, Any] = {"n_baseline": len(base), "n_current": len(cur)}
    if not cur:
        return out | {"verdict": "no_data"}
    out |= {
        "current_mean": statistics.fmean(cur),
        "current_max": max(cur),
        "current_min": min(cur),
        "last": cur[-1],
    }
    if len(base) < MIN_BASELINE_POINTS:
        return out | {"verdict": "no_baseline"}
    bmean = statistics.fmean(base)
    med = statistics.median(base)
    mad = statistics.median([abs(v - med) for v in base]) * 1.4826
    scale = max(mad, abs(med) * 0.05, 1e-9)
    out |= {
        "baseline_mean": bmean,
        "baseline_max": max(base),
        "robust_z": (out["current_mean"] - med) / scale,
    }
    try:
        p = (
            float(mannwhitneyu(base, cur, alternative="two-sided").pvalue)  # type: ignore[no-untyped-call]
            if len(base) > 2 and len(cur) > 2
            else 1.0
        )
    except ValueError:
        p = 1.0
    out["p_value"] = p if not math.isnan(p) else 1.0
    # Onset: first current point beyond the baseline band, sustained for at least two points.
    band = max(3 * scale, ABS_FLOOR.get(unit, 0.0))
    hi, lo = med + band, med - band
    onset = None
    pts = [(t, v) for t, v in points if t >= anchor - 300]

    def bad(x: float) -> bool:
        if worse_when == "higher":
            return x > hi
        if worse_when == "lower":
            return x < lo
        return x > hi or x < lo

    # The onset is where the degraded run that is still going at the anchor began. Taking the first bad
    # pair instead picked up the tail of an earlier, already-reset fault in back-to-back runs (live,
    # INC-0023: "onset 19:28:51" for a fault injected at 19:34:02, five minutes after the last one ended).
    runs: list[tuple[float, float]] = []
    i = 0
    while i < len(pts):
        if bad(pts[i][1]):
            j = i
            while j + 1 < len(pts) and bad(pts[j + 1][1]):
                j += 1
            if j > i:
                runs.append((pts[i][0], pts[j][0]))
            i = j + 1
        else:
            i += 1
    if runs:
        onset = next((a for a, b in runs if b >= anchor), runs[-1][0])
    out["onset"] = out["onset_ts"] = None
    shifted = (
        out["p_value"] < 0.01
        and abs(out["robust_z"]) >= 3
        and abs(out["current_mean"] - med) >= ABS_FLOOR.get(unit, 0.0)
    )
    direction = "up" if out["current_mean"] > bmean else "down"
    worse = shifted and (worse_when == "either" or (worse_when == "higher") == (direction == "up"))
    if not worse and worse_when != "either":
        # A fault that was mitigated inside the window is diluted by the recovery that follows it,
        # so also judge the worst sustained segment (PEAK_SEGMENT_S) against the same baseline.
        seg = _worst_segment([(t, v) for t, v in points if t >= anchor and not math.isnan(v)], worse_when)
        if seg:
            smean = statistics.fmean(seg)
            try:
                sp = float(mannwhitneyu(base, seg, alternative="two-sided").pvalue)  # type: ignore[no-untyped-call]
            except ValueError:
                sp = 1.0
            if (
                not math.isnan(sp)
                and sp < 0.01
                and abs(smean - med) / scale >= 3
                and abs(smean - med) >= ABS_FLOOR.get(unit, 0.0)
                and ((smean > med) == (worse_when == "higher"))
            ):
                shifted = worse = True
                direction = "up" if smean > med else "down"
                out["peak_mean"] = smean
                out["recovered"] = not bad(out["last"])
                if onset is None:
                    onset = next((t for t, v in pts if bad(v)), None)
    if saturation is not None:
        sat_b = sum(v >= saturation for v in base) / len(base)
        sat_c = sum(v >= saturation for v in cur) / len(cur)
        seg = _worst_segment([(t, v) for t, v in points if t >= anchor and not math.isnan(v)], "higher")
        sat_peak = sum(v >= saturation for v in seg) / len(seg) if seg else 0.0
        out["saturated_fraction"], out["baseline_saturated_fraction"] = sat_c, sat_b
        sat = max(sat_c, sat_peak)
        if sat >= SATURATED_MIN_FRACTION and sat - sat_b >= SATURATED_MIN_INCREASE:
            shifted = worse = True
            direction = "up"
            out["saturated_peak_fraction"] = sat_peak
            if onset is None:
                onset = next((t for t, v in pts if t >= anchor and v >= saturation), None)
    out["verdict"] = "degraded" if worse else "shifted" if shifted else "normal"
    if shifted:  # an onset is only meaningful for a signal that actually moved
        out["onset"], out["onset_ts"] = _iso(onset), onset
    out["direction"] = direction
    return out


def summarise(
    t: QueryTemplate, params: dict[str, str], result: dict[str, Any], anchor: datetime
) -> tuple[str, dict[str, Any]]:
    """Return (one-line summary, structured stats)."""
    who = params.get("service", "")
    a = anchor.timestamp()
    stats: dict[str, Any]
    if result.get("type") == "series":
        series = result.get("series", [])
        if not series:
            return f"{who} {t.name}: no data{' (' + result['note'] + ')' if result.get('note') else ''}", {
                "verdict": "no_data"
            }
        per = []
        for s in series:
            st = series_stats(s["points"], a, t.worse_when, t.unit, t.saturation)
            label = s["labels"].get("peer") or s["labels"].get("level") or s["labels"].get("version") or ""
            per.append({"labels": s["labels"], "label": label, **st})
        if t.name == "build_info":
            versions = sorted({s["labels"].get("version", "?") for s in series})
            first_seen: dict[str, float] = {}
            for s in series:
                ts = [p[0] for p in s["points"] if p[1] > 0]
                if ts:
                    v = s["labels"].get("version", "?")
                    first_seen[v] = min(first_seen.get(v, ts[0]), ts[0])
            # A version already present at the start of the window is not new.
            w0 = min((p[0] for s in series for p in s["points"]), default=a)
            new = [v for v, ts in first_seen.items() if ts > w0 + 60]
            stats = {
                "versions": versions,
                "first_seen": {v: _iso(ts) for v, ts in first_seen.items()},
                "new_versions": new,
                "verdict": "shifted" if len(versions) > 1 or new else "normal",
            }
            return f"{who} running version(s) {', '.join(versions)}" + (
                f"; first seen in window: {', '.join(new)}" if new else ""
            ), stats
        worst = max(per, key=lambda x: (x["verdict"] == "degraded", abs(x.get("robust_z", 0))))
        u = t.unit
        if worst["verdict"] in ("no_data", "no_baseline"):
            tag = f"[{worst['label']}]" if worst["label"] else ""
            line = f"{who} {t.name}{tag}: now {_fmt(worst.get('current_mean'), u)} (no baseline)"
        else:
            line = (
                f"{who} {t.name}{'[' + worst['label'] + ']' if worst['label'] else ''}: "
                f"{_fmt(worst['baseline_mean'], u)} → {_fmt(worst['current_mean'], u)} "
                f"(max {_fmt(worst['current_max'], u)}"
                + (f", worst 2 min {_fmt(worst['peak_mean'], u)}" if "peak_mean" in worst else "")
                + f"), {worst['verdict']}"
                + (
                    f", at capacity {worst['saturated_fraction']:.0%} of the time "
                    f"(baseline {worst['baseline_saturated_fraction']:.0%})"
                    if worst.get("saturated_fraction")
                    else ""
                )
                + (", since recovered" if worst.get("recovered") else "")
                + (f", onset {worst['onset']}" if worst.get("onset") else "")
                + (f", p={worst['p_value']:.1g}" if worst["verdict"] != "normal" else "")
            )
        return line, {"verdict": worst["verdict"], "series": per}

    if result.get("type") == "logs":
        lines = result.get("lines", [])
        if not lines:
            return f"{who} {t.name}: no matching lines", {"verdict": "no_data", "count": 0}
        drain = Drain()
        levels: Counter[str] = Counter()
        trace_ids: list[str] = []
        for ln in lines:
            msg = message_of(ln["line"])
            drain.add(msg, ln["ts"])
            lvl = msg.split(" ", 1)[0] if msg[:1].isupper() else ""
            if lvl:
                levels[lvl] += 1
            if '"trace_id"' in ln["line"] and len(trace_ids) < 5:
                try:
                    tid = json.loads(ln["line"]).get("trace_id")
                    if tid and tid not in trace_ids:
                        trace_ids.append(tid)
                except ValueError:
                    pass
        top = drain.top(5)
        templates = [
            {
                "template": c.template,
                "count": c.size,
                "first_seen": _iso(c.first_ts),
                "last_seen": _iso(c.last_ts),
                "sample": c.samples[0] if c.samples else "",
            }
            for c in top
        ]
        first_after = min((c["first_seen"] for c in templates if c["first_seen"]), default=None)
        stats = {
            "verdict": "degraded" if t.name == "error_logs" else "observed",
            "count": len(lines),
            "templates": templates,
            "levels": dict(levels),
            "trace_ids": trace_ids,
            "first_seen": first_after,
            # Backends return the newest lines first; a full page means earlier lines were not seen, so
            # first_seen is a lower bound. Use log_volume_by_level for onset timing.
            "truncated": len(lines) >= MAX_LOG_LINES,
        }
        return (
            f'{who} {t.name}: {len(lines)} line(s); top pattern x{top[0].size}: "{top[0].template[:140]}"'
        ), stats

    if result.get("type") == "traces":
        traces = result.get("traces", [])
        if not traces:
            return f"{who} {t.name}: no matching traces", {"verdict": "no_data", "count": 0}
        culprits: Counter[str] = Counter()
        for tr in traces:
            for e in tr.get("error_spans", []):
                culprits[f"{e.get('service')}:{e.get('operation')}"] += 1
        deepest = culprits.most_common(3)
        stats = {
            "verdict": "degraded",
            "count": len(traces),
            "error_spans": dict(culprits),
            "trace_ids": [tr["trace_id"] for tr in traces[:5]],
        }
        tail = f"; most frequent error span {deepest[0][0]} x{deepest[0][1]}" if deepest else ""
        return f"{who} {t.name}: {len(traces)} trace(s){tail}", stats

    if result.get("type") == "changes":
        ch = result.get("changes", [])
        if not ch:
            return f"{who}: no recorded changes in window", {"verdict": "normal", "count": 0}
        latest = ch[-1]
        rev = f" {latest['revision']}" if latest.get("revision") else ""
        line = f"{who}: {len(ch)} change(s); latest {latest['kind']}{rev} at {latest['ts']}"
        return line, {"verdict": "shifted", "count": len(ch), "changes": ch}
    return f"{who} {t.name}: unrecognised result", {"verdict": "no_data"}
