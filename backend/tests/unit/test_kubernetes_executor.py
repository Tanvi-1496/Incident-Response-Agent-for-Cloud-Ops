"""KubernetesExecutor against a fake AppsV1 API: what it reads, what it patches, and how it undoes it."""

from __future__ import annotations

from types import SimpleNamespace as Ns
from typing import Any

import pytest

from aegis.remediation.executors import ExecutorError, KubernetesExecutor

T = {"name": "catalog", "namespace": "meridian"}


def _rs(rev: int, image: str) -> Any:
    tpl = Ns(metadata=Ns(labels={"app": "catalog", "pod-template-hash": f"h{rev}"}), spec=Ns(image=image))
    return Ns(
        metadata=Ns(
            annotations={"deployment.kubernetes.io/revision": str(rev)},
            owner_references=[Ns(kind="Deployment", name="catalog")],
        ),
        spec=Ns(template=tpl),
    )


class FakeApps:
    def __init__(self, revisions: int = 2) -> None:
        self.replicas = 1
        self.patches: list[tuple[dict[str, Any], str | None]] = []
        self.rs = [_rs(i, f"catalog:1.{i}") for i in range(1, revisions + 1)]

    def read_namespaced_deployment(self, name: str, ns: str) -> Any:
        if name != "catalog":
            raise type("ApiException", (Exception,), {"status": 404})()
        return Ns(
            metadata=Ns(annotations={"deployment.kubernetes.io/revision": str(len(self.rs))}),
            spec=Ns(
                replicas=self.replicas,
                template=Ns(
                    spec=Ns(containers=[Ns(image=f"catalog:1.{len(self.rs)}")]),
                    metadata=Ns(labels={"app.kubernetes.io/version": "1.8.2"}),
                ),
            ),
            status=Ns(ready_replicas=self.replicas),
        )

    def patch_namespaced_deployment(
        self, name: str, ns: str, body: dict[str, Any], dry_run: str | None = None
    ) -> None:
        self.patches.append((body, dry_run))
        if dry_run is None and "replicas" in body.get("spec", {}):
            self.replicas = body["spec"]["replicas"]

    def list_namespaced_replica_set(self, ns: str) -> Any:
        return Ns(
            items=[
                *self.rs,
                Ns(
                    metadata=Ns(annotations={}, owner_references=[Ns(kind="Deployment", name="other")]),
                    spec=None,
                ),
            ]
        )


async def test_describe_and_missing_deployment() -> None:
    ex = KubernetesExecutor(FakeApps())
    d = await ex.describe(T)
    assert d == {
        "exists": True,
        "replicas": 1,
        "ready": True,
        "revision": "2",
        "image": "catalog:1.2",
        "version": "1.8.2",
    }
    assert await ex.describe({"name": "nope", "namespace": "meridian"}) == {"exists": False}


async def test_restart_is_dry_run_on_the_server_first_then_patched() -> None:
    api = FakeApps()
    ex = KubernetesExecutor(api)
    out = await ex.dry_run("rollout_restart", T, {})
    assert "server-side dry run" in out["would"] and api.patches[-1][1] == "All"
    res = await ex.execute("rollout_restart", T, {})
    body, dry = api.patches[-1]
    assert (
        dry is None
        and "kubectl.kubernetes.io/restartedAt" in body["spec"]["template"]["metadata"]["annotations"]
    )
    assert res["changed"] and res["simulated"] is False and res["rollback"]["before"]["replicas"] == 1


async def test_scale_then_rollback_restores_replicas() -> None:
    api = FakeApps()
    ex = KubernetesExecutor(api)
    res = await ex.execute("scale_replicas", T, {"replicas": 3})
    assert api.replicas == 3
    back = await ex.rollback(res["rollback"], T)
    assert back["rolled_back"] and api.replicas == 1


async def test_rollback_deployment_uses_the_previous_owned_revision() -> None:
    api = FakeApps(revisions=3)
    ex = KubernetesExecutor(api)
    assert (await ex.dry_run("rollback_deployment", T, {}))["would"] == "roll back to revision 2"
    res = await ex.execute("rollback_deployment", T, {})
    tpl = api.patches[-1][0]["spec"]["template"]
    assert res["to_revision"] == "2" and tpl.spec.image == "catalog:1.2"
    assert "pod-template-hash" not in tpl.metadata.labels  # the hash label must not be copied back


async def test_rollback_without_history_is_refused() -> None:
    ex = KubernetesExecutor(FakeApps(revisions=1))
    with pytest.raises(ExecutorError, match="no previous revision"):
        await ex.execute("rollback_deployment", T, {})
    assert not ex.supports("delete_namespace") and ex.supports("rollout_restart")
