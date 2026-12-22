"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * /productivity — how fast pull requests move from first commit to
 * production, and how stable the releases are: cycle time split into coding,
 * pickup and review, the four DORA figures, PR size, throughput, and who does
 * the work.
 *
 * Enterprise: rendered by the AGPL route `app/(app)/productivity/page.tsx`
 * only when /api/capabilities does not report `productivity` off — the API
 * mounts these endpoints under the same licence feature as /analytics.
 *
 * Owner or admin only (it names people and holds the sync settings). The API
 * refuses everyone else; the hook below only decides what to draw.
 *
 * This is the Delivery view of Insights; Reviews is /analytics. The period and
 * the filters live in the URL, so a view can be linked and survives Back.
 * With nothing to show (no repository measured, or a quiet period) the page
 * keeps its shape: tiles read "—", charts keep their frames with a sentence,
 * and the action that fixes it is in the empty state.
 *
 * Every figure comes with the same figure for the previous equal period, and
 * is a median (with p75/p90 in the hint): a mean of cycle times is a number
 * about the slowest PR. Medians of fewer than three PRs are not shown per
 * person. Where the data is partial (history still loading, PRs not read in
 * detail yet) the page says so rather than showing a smaller truth.
 */

import { Suspense, useId, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDownRightIcon, ArrowUpRightIcon, ExternalLinkIcon, GaugeIcon } from "lucide-react";

import { PageShell } from "@/components/page-shell";
import { ChartCard } from "@/components/chart-card";
import { buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar } from "@/components/ui/filter-bar";
import { InlineHelp } from "@/components/ui/inline-help";
import { LockedState } from "@/components/ui/locked-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatTile, StatTileGrid, type StatTone } from "@/components/ui/stat-tile";
import { StatusPill } from "@/components/ui/status";
import {
  DeployTimeline, LineSeries, SizeBars, StackedBars, duration, type Series,
} from "@/ee/analytics/productivity-charts";
import {
  productivityApi, type Band, type Figure, type ProductivityDeveloper, type ProductivityFilters,
  type ProductivityOverview, type ProductivityPr, type ProductivityWindow,
} from "@/ee/analytics/productivity-api";
import { InsightsHeader, InsightsToolbar } from "@/ee/analytics/insights-frame";
import { anyNumber, anyPositive, resolvePeriod } from "@/ee/analytics/insights-logic";
import { SyncPanel, useSyncOverview } from "@/ee/analytics/productivity-sync";
import { formatDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { useToken } from "@/lib/use-token";

// Stable empty lists: a new [] each render would make the table re-sync its rows every time.
const NO_PRS: ProductivityPr[] = [];
const NO_DEVELOPERS: ProductivityDeveloper[] = [];

const SORTS = ["cycle", "size", "pickup", "review"] as const;
type Sort = (typeof SORTS)[number];

/** How the DORA band reads on a tile: the word carries it, the tone repeats it. */
const BAND_TONE: Record<Band, StatTone> = {
  elite: "success", high: "success", medium: "warning", low: "danger",
};

/** The period and the four filters, kept in the URL. */
const PERIOD = { days: {} } as const;
const FILTERS = { repo: {}, group: {}, author: {}, target: {} } as const;

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);
const lines = (v: number | null | undefined) => (v === null || v === undefined ? "—" : String(Math.round(v)));
const perWeek = (v: number | null | undefined) => (v === null || v === undefined ? "—" : (v < 10 ? v.toFixed(1) : String(Math.round(v))));

export function ProductivityView() {
  // useSearchParams (inside useUrlFilters) needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <DeliveryInsights />
    </Suspense>
  );
}

