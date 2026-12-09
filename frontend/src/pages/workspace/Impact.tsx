import { Link } from "react-router";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";
import { useBlastRadius } from "@/lib/api/hooks";
import type { Impacted } from "@/lib/api/types";
import { fmtDateTime } from "@/lib/format";

function Rows({ items, empty }: { items: Impacted[]; empty: string }) {
  if (!items.length) return <p className="text-xs text-ink-3">{empty}</p>;
  return (
    <ul className="flex flex-col divide-y divide-line text-xs">
      {items.map((d) => (
        <li key={d.service} className="flex flex-wrap items-center gap-2 py-1.5">
          <span className="font-mono text-ink">{d.service}</span>
          <span className="font-mono text-micro text-ink-3">{d.hops} hop{d.hops > 1 ? "s" : ""}</span>
          {d.alerts.length > 0 && <span className="text-warning">alerting here: {d.alerts.join(", ")}</span>}
          {d.open_incidents.map((k) => <Link key={k} to={`/incidents/${k}`} className="font-mono text-signal underline">{k}</Link>)}
        </li>
      ))}
    </ul>
  );
}

/** Blast radius: callers of the incident's service (where symptoms appear) and what it calls (upstream suspects). */
export function Impact({ incidentKey }: { incidentKey: string }) {
  const q = useBlastRadius(incidentKey);
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <SkeletonLines lines={5} />;
  const b = q.data;
  if (!b.captured_at) return <EmptyState title="No topology available" description="Blast radius needs a trace-derived topology snapshot; see the Topology page." />;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-ink-2">
        From the topology snapshot of {fmtDateTime(b.captured_at)}. A fault in <span className="font-mono text-ink">{b.service}</span> shows up in the services that call it.
      </p>
      <section>
        <h3 className="label-micro mb-1">Blast radius (callers)</h3>
        <Rows items={b.dependants} empty="Nothing calls this service." />
      </section>
      <section>
        <h3 className="label-micro mb-1">Dependencies (what it calls)</h3>
        <Rows items={b.dependencies} empty="It calls no other service." />
      </section>
      <Link to="/topology" className="text-xs text-signal underline">Open the topology</Link>
    </div>
  );
}
