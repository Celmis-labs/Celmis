"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * /analytics — what the reviewer did for this workspace, and what came of it.
 *
 * Enterprise: rendered by the AGPL route `app/(app)/analytics/page.tsx` only
 * when /api/capabilities does not report `review_analytics` off — the API
 * mounts /api/analytics only under a licence that grants "analytics".
 *
 * Owner, admin or editor of the workspace (or a global admin): it reports
 * cost and how often the team merged what the reviewer flagged. The API
 * refuses everyone else (`require_analytics_access`); the hook below only
 * decides what to draw.
 *
 * Charts are plain SVG/CSS — one series each, so no legend: the card title
 * names it. Every bar carries a <title> for hover, each chart sits in a
 * ChartCard that says it in words for assistive technology, and every chart
 * has a table view underneath (ChartTable) for anyone who would rather not
 * read a chart. With no data the page keeps its shape: the tiles read "—" and every
 * chart keeps its frame with a sentence in it.
 *
 * This is the Reviews view of Insights; Delivery is /productivity.
 */

import { Suspense } from "react";
import { useQuery } from "@tanstack/react-query";

import { analyticsApi, type AnalyticsSummary } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDate } from "@/lib/format";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useCanViewAnalytics } from "@/lib/use-analytics-access";
import { PageShell } from "@/components/page-shell";
import { ChartCard } from "@/components/chart-card";
import { ChartTable } from "@/components/chart-table";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";
import { SEVERITY_COLOR, SeverityIcon } from "@/components/ui/status";
import { InsightsHeader, InsightsToolbar } from "@/ee/analytics/insights-frame";
import { hasAny, peakIndex, peakOf, resolvePeriod, totalOf } from "@/ee/analytics/insights-logic";

type Window = 7 | 30 | 90;

/** The period lives in the URL (`?days=`), shared with the Delivery view. */
const PERIOD = { days: {} } as const;

function money(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return v < 0.01 && v > 0 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
}

function seconds(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v < 90) return `${Math.round(v)}s`;
  return `${(v / 60).toFixed(1)}m`;
}

export function AnalyticsView() {
  // useSearchParams (inside useUrlFilters) needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <ReviewsInsights />
    </Suspense>
  );
}

function ReviewsInsights() {
  const t = useT();
  const token = useToken();
  const allowed = useCanViewAnalytics();
  const url = useUrlFilters(PERIOD);
  const days = resolvePeriod(url.values.days as string, "reviews") as Window;

  const summary = useQuery({
    queryKey: ["analytics", days],
    queryFn: () => analyticsApi.summary(token!, days),
    enabled: !!token && allowed === true,
  });

  return (
    <PageShell width="wide">
      <InsightsHeader view="reviews" seesCost={!!summary.data?.cost_usd} />

      {allowed === undefined && <Tiles loading />}

      {allowed === false && (
        <LockedState
          title={t("analytics.forbiddenTitle")}
          description={t("analytics.insights.measures")}
          role={t("analytics.insights.roleReviews")}
        />
      )}

      {allowed === true && (
        <>
          <InsightsToolbar view="reviews" days={days} onDays={(n) => url.set({ days: String(n) })} />
          {summary.isError ? (
            <ErrorState error={summary.error} onRetry={() => summary.refetch()} retrying={summary.isFetching} />
          ) : summary.data ? (
            <Dashboard s={summary.data} />
          ) : (
            <Loading />
          )}
        </>
      )}
    </PageShell>
  );
}

function Tiles({ loading }: { loading: boolean }) {
  const t = useT();
  return (
    <StatTileGrid>
      <StatTile label={t("analytics.kpi.reviews")} value="—" loading={loading} />
      <StatTile label={t("analytics.kpi.time")} value="—" loading={loading} />
      <StatTile label={t("analytics.kpi.cost")} value="—" loading={loading} />
      <StatTile label={t("analytics.kpi.fixRate")} value="—" loading={loading} />
    </StatTileGrid>
  );
}

