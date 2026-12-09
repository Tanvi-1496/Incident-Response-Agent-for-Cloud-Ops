#!/usr/bin/env python3
"""Offline structural check of rendered manifests (no cluster needed).

Usage (from backend/, which has the kubernetes client):
    helm template aegis ../deploy/helm/aegis > /tmp/aegis.yaml
    uv run python ../deploy/helm/validate_manifests.py /tmp/aegis.yaml ../deploy/kind/meridian.yaml

Round-trips each document through the typed Kubernetes models and
Reports any field the models drop (unknown or misplaced) and any required field that is missing."""
import json, sys
import yaml
from kubernetes.client import ApiClient

MODELS = {"Deployment": "V1Deployment", "Service": "V1Service", "Secret": "V1Secret", "ConfigMap": "V1ConfigMap",
          "Job": "V1Job", "ServiceAccount": "V1ServiceAccount", "Role": "V1Role", "RoleBinding": "V1RoleBinding",
          "NetworkPolicy": "V1NetworkPolicy", "Ingress": "V1Ingress", "Namespace": "V1Namespace",
          "ValidatingAdmissionPolicy": "V1ValidatingAdmissionPolicy",
          "ValidatingAdmissionPolicyBinding": "V1ValidatingAdmissionPolicyBinding"}

def diff(a, b, path=""):
    out = []
    if isinstance(a, dict):
        for k, v in a.items():
            if not isinstance(b, dict) or k not in b:
                out.append(f"{path}.{k}")
            else:
                out += diff(v, b[k], f"{path}.{k}")
    elif isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b or [])):
            out += diff(x, y, f"{path}[{i}]")
    return out

def hardening(d):
    """The rules of templates/admission.yaml, applied offline to every pod template (the chart must pass its own policy)."""
    if d["kind"] not in ("Deployment", "Job", "StatefulSet", "DaemonSet"):
        return []
    spec = d["spec"]["template"]["spec"]
    probs = [f"host {k}" for k in ("hostNetwork", "hostPID", "hostIPC") if spec.get(k)]
    for c in spec["containers"] + spec.get("initContainers", []):
        sc = c.get("securityContext") or {}
        if sc.get("privileged"):
            probs.append(f"{c['name']}: privileged")
        if sc.get("allowPrivilegeEscalation"):
            probs.append(f"{c['name']}: allowPrivilegeEscalation")
    for c in spec["containers"]:
        if "memory" not in ((c.get("resources") or {}).get("limits") or {}):
            probs.append(f"{c['name']}: no memory limit")
    return probs


c = ApiClient(); bad = 0; n = 0
for f in sys.argv[1:]:
    for d in yaml.safe_load_all(open(f)):
        if not d: continue
        n += 1
        m = MODELS.get(d["kind"])
        if not m: print("SKIP", d["kind"]); continue
        try:
            obj = c.deserialize(json.dumps(d), m, "application/json")
        except ValueError as e:
            bad += 1; print("INVALID", d["kind"], d["metadata"].get("name"), e); continue
        back = c.sanitize_for_serialization(obj)
        lost = [p for p in diff(d, back) if not p.endswith(".data") or d["kind"] not in ("Secret", "ConfigMap")]
        if lost:
            bad += 1; print("UNKNOWN FIELDS", d["kind"], d["metadata"].get("name"), lost)
        if probs := hardening(d):
            bad += 1; print("ADMISSION POLICY", d["kind"], d["metadata"].get("name"), probs)
print(f"{n} documents, {bad} with problems")
sys.exit(1 if bad else 0)
