// Page-local until the shared ProgressLine (F3) lands; replace then.

import { cn } from "@/lib/utils";

/**
 * Work that is running and has no percentage: a thin line that moves, with the
 * words next to it so it is never the only signal. The motion stops for anyone
 * who asked for less; the words and the bar's own role still say "running".
 */
export function ProgressLine({
  label, hint, className, compact = false,
}: { label: string; hint?: string; className?: string; compact?: boolean }) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1", className)}>
      <div
        role="progressbar"
        aria-label={label}
        aria-busy="true"
        className="h-1 w-full max-w-xs overflow-hidden rounded-full bg-[var(--color-status-running-soft)]"
      >
        <div className="h-full w-full bg-[linear-gradient(90deg,var(--color-status-running-soft),var(--color-status-running),var(--color-status-running-soft))] bg-[length:200%_100%] motion-safe:animate-shimmer" />
      </div>
      <p className={cn("text-xs text-[var(--color-muted-foreground)]", compact && "sr-only")}>
        {label}
        {hint ? <span className="text-[var(--color-subtle-foreground)]"> · {hint}</span> : null}
      </p>
    </div>
  );
}
