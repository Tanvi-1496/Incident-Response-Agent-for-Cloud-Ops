import { cn } from "@/lib/cn";

export function EvidenceChip({ k, tone = "neutral", onClick }: { k: string; tone?: "neutral" | "support" | "contra"; onClick: (k: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onClick(k)}
      className={cn(
        "rounded-xs border px-1 font-mono text-micro hover:text-ink",
        tone === "support" && "border-healthy/40 text-healthy",
        tone === "contra" && "border-critical/40 text-critical",
        tone === "neutral" && "border-line text-ink-2",
      )}
    >
      {k}
    </button>
  );
}
