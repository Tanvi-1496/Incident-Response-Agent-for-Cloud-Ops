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
  NetworkPolicy admits only the API and the worker to Warden, which also requires its bearer token, and limits
  Warden's **egress** to DNS, Postgres (audit log), OPA and the Kubernetes API server (`warden.apiServerCidr`,
  default `0.0.0.0/0` on ports 443/6443: narrow it to your control plane). Every other pod runs with
  `automountServiceAccountToken: false`.
* **Admission control** (`admissionPolicies.enabled`, default true): a built-in **ValidatingAdmissionPolicy**
  (CEL, Kubernetes ≥ 1.30, no extra controller such as Kyverno or Gatekeeper) bound to the release namespace and
  every namespace in `warden.namespaces`. It refuses privileged containers, `allowPrivilegeEscalation: true`, host
  network/PID/IPC and containers without a memory limit, so a remediation cannot introduce such a pod either. Use
  `admissionPolicies.validationActions: [Warn, Audit]` to roll it out without blocking. Installing it needs
  permission to create cluster-scoped `admissionregistration.k8s.io` objects. Every pod the chart and
  `deploy/kind/meridian.yaml` create is checked against the same rules offline.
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

Upgrade and removal:

```bash
helm upgrade aegis deploy/helm/aegis -n aegis --reuse-values   # reruns the migrate Job; generated secrets are kept
helm uninstall aegis -n aegis                                   # the generated Secret is kept (resource-policy: keep)
```

## kind

`deploy/kind/up.sh` creates a single-node cluster, loads the locally built images, deploys Meridian into the
`meridian` namespace (`deploy/kind/meridian.yaml`) and installs the chart with the Kubernetes executor.
`deploy/kind/smoke.sh` then checks readiness, the API and web proxy, the Warden RBAC boundaries
(`kubectl auth can-i` as the Warden ServiceAccount: patch in `meridian` yes; `kube-system`, delete and secrets
no), the admission policy (server-side dry runs of a privileged pod, a pod without limits and a compliant pod)
and runs the Kubernetes executor inside the Warden pod: server-side dry run, a real rollout restart, scale to
2 and roll back to 1, and a refused patch in `kube-system`.

**Status:** not yet run successfully. In the development sandbox the kind control plane could not start any pod
(`runc create failed: can't get final child's PID from pipe`), a limitation of nested containers there, not of the
chart. The Kubernetes executor itself is unit-tested against a fake AppsV1 API (`backend/tests/unit/test_kubernetes_executor.py`: server-side dry run, restart, scale and rollback, previous-revision rollback). Retried on
2026-12-10 (kind v0.29.0, new sandbox kernel): the same error, 300+ times, for every control-plane pod sandbox; the
cluster was deleted. Offline checks that did run: `helm lint`, `helm template` and `validate_manifests.py` (26
documents, 0 problems). To complete this check on a machine with Docker Desktop (enable WSL 2) or native Docker:

```bash
docker compose --profile demo build api web gateway  # images aegis/backend:dev, aegis/web:dev, aegis/meridian:dev
deploy/kind/up.sh
deploy/kind/smoke.sh
kind delete cluster --name aegis                    # afterwards
```

On Windows, run these from WSL 2 (the scripts are Bash) with Docker Desktop's WSL integration enabled.
