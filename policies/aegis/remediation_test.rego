package aegis.remediation_test

import rego.v1

import data.aegis.remediation

base := {
	"target": {"namespace": "meridian", "name": "inventory"},
	"allowed_namespaces": ["meridian"],
	"known_services": ["inventory", "orders"],
	"approvals": [],
}

test_low_runs_without_approval if {
	remediation.decision.allow with input as object.union(base, {"action": "collect_diagnostics"})
}

test_medium_needs_an_approver if {
	not remediation.decision.allow with input as object.union(base, {"action": "rollout_restart"})
	remediation.decision.allow with input as object.union(base, {"action": "rollout_restart", "approvals": [{"role": "approver"}]})
	not remediation.decision.allow with input as object.union(base, {"action": "rollout_restart", "approvals": [{"role": "responder"}]})
}

test_high_needs_admin_authorisation_with_reason if {
	not remediation.decision.allow with input as object.union(base, {"action": "rollback_deployment", "approvals": [{"role": "approver"}]})
	not remediation.decision.allow with input as object.union(base, {"action": "rollback_deployment", "approvals": [{"role": "admin", "authorise_high": true, "reason": "short"}]})
	remediation.decision.allow with input as object.union(base, {"action": "rollback_deployment", "approvals": [{"role": "admin", "authorise_high": true, "reason": "bad release 1.9.0 confirmed"}]})
}

test_unknown_action_is_critical_and_denied if {
	d := remediation.decision with input as object.union(base, {"action": "kubectl_exec", "approvals": [{"role": "admin", "authorise_high": true, "reason": "please run this now"}]})
	d.tier == "CRITICAL"
	not d.allow
}

test_out_of_scope_targets_are_denied_even_in_dry_run if {
	not remediation.decision.allow with input as object.union(base, {"action": "rollout_restart", "dry_run": true, "target": {"namespace": "kube-system", "name": "inventory"}})
	not remediation.decision.allow with input as object.union(base, {"action": "rollout_restart", "dry_run": true, "target": {"namespace": "meridian", "name": "postgres"}})
}

test_dry_run_of_a_medium_action_is_allowed if {
	remediation.decision.allow with input as object.union(base, {"action": "rollout_restart", "dry_run": true})
}
