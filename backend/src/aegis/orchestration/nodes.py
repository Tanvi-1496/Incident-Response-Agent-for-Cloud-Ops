"""Graph nodes. Each node is one agent step with its own agent_run record."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from aegis.agents.context import AlertView, IncidentContext, services_in
from aegis.agents.correlation import CorrelationReport, correlate
from aegis.agents.findings import SpecialistOutput, enforce_citations
from aegis.agents.rca import RCAOutput, enforce_rca_citations, fold_consequences, heuristic_rca, rca_request
from aegis.agents.specialists import SPECIALISTS
from aegis.agents.triage import TriageOutput, triage_request
from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.logging import get_logger
from aegis.db.models import Alert, Hypothesis, Incident
from aegis.db.session import session_scope
from aegis.incidents import service
from aegis.incidents.lifecycle import Status, can_transition
from aegis.llm import LLMRouter, ProviderUnavailable
from aegis.llm.usage import DbUsageSink
from aegis.orchestration.runs import agent_run
from aegis.orchestration.state import InvestigationState, SpecialistInput
from aegis.telemetry.catalogue import TemplateError
from aegis.telemetry.evidence import Evidence, EvidenceCollector

log = get_logger(__name__)
ACTOR = "aegis"
_SEV = {"sev1": 1, "sev2": 2, "sev3": 3, "sev4": 4}


def _router(run_id: uuid.UUID) -> LLMRouter:
    return LLMRouter(sink=DbUsageSink(agent_run_id=run_id))


def _ev(d: dict[str, Any]) -> Evidence:
    return Evidence(**d)


async def _move(db: Any, inc: Incident, to: Status, reason: str) -> None:
    if inc.status != to.value and can_transition(inc.status, to.value):
        await service.transition(db, inc, to, actor=ACTOR, reason=reason)


async def load_context(state: InvestigationState) -> dict[str, Any]:
    """Load the incident and its alerts; fix the investigation window."""
    s = get_settings()
    async with session_scope() as db:
        inc = (await db.execute(select(Incident).where(Incident.key == state["incident_key"]))).scalar_one()
        alerts = (
            (await db.execute(select(Alert).where(Alert.incident_id == inc.id).order_by(Alert.starts_at)))
            .scalars()
            .all()
        )
        ctx = IncidentContext(
            incident_id=str(inc.id),
            key=inc.key,
            title=inc.title,
            severity=inc.severity,  # type: ignore[arg-type]
            service=inc.service,
            namespace=inc.namespace,
            detected_at=inc.detected_at,
            alerts=[
                AlertView(
                    alertname=a.alertname,
                    service=a.service,
                    severity=a.severity,
                    status=a.status,
                    starts_at=a.starts_at,
                    labels=a.labels,
                    annotations=a.annotations,
                )
                for a in alerts[:50]
            ],
        )
        from aegis.topology.service import latest

        snap = await latest(db)
        if snap is not None:
            ctx.dependencies = {
                svc: list(snap[0].dependencies(svc)) for svc in services_in(ctx) if snap[0].dependencies(svc)
            }
        firing = [a.starts_at for a in alerts if a.status == "firing"] or [a.starts_at for a in alerts]
        anchor: datetime = min(firing) if firing else inc.detected_at
    # Alerts fire after a "for:" delay; the fault usually starts a little earlier.
    anchor = anchor - timedelta(minutes=1)
    end = min(utcnow(), anchor + timedelta(minutes=45))
    window = {
        "start": (anchor - timedelta(minutes=s.baseline_minutes)).isoformat(),
        "end": end.isoformat(),
        "anchor": anchor.isoformat(),
    }
    return {"incident_id": str(ctx.incident_id), "context": ctx.model_dump(mode="json"), "window": window}


async def triage_node(state: InvestigationState) -> dict[str, Any]:
    ctx = IncidentContext.model_validate(state["context"])
    async with agent_run(ctx.incident_id, "triage") as run:
        res = await _router(run.id).run(triage_request(ctx))
        t = res.value
        run.summary = t.summary
        run.extra = {"provider": res.provider, "fallback_from": res.fallback_from}
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(ctx.incident_id))
            assert inc is not None
            inc.summary = t.summary
            if t.primary_service and not inc.service:
                inc.service = t.primary_service
            if _SEV[t.severity] < _SEV.get(inc.severity, 4):
                await service.record_event(
                    db,
                    inc,
                    "severity_changed",
                    ACTOR,
                    f"Severity raised {inc.severity} → {t.severity}: {t.severity_rationale}",
                )
                inc.severity = t.severity
            await _move(db, inc, Status.TRIAGED, "triage complete")
            await service.record_event(
                db,
                inc,
                "agent.triage",
                ACTOR,
                t.summary,
                {
                    "provider": res.provider,
                    "confidence": t.confidence,
                    "fault_classes": t.suspected_fault_classes,
                },
            )
            await _move(db, inc, Status.INVESTIGATING, "evidence gathering started")
    notes = [f"triage used {res.provider} (fallback from {res.fallback_from})"] if res.fallback_from else []
    return {"triage": t.model_dump(mode="json"), "degraded": notes}


async def specialist_node(inp: SpecialistInput) -> dict[str, Any]:
    spec = SPECIALISTS[inp["name"]]
    ctx = IncidentContext.model_validate(inp["context"])
    triage = TriageOutput.model_validate(inp["triage"])
    w = {k: datetime.fromisoformat(v) for k, v in inp["window"].items()}
    notes: list[str] = []
    async with agent_run(ctx.incident_id, spec.name) as run:
        collector = EvidenceCollector(uuid.UUID(ctx.incident_id), spec.name, agent_run_id=run.id)
        sem = asyncio.Semaphore(4)

        async def one(template: str, svc: str) -> Evidence | None:
            async with sem:
                try:
                    return await collector.collect(
                        template, {"service": svc}, w["start"], w["end"], w["anchor"]
                    )
                except TemplateError as e:
                    notes.append(f"{spec.name}: skipped {template} for {svc!r}: {e}")
                    return None

        plan = spec.plan(ctx, triage)
        got = await asyncio.gather(*(one(t, s) for t, s in plan))
        evidence = [e for e in got if e is not None]
        if len(evidence) < len(plan):
            notes.append(
                f"{spec.name}: {len(plan) - len(evidence)} of {len(plan)} queries returned no evidence"
            )
        if not evidence:
            out = SpecialistOutput(
                findings=[], suspected_fault_classes=[], notes="No telemetry could be retrieved."
            )
            provider = "none"
        else:
            res = await _router(run.id).run(spec.request(ctx, triage, evidence))
            out, dropped = enforce_citations(res.value, {e.key for e in evidence})
            provider = res.provider
            if dropped:
                notes.append(f"{spec.name}: dropped {dropped} finding(s) citing unknown evidence")
        run.summary = f"{len(out.findings)} finding(s) from {len(evidence)} evidence item(s)" + (
            f". {out.notes}" if out.notes else ""
        )
        run.extra = {"provider": provider, "evidence": [e.key for e in evidence]}
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(ctx.incident_id))
            assert inc is not None
            await service.record_event(
                db,
                inc,
                f"agent.{spec.name}",
                ACTOR,
                run.summary,
                {"findings": [f.model_dump() for f in out.findings[:5]], "provider": provider},
            )
    return {
        "evidence": [dataclasses.asdict(e) for e in evidence],
        "outputs": {spec.name: out.model_dump(mode="json")},
        "degraded": notes,
    }


async def correlate_node(state: InvestigationState) -> dict[str, Any]:
    triage = TriageOutput.model_validate(state["triage"])
    evidence = [_ev(d) for d in state.get("evidence", [])]
    async with agent_run(state["incident_id"], "correlation") as run:
        report = correlate(evidence, triage.primary_service)
        run.summary = report.summary
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
            assert inc is not None
            await service.record_event(
                db, inc, "agent.correlation", ACTOR, report.summary, report.model_dump(mode="json")
            )
    return {"correlation": report.model_dump(mode="json")}


async def rca_node(state: InvestigationState) -> dict[str, Any]:
    ctx = IncidentContext.model_validate(state["context"])
    triage = TriageOutput.model_validate(state["triage"])
    outputs = {k: SpecialistOutput.model_validate(v) for k, v in state.get("outputs", {}).items()}
    corr = CorrelationReport.model_validate(state["correlation"])
    evidence = [_ev(d) for d in state.get("evidence", [])]
    if not evidence:
        return {"rca": {}, "degraded": ["rca: skipped, no evidence was collected"]}
    valid = {e.key for e in evidence}
    async with agent_run(ctx.incident_id, "rca") as run:
        try:
            res = await _router(run.id).run(rca_request(ctx, triage, outputs, corr, evidence))
            out = enforce_rca_citations(res.value, valid)
            provider = res.provider
        except (ProviderUnavailable, ValueError) as e:
            out = heuristic_rca(ctx, triage, outputs, corr, evidence)
            provider = f"heuristic ({type(e).__name__})"
        out = fold_consequences(out, ctx.dependencies)
        ids: dict[str, str] = {}
        async with session_scope() as db:
            inc = await db.get(Incident, uuid.UUID(ctx.incident_id))
            assert inc is not None
            existing = (
                await db.execute(
                    select(func.count(Hypothesis.id), func.coalesce(func.max(Hypothesis.round), 0)).where(
                        Hypothesis.incident_id == inc.id
                    )
                )
            ).one()
            n, round_ = int(existing[0]), int(existing[1]) + 1
            for i, h in enumerate(out.hypotheses, start=n + 1):
                row = Hypothesis(
                    incident_id=inc.id,
                    label=f"H{i}",
                    round=round_,
                    title=h.title,
                    statement=h.statement,
                    fault_class=h.fault_class,
                    component=h.component,
                    prior=h.prior,
                    confidence=h.prior,
                    status="proposed",
                    relation=h.relation,
                    supporting=h.supporting,
                    contradicting=h.contradicting,
                    reasoning=h.reasoning,
                )
                db.add(row)
                await db.flush()
                ids[row.label] = str(row.id)
            await service.record_event(
                db,
                inc,
                "agent.rca",
                ACTOR,
                out.summary,
                {"hypotheses": list(ids), "provider": provider, "round": round_},
            )
        run.summary = out.summary
        run.extra = {"provider": provider, "hypotheses": list(ids)}
    return {"rca": out.model_dump(mode="json"), "hypothesis_ids": ids}


async def conclude_node(state: InvestigationState) -> dict[str, Any]:
    s = get_settings()
    rca = RCAOutput.model_validate(state["rca"]) if state.get("rca") else None
    ids = state.get("hypothesis_ids", {})
    async with session_scope() as db:
        inc = await db.get(Incident, uuid.UUID(state["incident_id"]))
        assert inc is not None
        if rca is None:
            await _move(
                db, inc, Status.ESCALATED, "no evidence could be collected; human investigation needed"
            )
            return {"conclusion": {"outcome": "escalated", "reason": "no evidence"}}
        hyps = (
            (
                await db.execute(
                    select(Hypothesis).where(Hypothesis.id.in_([uuid.UUID(i) for i in ids.values()]))
                )
            )
            .scalars()
            .all()
        )
        top = max(hyps, key=lambda h: h.confidence)
        # Concluding requires all three: verification survived, enough confidence, and independent sources.
        confident = (
            top.status == "survived"
            and top.confidence >= s.confidence_threshold
            and top.relation == "supported_cause"
        )
        if confident:
            inc.root_cause_hypothesis_id = top.id
            inc.fault_class = top.fault_class
            await _move(
                db,
                inc,
                Status.ROOT_CAUSE_IDENTIFIED,
                f"{top.label} {top.title} (confidence {top.confidence:.0%})",
            )
            outcome = "root_cause_identified"
        else:
            unmet = []
            if top.status != "survived":
                unmet.append(f"the Tribunal left it {top.status}")
            if top.confidence < s.confidence_threshold:
                unmet.append(f"confidence below the {s.confidence_threshold:.0%} bar")
            if top.relation != "supported_cause":
                unmet.append("supported by one kind of evidence only (correlation)")
            why = f"leading hypothesis {top.label} at {top.confidence:.0%} is not conclusive: " + "; ".join(
                unmet
            )
            await _move(db, inc, Status.ESCALATED, why)
            outcome = "escalated"
        degraded = state.get("degraded", [])
        await service.record_event(
            db,
            inc,
            "investigation_completed",
            ACTOR,
            f"Investigation finished: {outcome.replace('_', ' ')}. Leading hypothesis "
            f"{top.label}: {top.title} ({top.confidence:.0%}).",
            {"outcome": outcome, "top": top.label, "degraded": degraded[:20]},
        )
    return {"conclusion": {"outcome": outcome, "top": top.label, "confidence": top.confidence}}


async def tribunal_node(state: InvestigationState) -> dict[str, Any]:
    """Hypothesis Tribunal: design falsification tests, run them deterministically, update confidence."""
    from aegis.agents.tribunal import (
        RUNNERS,
        TEST_DESCRIPTIONS,
        FalsificationResult,
        RunContext,
        mark_non_diagnostic,
        normalise,
        plan_request,
        sanitise_plan,
        update_confidence,
    )
    from aegis.db.models import FalsificationTest
    from aegis.telemetry.evidence import record_derived

    if not state.get("rca"):
        return {}
    ctx = IncidentContext.model_validate(state["context"])
    triage = TriageOutput.model_validate(state["triage"])
    rca = RCAOutput.model_validate(state["rca"])
    corr = CorrelationReport.model_validate(state["correlation"])
    ids = state.get("hypothesis_ids", {})
    labels = list(ids)
    evidence = [_ev(d) for d in state.get("evidence", [])]
    w = {k: datetime.fromisoformat(v) for k, v in state["window"].items()}
    known = {*triage.affected_services, *(e.params.get("service", "") for e in evidence)} - {""}
    inc_id = uuid.UUID(ctx.incident_id)

    async with agent_run(ctx.incident_id, "verification") as run:
        try:
            res = await _router(run.id).run(plan_request(ctx, rca, labels))
            plan, provider = res.value, res.provider
        except ProviderUnavailable as e:
            from aegis.agents.tribunal import heuristic_plan

            plan, provider = heuristic_plan(rca, labels), f"heuristic ({type(e).__name__})"
        planned = sanitise_plan(plan, rca, labels)
        rc = RunContext(
            evidence=evidence,
            corr=corr,
            window=w,
            known_services=known,
            collector=EvidenceCollector(inc_id, "verification", agent_run_id=run.id),
        )
        by_label = dict(zip(labels, rca.hypotheses, strict=True))
        results: dict[str, list[FalsificationResult]] = {lb: [] for lb in labels}
        for pt in planned:
            h = by_label[pt.hypothesis]
            outcome, observed, cited, weight = await RUNNERS[pt.test](h, rc)
            summary = f"{pt.hypothesis} {pt.test}: {outcome}" + (
                f" ({observed.get('reason') or observed.get('summary') or observed.get('change') or ''})".rstrip(
                    " ()"
                )
            )
            key = await record_derived(
                inc_id,
                "verification",
                pt.test,
                TEST_DESCRIPTIONS[pt.test],
                {"hypothesis": pt.hypothesis, "component": h.component},
                {"outcome": outcome, "observed": observed},
                summary,
                cited,
            )
            results[pt.hypothesis].append(
                FalsificationResult(
                    pt.hypothesis, pt.test, outcome, observed, cited, pt.rationale, weight, key
                )
            )
        mark_non_diagnostic(results)
        raw: dict[str, float] = {}
        statuses: dict[str, str] = {}
        for lb in labels:
            raw[lb], statuses[lb] = update_confidence(by_label[lb].prior, results[lb])
        conf = normalise(raw)
        lines = []
        async with session_scope() as db:
            inc = await db.get(Incident, inc_id)
            assert inc is not None
            for lb in labels:
                hyp = await db.get(Hypothesis, uuid.UUID(ids[lb]))
                assert hyp is not None
                hyp.confidence, hyp.status = conf[lb], statuses[lb]
                for r in results[lb]:
                    db.add(
                        FalsificationTest(
                            hypothesis_id=hyp.id,
                            template=r.test,
                            params={"component": hyp.component},
                            expectation={"description": TEST_DESCRIPTIONS[r.test]},
                            rationale=r.rationale,
                            outcome=r.outcome,
                            observed=r.observed,
                            evidence_key=r.evidence_key,
                            weight=r.weight,
                        )
                    )
                diag = [r for r in results[lb] if r.weight > 0]
                tally = {
                    o: sum(1 for r in diag if r.outcome == o) for o in ("survived", "refuted", "inconclusive")
                }
                nd = len(results[lb]) - len(diag)
                lines.append(
                    f"{lb} {statuses[lb]} ({tally['survived']} survived, {tally['refuted']} refuted, "
                    f"{tally['inconclusive']} inconclusive"
                    + (f", {nd} non-diagnostic" if nd else "")
                    + f"): {hyp.prior:.0%} → {conf[lb]:.0%}"
                )
            summary = "Tribunal: " + "; ".join(lines)
            await service.record_event(
                db,
                inc,
                "agent.verification",
                ACTOR,
                summary,
                {"provider": provider, "confidence": conf, "status": statuses},
            )
        run.summary = summary
        run.extra = {"provider": provider, "tests": len(planned)}
    extra = [dataclasses.asdict(e) for e in rc.extra]
    return {"evidence": extra, "tribunal": {"confidence": conf, "status": statuses}}


async def knowledge_node(state: InvestigationState) -> dict[str, Any]:
    """Attach runbook guidance and similar confirmed incidents to the leading hypotheses.

    Knowledge informs the remediation plan and the report; it never changes a hypothesis's confidence, because
    a runbook describing a failure mode is not an observation that it happened here.
    """
    from aegis.knowledge.memory import fingerprint_text, recall
    from aegis.knowledge.retriever import get_index
    from aegis.telemetry.evidence import record_derived

    s = get_settings()
    ids = state.get("hypothesis_ids", {})
    if not ids:
        return {}
    ctx = IncidentContext.model_validate(state["context"])
    async with session_scope() as db:
        hyps = list(
            (
                await db.execute(
                    select(Hypothesis).where(Hypothesis.id.in_([uuid.UUID(i) for i in ids.values()]))
                )
            )
            .scalars()
            .all()
        )
    ranked = sorted((h for h in hyps if h.status != "refuted"), key=lambda h: -h.confidence)[:2]
    out: dict[str, Any] = {"by_hypothesis": {}, "similar": []}
    async with agent_run(ctx.incident_id, "knowledge") as run:
        try:
            index = await get_index()
        except Exception as e:  # corpus missing, embedder or store unavailable
            note = f"knowledge: retrieval unavailable ({type(e).__name__}: {e})"[:300]
            run.summary = note
            return {"degraded": [note]}
        alerts = [a.alertname for a in ctx.alerts]
        lines = []
        new_evidence = []
        for h in ranked:
            query = f"{h.title}. {h.statement}"
            # Documents whose metadata says they cover this fault class come first; the rest of the list is
            # filled from the unfiltered search so related guidance (a postmortem, say) can still appear.
            cites = await index.search_docs(
                query, k=2, mode=s.knowledge_mode, where={"fault_classes": [h.fault_class]}
            )
            seen = {c.doc_id for c in cites}
            cites += [
                c for c in await index.search_docs(query, k=4, mode=s.knowledge_mode) if c.doc_id not in seen
            ][: 3 - len(cites)]
            key = await record_derived(
                uuid.UUID(str(ctx.incident_id)),
                "knowledge",
                "retrieval",
                f"knowledge search ({s.knowledge_mode}) for {h.label}: {query[:200]}",
                {"hypothesis": h.label, "mode": s.knowledge_mode},
                {"collection": index.collection, "results": [c.as_dict() for c in cites]},
                f"{h.label}: " + "; ".join(c.ref() for c in cites)
                if cites
                else f"{h.label}: no matching guidance",
                [],
                kind="knowledge",
            )
            new_evidence.append(key)
            out["by_hypothesis"][h.label] = {"evidence": key, "citations": [c.as_dict() for c in cites]}
            if cites:
                lines.append(f"{h.label} → {cites[0].title} ({cites[0].section})")
        if ranked:
            top = ranked[0]
            text = fingerprint_text(top.component, top.fault_class, alerts, top.title, top.statement)
            try:
                similar = await recall(text, k=3, exclude=ctx.key)
            except Exception as e:
                similar = []
                lines.append(f"memory unavailable ({type(e).__name__})")
            out["similar"] = [r.as_dict() for r in similar]
            if similar:
                lines.append(
                    "similar confirmed: " + ", ".join(f"{r.incident} ({r.similarity:.2f})" for r in similar)
                )
        summary = "Knowledge: " + ("; ".join(lines) if lines else "no relevant guidance found")
        async with session_scope() as db:
            inc = await db.get(Incident, ctx.incident_id)
            assert inc is not None
            await service.record_event(
                db, inc, "agent.knowledge", ACTOR, summary, {"evidence": new_evidence, **index.describe()}
            )
        run.summary = summary
        run.extra = {"mode": s.knowledge_mode, **index.describe()}
    return {"knowledge": out}
