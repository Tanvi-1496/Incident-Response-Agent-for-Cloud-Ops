import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { EmptyState } from "@/components/ui/States";

/**
 * Honest placeholder used while a page's backend is being built.
 * It names the API it will read from and the roadmap phase that delivers it.
 */
export function PlannedPage({ title, phase, sources }: { title: string; phase: number; sources: string[] }) {
  return (
    <Page title={title}>
      <Panel title="Implementation status">
        <EmptyState
          title={`Delivered in Phase ${phase}`}
          description={
            <>
              This page reads only from the AEGIS API and shows no sample numbers. It will read from:
              <ul className="mt-2 list-disc pl-5 font-mono text-xs text-ink-2">
                {sources.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </>
          }
        />
      </Panel>
    </Page>
  );
}
