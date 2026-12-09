#!/usr/bin/env bash
# Checks an AEGIS install on kind (after up.sh): the pods are ready, the API answers, the Warden
# ServiceAccount can patch Deployments in "meridian" and nothing else, and the Kubernetes executor
# performs a server-side dry run, a real rollout restart and a scale with rollback on Meridian.
set -uo pipefail
NS=aegis; SA=system:serviceaccount:aegis:aegis-warden
pass=0; fail=0
check() { if eval "$2" >/dev/null 2>&1; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; fail=$((fail+1)); fi; }

check "all AEGIS deployments available" "kubectl -n $NS wait deploy --all --for=condition=Available --timeout=300s"
check "migration job completed" "kubectl -n $NS wait job --all --for=condition=Complete --timeout=300s"
check "API /readyz answers 200" "kubectl -n $NS exec deploy/aegis-api -- python -c \"import urllib.request as u;assert u.urlopen('http://127.0.0.1:8000/readyz',timeout=5).status==200\""
check "web serves the SPA" "kubectl -n $NS exec deploy/aegis-web -- wget -qO- http://127.0.0.1:8080/ | grep -q 'id=.root'"
check "web proxies /api/ to the API (JSON from FastAPI)" "kubectl -n $NS exec deploy/aegis-web -- sh -c 'wget -S -qO- http://127.0.0.1:8080/api/v1/no-such-route 2>&1' | grep -qi 'content-type: application/json'"
check "Warden may patch deployments in meridian" "kubectl auth can-i patch deployments -n meridian --as=$SA | grep -qx yes"
check "Warden may NOT patch deployments in kube-system" "kubectl auth can-i patch deployments -n kube-system --as=$SA | grep -qx no"
check "Warden may NOT delete deployments in meridian" "kubectl auth can-i delete deployments -n meridian --as=$SA | grep -qx no"
check "Warden may NOT read secrets in meridian" "kubectl auth can-i get secrets -n meridian --as=$SA | grep -qx no"
# ValidatingAdmissionPolicy (server-side dry run: nothing is created).
check "admission refuses a privileged pod in meridian" "kubectl -n meridian run vap-priv --image=redis:7-alpine --dry-run=server --privileged --overrides='{\"spec\":{\"containers\":[{\"name\":\"vap-priv\",\"image\":\"redis:7-alpine\",\"securityContext\":{\"privileged\":true},\"resources\":{\"limits\":{\"memory\":\"64Mi\"}}}]}}' 2>&1 | grep -q 'privileged containers are not allowed'"
check "admission refuses a pod without a memory limit" "kubectl -n meridian run vap-nolimit --image=redis:7-alpine --dry-run=server 2>&1 | grep -q 'memory limit'"
check "admission accepts a compliant pod" "kubectl -n meridian run vap-ok --image=redis:7-alpine --dry-run=server --overrides='{\"spec\":{\"containers\":[{\"name\":\"vap-ok\",\"image\":\"redis:7-alpine\",\"resources\":{\"limits\":{\"memory\":\"64Mi\"}}}]}}'"
check "API pod has no ServiceAccount token" "! kubectl -n $NS exec deploy/aegis-api -- test -e /var/run/secrets/kubernetes.io/serviceaccount/token"

# The executor itself, inside the Warden pod, against the real API server.
out=$(kubectl -n $NS exec -i deploy/aegis-warden -- python - <<'PY' 2>&1
import asyncio, json
from aegis.remediation.executors import KubernetesExecutor, ExecutorError

async def main():
    ex = KubernetesExecutor()
    t = {"name": "catalog", "namespace": "meridian"}
    r = {}
    r["describe"] = await ex.describe(t)
    r["dry_run"] = await ex.dry_run("rollout_restart", t, {})
    r["restart"] = await ex.execute("rollout_restart", t, {})
    scaled = await ex.execute("scale_replicas", t, {"replicas": 2})
    r["scaled_to"] = (await ex.describe(t))["replicas"]
    r["rollback"] = await ex.rollback(scaled["rollback"], t)
    r["after_rollback"] = (await ex.describe(t))["replicas"]
    try:
        await ex.execute("rollout_restart", {"name": "coredns", "namespace": "kube-system"}, {})
        r["forbidden"] = "NOT REFUSED"
    except Exception as e:
        r["forbidden"] = getattr(e, "status", type(e).__name__)
    print("RESULT " + json.dumps(r, default=str))

asyncio.run(main())
PY
)
echo "$out" | grep '^RESULT' | cut -c8- > /tmp/aegis-kind-executor.json || true
res=$(cat /tmp/aegis-kind-executor.json 2>/dev/null)
check "executor reads meridian/catalog" "echo '$res' | grep -q '\"exists\": true'"
check "server-side dry run accepted" "echo '$res' | grep -q 'server-side dry run'"
check "rollout restart applied (not simulated)" "echo '$res' | grep -q '\"simulated\": false'"
check "scale to 2 then rollback to 1" "echo '$res' | grep -q '\"scaled_to\": 2' && echo '$res' | grep -q '\"after_rollback\": 1'"
check "patching kube-system is refused by RBAC (403)" "echo '$res' | grep -q '\"forbidden\": 403'"
check "catalog rolls out again after the restart" "kubectl -n meridian rollout status deploy/catalog --timeout=180s"
[ -n "$res" ] && echo "executor: $res" || echo "$out" | tail -20
echo; echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
