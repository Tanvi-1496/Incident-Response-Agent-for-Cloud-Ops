import type { AgentId } from "@/lib/domain";

/**
 * Custom 16 px monoline glyphs, one per agent. Each encodes the agent's job:
 * triage = funnel, infrastructure = stacked nodes, logs = lines, deployment = branch,
 * rca = converging lines, verification = balance, remediation = wrench-like hook, reporting = page.
 */
const PATHS: Record<AgentId, string> = {
  triage: "M2 3h12l-4.5 5.5V13l-3 1.5V8.5z",
  infrastructure: "M3 3h10v3H3zM3 10h10v3H3zM8 6v4",
  logs: "M2 3.5h12M2 6.5h9M2 9.5h12M2 12.5h7",
  deployment: "M4 2v12M4 5c5 0 8 1 8 5v4M12 14l-2-2M12 14l2-2",
  rca: "M2 3l6 5M2 13l6-5M14 8H8M8 8a1.2 1.2 0 1 0 0 .01",
  verification: "M8 2v12M3 14h10M3 5h10M3 5l-1.5 4h3zM13 5l-1.5 4h3z",
  remediation: "M10 2a4 4 0 0 0-3.6 5.6L2 12l2 2 4.4-4.4A4 4 0 0 0 14 6l-2.5 2.5-2-2L12 4",
  reporting: "M4 1.5h6l3 3v10H4zM10 1.5v3h3M6 8h5M6 10.5h5M6 13h3",
};

export function AgentGlyph({ agent, size = 16, className }: { agent: AgentId; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" className={className} aria-hidden="true" focusable="false">
      <path d={PATHS[agent]} fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
