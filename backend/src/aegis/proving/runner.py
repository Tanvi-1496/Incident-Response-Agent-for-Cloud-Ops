"""Proving Ground: run catalogued fault scenarios through the real investigation graph and score the result.

Each scenario runs in an isolated *work* database (truncated before every scenario) and a separate Redis
database, with seeded synthetic telemetry served by the fixture backend. Nothing touches the live incident
list. The investigation, the Tribunal and the remediation *planner* are the production code paths; nothing is
executed (the planner only proposes). Results can be published to the main database as ``ProvingRun`` rows,
where the UI reads them.

Two variants are scored on the same scenarios:

* ``multi_agent`` — the full AEGIS investigation (whichever LLM provider is configured, or the heuristic
  fallback; the provider actually used is recorded).
* ``alert_baseline`` — a naive responder that blames the first alerting service with the alert's most likely
  fault class. It needs no telemetry and is the bar AEGIS has to clear.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from sqlalchemy import func, insert, select, text

from aegis.agents.context import ALERT_FAULT_PRIORS
from aegis.proving.synth import ScenarioSpec, absolute_changes, write_fixtures

VARIANTS = ("multi_agent", "alert_baseline")
SAFE_DB_SUFFIXES = ("_proving", "_test")


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    spec: ScenarioSpec
    alerts: list[dict[str, Any]]
    truth: dict[str, Any]
    topology: list[tuple[str, str]] = field(default_factory=list)
    # Frozen from a real incident (proving/regression.py): recorded fixtures and changes replace the synthesizer.
    fixtures: Path | None = None
    changes: list[dict[str, Any]] = field(default_factory=list)


def load_catalogue(path: str | Path) -> list[Scenario]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    base = Path(path).resolve().parent
    out = []
    for s in raw.get("scenarios", []):
        spec = dict(s["spec"])
        for k in ("callers", "extra_services"):
            if k in spec:
                spec[k] = tuple(spec[k])
        out.append(
            Scenario(
                id=s["id"],
                title=s["title"],
                spec=ScenarioSpec(name=s["id"], **spec),
                alerts=list(s["alerts"]),
                truth=dict(s["truth"]),
                topology=[(a, b) for a, b in s.get("topology", [])],
                fixtures=_fixture_dir(base, s["fixtures"]) if s.get("fixtures") else None,
                changes=list(s.get("changes", [])),
            )
        )
    ids = [s.id for s in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate scenario id in catalogue")
    return out


def _fixture_dir(base: Path, rel: str) -> Path:
    """A frozen scenario's fixtures, which must sit inside the catalogue's own directory."""
    d = (base / rel).resolve()
    if base not in d.parents and d != base:
        raise ValueError(f"fixtures path {rel!r} leaves the catalogue directory")
    if not d.is_dir():
        raise ValueError(f"fixtures directory {d} does not exist")
    return d


def check_work_db(work_url: str, main_url: str | None) -> None:
    """The work database is truncated before every scenario: refuse anything that could be a real one."""
    name = urlsplit(work_url).path.lstrip("/")
    if not name.endswith(SAFE_DB_SUFFIXES):
        raise SystemExit(
            f"refusing to use database {name!r}: its name must end with {' or '.join(SAFE_DB_SUFFIXES)}"
        )
    if main_url and urlsplit(main_url)._replace(scheme="") == urlsplit(work_url)._replace(scheme=""):
        raise SystemExit("the work database must not be the main AEGIS database")


# ---------------------------------------------------------------- scoring (pure)
def score_baseline(sc: Scenario) -> dict[str, Any]:
    first = sc.alerts[0]
    fault = (ALERT_FAULT_PRIORS.get(first["alertname"]) or ["unknown"])[0]
    # A naive responder acts on its guess, so it always "concludes".
    return _score(
        sc,
        service=first["service"],
        fault=fault,
        confidence=None,
        actions=[],
        outcome="guess",
        concluded=True,
    )


def _score(
    sc: Scenario,
    *,
    service: str | None,
    fault: str | None,
    confidence: float | None,
    actions: list[str],
    outcome: str,
    concluded: bool,
    misattributed: list[str] | None = None,
) -> dict[str, Any]:
    """Score the leading hypothesis (concluded or not) and, separately, whether AEGIS concluded.

    ``root_cause_correct`` needs both a conclusion and the right answer; ``false_conclusion`` (concluded and
    wrong) is the costly error. Escalating with the right leading hypothesis counts as neither."""
    t = sc.truth
    service_ok = service == t["service"]
    fault_ok = fault == t["fault_class"]
    leading_ok = service_ok and fault_ok
    correct = concluded and leading_ok
    allowed = set(t.get("actions", []))
    if allowed:
        action_ok: bool | None = bool(actions) and actions[0] in allowed
    else:  # nothing in the catalogue fits: proposing nothing (escalating) is right
        action_ok = not actions
    return {
        "service": service,
        "fault_class": fault,
        "service_correct": service_ok,
        "fault_correct": fault_ok,
        "leading_correct": leading_ok,
        "concluded": concluded,
        "root_cause_correct": correct,
        "false_conclusion": concluded and not leading_ok,
        "confidence": confidence,
        # Brier score of the leading hypothesis' confidence against it being right (lower is better).
        "brier": None if confidence is None else round((confidence - (1.0 if leading_ok else 0.0)) ** 2, 4),
        "actions": actions,
        "action_correct": action_ok if outcome != "guess" else None,
        "outcome": outcome,
        "misattributed": misattributed or [],
    }


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per variant. Rates are over scenarios that ran; errors are counted separately."""
    out: dict[str, Any] = {}
    for v in VARIANTS:
        rows = [r for r in results if r["variant"] == v]
        ok = [r for r in rows if r["status"] == "completed"]
        n = len(ok)

        def rate(key: str, rs: list[dict[str, Any]] = ok) -> float | None:
            vals = [r["scores"][key] for r in rs if r["scores"].get(key) is not None]
            return round(sum(1 for x in vals if x) / len(vals), 3) if vals else None

        briers = [r["scores"]["brier"] for r in ok if r["scores"].get("brier") is not None]
        secs = sorted(r["duration_s"] for r in ok if r.get("duration_s") is not None)
        out[v] = {
            "scenarios": len(rows),
            "completed": n,
            "errors": len(rows) - n,
            "root_cause_accuracy": rate("root_cause_correct"),
            "leading_accuracy": rate("leading_correct"),
            "conclusion_rate": rate("concluded"),
            "false_conclusions": sum(1 for r in ok if r["scores"].get("false_conclusion")),
            "service_accuracy": rate("service_correct"),
            "fault_accuracy": rate("fault_correct"),
            "action_accuracy": rate("action_correct"),
            "brier": round(sum(briers) / len(briers), 4) if briers else None,
            "misattributions": sum(len(r["scores"].get("misattributed", [])) for r in ok),
            "median_duration_s": secs[len(secs) // 2] if secs else None,
        }
    return out


def to_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"# Proving Ground — batch {report['batch']}",
        "",
        f"Run {report['started_at']} · {len(report['scenarios'])} scenarios · "
        f"LLM providers used: {', '.join(report['providers']) or 'none recorded'}",
        "",
        "Telemetry is seeded synthetic data (aegis.proving.synth), not a live system.",
        "",
        "Root cause = concluded and correct. Leading = the top hypothesis is right, concluded or escalated.",
        "False = concluded with a wrong root cause (the costly error). Brier scores the leading hypothesis' confidence.",
        "",
        "| Variant | Root cause | Leading | Concluded | False | Action | Brier | Misattributed | Median time | Errors |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]

    def pct(x: float | None) -> str:
        return "n/a" if x is None else f"{int(x * 100 + 0.5)}%"  # half up, as the UI rounds

    for v in VARIANTS:
        a = s[v]
        lines.append(
            f"| {v} | {pct(a['root_cause_accuracy'])} | {pct(a['leading_accuracy'])} | "
            f"{pct(a['conclusion_rate'])} | {a['false_conclusions']} | {pct(a['action_accuracy'])} | "
            f"{'n/a' if a['brier'] is None else a['brier']} | {a['misattributions']} | "
            f"{'n/a' if a['median_duration_s'] is None else f'{a["median_duration_s"]:.1f} s'} | {a['errors']} |"
        )
    lines += [
        "",
        "## Per scenario (multi_agent)",
        "",
        "| Scenario | Truth | AEGIS leading hypothesis | Confidence | Action | Outcome |",
        "|---|---|---|---|---|---|",
    ]
    for r in report["results"]:
        if r["variant"] != "multi_agent":
            continue
        sc = r["scores"]
        mark = "✔" if sc.get("leading_correct") else "✘"
        conf = "n/a" if sc.get("confidence") is None else f"{sc['confidence'] * 100:.0f}%"
        act = ", ".join(sc.get("actions", [])) or "none"
        act_mark = {True: " ✔", False: " ✘"}.get(sc.get("action_correct"), "")
        truth = f"{r['ground_truth']['fault_class']} in {r['ground_truth']['service']}"
        got = (
            f"{sc.get('fault_class')} in {sc.get('service')}"
            if r["status"] == "completed"
            else r.get("error", "")
        )
        lines.append(
            f"| {r['scenario']} | {truth} | {mark} {got} | {conf} | {act}{act_mark} | {sc.get('outcome', r['status'])} |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- execution
def _use_work_environment(work_db: str, work_redis: str, fixture_dir: Path) -> None:
    os.environ["AEGIS_DATABASE_URL"] = work_db
    os.environ["AEGIS_REDIS_URL"] = work_redis
    os.environ["AEGIS_TELEMETRY_BACKEND"] = "fixture"
    os.environ["AEGIS_TELEMETRY_FIXTURE_DIR"] = str(fixture_dir)
    os.environ["AEGIS_AUTO_PLAN_REMEDIATION"] = "false"  # the runner calls the planner itself
    from aegis.core.config import get_settings

    get_settings.cache_clear()


async def _reset_work_db() -> None:
    import aegis.db.models  # noqa: F401  (registers every table)
    from aegis.db.base import Base
    from aegis.db.session import session_scope

    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with session_scope() as db:
        await db.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        for seq in ("incident_key_seq", "evidence_key_seq", "action_key_seq"):
            await db.execute(text(f"ALTER SEQUENCE IF EXISTS {seq} RESTART WITH 1"))


def _clear(fixture_dir: Path) -> None:
    for p in fixture_dir.glob("*/*.json"):
        p.unlink()


async def _run_scenario(sc: Scenario, fixture_dir: Path) -> dict[str, Any]:
    from aegis.db.models import ActionProposal, Change, Hypothesis, Incident, LLMCall, TopologySnapshot
    from aegis.db.session import session_scope
    from aegis.incidents.schemas import AlertEvent
    from aegis.incidents.service import ingest_alert
    from aegis.orchestration.worker import Investigator
    from aegis.remediation.graph import plan_node
    from aegis.topology.graph import Topology

    await _reset_work_db()
    _clear(fixture_dir)
    now = datetime.now(UTC)
    onset = now - timedelta(minutes=sc.spec.onset_min_before_end)
    if sc.fixtures is not None:  # a frozen real incident: replay exactly what its investigation saw
        shutil.copytree(sc.fixtures, fixture_dir, dirs_exist_ok=True)
        changes = sc.changes
    else:
        changes = write_fixtures(sc.spec, fixture_dir)
    keys: list[str] = []
    async with session_scope() as db:
        for c in absolute_changes(changes, now):
            db.add(
                Change(
                    ts=c["ts"],
                    kind=c["kind"],
                    namespace="meridian",
                    target=c["target"],
                    revision=c["revision"],
                    summary=c["summary"],
                    source=c["source"],
                    dedup_key=f"proving:{c['target']}:{c['revision']}",
                )
            )
        if sc.topology:
            topo = Topology.from_pairs([{"caller": a, "callee": b, "calls": 100} for a, b in sc.topology])
            db.add(TopologySnapshot(source="proving-ground", graph=topo.to_dict()))
        await db.flush()
        for a in sc.alerts:
            inc, created, _ = await ingest_alert(
                db,
                AlertEvent(
                    source="scenario",
                    alertname=a["alertname"],
                    severity={"critical": "sev2", "warning": "sev3"}.get(a.get("severity", ""), "sev3"),
                    service=a["service"],
                    namespace="meridian",
                    labels={"alertname": a["alertname"], "service": a["service"], "scenario": sc.id},
                    annotations={
                        "summary": f"{a['service']} {a['alertname']} (Proving Ground scenario {sc.id})"
                    },
                    starts_at=onset + timedelta(minutes=a.get("offset_min", 1)),
                ),
            )
            if inc is not None and created:
                inc.fault_started_at = onset
                keys.append(inc.key)
            await db.flush()

    inv = Investigator()
    started = time.perf_counter()
    for key in keys:
        await inv.investigate(key)
    duration = time.perf_counter() - started

    async with session_scope() as db:
        incs = (await db.execute(select(Incident).where(Incident.key.in_(keys)))).scalars().all()
        by_service = {i.service: i for i in incs}
        primary = by_service.get(sc.truth["service"]) or next(i for i in incs if i.key == keys[0])
        misattributed = []
        concluded: dict[str, tuple[Hypothesis | None, Incident]] = {}
        for i in incs:
            h = await db.get(Hypothesis, i.root_cause_hypothesis_id) if i.root_cause_hypothesis_id else None
            concluded[i.key] = (h, i)
            if h is not None and h.relation == "supported_cause" and h.component != sc.truth["service"]:
                misattributed.append(f"{i.key}: {h.fault_class} in {h.component}")
        providers = sorted(set((await db.execute(select(LLMCall.provider))).scalars()))
        n_hyp = (
            await db.execute(
                select(func.count()).select_from(Hypothesis).where(Hypothesis.incident_id == primary.id)
            )
        ).scalar_one()
    hyp, inc = concluded[primary.key]
    async with session_scope() as db:
        leading = (
            await db.execute(
                select(Hypothesis)
                .where(Hypothesis.incident_id == primary.id)
                .order_by(Hypothesis.confidence.desc().nulls_last())
                .limit(1)
            )
        ).scalar_one_or_none()
    lead = hyp or leading
    actions: list[str] = []
    if hyp is not None:
        await plan_node({"incident_key": primary.key})  # type: ignore[typeddict-item]
        async with session_scope() as db:
            actions = list(
                (
                    await db.execute(
                        select(ActionProposal.action_type)
                        .where(ActionProposal.incident_id == primary.id)
                        .order_by(ActionProposal.rank)
                    )
                ).scalars()
            )
    scores = _score(
        sc,
        service=lead.component if lead else None,
        fault=lead.fault_class if lead else None,
        confidence=round(lead.confidence, 3) if lead and lead.confidence is not None else None,
        actions=actions,
        outcome=inc.status,
        concluded=hyp is not None,
        misattributed=misattributed,
    )
    scores["incidents"] = keys
    scores["hypotheses"] = n_hyp
    return {"scores": scores, "duration_s": round(duration, 2), "providers": providers}


async def run(
    catalogue: list[Scenario],
    *,
    work_db: str,
    work_redis: str,
    main_db: str | None,
    only: set[str] | None = None,
    publish: bool = False,
    progress: Any = print,
) -> dict[str, Any]:
    check_work_db(work_db, main_db)
    from aegis.db.session import dispose_engine
    from aegis.events.bus import close_redis

    batch = datetime.now(UTC).strftime("PG-%Y%m%d-%H%M%S")
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    results: list[dict[str, Any]] = []
    providers: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="aegis-proving-") as tmp:
        fixture_dir = Path(tmp)
        _use_work_environment(work_db, work_redis, fixture_dir)
        await dispose_engine()
        await close_redis()
        try:
            for sc in catalogue:
                if only and sc.id not in only:
                    continue
                truth = dict(sc.truth)
                results.append(
                    {
                        "scenario": sc.id,
                        "variant": "alert_baseline",
                        "status": "completed",
                        "ground_truth": truth,
                        "scores": score_baseline(sc),
                        "duration_s": 0.0,
                    }
                )
                progress(f"[{sc.id}] investigating…")
                try:
                    r = await _run_scenario(sc, fixture_dir)
                    providers |= set(r["providers"])
                    results.append(
                        {
                            "scenario": sc.id,
                            "variant": "multi_agent",
                            "status": "completed",
                            "ground_truth": truth,
                            "scores": r["scores"],
                            "duration_s": r["duration_s"],
                            "providers": r["providers"],
                        }
                    )
                    s = r["scores"]
                    progress(
                        f"[{sc.id}] {'concluded' if s['concluded'] else 'escalated'}, leading "
                        f"{'right' if s['leading_correct'] else 'WRONG'}: "
                        f"{s['fault_class']} in {s['service']} ({s['confidence']}) · actions {s['actions'] or 'none'}"
                        f" · {r['duration_s']} s"
                    )
                except Exception as e:  # a failed scenario is a result, not a crash of the batch
                    results.append(
                        {
                            "scenario": sc.id,
                            "variant": "multi_agent",
                            "status": "error",
                            "ground_truth": truth,
                            "scores": {},
                            "error": f"{type(e).__name__}: {str(e)[:300]}",
                        }
                    )
                    progress(f"[{sc.id}] ERROR {type(e).__name__}: {e}")
        finally:
            await dispose_engine()
            await close_redis()
    report = {
        "batch": batch,
        "started_at": started_at,
        "scenarios": sorted({r["scenario"] for r in results}),
        "providers": sorted(providers),
        "summary": summarise(results),
        "results": results,
    }
    if publish and main_db:
        await _publish(report, main_db)
    return report


async def _publish(report: dict[str, Any], main_db: str) -> None:
    """Store the batch in the main database (ProvingRun rows) so the UI can show it."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from aegis.db.models import ProvingRun

    engine = create_async_engine(main_db)
    try:
        async with engine.begin() as conn:
            for r in report["results"]:
                await conn.execute(
                    insert(ProvingRun).values(
                        id=uuid.uuid4(),
                        scenario_id=r["scenario"],
                        variant=r["variant"],
                        status=r["status"],
                        ground_truth=r["ground_truth"],
                        scores={**r["scores"], "duration_s": r.get("duration_s"), "error": r.get("error")},
                        provider=",".join(r.get("providers", [])) or None,
                        batch=report["batch"],
                        finished_at=datetime.now(UTC),
                    )
                )
    finally:
        await engine.dispose()
