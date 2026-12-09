import { useParams, Link } from "react-router";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useReports } from "@/lib/api/hooks";
import { EmptyState, ErrorState, SkeletonLines } from "@/components/ui/States";

/**
 * Paper mode, printable. The stored markdown quotes untrusted text (log lines, alert labels), so it is rendered
 * with react-markdown's defaults: raw HTML is never interpreted, and only http(s)/mailto links survive.
 */
export function ReportPage() {
  const { key = "" } = useParams();
  const reports = useReports(key);
  const latest = reports.data?.[0];
  return (
    <div className="mx-auto max-w-3xl bg-ink px-10 py-8 text-canvas print:bg-white print:text-black">
      <div className="flex items-center justify-between text-xs print:hidden">
        <Link to={`/incidents/${key}`} className="underline">← back to {key}</Link>
        {latest && (
          <button type="button" className="underline" onClick={() => window.print()}>
            Print / save as PDF
          </button>
        )}
      </div>
      {reports.error ? (
        <ErrorState error={reports.error} />
      ) : reports.isLoading ? (
        <SkeletonLines lines={12} />
      ) : !latest ? (
        <EmptyState title="No report yet" description="Reports are written when remediation ends." />
      ) : (
        <article className="report mt-4 font-serif text-base leading-relaxed" data-testid="report">
          <Markdown remarkPlugins={[remarkGfm]}>{latest.markdown}</Markdown>
        </article>
      )}
    </div>
  );
}
