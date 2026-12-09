"""Correlation Engine (deterministic): which service went bad first, and what changed just before.

Deliberately not an LLM agent (ADR-0007): ordering onsets and matching change timestamps is arithmetic, and
arithmetic should be exact and repeatable.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from aegis.telemetry.evidence import Evidence

SYMPTOMS = {
    "error_ratio",
    "latency_p95",
    "availability",
    "upstream_errors",
    "db_pool_utilisation",
    "cpu_usage",
    "memory_rss",
}
CHANGE_LOOKBACK = timedelta(minutes=30)


class Onset(BaseModel):
    service: str
    signal: str
    onset: datetime
    evidence: str


class ChangeCandidate(BaseModel):
    service: str
    what: str
    at: datetime
    minutes_before_onset: float
    evidence: str


class CorrelationReport(BaseModel):
    onsets: list[Onset] = Field(default_factory=list)
    origin_service: str | None = None
    first_onset: datetime | None = None
    changes_before_onset: list[ChangeCandidate] = Field(default_factory=list)
    # AEGIS's own remediations before onset: context, never evidence of a code or config regression.
    remediations_before_onset: list[ChangeCandidate] = Field(default_factory=list)
    summary: str = ""


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def correlate(evidence: list[Evidence], primary: str | None = None) -> CorrelationReport:
    onsets: list[Onset] = []
    for e in evidence:
        if e.template not in SYMPTOMS:
            continue
        for s in e.stats.get("series", []):
            at = _parse(s.get("onset"))
            if at and s.get("verdict") == "degraded":
                onsets.append(Onset(service=e.params["service"], signal=e.template, onset=at, evidence=e.key))
    onsets.sort(key=lambda o: (o.onset, o.service != primary, o.signal))
    origin = onsets[0].service if onsets else primary
    first = onsets[0].onset if onsets else None

    changes: list[ChangeCandidate] = []
    remediations: list[ChangeCandidate] = []
    if first is not None:
        for e in evidence:
            svc = e.params.get("service", "")
            if e.template == "build_info":
                for v in e.stats.get("new_versions", []):
                    at = _parse(e.stats.get("first_seen", {}).get(v))
                    if at and first - CHANGE_LOOKBACK <= at <= first + timedelta(minutes=2):
                        changes.append(
                            ChangeCandidate(
                                service=svc,
                                what=f"version {v} started",
                                at=at,
                                minutes_before_onset=round((first - at).total_seconds() / 60, 1),
                                evidence=e.key,
                            )
                        )
            if e.template == "recent_changes":
                for c in e.stats.get("changes", []):
                    if c.get("source") == "prometheus:build_info":
                        continue  # the build_info evidence above already reports this version change
                    at = _parse(c["ts"])
                    if at and first - CHANGE_LOOKBACK <= at <= first + timedelta(minutes=2):
                        what = f"{c['kind']} {c.get('revision') or ''}".strip()
                        (remediations if c.get("kind") == "remediation" else changes).append(
                            ChangeCandidate(
                                service=svc,
                                what=what,
                                at=at,
                                minutes_before_onset=round((first - at).total_seconds() / 60, 1),
                                evidence=e.key,
                            )
                        )
    changes.sort(key=lambda c: c.minutes_before_onset)
    remediations.sort(key=lambda c: c.minutes_before_onset)
    if onsets:
        first_by_service: dict[str, Onset] = {}
        for o in onsets:
            first_by_service.setdefault(o.service, o)
        chain = " → ".join(
            f"{o.service} ({o.signal} {o.onset:%H:%M:%S})" for o in list(first_by_service.values())[:4]
        )
        summary = f"Symptom onset order: {chain}."
        if changes:
            c = changes[0]
            summary += f" {c.service}: {c.what} {c.minutes_before_onset:g} min before first onset."
        else:
            summary += " No recorded change in the 30 minutes before onset."
        if remediations:
            r = remediations[0]
            summary += f" AEGIS ran {r.what} on {r.service} {r.minutes_before_onset:g} min before onset (context only)."
    else:
        summary = "No degraded signal with a measurable onset."
    return CorrelationReport(
        onsets=onsets,
        origin_service=origin,
        first_onset=first,
        changes_before_onset=changes,
        remediations_before_onset=remediations,
        summary=summary,
    )
