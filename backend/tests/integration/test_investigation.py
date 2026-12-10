"""End-to-end investigation on deterministic fixture telemetry (no LLM key, no observability stack)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from aegis.core.config import get_settings
from aegis.db.models import (
    AgentRun,
    Change,
    EvidenceItem,
    Hypothesis,
    Incident,
    IncidentEvent,
    LLMCall,
    MemoryItem,
)
from aegis.db.session import session_scope
from aegis.knowledge.memory import recall
from aegis.orchestration.worker import Investigator, handle_job
from aegis.proving.synth import ScenarioSpec, absolute_changes, write_fixtures
from aegis.security.webhook import sign
from aegis.telemetry.catalogue import TemplateError
from aegis.telemetry.evidence import replay_evidence
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


async def _alert(alertname: str, service: str, severity: str, starts: datetime) -> None:
    body = json.dumps(
        {
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": alertname,
                        "service": service,
                        "namespace": "meridian",
                        "severity": severity,
                    },
                    "annotations": {"summary": f"{service} {alertname}"},
                    "startsAt": starts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            ],
        }
    ).encode()
    async with client() as c:
        r = await c.post(
            "/api/v1/alerts/alertmanager",
            content=body,
            headers={"Content-Type": "application/json", "X-Aegis-Signature": sign(body)},
        )
        assert r.status_code in (200, 202), r.text


async def _scenario(spec: ScenarioSpec, root: Path) -> datetime:
    now = datetime.now(UTC)
    changes = write_fixtures(spec, root)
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
                    dedup_key=f"{c['target']}:{c['revision']}",
                )
            )
    # Alerts fire one minute after the fault starts; AEGIS anchors its window one minute before the alert.
    return now - timedelta(minutes=spec.onset_min_before_end - 1)


async def test_bad_deploy_is_identified_with_cited_evidence(
    db: None, fixtures_dir: Path, tmp_path: Path
) -> None:
    spec = ScenarioSpec(
        name="bad-deploy",
        origin="orders",
        callers=("gateway",),
        fault="deployment_regression",
        new_version="1.9.0",
        error_message='psycopg.errors.UndefinedColumn: column "discount_code" does not exist',
    )
    starts = await _scenario(spec, fixtures_dir)
    await _alert("HighErrorRate", "orders", "critical", starts)

    result = await Investigator().investigate("INC-0001")

    assert result["conclusion"]["outcome"] == "root_cause_identified", result.get("degraded")
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == "INC-0001"))).scalar_one()
        assert inc.status == "root_cause_identified" and inc.fault_class == "deployment_regression"
        top = await db.get(Hypothesis, inc.root_cause_hypothesis_id)
        assert top is not None and top.component == "orders" and top.relation == "supported_cause"
        keys = set((await db.execute(select(EvidenceItem.key))).scalars())
        assert top.supporting and set(top.supporting) <= keys
        hyps = (await db.execute(select(Hypothesis).where(Hypothesis.incident_id == inc.id))).scalars().all()
        assert len(hyps) >= 2, "alternatives must be kept for verification"
        runs = {r.agent: r.status for r in (await db.execute(select(AgentRun))).scalars()}
        assert runs == {
            a: "succeeded"
            for a in (
                "triage",
                "infrastructure",
                "logs",
                "deployments",
                "correlation",
                "rca",
                "verification",
                "knowledge",
            )
        }
        providers = set((await db.execute(select(LLMCall.provider))).scalars())
        assert providers == {"heuristic"}
        kinds = [
            e.kind for e in (await db.execute(select(IncidentEvent).order_by(IncidentEvent.id))).scalars()
        ]
        assert kinds.index("agent.triage") < kinds.index("agent.rca") < kinds.index("investigation_completed")
        ev = (
            await db.execute(
                select(EvidenceItem).where(
                    EvidenceItem.template == "build_info", EvidenceItem.params["service"].astext == "orders"
                )
            )
        ).scalar_one()
    replay = await replay_evidence(ev.key)
    assert replay.match, (replay.summary_then, replay.summary_now)

    # Knowledge is attached to the conclusion as cited, recorded evidence; it does not move confidence.
    kb = result["knowledge"]["by_hypothesis"][top.label]
    cited = [c["doc_id"] for c in kb["citations"]]
    assert {"rb-bad-deployment-rollback", "pm-2026-014"} & set(cited), cited
    async with session_scope() as db:
        item = (await db.execute(select(EvidenceItem).where(EvidenceItem.key == kb["evidence"]))).scalar_one()
        assert item.kind == "knowledge" and item.template == "kb:retrieval"
        assert item.result["collection"].startswith("aegis_kb__")
    with pytest.raises(TemplateError):
        await replay_evidence(item.key)

    # A human confirms the root cause through the API; the memorise job stores it; a similar incident recalls it.
    await make_user("rita", "responder")
    async with client() as c:
        r = await c.post(
            "/api/v1/incidents/INC-0001/feedback",
            headers=await login(c, "rita"),
            json={
                "target_type": "hypothesis",
                "target_id": str(top.id),
                "verdict": "confirm_root_cause",
                "reason": "rolled back 1.9.0 and errors stopped",
            },
        )
        assert r.status_code == 201, r.text
    await handle_job(Investigator(), "memorise", {"incident": "INC-0001", "user_id": None})
    async with session_scope() as db:
        mem = (await db.execute(select(MemoryItem))).scalar_one()
        assert mem.fault_class == "deployment_regression" and mem.service == "orders"
    found = await recall(mem.fingerprint_text, k=3)
    assert [f.incident for f in found] == ["INC-0001"]
    assert await recall(mem.fingerprint_text, k=3, exclude="INC-0001") == []

    # Postmortem-to-Regression: the confirmed incident becomes a Proving Ground scenario with its own evidence.
    from aegis.proving.regression import freeze
    from aegis.proving.runner import load_catalogue
    from aegis.telemetry.backends import FixtureBackend
    from aegis.telemetry.catalogue import get_template

    path = await freeze("INC-0001", tmp_path / "regression")
    (sc,) = load_catalogue(path)
    assert sc.id == "regression-inc-0001" and sc.fixtures is not None
    assert sc.truth == {"service": "orders", "fault_class": "deployment_regression", "actions": []}
    assert [c["kind"] for c in sc.changes] == ["deployment"] and sc.changes[0]["rel_s"] < 0
    assert sc.alerts[0]["alertname"] == "HighErrorRate" and sc.alerts[0]["offset_min"] >= 0
    # Replaying a frozen query returns the values the investigation saw, re-anchored to the new window end.
    async with session_scope() as db:
        seen = (
            await db.execute(
                select(EvidenceItem)
                .where(
                    EvidenceItem.template == "error_ratio", EvidenceItem.params["service"].astext == "orders"
                )
                .order_by(EvidenceItem.captured_at.desc())
                .limit(1)
            )
        ).scalar_one()
    t = get_template("error_ratio")
    end = datetime.now(UTC)
    replayed = await FixtureBackend(sc.fixtures).fetch(
        t, "", {"service": "orders"}, end - timedelta(hours=2), end, 15
    )
    then = [v for _, v in seen.result["series"][0]["points"]]
    now_ = [v for _, v in replayed["series"][0]["points"]]
    assert now_ == then[-len(now_) :] and len(now_) >= len(then) - 1


async def test_pool_exhaustion_without_deploy(db: None, fixtures_dir: Path) -> None:
    spec = ScenarioSpec(
        name="pool",
        origin="orders",
        fault="db_pool_exhaustion",
        error_message="psycopg_pool.PoolTimeout: couldn't get a connection after 5.00 sec",
    )
    starts = await _scenario(spec, fixtures_dir)
    await _alert("HighLatencyP95", "orders", "warning", starts)

    await Investigator().investigate("INC-0001")
    async with session_scope() as db:
        hyps = (await db.execute(select(Hypothesis).order_by(Hypothesis.prior.desc()))).scalars().all()
        assert hyps[0].fault_class == "db_pool_exhaustion"
        deploy = [h for h in hyps if h.fault_class == "deployment_regression"]
        assert all(h.contradicting for h in deploy)


async def test_unreachable_telemetry_escalates_honestly(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEGIS_TELEMETRY_BACKEND", "live")
    monkeypatch.setenv("AEGIS_PROMETHEUS_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("AEGIS_LOKI_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("AEGIS_JAEGER_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("AEGIS_TELEMETRY_TIMEOUT_S", "1")
    get_settings.cache_clear()
    try:
        await _alert("HighErrorRate", "orders", "critical", datetime.now(UTC) - timedelta(minutes=3))
        result = await Investigator().investigate("INC-0001")
    finally:
        get_settings.cache_clear()
    assert result["conclusion"]["outcome"] == "escalated"
    assert any("returned no evidence" in n for n in result["degraded"])
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == "INC-0001"))).scalar_one()
        assert inc.status == "escalated"
