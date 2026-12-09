import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge, SeverityBadge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { LifecycleTrack } from "@/components/ui/LifecycleTrack";
import { EmptyState, ErrorState, Skeleton, SkeletonLines } from "@/components/ui/States";
import { Tabs, TabsList, Tab, TabPanel } from "@/components/ui/Primitives";
import {
  useActions, useAgentRuns, useEvents, useEvidence, useHypotheses, useIncident, useIncidentCommand, useReports,
} from "@/lib/api/hooks";
import { STATUS_LABEL } from "@/lib/domain";
import { fmtDateTime, fmtDuration, fmtNumber, fmtTime, humanise } from "@/lib/format";
import { hasRole, useAuth } from "@/stores/auth";
import { toast } from "@/stores/toast";
import { Squad } from "./Squad";
import { Tribunal } from "./Tribunal";
import { Seismograph } from "./Seismograph";
import { Ledger } from "./Ledger";
import { ActionCard } from "./ActionCard";
import { Impact } from "./Impact";

export function WorkspacePage() {
  const { key = "" } = useParams();
  const incident = useIncident(key);
  const events = useEvents(key);
  const hyps = useHypotheses(key);
  const evidence = useEvidence(key);
  const runs = useAgentRuns(key);
  const actions = useActions(key);
  const reports = useReports(key);
  const command = useIncidentCommand(key);
  const user = useAuth((s) => s.user);
  // ?evidence=EV-… (e.g. from the Approval Center) opens the Ledger on that item.
  const [params] = useSearchParams();
  const linked = params.get("evidence");
  const [tab, setTab] = useState(linked ? "ledger" : "docket");
  const [focus, setFocus] = useState<string | null>(linked);
  const showEvidence = (k: string) => {
    setTab("ledger");
    setFocus(k);
  };

  if (incident.error) return <Page title={key}><ErrorState error={incident.error} onRetry={() => void incident.refetch()} /></Page>;
  const inc = incident.data;
  const escalation = [...(events.data ?? [])].reverse().find((e) => e.kind === "state_changed" && /escalated|failed/.test(e.summary))?.summary;
  const pending = actions.data?.filter((a) => a.status === "approval_pending").length ?? 0;
  const run = (path: "acknowledge" | "investigate" | "remediate", label: string) =>
    command.mutate(path, {
      onSuccess: () => toast({ tone: "info", title: label }),
      onError: (e) => toast({ tone: "critical", title: `${label} failed`, description: (e as Error).message }),
    });

  return (
    <Page
      fullBleed
      title={inc ? `${inc.key}` : key}
      lede={inc?.title}
      actions={
        inc && (
          <>
            {!inc.owner && !["resolved", "suppressed"].includes(inc.status) && hasRole(user, "responder") && <Button size="sm" onClick={() => run("acknowledge", "Acknowledged")}>Acknowledge</Button>}
            <Link to={`/agents?incident=${inc.key}`} className="self-center text-xs text-signal underline">Decision graph</Link>
            {["escalated", "failed", "reopened"].includes(inc.status) && hasRole(user, "responder") && (
              <Button size="sm" onClick={() => run("investigate", "Investigation re-run requested")}>Re-run investigation</Button>
            )}
            {inc.status === "root_cause_identified" && hasRole(user, "responder") && (
              <Button size="sm" variant="primary" onClick={() => run("remediate", "Remediation plan requested")}>Plan remediation</Button>
            )}
          </>
        )
      }
    >
      {/* Header */}
      <Panel>
        {!inc ? <Skeleton className="h-16" /> : (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={inc.severity} />
              <Badge tone={inc.status === "resolved" ? "resolved" : inc.status === "escalated" || inc.status === "failed" ? "critical" : "signal"}>
                {STATUS_LABEL[inc.status] ?? inc.status}
              </Badge>
              {inc.fault_class && <Badge tone="info">{humanise(inc.fault_class)}</Badge>}
              <Badge tone={inc.mode === "live" ? "neutral" : "copper"} mono>{inc.mode.toUpperCase()}</Badge>
            </div>
            <LifecycleTrack status={inc.status} />
            <p className="font-mono text-xs text-ink-3">
              service {inc.service ?? "—"} · ns {inc.namespace ?? "—"} · detected {fmtDateTime(inc.detected_at)} · open {fmtDuration(inc.detected_at, inc.resolved_at)}
              {" "}· owner {inc.owner?.display_name ?? "—"} · {inc.alert_count} alerts · budget {fmtNumber(inc.tokens_used)} / {fmtNumber(inc.budget_tokens)} tokens
            </p>
          </div>
        )}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)_400px]">
        <div className="lg:h-[calc(100dvh-220px)]">
          <Squad runs={runs.data} loading={runs.isLoading} error={runs.error} onEvidence={showEvidence} />
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <Seismograph evidence={evidence.data} onEvidence={showEvidence} />
          <Tribunal hypotheses={hyps.data} loading={hyps.isLoading} error={hyps.error} escalation={escalation} onEvidence={showEvidence} />
          <Panel title="Timeline" meta={events.data ? `${events.data.length} events` : undefined} bodyClassName="max-h-96 overflow-y-auto p-0">
            {events.error ? <ErrorState error={events.error} /> : events.isLoading ? <SkeletonLines lines={6} className="p-3" /> : (
              <ol className="divide-y divide-line">
                {events.data?.map((e) => (
                  <li key={e.id} className="flex gap-3 px-3 py-1.5 text-xs">
                    <span className="font-mono text-ink-3">{fmtTime(e.ts)}</span>
                    <span className="w-40 shrink-0 truncate font-mono text-ink-3">{e.kind}</span>
                    <span className="min-w-0 flex-1 text-ink-2">{e.summary}</span>
                    <span className="font-mono text-micro text-ink-3">{e.actor}</span>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        </div>
        <Panel className="lg:h-[calc(100dvh-220px)]" bodyClassName="flex min-h-0 flex-col p-0">
          <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
            <TabsList label="Incident detail">
              <Tab value="docket">Docket{pending > 0 && <Badge tone="warning" className="ml-1">{pending}</Badge>}</Tab>
              <Tab value="ledger">Ledger{evidence.data && <span className="ml-1 font-mono text-micro text-ink-3">{evidence.data.length}</span>}</Tab>
              <Tab value="impact">Impact</Tab>
              <Tab value="report">Report</Tab>
            </TabsList>
            <TabPanel value="docket" className="min-h-0 flex-1 overflow-y-auto p-3">
              {actions.error ? <ErrorState error={actions.error} /> : actions.isLoading ? <SkeletonLines lines={6} /> : !actions.data?.length ? (
                <EmptyState
                  title="No remediation proposed"
                  description={inc?.status === "root_cause_identified" ? "Plan remediation to have AEGIS propose catalogue actions." : "Actions are proposed once a root cause is identified with enough confidence."}
                />
              ) : (
                <div className="flex flex-col gap-3">
                  {actions.data.map((a) => <ActionCard key={a.key} action={a} incidentKey={key} onEvidence={showEvidence} />)}
                </div>
              )}
            </TabPanel>
            <TabPanel value="ledger" className="min-h-0 flex-1 overflow-y-auto p-2">
              <Ledger evidence={evidence.data} loading={evidence.isLoading} error={evidence.error} focus={focus} />
            </TabPanel>
            <TabPanel value="impact" className="min-h-0 flex-1 overflow-y-auto p-3">
              <Impact incidentKey={key} />
            </TabPanel>
            <TabPanel value="report" className="min-h-0 flex-1 overflow-y-auto p-3">
              {reports.data?.length ? (
                <>
                  <Link to={`/incidents/${key}/report`} className="text-xs text-signal underline">Open printable report</Link>
                  <pre className="mt-2 font-sans text-xs whitespace-pre-wrap text-ink-2">{reports.data[0]?.markdown}</pre>
                </>
              ) : (
                <EmptyState title="No report yet" description="The Reporting agent writes a summary when remediation ends (resolved, rejected or escalated)." />
              )}
            </TabPanel>
          </Tabs>
        </Panel>
      </div>
    </Page>
  );
}
