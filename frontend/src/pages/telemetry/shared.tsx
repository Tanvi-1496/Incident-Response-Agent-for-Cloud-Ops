import type { ReactNode } from "react";
import { Badge } from "@/components/ui/Badge";

export const RANGES = [
  { label: "15 min", minutes: 15 },
  { label: "1 h", minutes: 60 },
  { label: "6 h", minutes: 360 },
  { label: "24 h", minutes: 1440 },
] as const;

export const selectCls = "h-7 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink";

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex items-center gap-2 text-xs text-ink-3">
      {label}
      {children}
    </label>
  );
}

export function ServicePicker({ services, value, onChange }: { services: string[]; value: string; onChange: (s: string) => void }) {
  return (
    <Field label="Service">
      <select className={selectCls} value={value} onChange={(e) => onChange(e.target.value)} aria-label="Service">
        {services.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
    </Field>
  );
}

export function RangePicker({ value, onChange }: { value: number; onChange: (m: number) => void }) {
  return (
    <Field label="Range">
      <select className={selectCls} value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label="Range">
        {RANGES.map((r) => (
          <option key={r.minutes} value={r.minutes}>
            {r.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** Where the data came from: the live backends, or recorded fixtures (labelled, never presented as live). */
export function SourceBadge({ backend, source }: { backend: string; source: string }) {
  return backend === "live" ? (
    <Badge tone="neutral">{source} · live</Badge>
  ) : (
    <Badge tone="warning">{source} · {backend} (recorded data)</Badge>
  );
}

/** Format a value in a catalogue unit. */
export function fmtUnit(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  switch (unit) {
    case "ratio":
      return `${(v * 100).toFixed(v < 0.1 ? 2 : 1)} %`;
    case "s":
      return v < 1 ? `${(v * 1000).toFixed(0)} ms` : `${v.toFixed(2)} s`;
    case "bytes":
      return v >= 1 << 30 ? `${(v / (1 << 30)).toFixed(2)} GiB` : `${(v / (1 << 20)).toFixed(1)} MiB`;
    default:
      return `${Number(v.toPrecision(3))}${unit ? ` ${unit}` : ""}`;
  }
}
