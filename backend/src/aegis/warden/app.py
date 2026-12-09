"""Warden HTTP service.

Every request is re-validated here, whatever the API already checked:
catalogue validation → policy (OPA and in-process, fail closed) → executor support → for execution, the
target's state must still match the digest taken at pre-flight (no acting on a world that has changed) →
one action per target at a time → hard timeout → hash-chained audit record, success or failure.
"""

from __future__ import annotations

import asyncio
import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from aegis.audit.chain import append_audit
from aegis.core.config import get_settings
from aegis.core.logging import configure_logging, get_logger
from aegis.db.session import session_scope
from aegis.remediation.catalogue import ActionRejected, validate
from aegis.remediation.executors import Executor, ExecutorError, get_executor, state_digest
from aegis.remediation.policy import decide

log = get_logger(__name__)


class Approval(BaseModel):
    role: str = Field(max_length=16)
    user: str = Field(max_length=64)
    authorise_high: bool = False
    reason: str = Field(default="", max_length=500)


class ActionRequest(BaseModel):
    proposal: str = Field(pattern=r"^ACT-\d{4,}$")
    incident: str = Field(pattern=r"^INC-\d{4,}$")
    action: str = Field(max_length=48)
    target: dict[str, str]
    params: dict[str, Any] = Field(default_factory=dict)
    approvals: list[Approval] = Field(default_factory=list, max_length=5)
    precondition_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RollbackRequest(BaseModel):
    proposal: str = Field(pattern=r"^ACT-\d{4,}$")
    incident: str = Field(pattern=r"^INC-\d{4,}$")
    target: dict[str, str]
    record: dict[str, Any]


def _auth(authorization: str | None = Header(default=None)) -> None:
    expected = f"Bearer {get_settings().warden_token.get_secret_value()}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="invalid Warden token")


_locks: dict[str, asyncio.Lock] = {}
_executor: Executor | None = None


def executor() -> Executor:
    global _executor
    if _executor is None:
        _executor = get_executor()
    return _executor


def set_executor(ex: Executor | None) -> None:
    global _executor
    _executor = ex


