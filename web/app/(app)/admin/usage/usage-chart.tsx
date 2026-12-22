"use client";

/**
 * "Over time": the series of the window and filters above, one bar per
 * bucket, in a ChartCard whose own control picks the measure. The bars are
 * drawn by hand (there is no chart library); every bar carries its exact
 * figures as a tooltip, the card says the series in words for assistive
 * technology, and "Show as table" under it lists every bucket with all four
 * figures, so the bars are never the only place a value is.
 */

import type { SpendBucket, SpendDaily } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { ChartCard } from "@/components/chart-card";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

import { METRIC_LABEL } from "./usage-labels";
import { METRICS, metricValue, seriesHasData, type Metric } from "./usage-logic";
import { useUsageFormat } from "./use-usage-view";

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
  const f = useUsageFormat();
  const bucketLabel = f.bucket;
  const fmt = (p: SpendDaily) => (metric === "cost" ? f.usd(p.cost_usd) : f.compact(metricValue(p, metric)));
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
                    calls: f.int(p.calls),
                    tin: f.int(p.tokens_in),
                    tout: f.int(p.tokens_out),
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
        <SeriesTable points={points} bucket={bucket} />
      </div>
    </ChartCard>
  );
}

/** The series as rows: every bucket that recorded anything, with cost,
 *  calls and tokens at full precision. Collapsed by default; a native
 *  disclosure, so it works by keyboard and is announced as one. */
function SeriesTable({ points, bucket }: { points: SpendDaily[]; bucket: SpendBucket }) {
  const t = useT();
  const f = useUsageFormat();
  const rows = points.filter((p) => p.calls > 0 || p.cost_usd > 0 || p.tokens_in + p.tokens_out > 0);
  if (rows.length === 0) return null;
  return (
    <details className="pt-2 text-xs">
      <summary className="w-fit cursor-pointer rounded-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
        {t("analytics.tableView")}
      </summary>
      <div className="mt-2 max-h-72 overflow-auto">
        <Table className="text-xs">
          <THead>
            <TR>
              <TH scope="col">{t("admin.usage.period")}</TH>
              <TH scope="col" className="text-right">{t("admin.usage.colCost")}</TH>
              <TH scope="col" className="text-right">{t("admin.usage.colCalls")}</TH>
              <TH scope="col" className="text-right">{t("admin.usage.colTokensIn")}</TH>
              <TH scope="col" className="text-right">{t("admin.usage.colTokensOut")}</TH>
            </TR>
          </THead>
          <TBody>
            {rows.map((p) => (
              <TR key={p.date}>
                <TD className="py-1">{f.bucket(p.date, bucket)}</TD>
                <TD className="py-1 text-right tabular-nums">{f.usd(p.cost_usd)}</TD>
                <TD className="py-1 text-right tabular-nums">{f.int(p.calls)}</TD>
                <TD className="py-1 text-right tabular-nums">{f.int(p.tokens_in)}</TD>
                <TD className="py-1 text-right tabular-nums">{f.int(p.tokens_out)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </div>
    </details>
  );
}