function DeliveryInsights() {
  const t = useT();
  const token = useToken();
  // Owner or admin only, as the API enforces: the page is not a lead's view,
  // it lists people and holds the sync settings.
  const allowed = useCanManageWorkspace();
  const period = useUrlFilters(PERIOD);
  const narrow = useUrlFilters(FILTERS);
  const days = resolvePeriod(period.values.days as string, "delivery") as ProductivityWindow;
  const { repo, group, author, target } = narrow.values as Record<keyof typeof FILTERS, string>;
  const filters = useMemo<ProductivityFilters>(
    () => ({ repo: repo || undefined, group: group || undefined, author: author || undefined, target: target || undefined }),
    [repo, group, author, target],
  );
  const [sort, setSort] = useState<Sort>("cycle");
  const on = !!token && allowed === true;

  const options = useQuery({
    queryKey: ["productivity", "filters"],
    queryFn: () => productivityApi.filters(token!),
    enabled: on,
  });
  const sync = useSyncOverview(on);
  const overview = useQuery({
    queryKey: ["productivity", "overview", days, filters],
    queryFn: () => productivityApi.overview(token!, days, filters),
    enabled: on,
  });

  const noRepos = !!sync.data && !sync.data.any_enabled;
  const syncing = !!sync.data?.repos.some((r) => r.enabled && r.status?.running);

  return (
    <PageShell width="wide">
      <InsightsHeader
        view="delivery"
        status={allowed === true && syncing ? <StatusPill status="running" label={t("productivity.sync.running")} /> : undefined}
      />

      {allowed === undefined && <Tiles loading />}

      {allowed === false && (
        <LockedState
          title={t("productivity.forbiddenTitle")}
          description={t("analytics.insights.measuresDelivery")}
          role={t("analytics.insights.roleDelivery")}
        />
      )}

      {allowed === true && (
        <div className="space-y-6">
          <InsightsToolbar view="delivery" days={days} onDays={(n) => period.set({ days: String(n) })}>
            {!noRepos && (
              <FilterBar
                onClearAll={narrow.clear}
                filters={[
                  {
                    id: "repo", label: t("productivity.filter.repo"), allLabel: t("productivity.filter.allRepos"),
                    value: repo, onChange: (v) => narrow.set({ repo: v }),
                    options: (options.data?.repos ?? []).map((r) => ({ value: r.repo, label: r.repo })),
                  },
                  {
                    id: "group", label: t("productivity.filter.group"), allLabel: t("productivity.filter.allGroups"),
                    value: group, onChange: (v) => narrow.set({ group: v }),
                    options: (options.data?.groups ?? []).map((g) => ({ value: g, label: g })),
                  },
                  {
                    id: "author", label: t("productivity.filter.author"), allLabel: t("productivity.filter.allAuthors"),
                    value: author, onChange: (v) => narrow.set({ author: v }),
                    options: (options.data?.authors ?? []).map((a) => ({ value: a.key, label: a.name })),
                  },
                  {
                    id: "target", label: t("productivity.filter.target"), allLabel: t("productivity.filter.allTargets"),
                    value: target, onChange: (v) => narrow.set({ target: v }),
                    options: (options.data?.targets ?? []).map((b) => ({ value: b, label: b })),
                  },
                ]}
              />
            )}
          </InsightsToolbar>

          <DataNotes sync={sync.data} />

          {noRepos && (
            <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] shadow-[var(--shadow-xs)]">
              <EmptyState
                variant="first-use"
                title={t("productivity.setupTitle")}
                description={t("productivity.insights.firstUse")}
                action={<a href="#data-sources" className={buttonVariants()}>{t("productivity.insights.choose")}</a>}
              />
            </div>
          )}

          {overview.isError ? (
            <ErrorState error={overview.error} onRetry={() => overview.refetch()} retrying={overview.isFetching} />
          ) : (
            <Dashboard o={overview.data} days={days} nothing={noRepos} />
          )}

          {!noRepos && <PrTable days={days} filters={filters} sort={sort} onSort={setSort} />}
          {!noRepos && <DeveloperTable days={days} filters={filters} />}

          {/* The source block: it moves to Review settings later and keeps
              working here until then. The note does not link there: Review
              settings has no Data sources section yet, so a link would open
              its General section. */}
          <section id="data-sources" tabIndex={-1} aria-label={t("productivity.sync.title")} className="scroll-mt-16 space-y-2 outline-none">
            <SyncPanel sync={sync.data} />
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("productivity.insights.movingLater")}</p>
          </section>
        </div>
      )}
    </PageShell>
  );
}