function Loading() {
  const t = useT();
  return (
    <div className="space-y-6">
      <Tiles loading />
      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard className="lg:col-span-2" title={t("analytics.outcomesTitle")} description={t("analytics.outcomesDesc")} loading />
        <ChartCard title={t("analytics.reviewsPerDay")} loading />
        <ChartCard title={t("analytics.findingsPerDay")} loading />
        <ChartCard title={t("analytics.bySeverity")} loading />
        <ChartCard title={t("analytics.byCategory")} description={t("analytics.byCategoryDesc")} loading />
      </div>
    </div>
  );
}

function Dashboard({ s }: { s: AnalyticsSummary }) {
  const t = useT();
  const oc = s.outcomes;
  const sev = s.findings_by_severity;
  const totalFindings = sev.critical + sev.error + sev.warning + sev.info;
  // Nothing in the period: the tiles read "—" and every chart keeps its frame.
  const nothing = s.reviews.total === 0 && oc.found === 0;
  const dash = (v: string) => (nothing ? "—" : v);

  const reviewsDaily = s.daily.map((d) => d.reviews);
  const findingsDaily = s.daily.map((d) => d.findings);
  const categories = Object.entries(s.issues_by_category)
    .map(([k, v]) => ({ label: t(`issues.category.${k}`), value: v }))
    .sort((a, b) => b.value - a.value);
  const severities = (["critical", "error", "warning", "info"] as const).map((k) => ({
    label: t(`issues.severity.${k}`), value: sev[k],
    color: SEVERITY_COLOR[k],
    icon: <SeverityIcon severity={k} className="size-3.5" />,
  }));
  const outcome = outcomeSegments(s);
  const outcomeTotal = totalOf(outcome.map((g) => g.value));
  const listed = (rows: Array<{ label: string; value: number }>) => rows.map((r) => `${r.label}: ${r.value}`).join(", ");
  const perDay = (values: number[]) => {
    const at = peakIndex(values);
    return t("analytics.insights.summaryPerDay", {
      total: totalOf(values), days: s.days,
      date: at >= 0 ? formatDate(s.daily[at]?.date) : "—", peak: peakOf(values),
    });
  };

  return (
    <div className="space-y-6">
      <StatTileGrid>
        <StatTile
          label={t("analytics.kpi.reviews")}
          value={dash(String(s.reviews.total))}
          note={nothing ? undefined : t("analytics.kpi.reviewsHint", {
            failed: s.reviews.by_status.failed ?? 0,
            skipped: s.reviews.by_status.skipped ?? 0,
          })}
        />
        <StatTile
          label={t("analytics.kpi.time")}
          value={dash(seconds(s.review_time_seconds.avg))}
          note={nothing ? undefined : t("analytics.kpi.timeHint", {
            p50: seconds(s.review_time_seconds.p50),
            p90: seconds(s.review_time_seconds.p90),
          })}
        />
        {/* What reviews cost is the payer's: the API leaves `cost_usd` out for
            anyone below owner/admin, and an absent figure is hidden, never
            drawn as $0. */}
        {s.cost_usd && (
          <StatTile
            label={t("analytics.kpi.cost")}
            // No run with a known price: "$0.00" would read as free.
            value={s.cost_usd.runs_with_cost ? money(s.cost_usd.total) : "—"}
            note={nothing ? undefined : t("analytics.kpi.costHint", {
              avg: money(s.cost_usd.avg_per_review),
              unknown: s.cost_usd.runs_with_unknown_cost,
            })}
          />
        )}
        <StatTile
          label={t("analytics.kpi.fixRate")}
          value={oc.fix_rate_pct === null ? "—" : `${oc.fix_rate_pct}%`}
          note={nothing ? undefined : t("analytics.kpi.fixRateHint", {
            fixed: oc.fixed_any, found: oc.found - oc.dismissed,
          })}
        />
      </StatTileGrid>

      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard
          className="lg:col-span-2"
          title={t("analytics.outcomesTitle")}
          description={t("analytics.outcomesDesc")}
          empty={outcomeTotal === 0}
          emptyMessage={t("analytics.noIssues")}
          summary={listed(outcome.map((g) => ({ label: t(`analytics.outcome.${g.key}`), value: g.value })))}
        >
          <OutcomeBar segments={outcome} total={outcomeTotal} />
        </ChartCard>
        <ChartCard
          title={t("analytics.reviewsPerDay")}
          empty={!hasAny(reviewsDaily)}
          emptyMessage={t("analytics.insights.noRuns")}
          summary={`${t("analytics.reviewsPerDay")}. ${perDay(reviewsDaily)}`}
        >
          <DailyBars s={s} field="reviews" />
        </ChartCard>
        <ChartCard
          title={t("analytics.findingsPerDay")}
          empty={!hasAny(findingsDaily)}
          emptyMessage={t("analytics.insights.noFindings")}
          summary={`${t("analytics.findingsPerDay")}. ${perDay(findingsDaily)}`}
        >
          <DailyBars s={s} field="findings" />
        </ChartCard>
        <ChartCard
          title={t("analytics.bySeverity")}
          description={t("analytics.bySeverityDesc", { n: totalFindings })}
          empty={totalFindings === 0}
          emptyMessage={t("analytics.insights.noFindings")}
          summary={listed(severities)}
        >
          {/* Each severity in its own colour, with its icon by the label:
              the one chart here where hue carries meaning. */}
          <HBars rows={severities} head={[t("issues.col.severity"), t("analytics.table.findings")]} />
        </ChartCard>
        <ChartCard
          title={t("analytics.byCategory")}
          description={t("analytics.byCategoryDesc")}
          empty={categories.length === 0}
          emptyMessage={t("analytics.insights.noFindings")}
          summary={listed(categories)}
        >
          <HBars rows={categories} head={[t("issues.col.category"), t("analytics.table.issues")]} />
        </ChartCard>
      </div>

      {s.cost_usd && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("analytics.costBasis")}
        </p>
      )}
    </div>
  );
}

