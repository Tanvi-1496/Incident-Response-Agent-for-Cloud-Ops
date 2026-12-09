import { Link, useNavigate } from "react-router";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { SeverityBadge } from "@/components/ui/Badge";
import { usePendingApprovals } from "@/lib/api/hooks";
import { ActionCard } from "./workspace/ActionCard";

/** Remediation Approval Center: every action waiting for a human, with its evidence, RCI and pre-flight. */
export function ApprovalsPage() {
  const q = usePendingApprovals();
  const navigate = useNavigate();
  return (
    <Page title="Approvals" lede="Actions AEGIS has proposed and pre-flighted. Nothing runs until someone with the right role approves it.">
      <Panel title="Awaiting decision" meta={q.data ? `${q.data.length} pending` : undefined}>
        {q.error ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : q.isLoading ? <SkeletonLines lines={6} /> : !q.data?.length ? (
          <EmptyState title="Nothing awaiting approval" description="Proposals appear here after a root cause is identified and pre-flight passes." />
        ) : (
          <div className="flex flex-col gap-4">
            {q.data.map(({ incident, action }) => (
              <div key={action.key}>
                <div className="mb-1 flex items-center gap-2 text-xs">
                  <SeverityBadge severity={incident.severity} />
                  <Link to={`/incidents/${incident.key}`} className="font-mono text-signal underline">{incident.key}</Link>
                  <span className="text-ink-2">{incident.title}</span>
                </div>
                <ActionCard action={action} incidentKey={incident.key} onEvidence={(k) => void navigate(`/incidents/${incident.key}?evidence=${encodeURIComponent(k)}`)} />
              </div>
            ))}
          </div>
        )}
      </Panel>
    </Page>
  );
}