// ─── notices ─────────────────────────────────────────────────────────

function DataNotes({ sync }: { sync: ReturnType<typeof useSyncOverview>["data"] }) {
  const t = useT();
  if (!sync) return null;
  const done = sync.repos.reduce((a, r) => a + (r.enabled ? r.status?.prs_detailed ?? 0 : 0), 0);
  const total = sync.repos.reduce((a, r) => a + (r.enabled ? r.status?.prs_total ?? 0 : 0), 0);
  const limited = sync.rate_limited_until && new Date(sync.rate_limited_until) > new Date();
  return (
    <>
      {sync.backfilling && sync.any_enabled && (
        <Callout tone="info">{t("productivity.sync.backfilling", { done, total })}</Callout>
      )}
      {limited && <Callout tone="warning">{t("productivity.sync.limitedUntil", { when: formatDate(sync.rate_limited_until) })}</Callout>}
    </>
  );
}

// ─── the dashboard ───────────────────────────────────────────────────

type Tone = "up" | "down" | "none";

/** The change against the previous period. `good` says which direction is the better one. */
function Delta({ f, good }: { f: Figure; good: Tone }) {
  const t = useT();
  if (f.delta === null || f.delta === undefined) return null;
  const rounded = Math.round(f.delta * 100);
  if (rounded === 0) return <span className="text-xs text-[var(--color-muted-foreground)]">±0%</span>;
  const up = rounded > 0;
  const better = good === "none" ? null : (good === "up") === up;
  const color = better === null ? "text-[var(--color-muted-foreground)]"
    : better ? "text-[var(--color-success)]" : "text-[var(--color-destructive)]";
  const Icon = up ? ArrowUpRightIcon : ArrowDownRightIcon;
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-medium tabular-nums ${color}`}>
      <Icon className="size-3.5" aria-hidden />
      {`${up ? "+" : "−"}${Math.abs(rounded)}%`}
      <span className="sr-only">{t("productivity.vsPrevious")}</span>
      {/* Better or worse is the colour; said in words too. */}
      {better !== null && <span className="sr-only">{`, ${t(better ? "productivity.deltaBetter" : "productivity.deltaWorse")}`}</span>}
    </span>
  );
}

/** The eight tiles as "—" frames: loading, or nothing to measure. */
function Tiles({ loading }: { loading: boolean }) {
  const t = useT();
  const first = ["cycle", "lead", "deploys", "cfr"] as const;
  const second = ["recover", "merged", "size", "implementation"] as const;
  return (
    <div className="space-y-4">
      {[first, second].map((row, i) => (
        <StatTileGrid key={i}>
          {row.map((k) => <StatTile key={k} label={t(`productivity.kpi.${k}`)} value="—" loading={loading} />)}
        </StatTileGrid>
      ))}
    </div>
  );
}

/** One tile: the figure, its change against the previous period, and the
 *  band word where the figure has one. */
function Kpi({ label, value, hint, delta, good, band }: {
  label: string; value: string; hint?: string; delta?: Figure; good: Tone; band?: Band | null;
}) {
  const t = useT();
  return (
    <StatTile
      label={label}
      value={value}
      tone={band ? BAND_TONE[band] : "neutral"}
      status={band ? { icon: GaugeIcon, word: t("productivity.band", { band: t(`productivity.band.${band}`) }) } : undefined}
      note={(delta || hint) && (
        <span className="inline-flex flex-wrap items-center gap-x-2">
          {delta && <Delta f={delta} good={good} />}
          {hint}
        </span>
      )}
    />
  );
}

function Dashboard({ o, days, nothing: noRepos }: { o: ProductivityOverview | undefined; days: number; nothing: boolean }) {
  const t = useT();
  const loading = !o && !noRepos;
  const quiet = !!o && o.kpis.merged_prs.value === 0 && o.kpis.deploy_frequency.total === 0 && o.kpis.opened_prs.value === 0;
  // No repository measured, or a period with nothing in it: the same frames,
  // each saying which of the two it is. With no repository switched on there
  // is no period to speak of: "nothing in the last 30 days" would read as a
  // measured result.
  const nothing = noRepos || quiet;
  const emptyMessage = t(noRepos ? "productivity.insights.notMeasured" : "productivity.emptyShort");

  const cycleSeries: Series[] = [
    { key: "coding", label: t("productivity.coding"), color: "var(--color-info)" },
    { key: "pickup", label: t("productivity.pickup"), color: "var(--color-warning)" },
    { key: "review", label: t("productivity.review"), color: "var(--color-primary)" },
  ];
  const flowSeries: Series[] = [
    { key: "opened", label: t("productivity.opened"), color: "var(--color-info)" },
    { key: "merged", label: t("productivity.merged"), color: "var(--color-primary)" },
    { key: "declined", label: t("productivity.declined"), color: "var(--color-muted-foreground)" },
  ];
  const deploySeries: Series[] = [
    { key: "ok", label: t("productivity.deployOk"), color: "var(--color-primary)" },
    { key: "failed", label: t("productivity.deployFailed"), color: "var(--color-destructive)" },
  ];

  if (!o || nothing) {
    return (
      <div className="space-y-6">
        <Tiles loading={loading} />
        {quiet && !noRepos && <p className="text-sm text-[var(--color-muted-foreground)]">{t("productivity.emptyDesc", { n: days })}</p>}
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartCard title={t("productivity.chart.cycle")} description={t("productivity.chart.cycleDesc")} loading={loading} empty emptyMessage={emptyMessage} />
          <ChartCard title={t("productivity.chart.flow")} description={t("productivity.chart.flowDesc")} loading={loading} empty emptyMessage={emptyMessage} />
          <ChartCard title={t("productivity.chart.deploys")} description={t("productivity.chart.deploysDesc")} loading={loading} empty emptyMessage={emptyMessage} />
          <ChartCard title={t("productivity.chart.size")} description={t("productivity.chart.sizeDesc")} loading={loading} empty emptyMessage={emptyMessage} />
        </div>
      </div>
    );
  }

  const k = o.kpis;
  const impl = k.implementation_rate;
  const b = o.breakdown;
  const percentiles = (f: Figure) => t("productivity.hint.percentiles", { p75: duration(f.p75), p90: duration(f.p90), n: f.n ?? 0 });
  const sum = (key: string) => o.series.throughput.reduce((a, r) => a + (r[key as "opened"] ?? 0), 0);
  const failedDeploys = o.deployments.filter((d) => d.failed).length;

  return (
    <div className="space-y-6">
      {(o.truncated || o.previous_incomplete || b.not_enriched > 0 || b.merged_without_review > 0) && (
        <Callout tone="info">
          <ul className="space-y-0.5">
            {o.truncated && <li>{t("productivity.note.truncated")}</li>}
            {o.previous_incomplete && o.covered_from && (
              <li>{t("productivity.note.previousIncomplete", { date: o.covered_from.slice(0, 10) })}</li>
            )}
            {b.not_enriched > 0 && <li>{t("productivity.note.notEnriched", { n: b.not_enriched })}</li>}
            {b.merged_without_review > 0 && <li>{t("productivity.note.noReview", { n: b.merged_without_review })}</li>}
          </ul>
        </Callout>
      )}

      <div className="space-y-4">
        <StatTileGrid>
          <Kpi label={t("productivity.kpi.cycle")} value={duration(k.cycle_time.value)} delta={k.cycle_time} good="down"
            hint={percentiles(k.cycle_time)} />
          <Kpi label={t("productivity.kpi.lead")} value={duration(k.lead_time.value)} delta={k.lead_time} good="down"
            band={k.lead_time.band}
            hint={k.lead_time.undeployed_merged ? t("productivity.hint.undeployed", { n: k.lead_time.undeployed_merged }) : percentiles(k.lead_time)} />
          <Kpi label={t("productivity.kpi.deploys")} value={perWeek(k.deploy_frequency.value)} delta={k.deploy_frequency} good="up"
            band={k.deploy_frequency.band}
            hint={t("productivity.hint.deploys", { n: k.deploy_frequency.total, days: o.days })} />
          <Kpi label={t("productivity.kpi.cfr")} value={pct(k.change_failure_rate.value)} delta={k.change_failure_rate} good="down"
            band={k.change_failure_rate.band}
            hint={t("productivity.hint.cfr", {
              failed: k.change_failure_rate.failed, settled: k.change_failure_rate.settled, recent: k.change_failure_rate.unsettled,
            })} />
        </StatTileGrid>
        <StatTileGrid>
          <Kpi label={t("productivity.kpi.recover")} value={duration(k.time_to_recover.value)} delta={k.time_to_recover} good="down"
            band={k.time_to_recover.band} hint={percentiles(k.time_to_recover)} />
          <Kpi label={t("productivity.kpi.merged")} value={String(k.merged_prs.value ?? 0)} delta={k.merged_prs} good="up"
            hint={t("productivity.hint.opened", { n: k.opened_prs.value ?? 0 })} />
          <Kpi label={t("productivity.kpi.size")} value={lines(k.pr_size.value)} delta={k.pr_size} good="down"
            hint={t("productivity.hint.size", { p90: lines(k.pr_size.p90) })} />
          <Kpi label={t("productivity.kpi.implementation")}
            value={impl.available ? pct(impl.value) : "—"} delta={impl.available ? impl : undefined} good="up"
            hint={impl.available
              ? t("productivity.hint.implementation", { taken: impl.implemented, notTaken: impl.unimplemented })
              : t("productivity.hint.implementationOff")} />
        </StatTileGrid>
      </div>

      <InlineHelp question={t("productivity.def.question")}>
        <dl className="mt-1 grid gap-x-6 gap-y-2 sm:grid-cols-2">
          {(["cycle", "lead", "deploys", "cfr", "recover", "merged", "size", "implementation"] as const).map((key) => (
            <div key={key}>
              <dt className="font-medium">{t(`productivity.kpi.${key}`)}</dt>
              <dd className="text-[var(--color-muted-foreground)]">{t(`productivity.def.${key}`)}</dd>
            </div>
          ))}
        </dl>
      </InlineHelp>

      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard
          title={t("productivity.chart.cycle")} description={t("productivity.chart.cycleDesc")}
          empty={!anyPositive(o.series.cycle, ["coding", "pickup", "review"])} emptyMessage={emptyMessage}
          summary={`${t("productivity.kpi.cycle")} ${duration(k.cycle_time.value)}. ${t("productivity.coding")} ${duration(b.coding.value)}, ${t("productivity.pickup")} ${duration(b.pickup.value)}, ${t("productivity.review")} ${duration(b.review.value)}.`}
        >
          <StackedBars rows={o.series.cycle} series={cycleSeries} label={t("productivity.chart.cycle")} />
        </ChartCard>
        <ChartCard
          title={t("productivity.chart.flow")} description={t("productivity.chart.flowDesc")}
          empty={!anyPositive(o.series.throughput, ["opened", "merged", "declined"])} emptyMessage={emptyMessage}
          summary={`${t("productivity.opened")} ${sum("opened")}, ${t("productivity.merged")} ${sum("merged")}, ${t("productivity.declined")} ${sum("declined")}.`}
        >
          <LineSeries rows={o.series.throughput} series={flowSeries} label={t("productivity.chart.flow")} />
        </ChartCard>
        <ChartCard
          title={t("productivity.chart.deploys")} description={t("productivity.chart.deploysDesc")}
          empty={o.deployments.length === 0} emptyMessage={emptyMessage}
          summary={`${t("productivity.hint.deploys", { n: o.deployments.length, days: o.days })}. ${t("productivity.deployFailed")}: ${failedDeploys}.`}
        >
          <DeployTimeline rows={o.deployments} from={o.from} to={o.to} label={t("productivity.chart.deploys")}
            legend={deploySeries} tableHead={[t("productivity.col.when"), t("productivity.col.repo")]} />
        </ChartCard>
        <ChartCard
          title={t("productivity.chart.size")} description={t("productivity.chart.sizeDesc")}
          empty={!anyPositive(o.size_histogram, ["count"])} emptyMessage={emptyMessage}
          summary={o.size_histogram.map((r) => `${r.bucket.toUpperCase()}: ${t("productivity.chart.sizeCaption", { count: r.count, cycle: duration(r.cycle_p50) })}`).join("; ")}
        >
          <SizeBars rows={o.size_histogram}
            caption={(count, cycle) => t("productivity.chart.sizeCaption", { count, cycle })}
            tableHead={[t("productivity.col.bucket"), t("productivity.col.prs"), t("productivity.col.median")]} />
        </ChartCard>
        {impl.available && (
          <ChartCard
            title={t("productivity.chart.implementation")} description={t("productivity.chart.implementationDesc")}
            empty={!anyNumber(impl.series, ["rate"])} emptyMessage={emptyMessage}
            summary={`${t("productivity.kpi.implementation")} ${pct(impl.value)}. ${t("productivity.hint.implementation", { taken: impl.implemented, notTaken: impl.unimplemented })}.`}
          >
            <LineSeries rows={impl.series}
              series={[{ key: "rate", label: t("productivity.kpi.implementation"), color: "var(--color-primary)" }]}
              label={t("productivity.chart.implementation")} format={pct} />
          </ChartCard>
        )}
      </div>
    </div>
  );
}

// ─── tables ──────────────────────────────────────────────────────────

/** A heading over a table: the title, one line under it, and the control that
 *  belongs to the table at the right. */
function TableSection({ title, description, control, children }: {
  title: string; description: string; control?: React.ReactNode; children: React.ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="space-y-2">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 id={id} className="text-base font-semibold tracking-tight">{title}</h2>
          <p className="text-sm text-[var(--color-muted-foreground)]">{description}</p>
        </div>
        {control}
      </div>
      {children}
    </section>
  );
}

function PrTable({ days, filters, sort, onSort }: {
  days: ProductivityWindow; filters: ProductivityFilters; sort: Sort; onSort: (s: Sort) => void;
}) {
  const t = useT();
  const token = useToken();
  const query = useQuery({
    queryKey: ["productivity", "prs", days, sort, filters],
    queryFn: () => productivityApi.prs(token!, days, sort, filters),
    enabled: !!token,
  });
  const title = (p: ProductivityPr) => p.title || `#${p.number}`;
  const columns: DataTableColumn<ProductivityPr>[] = [
    {
      id: "pr", header: t("productivity.col.pr"), priority: 1, className: "max-w-[28rem]",
      cell: (p) => (
        <>
          <div className="flex items-center gap-1.5">
            {p.url ? (
              <a href={p.url} target="_blank" rel="noopener noreferrer"
                className="inline-flex min-w-0 items-center gap-1 rounded hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
                <span className="truncate">{title(p)}</span>
                <ExternalLinkIcon className="size-3 shrink-0 text-[var(--color-muted-foreground)]" aria-hidden />
              </a>
            ) : <span className="truncate">{title(p)}</span>}
          </div>
          <div className="truncate text-xs text-[var(--color-muted-foreground)]">{p.repo} #{p.number} · {formatDate(p.merged_at)}</div>
        </>
      ),
    },
    { id: "author", header: t("productivity.col.author"), priority: 2, cell: (p) => p.author ?? "—" },
    { id: "coding", header: t("productivity.coding"), priority: 4, numeric: true, cell: (p) => duration(p.coding) },
    { id: "pickup", header: t("productivity.pickup"), priority: 5, numeric: true, cell: (p) => (p.reviewed ? duration(p.pickup) : "—") },
    { id: "review", header: t("productivity.review"), priority: 6, numeric: true, cell: (p) => (p.reviewed ? duration(p.review) : "—") },
    { id: "cycle", header: t("productivity.col.cycle"), priority: 3, numeric: true, cell: (p) => <span className="font-medium">{duration(p.cycle)}</span> },
    { id: "lines", header: t("productivity.col.size"), priority: 7, numeric: true, cell: (p) => lines(p.lines) },
  ];
  return (
    <TableSection
      title={t("productivity.prs.title")}
      description={t("productivity.prs.desc")}
      control={(
        <SegmentedControl
          label={t("productivity.prs.sort")}
          size="sm"
          value={sort}
          onValueChange={(v) => onSort(v as Sort)}
          segments={SORTS.map((s) => ({ value: s, label: t(`productivity.sort.${s}`) }))}
        />
      )}
    >
      <DataTable
        label={t("productivity.prs.title")}
        columns={columns}
        rows={query.data?.prs ?? NO_PRS}
        rowId={(p) => `${p.provider}:${p.repo}:${p.number}`}
        rowLabel={title}
        // The title cell already says "repo #number · merged": the meta line
        // carries only the figures, each with its name.
        cardMeta={(p) => [
          `${t("productivity.col.cycle")} ${duration(p.cycle)}`,
          `${t("productivity.coding")} ${duration(p.coding)}`,
          `${t("productivity.pickup")} ${p.reviewed ? duration(p.pickup) : "—"}`,
          `${t("productivity.review")} ${p.reviewed ? duration(p.review) : "—"}`,
          `${t("productivity.col.size")} ${lines(p.lines)}`,
        ]}
        loading={query.isPending}
        loadingDelayMs={300}
        error={query.isError ? <ErrorState error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching} className="py-6" /> : undefined}
        empty={<EmptyState variant="compact" title={t("productivity.emptyShort")} />}
        skeletonRows={4}
      />
    </TableSection>
  );
}

