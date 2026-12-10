"""Postmortem-to-Regression (blueprint F7): a confirmed real incident becomes a Proving Ground scenario.

When a person has confirmed an incident's root cause (operator feedback ``confirm_root_cause``, the same gate as
validated memory), its Evidence Ledger already holds every telemetry result the investigation saw. ``freeze``
writes those results as fixture files, with timestamps relative to the investigation window, plus a one-scenario
catalogue whose ground truth is the *confirmed* root cause. ``aegis prove --catalogue <that file>`` then replays
the incident offline through the real investigation graph against the fixture backend, so every confirmed
incident becomes a regression test for future prompt, model or detector changes.

Nothing is invented: a query the original investigation did not make has no fixture, and the fixture backend
returns an empty result labelled as such. Results are redacted again before they are written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select

from aegis.security.redaction import redact_obj

SUCCEEDED = {"succeeded", "verified"}
TELEMETRY_KINDS = {"metric", "log", "trace"}
SEVERITY = {"sev1": "critical", "sev2": "critical", "sev3": "warning", "sev4": "warning"}


class NotConfirmed(ValueError):
    """The incident has no human-confirmed root cause; it cannot be ground truth."""


@dataclass(frozen=True)
class EvidenceRow:
    template: str
    service: str
    captured_at: datetime
    result: dict[str, Any]


def fixture_payload(result: dict[str, Any], anchor: float) -> dict[str, Any]:
    """One stored result as a fixture with times relative to ``anchor`` (the window end). Pure.

    Points and log lines after the anchor are dropped (the investigation had not seen them); the computed
    ``stats`` are dropped too, so the replay recomputes them from the data."""
    out: dict[str, Any] = {"rel": True, "type": result.get("type", "series")}
    if "series" in result:
        out["series"] = [
            {
                "labels": s.get("labels", {}),
                "points": [[round(t - anchor, 3), v] for t, v in s.get("points", []) if t <= anchor],
            }
            for s in result["series"]
        ]
    if "lines" in result:
        out["lines"] = [
            {**ln, "ts": round(float(ln["ts"]) - anchor, 3)}
            for ln in result["lines"]
            if float(ln["ts"]) <= anchor
        ]
    if "traces" in result:
        out["traces"] = result["traces"]
    return redact_obj(out)  # type: ignore[no-any-return]


def latest_per_query(rows: list[EvidenceRow]) -> dict[tuple[str, str], EvidenceRow]:
    """The newest result for each (template, service): a re-investigation supersedes the first look. Pure."""
    best: dict[tuple[str, str], EvidenceRow] = {}
    for r in rows:
        k = (r.template, r.service)
        if k not in best or r.captured_at > best[k].captured_at:
            best[k] = r
    return best


def scenario_id(key: str) -> str:
    return "regression-" + re.sub(r"[^a-z0-9-]", "-", key.lower())


async def freeze(key: str, out_root: Path) -> Path:
    """Freeze a confirmed incident into ``out_root/<id>/`` and return its catalogue file."""
    from aegis.db.models import (
        ActionProposal,
        Alert,
        Change,
        EvidenceItem,
        Hypothesis,
        Incident,
        OperatorFeedback,
    )
    from aegis.db.session import session_scope
    from aegis.topology.service import latest

    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == key.upper()))).scalar_one_or_none()
        if inc is None:
            raise LookupError(f"{key}: no such incident")
        fb = (
            await db.execute(
                select(OperatorFeedback)
                .where(
                    OperatorFeedback.incident_id == inc.id, OperatorFeedback.verdict == "confirm_root_cause"
                )
                .order_by(OperatorFeedback.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if fb is None:
            raise NotConfirmed(f"{inc.key}: no confirmed root cause; a person must confirm it first")
        hyp_id = (
            fb.target_id if fb.target_type == "hypothesis" and fb.target_id else inc.root_cause_hypothesis_id
        )
        hyp = await db.get(Hypothesis, hyp_id) if hyp_id else None
        if hyp is None or hyp.incident_id != inc.id or not hyp.component:
            raise NotConfirmed(f"{inc.key}: the confirmation names no root-cause hypothesis of this incident")

        items = (
            (
                await db.execute(
                    select(EvidenceItem).where(
                        EvidenceItem.incident_id == inc.id,
                        EvidenceItem.kind.in_(TELEMETRY_KINDS),
                        EvidenceItem.captured_by != "verification",
                        EvidenceItem.template.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        rows = [
            EvidenceRow(str(e.template), str(e.params.get("service", "_")), e.captured_at, e.result)
            for e in items
            if e.window_end is not None
        ]
        if not rows:
            raise ValueError(f"{inc.key}: no telemetry evidence to freeze")
        ends = [e.window_end for e in items if e.window_end is not None]
        anchor_dt = max(ends)
        anchor = anchor_dt.timestamp()

        alerts = (
            (await db.execute(select(Alert).where(Alert.incident_id == inc.id).order_by(Alert.starts_at)))
            .scalars()
            .all()
        )
        firing = [a for a in alerts if a.status == "firing"] or list(alerts)
        onset_dt = min(
            x for x in (inc.fault_started_at, firing[0].starts_at if firing else None, inc.detected_at) if x
        )
        window_start = min(e.window_start for e in items if e.window_start is not None)
        changes = (
            (
                await db.execute(
                    select(Change).where(
                        Change.ts >= window_start, Change.ts <= anchor_dt, Change.kind != "remediation"
                    )
                )
            )
            .scalars()
            .all()
        )
        actions = sorted(
            {
                p.action_type
                for p in (
                    await db.execute(
                        select(ActionProposal).where(
                            ActionProposal.incident_id == inc.id, ActionProposal.status.in_(SUCCEEDED)
                        )
                    )
                ).scalars()
            }
        )
        snap = await latest(db)
        topology = (
            [[e["caller"], e["callee"]] for e in snap[0].to_dict().get("edges", [])]
            if snap is not None
            else []
        )
        truth = {"service": hyp.component, "fault_class": hyp.fault_class, "actions": actions}
        title = f"Regression from {inc.key}: {inc.title}"[:200]
        sid = scenario_id(inc.key)

    target = out_root / sid
    fixtures = target / "fixtures"
    for (template, service), r in sorted(latest_per_query(rows).items()):
        d = fixtures / template
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{service}.json").write_text(
            json.dumps(fixture_payload(r.result, anchor), indent=1), encoding="utf-8"
        )
    seen: set[tuple[str, str]] = set()
    scenario_alerts = []
    for a in firing:
        if (a.alertname, a.service or "") in seen:
            continue
        seen.add((a.alertname, a.service or ""))
        scenario_alerts.append(
            {
                "alertname": a.alertname,
                "service": a.service,
                "severity": SEVERITY.get(a.severity, "warning"),
                "offset_min": max(0.0, round((a.starts_at - onset_dt).total_seconds() / 60, 2)),
            }
        )
    catalogue = {
        "scenarios": [
            {
                "id": sid,
                "title": title,
                "source_incident": inc.key,
                "confirmed_by_feedback": str(fb.id),
                "fixtures": "fixtures",
                "spec": {
                    "origin": hyp.component,
                    "fault": hyp.fault_class,
                    "onset_min_before_end": round((anchor - onset_dt.timestamp()) / 60, 2),
                },
                "changes": [
                    {
                        "rel_s": round(c.ts.timestamp() - anchor, 3),
                        "kind": c.kind,
                        "target": c.target,
                        "revision": c.revision,
                        "summary": c.summary,
                        "source": "regression",
                    }
                    for c in changes
                ],
                "alerts": scenario_alerts,
                "truth": truth,
                "topology": topology,
            }
        ]
    }
    path = target / "scenario.yaml"
    path.write_text(
        "# Frozen from a real, human-confirmed incident by `aegis prove freeze`. Replay with\n"
        f"# `aegis prove --catalogue {path.as_posix()}`.\n" + yaml.safe_dump(catalogue, sort_keys=False),
        encoding="utf-8",
    )
    return path
