"use client";

/**
 * "Over time": the series of the window and filters above, one bar per
 * bucket, in a ChartCard whose own control picks the measure. The bars are
 * drawn by hand (there is no chart library); every bar carries its exact
 * figures as a tooltip and the card says the series in words for assistive
 * technology.
 */

import type { SpendBucket, SpendDaily } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { ChartCard } from "@/components/chart-card";
import { SegmentedControl } from "@/components/ui/segmented-control";

import { METRIC_LABEL } from "./usage-labels";
import {
  METRICS, fmtCompact, fmtInt, fmtUsd, metricValue, seriesHasData, type Metric,
} from "./usage-logic";

/** A bucket's timestamp at the granularity it has: the hour bucket is a full
 *  ISO timestamp, the rest are plain dates, and a plain date must NOT go
 *  through `new Date(iso)`, which reads it as UTC midnight and shows the
 *  previous day west of Greenwich. */
function bucketLabel(raw: string, bucket: SpendBucket): string {
  if (bucket === "hour") return formatDateTime(raw);
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(raw);
  if (!m) return raw;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (bucket === "month") return d.toLocaleDateString(undefined, { year: "numeric", month: "short" });
  return d.toLocaleDateString(undefined, { day: "2-digit", month: "short" });
}

export function UsageChart({
  points, bucket, metric, onMetric, loading, error, onRetry, empty, emptyMessage, windowText,
}: {
  points: SpendDaily[];
  bucket: SpendBucket;
  metric: Metric;
  onMetric: (m: Metric) => void;
  loading: boolean;
  error?: unknown;
  onRetry?: () => void;
  /** No calls in the window at all (from the summary). */
  empty: boolean;
  emptyMessage: string;
  /** The window the API used, echoed back, as "from → to". */
  windowText?: string;
}) {
  const t = useT();
  const fmt = (p: SpendDaily) => (metric === "cost" ? fmtUsd(p.cost_usd) : fmtCompact(metricValue(p, metric)));
  const hasData = seriesHasData(points, metric);
  const peak = hasData
    ? points.reduce((a, b) => (metricValue(b, metric) > metricValue(a, metric) ? b : a))
    : undefined;
  const max = Math.max(1, ...points.map((p) => metricValue(p, metric)));

  return (
    <ChartCard
      title={t("admin.usage.trendTitle")}
      description={windowText}
      selector={
        <SegmentedControl
          size="sm"
          label={t("admin.usage.trendTitle")}
          value={metric}
          onValueChange={onMetric}
          segments={METRICS.map((m) => ({ value: m, label: t(METRIC_LABEL[m]) }))}
        />
      }
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={empty || !hasData}
      emptyMessage={empty ? emptyMessage : t("admin.usage.trendEmpty")}
      summary={peak ? t("admin.usage.chartSummary", {
        metric: t(METRIC_LABEL[metric]),
        n: points.length,
        peak: fmt(peak),
        date: bucketLabel(peak.date, bucket),
      }) : undefined}
    >
      <div className="space-y-1">
        <div className="overflow-x-auto">
          <div className="flex h-40 min-w-full items-stretch gap-px" aria-hidden>
            {points.map((p) => {
              const v = metricValue(p, metric);
              return (
                <div
                  key={p.date}
                  className="flex h-full min-w-0.5 flex-1 items-end"
                  title={t("admin.usage.pointTooltip", {
                    date: bucketLabel(p.date, bucket),
                    value: fmt(p),
                    calls: fmtInt(p.calls),
                    tin: fmtInt(p.tokens_in),
                    tout: fmtInt(p.tokens_out),
                  })}
                >
                  <div
                    className="w-full rounded-t-sm bg-[var(--color-primary)]/70 transition-colors hover:bg-[var(--color-primary)]"
                    style={{ height: `${v > 0 ? Math.max((v / max) * 100, 2) : 0}%` }}
                  />
                </div>
              );
            })}
          </div>
        </div>
        {points.length > 0 && (
          <div className="flex justify-between gap-2 text-2xs tabular-nums text-[var(--color-muted-foreground)]">
            <span>{bucketLabel(points[0].date, bucket)}</span>
            {peak && <span>{t("admin.usage.trendPeak", { value: fmt(peak) })}</span>}
            <span>{bucketLabel(points[points.length - 1].date, bucket)}</span>
          </div>
        )}
      </div>
    </ChartCard>
  );
}