def _policy_input(req: ActionRequest, target: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    s = get_settings()
    return {
        "action": req.action,
        "target": target,
        "params": req.params,
        "allowed_namespaces": s.remediation_namespaces,
        "known_services": s.remediation_services,
        "approvals": [a.model_dump() for a in req.approvals],
        "dry_run": dry_run,
    }


async def _audit(action: str, req: ActionRequest | RollbackRequest, payload: dict[str, Any]) -> None:
    async with session_scope() as db:
        await append_audit(
            db,
            actor="warden",
            action=action,
            subject=f"{req.incident}/{req.proposal}",
            payload={"target": req.target, **payload},
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    ex = executor()
    log.info("warden.started", executor=ex.name, simulated=ex.simulated)
    yield


app = FastAPI(title="AEGIS Warden", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    ex = executor()
    return {"status": "ok", "executor": ex.name, "simulated": ex.simulated}


@app.post("/v1/preflight", dependencies=[Depends(_auth)])
async def preflight(req: ActionRequest) -> dict[str, Any]:
    """Validate without changing anything. Returns every check, pass or fail, and the state digest."""
    s = get_settings()
    ex = executor()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> bool:
        checks.append({"name": name, "ok": ok, "detail": detail})
        return ok

    try:
        spec, params = validate(req.action, req.target, req.params)
        check("allowlisted", True, f"{spec.title} ({spec.tier.value})")
    except ActionRejected as e:
        check("allowlisted", False, str(e))
        await _audit("warden.preflight", req, {"ok": False, "checks": checks})
        return {"ok": False, "checks": checks, "executor": ex.name, "simulated": ex.simulated}
    target = {"namespace": req.target["namespace"], "kind": "deployment", "name": req.target["name"]}
    decision = await decide(_policy_input(req, target, dry_run=True), s.warden_opa_url)
    check("policy", decision.allow, "; ".join(decision.reasons) or f"in scope; tier {decision.tier}")
    check(
        "executor_support",
        ex.supports(req.action),
        f"{ex.name}{' (local simulation)' if ex.simulated else ''} "
        + ("can run this action" if ex.supports(req.action) else "cannot run this action"),
    )
    state: dict[str, Any] = {}
    digest = None
    try:
        state = await ex.describe(target)
        check("target_exists", bool(state.get("exists")), f"{target['namespace']}/{target['name']}")
        digest = state_digest(state)
    except ExecutorError as e:
        check("target_exists", False, str(e))
    if spec.name == "scale_replicas" and state.get("exists"):
        cur = state.get("replicas") or 0
        check(
            "resource_limits", params["replicas"] <= 10, f"{cur} → {params['replicas']} replicas (limit 10)"
        )
    dry: dict[str, Any] | None = None
    if all(c["ok"] for c in checks):
        try:
            dry = await asyncio.wait_for(ex.dry_run(req.action, target, params), s.warden_action_timeout_s)
            check("dry_run", True, str(dry.get("would", "accepted")))
        except (ExecutorError, TimeoutError) as e:
            check("dry_run", False, str(e) or "timed out")
    ok = all(c["ok"] for c in checks)
    out = {
        "ok": ok,
        "checks": checks,
        "state": state,
        "state_digest": digest,
        "dry_run": dry,
        "policy": decision.as_dict(),
        "executor": ex.name,
        "simulated": ex.simulated,
        "side_effects": spec.side_effects,
        "reversible": spec.reversible,
    }
    await _audit("warden.preflight", req, {"ok": ok, "checks": checks, "state_digest": digest})
    return out


@app.post("/v1/execute", dependencies=[Depends(_auth)])
async def execute(req: ActionRequest) -> dict[str, Any]:
    s = get_settings()
    ex = executor()
    try:
        _, params = validate(req.action, req.target, req.params)
    except ActionRejected as e:
        await _audit("warden.execute_refused", req, {"reason": str(e)})
        raise HTTPException(status_code=422, detail=str(e)) from e
    target = {"namespace": req.target["namespace"], "kind": "deployment", "name": req.target["name"]}
    decision = await decide(_policy_input(req, target, dry_run=False), s.warden_opa_url)
    if not decision.allow:
        await _audit("warden.execute_refused", req, {"policy": decision.as_dict()})
        raise HTTPException(status_code=403, detail="; ".join(decision.reasons) or "denied by policy")
    if not ex.supports(req.action):
        raise HTTPException(status_code=409, detail=f"{ex.name} executor cannot run {req.action}")
    if req.precondition_hash is None:
        raise HTTPException(status_code=409, detail="no pre-flight state digest; run pre-flight first")
    key = f"{target['namespace']}/{target['name']}"
    lock = _locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        raise HTTPException(status_code=409, detail=f"another action is running on {key}")
    async with lock:
        now = state_digest(await ex.describe(target))
        if not hmac.compare_digest(now, req.precondition_hash):
            await _audit("warden.execute_refused", req, {"reason": "state changed since pre-flight"})
            raise HTTPException(
                status_code=409, detail="target state changed since pre-flight; re-run pre-flight"
            )
        await _audit(
            "warden.execute_started", req, {"action": req.action, "params": params, "executor": ex.name}
        )
        try:
            result = await asyncio.wait_for(ex.execute(req.action, target, params), s.warden_action_timeout_s)
        except TimeoutError as e:
            await _audit("warden.execute_failed", req, {"error": "timeout"})
            raise HTTPException(
                status_code=504, detail=f"action timed out after {s.warden_action_timeout_s}s"
            ) from e
        except ExecutorError as e:
            await _audit("warden.execute_failed", req, {"error": str(e)})
            raise HTTPException(status_code=502, detail=str(e)) from e
    result |= {"executor": ex.name, "simulated": ex.simulated}
    await _audit(
        "warden.execute_succeeded", req, {"result": {k: v for k, v in result.items() if k != "diagnostics"}}
    )
    return result


@app.post("/v1/rollback", dependencies=[Depends(_auth)])
async def rollback(req: RollbackRequest) -> dict[str, Any]:
    s = get_settings()
    ex = executor()
    target = {
        "namespace": req.target.get("namespace", ""),
        "kind": "deployment",
        "name": req.target.get("name", ""),
    }
    if target["namespace"] not in s.remediation_namespaces or target["name"] not in s.remediation_services:
        raise HTTPException(status_code=403, detail="target out of scope")
    try:
        out = await asyncio.wait_for(ex.rollback(req.record, target), s.warden_action_timeout_s)
    except (ExecutorError, TimeoutError) as e:
        await _audit("warden.rollback_failed", req, {"error": str(e) or "timeout"})
        raise HTTPException(status_code=502, detail=str(e) or "rollback timed out") from e
    await _audit("warden.rollback", req, {"result": out})
    return out
