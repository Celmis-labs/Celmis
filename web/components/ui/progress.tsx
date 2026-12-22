"use client";

import * as React from "react";
import Link from "next/link";
import { CircleAlertIcon, OctagonAlertIcon } from "lucide-react";

import { fillPercent, meterLevel, type MeterLevel } from "@/components/ui/progress-logic";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Progress of work that takes more than a few seconds: a 4px bar, a sentence
 * ("Indexing 2 of 5 repositories"), an estimate when one is known, and a link
 * to the job. Without `value` and `max` (no count exists) the bar is
 * indeterminate: a light sweep, still under reduced motion.
 *
 * It is a `progressbar` whose value text is the sentence, so a screen reader
 * hears the same thing the page shows.
 */
export function ProgressLine({
  sentence, value, max, estimate, link, className,
}: {
  sentence: string;
  value?: number;
  max?: number;
  /** "About 2 minutes left". */
  estimate?: string;
  link?: { href: string; label: string };
  className?: string;
}) {
  const determinate = value !== undefined && max !== undefined && max > 0;
  const pct = determinate ? fillPercent(value, max) : 0;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div
        role="progressbar"
        aria-label={sentence}
        aria-valuemin={0}
        aria-valuemax={determinate ? max : undefined}
        aria-valuenow={determinate ? value : undefined}
        aria-valuetext={sentence}
        className="h-1 overflow-hidden rounded-full bg-[var(--color-muted)] ring-1 ring-inset ring-[var(--color-border)]/60"
      >
        {determinate ? (
          <div
            className="h-full rounded-full bg-[var(--color-primary)] transition-[width] duration-300 ease-out-quint motion-reduce:transition-none"
            style={{ width: `${pct}%` }}
          />
        ) : (
          <div
            className={cn(
              "h-full w-full rounded-full bg-no-repeat bg-[length:40%_100%] animate-shimmer",
              "bg-[linear-gradient(90deg,transparent,var(--color-primary),transparent)]",
              // Reduced motion: no sweep, a steady half-strength bar.
              "motion-reduce:animate-none motion-reduce:bg-[var(--color-primary)]/40 motion-reduce:bg-none",
            )}
          />
        )}
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 text-sm">
        <p className="min-w-0">{sentence}</p>
        {(estimate || link) && (
          <p className="flex items-baseline gap-2 text-xs text-[var(--color-muted-foreground)]">
            {estimate && <span>{estimate}</span>}
            {link && (
              <Link
                href={link.href}
                className="inline-flex min-h-6 items-center rounded-sm text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
              >
                {link.label}
              </Link>
            )}
          </p>
        )}
      </div>
    </div>
  );
}

const METER_FILL: Record<MeterLevel, string> = {
  ok: "bg-[var(--color-primary)]",
  warning: "bg-[var(--color-warning)]",
  danger: "bg-[var(--color-destructive)]",
};
const METER_TEXT: Record<MeterLevel, string> = {
  ok: "text-[var(--color-muted-foreground)]",
  warning: "text-[var(--color-warning)]",
  danger: "text-[var(--color-destructive)]",
};

/**
 * A quantity against a limit: budget spent of its cap, characters of 3,000,
 * seats. A static bar that turns to the warning colour at `threshold` (80% by
 * default) and to the danger colour at the limit, and whose words change with
 * it ("Nearing the limit", "Limit reached"), with an icon, so the state is
 * never colour alone.
 */
export function Meter({
  label, value, limit, unit, threshold = 0.8, format, className,
}: {
  /** What is measured ("Characters used", "Seats"). */
  label: string;
  value: number;
  limit: number;
  /** Words after the numbers, already translated ("characters"). */
  unit?: string;
  threshold?: number;
  /** The words a screen reader hears for the value, already translated. By
   *  default "30 of 50 USD" (with "Nearing the limit" or "Limit reached" when
   *  it applies), and over the limit "61.2 USD, over the 50 USD limit" rather
   *  than "61.2 of 50 USD", which reads as a share of the limit. */
  format?: (value: number, limit: number) => string;
  className?: string;
}) {
  const { t, locale } = useI18n();
  const level = meterLevel(value, limit, threshold);
  const num = (n: number) => n.toLocaleString(locale);
  const summary = [
    t("ui.forms.meter.of", { value: num(value), limit: num(limit) }),
    unit,
  ].filter(Boolean).join(" ");
  const status = level === "danger"
    ? (value > limit
      ? t("ui.forms.meter.over", { n: num(value - limit) })
      : t("ui.forms.meter.reached"))
    : level === "warning"
      ? t("ui.forms.meter.near")
      : null;
  const Icon = level === "danger" ? OctagonAlertIcon : CircleAlertIcon;
  const withUnit = (n: number) => [num(n), unit].filter(Boolean).join(" ");
  const valueText = format
    ? format(value, limit)
    : value > limit
      ? t("ui.forms.meter.overText", { value: withUnit(value), limit: withUnit(limit) })
      : status ? `${summary}. ${status}` : summary;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 text-sm">
        <span className="font-medium">{label}</span>
        <span className={cn("tabular-nums", METER_TEXT[level])}>{summary}</span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={Math.min(value, limit)}
        aria-valuetext={valueText}
        className="h-1 overflow-hidden rounded-full bg-[var(--color-muted)] ring-1 ring-inset ring-[var(--color-border)]/60"
      >
        <div
          className={cn("h-full rounded-full transition-[width] duration-300 ease-out-quint motion-reduce:transition-none", METER_FILL[level])}
          style={{ width: `${fillPercent(value, limit)}%` }}
        />
      </div>
      {status && (
        <p className={cn("flex items-center gap-1.5 text-xs font-medium", METER_TEXT[level])}>
          <Icon aria-hidden className="size-3.5 shrink-0" />
          {status}
        </p>
      )}
    </div>
  );
}
