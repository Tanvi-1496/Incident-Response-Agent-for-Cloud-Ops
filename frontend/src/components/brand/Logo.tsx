import { cn } from "@/lib/cn";

interface LogoMarkProps {
  size?: number;
  className?: string;
  /** Animate the seismograph trace once (spike, then settle). */
  animate?: boolean;
}

/** The AEGIS mark: an open chevron whose crossbar is a seismograph trace. */
export function LogoMark({ size = 24, className, animate = false }: LogoMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M6 26 L16 5 L26 26"
        fill="none"
        stroke="var(--color-ink)"
        strokeWidth="2.2"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <path
        d="M9.5 18.5 H13.4 L15 14.6 L17.2 21.4 L18.6 18.5 H22.5"
        fill="none"
        stroke="var(--color-signal)"
        strokeWidth="1.9"
        strokeLinejoin="round"
        strokeLinecap="round"
        pathLength={1}
        className={cn(animate && "motion-safe:animate-trace")}
        style={animate ? { strokeDasharray: 1, strokeDashoffset: 0 } : undefined}
      />
    </svg>
  );
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <LogoMark size={22} />
      <span className="font-mono text-sm font-medium tracking-[0.12em] text-ink">AEGIS</span>
    </span>
  );
}
