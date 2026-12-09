#!/usr/bin/env bash
# Brings AEGIS up on a local kind cluster: Meridian in namespace "meridian", AEGIS in namespace "aegis",
# Warden using the Kubernetes executor with a Role in "meridian" only.
# Needs: docker, kind, kubectl, helm, and the images built by `docker compose build` (aegis/backend:dev,
# aegis/web:dev, aegis/meridian:dev). Secrets are generated here and never written to disk.
set -euo pipefail
cd "$(dirname "$0")/../.."

CLUSTER=${AEGIS_KIND_CLUSTER:-aegis}
rand() { head -c 64 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "${1:-32}"; }

kind get clusters | grep -qx "$CLUSTER" || kind create cluster --name "$CLUSTER" --config deploy/kind/kind-config.yaml
kubectl config use-context "kind-$CLUSTER" >/dev/null

for img in aegis/backend:dev aegis/web:dev aegis/meridian:dev postgres:16-alpine redis:7-alpine \
           qdrant/qdrant:v1.14.1 openpolicyagent/opa:1.5.1-static nginx:1.27-alpine; do
  docker image inspect "$img" >/dev/null 2>&1 || docker pull -q "$img"
  kind load docker-image --name "$CLUSTER" "$img" >/dev/null
done

kubectl create namespace meridian --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n meridian get secret meridian >/dev/null 2>&1 || \
  kubectl -n meridian create secret generic meridian \
    --from-literal=db-password="$(rand 24)" --from-literal=admin-token="$(rand 32)" >/dev/null
kubectl apply -f deploy/kind/meridian.yaml >/dev/null

kubectl create namespace aegis --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n aegis create configmap aegis-policies --from-file=policies/aegis \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

helm upgrade --install aegis deploy/helm/aegis --namespace aegis >/dev/null
if [ -n "${AEGIS_BOOTSTRAP_ADMIN_PASSWORD:-}" ]; then
  kubectl -n aegis patch secret aegis-secrets --type merge \
    -p "{\"stringData\":{\"bootstrap-admin-password\":\"${AEGIS_BOOTSTRAP_ADMIN_PASSWORD}\"}}" >/dev/null
  helm upgrade aegis deploy/helm/aegis --namespace aegis --reuse-values >/dev/null  # reruns migrate+bootstrap
fi

kubectl -n meridian rollout status deploy --timeout=300s
kubectl -n aegis rollout status deploy --timeout=600s
echo "AEGIS is up. UI: kubectl -n aegis port-forward svc/aegis-web 8080:8080"
