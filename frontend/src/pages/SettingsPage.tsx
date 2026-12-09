import { useState, type FormEvent } from "react";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { StatusGlyph } from "@/components/ui/StatusGlyph";
import { Tabs, TabsList, Tab, TabPanel } from "@/components/ui/Primitives";
import {
  useAudit, useAuditVerify, useCreateUser, usePolicies, useSystemStatus, useUsers,
} from "@/lib/api/hooks";
import type { AuditVerify } from "@/lib/api/types";
import { fmtDateTime, humanise } from "@/lib/format";
import { hasRole, useAuth } from "@/stores/auth";
import { toast } from "@/stores/toast";

const TIER_TONE = { LOW: "healthy", MEDIUM: "warning", HIGH: "critical" } as const;
const input = "h-8 rounded-xs border border-line bg-surface-2 px-2 text-sm text-ink";

function SystemTab() {
  const q = useSystemStatus();
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <SkeletonLines lines={6} />;
  const s = q.data;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-xs">
        <dt className="label-micro">Version</dt><dd className="font-mono">{s.version}</dd>
        <dt className="label-micro">Data mode</dt><dd><Badge tone={s.mode === "live" ? "neutral" : "copper"} mono>{s.mode.toUpperCase()}</Badge></dd>
        <dt className="label-micro">LLM provider</dt>
        <dd className="font-mono">
          {s.llm_provider} → fallback {s.llm_fallback.join(" → ") || "none"}
          {s.llm_effective_provider !== s.llm_provider && (
            <span className="mt-1 block text-warning">
              {s.llm_provider} is not configured (no API key): {s.llm_effective_provider} is answering
            </span>
          )}
        </dd>
        <dt className="label-micro">Models</dt><dd className="font-mono">{Object.entries(s.llm_models).map(([k, v]) => `${k}: ${v}`).join(" · ")}</dd>
        <dt className="label-micro">Telemetry</dt><dd className="font-mono">{s.telemetry_backend}</dd>
        <dt className="label-micro">Kubernetes</dt><dd>{s.kube_enabled ? "enabled" : "not configured"}</dd>
      </dl>
      <ul className="flex flex-col divide-y divide-line text-xs" aria-label="Dependencies">
        {s.dependencies.map((d) => (
          <li key={d.name} className="flex items-center gap-2 py-1.5">
            <StatusGlyph status={d.status === "up" ? "healthy" : d.status === "disabled" ? "unknown" : "critical"} label={d.status} />
            <span className="w-28 shrink-0 font-mono text-ink">{d.name}</span>
            <span className="text-ink-2">{d.status}</span>
            <span className="ml-auto font-mono text-micro text-ink-3">{d.detail}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PoliciesTab() {
  const q = usePolicies();
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <SkeletonLines lines={8} />;
  const p = q.data;
  return (
    <div className="flex flex-col gap-4 text-xs">
      <p className="text-ink-2">
        Read-only: policy is code (the Python catalogue and Rego, and both must allow), changed through review rather than here.
        Executor <span className="font-mono text-ink">{p.executor}</span>{p.executor === "compose" && " (local simulation)"} ·
        OPA {p.opa_enforced ? "enforced" : "not configured (Python policy only)"} · approval valid {p.approval_ttl_minutes} min ·
        recovery judged after {p.recovery_window_s} s · plans drafted automatically: {p.auto_plan_remediation ? "yes (never executed)" : "no"}.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="label-micro text-left"><tr><th className="py-1 pr-3">Action</th><th className="pr-3">Tier</th><th className="pr-3">Approver</th><th className="pr-3">Parameters</th><th className="pr-3">Must recover</th><th>Side effects</th></tr></thead>
          <tbody>
            {p.actions.map((a) => (
              <tr key={a.name} className="border-t border-line align-top">
                <td className="py-1.5 pr-3"><div className="font-mono text-ink">{a.name}</div><div className="text-ink-3">{a.description}</div></td>
                <td className="pr-3"><Badge tone={TIER_TONE[a.tier as keyof typeof TIER_TONE] ?? "critical"} mono>{a.tier}</Badge></td>
                <td className="pr-3 font-mono">{a.required_role ?? "—"}</td>
                <td className="pr-3 font-mono">
                  {Object.entries(a.params_schema.properties ?? {}).map(([k, v]) => (
                    <div key={k}>{k}: {v.type ?? "value"}{v.minimum !== undefined ? ` ${v.minimum}–${v.maximum ?? "∞"}` : ""}</div>
                  ))}
                  {!Object.keys(a.params_schema.properties ?? {}).length && <span className="text-ink-3">none</span>}
                </td>
                <td className="pr-3 font-mono">{a.fixes.join(", ") || "—"}</td>
                <td className="text-ink-2">{a.side_effects}{a.reversible ? " Reversible." : " Not reversible."}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <section><h3 className="label-micro mb-1">Scope</h3><p>Namespaces: <span className="font-mono">{p.namespaces.join(", ")}</span></p><p>Services: <span className="font-mono">{p.services.join(", ")}</span></p></section>
        <section><h3 className="label-micro mb-1">HIGH-risk actions need</h3><ul className="list-disc pl-4">{p.high_risk_rules.map((r) => <li key={r}>{r}</li>)}</ul></section>
        <section><h3 className="label-micro mb-1">Guarantees</h3><ul className="list-disc pl-4">{p.guarantees.map((g) => <li key={g}>{g}</li>)}</ul></section>
      </div>
    </div>
  );
}

function AuditTab() {
  const [action, setAction] = useState("");
  const [subject, setSubject] = useState("");
  const q = useAudit({ action: action || undefined, subject: subject || undefined }, true);
  const verify = useAuditVerify();
  const [result, setResult] = useState<AuditVerify | null>(null);
  return (
    <div className="flex flex-col gap-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <input aria-label="Audit action" placeholder="action, e.g. action.approved" value={action} onChange={(e) => setAction(e.target.value.trim())} className={input} />
        <input aria-label="Audit subject" placeholder="subject, e.g. INC-0019" value={subject} onChange={(e) => setSubject(e.target.value.trim())} className={input} />
        <Button size="sm" loading={verify.isPending} onClick={() => verify.mutate(undefined, {
          onSuccess: setResult,
          onError: (e) => toast({ tone: "critical", title: "Verification failed", description: (e as Error).message }),
        })}>Verify hash chain</Button>
        {result && (
          <span className={result.ok ? "text-healthy" : "text-critical"} role="status">
            {result.ok ? `Chain intact: ${result.records} records` : `Chain broken at record ${result.first_break_id}: ${result.reason}`}
          </span>
        )}
      </div>
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <SkeletonLines lines={8} /> : !q.data.length ? <EmptyState title="No audit records match" description="Clear the filters." /> : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="label-micro text-left"><tr><th className="py-1 pr-3">#</th><th className="pr-3">Time</th><th className="pr-3">Actor</th><th className="pr-3">Action</th><th className="pr-3">Subject</th><th className="pr-3">Detail</th><th>Hash</th></tr></thead>
            <tbody>
              {q.data.map((r) => (
                <tr key={r.id} className="border-t border-line align-top">
                  <td className="py-1 pr-3 font-mono text-ink-3">{r.id}</td>
                  <td className="pr-3 font-mono whitespace-nowrap">{fmtDateTime(r.ts)}</td>
                  <td className="pr-3 font-mono">{r.actor}</td>
                  <td className="pr-3 font-mono text-ink">{r.action}</td>
                  <td className="pr-3 font-mono">{r.subject}</td>
                  <td className="max-w-md truncate pr-3 font-mono text-ink-3" title={JSON.stringify(r.payload)}>{JSON.stringify(r.payload)}</td>
                  <td className="font-mono text-ink-3" title={r.hash}>{r.hash.slice(0, 10)}…</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function UsersTab() {
  const q = useUsers(true);
  const create = useCreateUser();
  const [f, setF] = useState({ username: "", display_name: "", role: "viewer", password: "" });
  const valid = /^[a-z0-9._-]{3,64}$/.test(f.username) && f.display_name.trim().length > 0 && f.password.length >= 12;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(f, {
      onSuccess: (u) => {
        toast({ tone: "info", title: `User ${u.username} created`, description: `Role ${u.role}` });
        setF({ username: "", display_name: "", role: "viewer", password: "" });
      },
      onError: (err) => toast({ tone: "critical", title: "Could not create user", description: (err as Error).message }),
    });
  };
  return (
    <div className="grid gap-4 text-xs lg:grid-cols-[minmax(0,1fr)_320px]">
      {q.error ? <ErrorState error={q.error} /> : !q.data ? <SkeletonLines lines={5} /> : (
        <table className="w-full">
          <thead className="label-micro text-left"><tr><th className="py-1 pr-3">Username</th><th className="pr-3">Name</th><th className="pr-3">Role</th><th>Last sign-in</th></tr></thead>
          <tbody>
            {q.data.map((u) => (
              <tr key={u.id} className="border-t border-line">
                <td className="py-1.5 pr-3 font-mono text-ink">{u.username}</td><td className="pr-3">{u.display_name}</td>
                <td className="pr-3 font-mono">{u.role}</td><td className="font-mono text-ink-3">{fmtDateTime(u.last_login_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form onSubmit={submit} className="flex flex-col gap-2 rounded-xs border border-line p-3" aria-label="Create user">
        <h3 className="label-micro">Create user</h3>
        <label className="flex flex-col gap-1">Username<input className={input} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></label>
        <label className="flex flex-col gap-1">Display name<input className={input} value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></label>
        <label className="flex flex-col gap-1">Role
          <select className={input} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
            {["viewer", "responder", "approver", "admin"].map((r) => <option key={r} value={r}>{humanise(r)}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">Initial password (12+ characters)
          <input type="password" autoComplete="new-password" className={input} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        </label>
        <Button type="submit" variant="primary" size="sm" disabled={!valid} loading={create.isPending}>Create</Button>
      </form>
    </div>
  );
}

/** Settings & Policies: system health, the remediation policy in force, the audit trail and (admins) users. */
export function SettingsPage() {
  const user = useAuth((s) => s.user);
  const responder = hasRole(user, "responder");
  const admin = hasRole(user, "admin");
  return (
    <Page title="Settings & Policies" lede="How this AEGIS is configured, what it is allowed to do, and the tamper-evident record of what it did.">
      <Panel bodyClassName="p-0">
        <Tabs defaultValue="system">
          <TabsList label="Settings sections">
            <Tab value="system">System</Tab>
            <Tab value="policies">Remediation policy</Tab>
            {responder && <Tab value="audit">Audit log</Tab>}
            {admin && <Tab value="users">Users</Tab>}
          </TabsList>
          <TabPanel value="system" className="p-3"><SystemTab /></TabPanel>
          <TabPanel value="policies" className="p-3"><PoliciesTab /></TabPanel>
          {responder && <TabPanel value="audit" className="p-3"><AuditTab /></TabPanel>}
          {admin && <TabPanel value="users" className="p-3"><UsersTab /></TabPanel>}
        </Tabs>
        {!admin && <p className="border-t border-line px-3 py-2 text-micro text-ink-3">{responder ? "User management needs the admin role." : "The audit log needs the responder role; user management needs admin."}</p>}
      </Panel>
    </Page>
  );
}
