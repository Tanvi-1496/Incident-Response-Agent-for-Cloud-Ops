"""Executors: the only code that changes the demo system or a cluster. They run inside Warden only.

* ``ComposeExecutor`` — **local simulation**: Meridian's admin API stands in for the orchestrator. A "rolling
  restart" is Meridian's soft restart (releases leaked connections and memory, which is what a pod restart does
  for those faults). Scaling and rollbacks are not possible in Compose and are reported as unsupported.
* ``KubernetesExecutor`` — real: patches Deployments through a namespace-scoped ServiceAccount.
* ``DryRunExecutor`` — records what would happen and changes nothing (tests, CI, and AEGIS_WARDEN_EXECUTOR=dryrun).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from aegis.core.config import Settings, get_settings
from aegis.core.hashing import sha256_of


class ExecutorError(RuntimeError):
    pass


class Executor(Protocol):
    name: str
    simulated: bool

    def supports(self, action: str) -> bool: ...
    async def describe(self, target: dict[str, Any]) -> dict[str, Any]: ...
    async def dry_run(
        self, action: str, target: dict[str, Any], params: dict[str, Any]
    ) -> dict[str, Any]: ...
    async def execute(
        self, action: str, target: dict[str, Any], params: dict[str, Any]
    ) -> dict[str, Any]: ...
    async def rollback(self, record: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]: ...


def state_digest(state: dict[str, Any]) -> str:
    """Digest of the fields that must not change between pre-flight and execution."""
    keep = {k: state.get(k) for k in ("exists", "version", "replicas", "revision", "image")}
    return sha256_of(keep)


class DryRunExecutor:
    name = "dryrun"
    simulated = True

    def __init__(self, known: dict[str, dict[str, Any]] | None = None) -> None:
        self.known = known or {}
        self.log: list[dict[str, Any]] = []

    def supports(self, action: str) -> bool:
        return True

    async def describe(self, target: dict[str, Any]) -> dict[str, Any]:
        st = self.known.get(target["name"], {"replicas": 1, "version": "unknown"})
        return {"exists": True, **st}

    async def dry_run(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        return {"would": f"{action} {target['namespace']}/{target['name']}", "params": params}

    async def execute(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        self.log.append({"action": action, "target": target, "params": params})
        before = await self.describe(target)
        if action == "scale_replicas":
            self.known.setdefault(target["name"], {})["replicas"] = params["replicas"]
        return {"changed": action != "collect_diagnostics", "simulated": True, "rollback": {"before": before}}

    async def rollback(self, record: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
        before = record.get("before", {})
        if "replicas" in before:
            self.known.setdefault(target["name"], {})["replicas"] = before["replicas"]
        return {"rolled_back": True, "simulated": True}


class ComposeExecutor:
    name = "compose"
    simulated = True
    _SUPPORTED = {"collect_diagnostics", "rollout_restart"}

    def __init__(self, settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.s = settings or get_settings()
        self._client = client

    def supports(self, action: str) -> bool:
        return action in self._SUPPORTED

    def _url(self, target: dict[str, Any], path: str) -> str:
        return f"http://{target['name']}:{self.s.warden_meridian_port}{path}"

    async def _req(self, method: str, url: str, **kw: Any) -> httpx.Response:
        try:
            if self._client is not None:
                return await self._client.request(method, url, **kw)
            async with httpx.AsyncClient(timeout=10.0) as c:
                return await c.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise ExecutorError(f"{type(e).__name__} calling {url.split('/')[2]}") from e

    async def describe(self, target: dict[str, Any]) -> dict[str, Any]:
        try:
            h = await self._req("GET", self._url(target, "/healthz"))
        except ExecutorError:
            return {"exists": False}
        if h.status_code != 200:
            return {"exists": False}
        r = await self._req("GET", self._url(target, "/readyz"))
        body = h.json()
        return {"exists": True, "version": body.get("version"), "replicas": 1, "ready": r.status_code == 200}

    async def dry_run(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        if not self.supports(action):
            raise ExecutorError(f"{action} is not possible in Compose simulation mode")
        return {
            "would": f"POST /admin/restart on {target['name']}"
            if action == "rollout_restart"
            else "read health"
        }

    async def execute(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        if action == "collect_diagnostics":
            return {"changed": False, "simulated": True, "diagnostics": await self.describe(target)}
        if action == "rollout_restart":
            token = self.s.warden_meridian_token.get_secret_value()
            if not token:
                raise ExecutorError("AEGIS_WARDEN_MERIDIAN_TOKEN is not set")
            r = await self._req(
                "POST", self._url(target, "/admin/restart"), headers={"Authorization": f"Bearer {token}"}
            )
            if r.status_code != 200:
                raise ExecutorError(f"restart refused ({r.status_code})")
            return {
                "changed": True,
                "simulated": True,
                "restarted_at": datetime.now(UTC).isoformat(),
                "rollback": {},
            }
        raise ExecutorError(f"{action} is not possible in Compose simulation mode")

    async def rollback(self, record: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
        # A restart has nothing to undo; the service is simply running again.
        return {"rolled_back": False, "reason": "a restart cannot be undone and leaves nothing to revert"}


class KubernetesExecutor:
    """Deployments only, in allowed namespaces only (enforced by policy before this is reached)."""

    name = "kubernetes"
    simulated = False
    _SUPPORTED = {"collect_diagnostics", "rollout_restart", "scale_replicas", "rollback_deployment"}

    def __init__(self, apps_api: Any | None = None) -> None:
        if apps_api is None:
            from kubernetes import client, config

            try:
                config.load_incluster_config()  # type: ignore[no-untyped-call]
            except config.ConfigException:
                config.load_kube_config()  # type: ignore[no-untyped-call]
            apps_api = client.AppsV1Api()
        self.api = apps_api

    def supports(self, action: str) -> bool:
        return action in self._SUPPORTED

    async def _call(self, fn: Any, *a: Any, **kw: Any) -> Any:
        return await asyncio.to_thread(fn, *a, **kw)

    async def describe(self, target: dict[str, Any]) -> dict[str, Any]:
        try:
            d = await self._call(self.api.read_namespaced_deployment, target["name"], target["namespace"])
        except Exception as e:
            if getattr(e, "status", None) == 404:
                return {"exists": False}
            raise ExecutorError(f"cannot read deployment: {type(e).__name__}") from e
        ann = d.metadata.annotations or {}
        return {
            "exists": True,
            "replicas": d.spec.replicas,
            "ready": (d.status.ready_replicas or 0) >= (d.spec.replicas or 0),
            "revision": ann.get("deployment.kubernetes.io/revision"),
            "image": d.spec.template.spec.containers[0].image,
            "version": (d.spec.template.metadata.labels or {}).get("app.kubernetes.io/version"),
        }

    def _patch(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "rollout_restart":
            now = datetime.now(UTC).isoformat()
            return {
                "spec": {
                    "template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now}}}
                }
            }
        if action == "scale_replicas":
            return {"spec": {"replicas": params["replicas"]}}
        raise ExecutorError(f"no patch for {action}")

    async def _template_for_revision(self, target: dict[str, Any], revision: int | None) -> tuple[Any, str]:
        rs_list = await self._call(self.api.list_namespaced_replica_set, target["namespace"])
        owned = [
            rs
            for rs in rs_list.items
            if any(
                o.kind == "Deployment" and o.name == target["name"]
                for o in (rs.metadata.owner_references or [])
            )
        ]
        revs = sorted(
            (
                (int((rs.metadata.annotations or {}).get("deployment.kubernetes.io/revision", 0)), rs)
                for rs in owned
            ),
            key=lambda x: x[0],
        )
        if len(revs) < 2 and revision is None:
            raise ExecutorError("no previous revision to roll back to")
        chosen = next((rs for r, rs in revs if r == revision), None) if revision else revs[-2][1]
        if chosen is None:
            raise ExecutorError(f"revision {revision} not found")
        tpl = chosen.spec.template
        if tpl.metadata and tpl.metadata.labels:
            tpl.metadata.labels.pop("pod-template-hash", None)
        return tpl, str((chosen.metadata.annotations or {}).get("deployment.kubernetes.io/revision"))

    async def dry_run(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        if action == "collect_diagnostics":
            return {"would": "read deployment status"}
        if action == "rollback_deployment":
            _, rev = await self._template_for_revision(target, params.get("to_revision"))
            return {"would": f"roll back to revision {rev}"}
        await self._call(
            self.api.patch_namespaced_deployment,
            target["name"],
            target["namespace"],
            self._patch(action, params),
            dry_run="All",
        )
        return {"would": f"{action} accepted by the API server (server-side dry run)"}

    async def execute(self, action: str, target: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        before = await self.describe(target)
        if action == "collect_diagnostics":
            return {"changed": False, "simulated": False, "diagnostics": before}
        if action == "rollback_deployment":
            tpl, rev = await self._template_for_revision(target, params.get("to_revision"))
            await self._call(
                self.api.patch_namespaced_deployment,
                target["name"],
                target["namespace"],
                {"spec": {"template": tpl}},
            )
            return {"changed": True, "simulated": False, "to_revision": rev, "rollback": {"before": before}}
        await self._call(
            self.api.patch_namespaced_deployment,
            target["name"],
            target["namespace"],
            self._patch(action, params),
        )
        return {"changed": True, "simulated": False, "rollback": {"before": before}}

    async def rollback(self, record: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
        before = record.get("before", {})
        if before.get("replicas") is not None:
            await self._call(
                self.api.patch_namespaced_deployment,
                target["name"],
                target["namespace"],
                {"spec": {"replicas": before["replicas"]}},
            )
        if before.get("revision"):
            tpl, _ = await self._template_for_revision(target, int(before["revision"]))
            await self._call(
                self.api.patch_namespaced_deployment,
                target["name"],
                target["namespace"],
                {"spec": {"template": tpl}},
            )
        return {"rolled_back": True, "simulated": False, "to": before}


def get_executor(settings: Settings | None = None) -> Executor:
    s = settings or get_settings()
    if s.warden_executor == "compose":
        return ComposeExecutor(s)
    if s.warden_executor == "kubernetes":
        return KubernetesExecutor()
    return DryRunExecutor()