function DeveloperTable({ days, filters }: { days: ProductivityWindow; filters: ProductivityFilters }) {
  const t = useT();
  const token = useToken();
  const query = useQuery({
    queryKey: ["productivity", "developers", days, filters.repo, filters.group, filters.target],
    queryFn: () => productivityApi.developers(token!, days, filters),
    enabled: !!token,
  });
  const columns: DataTableColumn<ProductivityDeveloper>[] = [
    { id: "person", header: t("productivity.col.person"), priority: 1, cell: (d) => d.name },
    // On a phone every figure goes into the meta line with its name: as the
    // card's second line the merged count was a bare number under the person.
    { id: "merged", header: t("productivity.col.merged"), priority: 2, numeric: true, cards: "hide", cell: (d) => d.prs_merged },
    { id: "lines", header: t("productivity.col.lines"), priority: 3, numeric: true, cards: "hide", cell: (d) => d.lines || "—" },
    { id: "median", header: t("productivity.col.median"), priority: 4, numeric: true, cards: "hide", cell: (d) => duration(d.cycle_p50) },
    { id: "reviews", header: t("productivity.col.reviews"), priority: 5, numeric: true, cards: "hide", cell: (d) => d.reviews_given },
    { id: "comments", header: t("productivity.col.comments"), priority: 6, numeric: true, cards: "hide", cell: (d) => d.comments_given },
  ];
  return (
    <TableSection title={t("productivity.devs.title")} description={t("productivity.devs.desc")}>
      <DataTable
        label={t("productivity.devs.title")}
        columns={columns}
        rows={query.data?.developers ?? NO_DEVELOPERS}
        rowId={(d) => d.key}
        rowLabel={(d) => d.name}
        cardMeta={(d) => [
          `${t("productivity.col.merged")} ${d.prs_merged}`,
          `${t("productivity.col.lines")} ${d.lines || "—"}`,
          `${t("productivity.col.median")} ${duration(d.cycle_p50)}`,
          `${t("productivity.col.reviews")} ${d.reviews_given}`,
          `${t("productivity.col.comments")} ${d.comments_given}`,
        ]}
        loading={query.isPending}
        loadingDelayMs={300}
        error={query.isError ? <ErrorState error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching} className="py-6" /> : undefined}
        empty={<EmptyState variant="compact" title={t("productivity.emptyShort")} />}
        skeletonRows={4}
      />
      {query.data && query.data.developers.length > 0 && (
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("productivity.devs.smallSample", { n: query.data.min_sample })}</p>
      )}
    </TableSection>
  );
}