type Segment = { key: string; value: number; color: string };

/** Found → fixed in a later commit / marked fixed by hand / open on merged
 *  PRs / still open / dismissed. */
function outcomeSegments(s: AnalyticsSummary): Segment[] {
  const oc = s.outcomes;
  const openElsewhere = Math.max(0, oc.still_open - oc.open_on_merged_prs);
  const fixedOther = Math.max(0, oc.fixed_any - oc.fixed_in_next_commits);
  return [
    { key: "fixedNext", value: oc.fixed_in_next_commits, color: "var(--color-success)" },
    { key: "fixedOther", value: fixedOther, color: "color-mix(in oklab, var(--color-success) 50%, var(--color-card))" },
    { key: "openMerged", value: oc.open_on_merged_prs, color: "var(--color-destructive)" },
    { key: "openOther", value: openElsewhere, color: "var(--color-warning)" },
    { key: "dismissed", value: oc.dismissed, color: "var(--color-input)" },
  ];
}

/** The segments as one stacked bar with a 2px surface gap between them.
 *  Every segment is also a labelled row beneath, so nothing is color-alone. */
function OutcomeBar({ segments, total }: { segments: Segment[]; total: number }) {
  const t = useT();
  return (
    <div className="space-y-3 pt-2">
      <div
        className="flex h-3 w-full gap-[2px] overflow-hidden rounded-full"
        role="img"
        aria-label={segments.map((g) => `${t(`analytics.outcome.${g.key}`)}: ${g.value}`).join(", ")}
      >
        {segments.filter((g) => g.value > 0).map((g) => (
          <div
            key={g.key}
            className="transition-[width] duration-500 ease-out-quint first:rounded-l-full last:rounded-r-full"
            style={{ width: `${(100 * g.value) / total}%`, background: g.color }}
            title={`${t(`analytics.outcome.${g.key}`)}: ${g.value}`}
          />
        ))}
      </div>
      <ul className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-5">
        {segments.map((g) => (
          <li key={g.key} className="flex items-center gap-2">
            <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-full" style={{ background: g.color }} />
            <span className="text-[var(--color-muted-foreground)]">{t(`analytics.outcome.${g.key}`)}</span>
            <span className="ml-auto font-semibold tabular-nums sm:ml-0">{g.value}</span>
          </li>
        ))}
      </ul>
      <ChartTable
        head={[t("analytics.table.outcome"), t("analytics.table.issues")]}
        rows={segments.map((g) => [t(`analytics.outcome.${g.key}`), g.value])}
      />
    </div>
  );
}

