# Remediation policy for AEGIS Warden. Mirrors backend/src/aegis/remediation/policy.py; a test checks they agree.
package aegis.remediation

import rego.v1

catalogue := {
	"collect_diagnostics": "LOW",
	"rollout_restart": "MEDIUM",
	"scale_replicas": "MEDIUM",
	"rollback_deployment": "HIGH",
}

tier := catalogue[input.action] if input.action in object.keys(catalogue)

else := "CRITICAL"

required_role := {"LOW": null, "MEDIUM": "approver", "HIGH": "admin", "CRITICAL": null}[tier]

scope_reasons contains msg if {
	not input.action in object.keys(catalogue)
	msg := sprintf("%q is not an allowlisted action", [input.action])
}

scope_reasons contains msg if {
	not input.target.namespace in input.allowed_namespaces
	msg := sprintf("namespace %q is not allowed", [input.target.namespace])
}

scope_reasons contains msg if {
	not input.target.name in input.known_services
	msg := sprintf("%q is not a known service", [input.target.name])
}

approved if {
	tier == "MEDIUM"
	some a in input.approvals
	a.role in {"approver", "admin"}
}

approved if {
	tier == "HIGH"
	some a in input.approvals
	a.role == "admin"
	a.authorise_high == true
	count(a.reason) >= 10
}

default allow := false

allow if {
	tier != "CRITICAL"
	count(scope_reasons) == 0
	tier == "LOW"
}

allow if {
	tier != "CRITICAL"
	count(scope_reasons) == 0
	input.dry_run == true
}

allow if {
	tier != "CRITICAL"
	count(scope_reasons) == 0
	approved
}

reasons := scope_reasons if count(scope_reasons) > 0

else := {"critical actions never run"} if tier == "CRITICAL"

else := set() if allow

else := {"needs approval from an approver or admin"} if tier == "MEDIUM"

else := {"needs an admin's explicit authorisation with a reason (≥ 10 characters)"}

decision := {
	"allow": allow,
	"tier": tier,
	"requires_approval": tier in {"MEDIUM", "HIGH"},
	"required_role": required_role,
	"reasons": reasons,
}
