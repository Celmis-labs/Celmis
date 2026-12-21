// Page-local: no shared component for this yet.
"use client";

import { SeverityIcon, toSeverity } from "@/components/ui/status";
import { cn } from "@/lib/utils";

const TONE = {
  critical: "bg-[var(--color-sev-critical-soft)] text-[var(--color-sev-critical)]",
  error: "bg-[var(--color-sev-error-soft)] text-[var(--color-sev-error)]",
  warning: "bg-[var(--color-sev-warning-soft)] text-[var(--color-sev-warning)]",
  info: "bg-[var(--color-sev-info-soft)] text-[var(--color-sev-info)]",
} as const;

/** How bad a finding is: an icon and the word in sentence case (not an
 *  upper-case chip), on the severity scale's soft ground. The icon's shape
 *  and the word carry the meaning, the colour only backs it. */
export function SeverityMark({
  severity, label, className,
}: { severity: string; label: string; className?: string }) {
  const s = toSeverity(severity);
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-sm px-1.5 py-0.5 text-xs font-medium leading-4",
        TONE[s],
        className,
      )}
    >
      <SeverityIcon severity={s} />
      {label}
    </span>
  );
}
