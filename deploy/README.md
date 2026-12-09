# Deploying AEGIS

| Target | Where | Status |
|---|---|---|
| Docker Compose (laptop, Windows/macOS/Linux) | `docker-compose.yml`, `scripts/aegis.ps1`, `scripts/aegis.sh` | Demonstrated: every live demo and E2E run uses it |
| Kubernetes (Helm) | `deploy/helm/aegis` | Lint, render and structural validation pass (also in CI). **Not yet run on a cluster** (see below) |
| kind (local Kubernetes) | `deploy/kind/up.sh`, `deploy/kind/smoke.sh` | Written; not yet run successfully (see below) |

## Helm chart

```bash
kubectl create namespace aegis
kubectl -n aegis create configmap aegis-policies --from-file=policies/aegis   # the OPA remediation policy
helm upgrade --install aegis deploy/helm/aegis -n aegis
kubectl -n aegis port-forward svc/aegis-web 8080:8080
```

What it creates:

* **api, worker, sentinel** Deployments and **web** (nginx with the same security headers as Compose; its API
  address is set per release). A **migrate** Job applies Alembic migrations and, only when the Secret holds
  `bootstrap-admin-password`, creates the demo users.
* **warden**, the only component with write access to workloads: a ServiceAccount bound to a namespaced **Role**
  (never a ClusterRole) in each namespace listed in `warden.namespaces`, limited to `get/list/patch` on
  Deployments and read-only ReplicaSets (needed for rollback). OPA refuses other namespaces as well. A
  NetworkPolicy admits only the API and the worker to Warden, which also requires its bearer token. Every other
  pod runs with `automountServiceAccountToken: false`.
* **Secrets** come only from a Kubernetes Secret: give your own with `secrets.existingSecret` (keys `database-url`,
  `jwt-secret`, `webhook-secret`, `warden-token`, optional `gemini-api-key`, `anthropic-api-key`, `openai-api-key`,
  `bootstrap-admin-password`), or let the chart generate random ones on first install (reused on upgrade, kept on
  uninstall). The backend refuses to start in `prod` with development secrets.
* `bundled.enabled: true` (the default, for kind and demos) adds single-replica, **non-persistent** Postgres, Redis,
  Qdrant and OPA. For real use set it to false and point `external.*` and the `database-url` key at managed
  services.

Validation without a cluster (also run by the `helm` CI job):

```bash
helm lint deploy/helm/aegis
helm template aegis deploy/helm/aegis -n aegis > /tmp/aegis.yaml
cd backend && uv run python ../deploy/helm/validate_manifests.py /tmp/aegis.yaml ../deploy/kind/meridian.yaml
```

`validate_manifests.py` round-trips every document through the typed Kubernetes models and reports unknown,
misplaced or missing required fields (checked against deliberately broken manifests).

## kind

`deploy/kind/up.sh` creates a single-node cluster, loads the locally built images, deploys Meridian into the
`meridian` namespace (`deploy/kind/meridian.yaml`) and installs the chart with the Kubernetes executor.
`deploy/kind/smoke.sh` then checks readiness, the API and web proxy, the Warden RBAC boundaries
(`kubectl auth can-i` as the Warden ServiceAccount: patch in `meridian` yes; `kube-system`, delete and secrets
no) and runs the Kubernetes executor inside the Warden pod: server-side dry run, a real rollout restart, scale to
2 and roll back to 1, and a refused patch in `kube-system`.

**Status:** not yet run successfully. In the development sandbox the kind control plane could not start any pod
(`runc create failed: can't get final child's PID from pipe`), a limitation of nested containers there, not of the
chart. The Kubernetes executor itself is unit-tested against a fake AppsV1 API (`backend/tests/unit/test_kubernetes_executor.py`: server-side dry run, restart, scale and rollback, previous-revision rollback). Run
`up.sh` then `smoke.sh` on a machine with Docker Desktop or native Docker to complete this check.