/** One series per day, a column per day of the window, zero days included. */
function DailyBars({ s, field }: { s: AnalyticsSummary; field: "reviews" | "findings" }) {
  const t = useT();
  const data = s.daily;
  const max = Math.max(1, ...data.map((d) => d[field]));
  const W = 600;
  const H = 140;
  const gap = data.length > 40 ? 1 : 2;
  const bw = Math.max(1, W / data.length - gap);
  return (
    <div>
      <svg
        viewBox={`0 0 ${W} ${H + 16}`}
        className="h-40 w-full"
        role="img"
        aria-label={t(field === "reviews" ? "analytics.reviewsPerDay" : "analytics.findingsPerDay")}
        preserveAspectRatio="none"
      >
        {/* Quarter gridlines, faint: enough to read a height against. */}
        {[0.25, 0.5, 0.75].map((r) => (
          <line key={r} x1={0} x2={W} y1={H - r * (H - 8)} y2={H - r * (H - 8)}
            stroke="var(--color-border)" strokeWidth={1} strokeDasharray="3 4" />
        ))}
        <line x1={0} x2={W} y1={H} y2={H} stroke="var(--color-border-strong)" strokeWidth={1} />
        {data.map((d, i) => {
          const h = (d[field] / max) * (H - 8);
          return (
            <g key={d.date}>
              {/* Hit target the full column height, bigger than the mark. */}
              <rect x={i * (bw + gap)} y={0} width={bw + gap} height={H} fill="transparent">
                <title>{`${formatDate(d.date)}: ${d[field]}`}</title>
              </rect>
              {d[field] > 0 && (
                <rect
                  x={i * (bw + gap)}
                  y={H - h}
                  width={bw}
                  height={h}
                  rx={Math.min(3, bw / 2)}
                  fill="var(--color-primary)"
                  fillOpacity={0.85}
                  pointerEvents="none"
                />
              )}
            </g>
          );
        })}
        <text x={0} y={H + 13} fontSize={11} fill="var(--color-muted-foreground)">
          {formatDate(data[0]?.date)}
        </text>
        <text x={W} y={H + 13} fontSize={11} textAnchor="end" fill="var(--color-muted-foreground)">
          {formatDate(data[data.length - 1]?.date)}
        </text>
      </svg>
      <div className="mt-1 text-xs tabular-nums text-[var(--color-muted-foreground)]">
        {t("analytics.peak", { n: max === 1 && !data.some((d) => d[field]) ? 0 : max })}
      </div>
      <ChartTable
        head={[t("analytics.table.date"), t(field === "reviews" ? "analytics.kpi.reviews" : "analytics.table.findings")]}
        rows={data.filter((d) => d[field] > 0).map((d) => [formatDate(d.date), d[field]])}
      />
    </div>
  );
}

/** Labelled horizontal bars — the label and the number are text, the bar is
 *  only the magnitude. */
function HBars({ rows, head }: {
  rows: Array<{ label: string; value: number; color?: string; icon?: React.ReactNode }>;
  /** The table view's columns: what a row is, and its figure. */
  head: [string, string];
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div>
      <ul className="space-y-2.5">
        {rows.map((r) => (
          <li key={r.label} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-3 text-sm">
            <span className="flex min-w-0 items-center gap-1.5 text-[var(--color-muted-foreground)]"
              style={r.color ? { color: r.color } : undefined}>
              {r.icon}
              <span className="truncate text-[var(--color-muted-foreground)]">{r.label}</span>
            </span>
            <span className="h-2 rounded-full bg-[var(--color-muted)]" title={`${r.label}: ${r.value}`}>
              <span
                className="block h-full rounded-full transition-[width] duration-500 ease-out-quint"
                style={{ width: `${(100 * r.value) / max}%`, background: r.color ?? "var(--color-primary)" }}
              />
            </span>
            <span className="text-right font-semibold tabular-nums">{r.value}</span>
          </li>
        ))}
      </ul>
      <ChartTable head={head} rows={rows.map((r) => [r.label, r.value])} />
    </div>
  );
}
