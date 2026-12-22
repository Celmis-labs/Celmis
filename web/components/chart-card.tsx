"use client";

import * as React from "react";

import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * ChartCard: the frame every chart of an Insights page sits in.
 *
 *   title        what the chart shows, a heading
 *   description  a sentence under it, wrapped in full: a tooltip is not
 *                there on a touch screen, so nothing of it is cut off
 *   selector     the right end of the head: a period, a series switch
 *   summary      the chart in words, with its numbers ("42 reviews in 30
 *                days, most on 3 Dec: 7"). Read by assistive technology as
 *                the figure's caption, so the chart is never the only carrier
 *   children     the chart itself (hand-drawn SVG or CSS: there is no chart
 *                library). Marks use token colours, and meaning is never in
 *                colour alone: put the legend, labels or a table beside it
 *
 * The body is exactly one of four things:
 *
 *   loading      a Skeleton the height of the chart, so nothing jumps, and
 *                "Loading…" said once through a status region
 *   error        an ErrorState (a sentence, Retry, details) when `error` is set
 *   empty        the frame stays, drawn as a quiet baseline with
 *                `emptyMessage` in it ("No runs in this period"): the page
 *                still shows what it will hold
 *   (otherwise)  the chart
 *
 * `error` wins over `loading`, `loading` over `empty`: a failed request is
 * not an empty period.
 */
export function ChartCard({
  title,
  description,
  selector,
  summary,
  loading = false,
  empty = false,
  emptyMessage,
  error,
  onRetry,
  retrying = false,
  footer,
  headingLevel = 2,
  className,
  children,
}: {
  title: string;
  description?: string;
  selector?: React.ReactNode;
  summary?: string;
  loading?: boolean;
  empty?: boolean;
  /** Said inside the empty frame. Required in practice when `empty` is set. */
  emptyMessage?: string;
  /** A failed load: shown in place of the chart. */
  error?: unknown;
  onRetry?: () => void;
  retrying?: boolean;
  /** Under the chart: a note, a basis, a link. */
  footer?: React.ReactNode;
  /** Heading level of the title: 2 by default (the page title is the h1), 3 when the card sits under a section heading. */
  headingLevel?: 2 | 3;
  className?: string;
  children?: React.ReactNode;
}) {
  const t = useT();
  const titleId = React.useId();
  const Heading = headingLevel === 3 ? "h3" : "h2";
  const failed = error !== undefined && error !== null && error !== false;
  return (
    <section
      aria-labelledby={titleId}
      aria-busy={loading || undefined}
      data-chart-card
      className={cn(
        "flex min-w-0 flex-col rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] text-[var(--color-card-foreground)] shadow-[var(--shadow-xs)]",
        className,
      )}
    >
      <header className="flex min-w-0 flex-wrap items-start justify-between gap-x-4 gap-y-2 px-4 pb-2 pt-4">
        <div className="min-w-0 flex-1 basis-48">
          <Heading id={titleId} className="truncate text-sm font-semibold tracking-tight text-[var(--color-foreground)]">
            {title}
          </Heading>
          {description && (
            <p className="mt-0.5 text-pretty text-xs text-[var(--color-muted-foreground)]">
              {description}
            </p>
          )}
        </div>
        {selector && <div className="shrink-0">{selector}</div>}
      </header>

      <div className="min-w-0 flex-1 px-4 pb-4">
        {failed ? (
          <ErrorState error={error} onRetry={onRetry} retrying={retrying} className="py-6" />
        ) : loading ? (
          <div role="status">
            <Skeleton className="h-40 w-full rounded-lg" />
            <span className="sr-only">{t("common.loading")}</span>
          </div>
        ) : empty ? (
          <EmptyFrame message={emptyMessage} />
        ) : (
          <figure className="m-0">
            {children}
            {summary && <figcaption className="sr-only">{summary}</figcaption>}
          </figure>
        )}
        {!failed && footer && <div className="mt-2 text-xs text-[var(--color-muted-foreground)]">{footer}</div>}
      </div>
    </section>
  );
}

/** The chart's frame with nothing in it: the baseline and three dashed
 *  gridlines the real charts also draw, and one sentence. */
function EmptyFrame({ message }: { message?: string }) {
  return (
    <div data-state="chart-empty" className="relative h-40 w-full">
      <svg viewBox="0 0 600 140" preserveAspectRatio="none" aria-hidden focusable="false" className="absolute inset-0 h-full w-full">
        {[0.25, 0.5, 0.75].map((r) => (
          <line
            key={r}
            x1={0}
            x2={600}
            y1={140 - r * 132}
            y2={140 - r * 132}
            stroke="var(--color-border)"
            strokeWidth={1}
            strokeDasharray="3 4"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <line x1={0} x2={600} y1={140} y2={140} stroke="var(--color-border-strong)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
      </svg>
      {message && (
        <p className="absolute inset-x-0 top-1/2 -translate-y-1/2 px-4 text-center text-sm text-[var(--color-muted-foreground)]">
          <span className="rounded-md bg-[var(--color-card)] px-2 py-0.5">{message}</span>
        </p>
      )}
    </div>
  );
}
