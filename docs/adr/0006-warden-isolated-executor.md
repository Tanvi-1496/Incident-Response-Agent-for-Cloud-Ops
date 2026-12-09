# ADR-0006: Isolated executor (Warden) with policy-as-code (OPA)

**Status:** Accepted

**Context.** Letting an LLM run infrastructure commands is unacceptable. Remediation must still be possible, fast and auditable.

**Decision.** All writes to Kubernetes go through **Warden**, a separate service with its own namespace-scoped ServiceAccount and an allowlisted action catalogue (each action is a typed schema plus a handler). Every action is evaluated by **Open Policy Agent** (Rego policies under `policies/`, unit-tested with `opa test`), checked with a server-side dry-run, bound to a precondition hash to prevent stale approvals, and recorded in a hash-chained audit log. Agents never hold Kubernetes credentials.

**Alternatives considered.** Policy rules inside Python (simpler, but mixes policy with application code and is harder to review independently); Kyverno/Gatekeeper alone (they guard admission, not the decision of *whether* to remediate).

**Consequences.** One more small service (OPA). Clear security boundary that can be explained and tested.
