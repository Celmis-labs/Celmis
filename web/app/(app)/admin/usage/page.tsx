"use client";

/**
 * /admin/usage: Operations › Usage and cost. Where the tokens and the money
 * went, for the workspace administrators who pay for model calls.
 *
 * Reads the llm_spend ledger: totals, a bucketed series and every breakdown
 * the API offers (by surface, repository, review agent, operation, model,
 * provider, user and billing). One breakdown is on screen at a time, picked
 * from one Select; the totals, the series and the active filters stay above
 * it, because those are the context that gives its numbers a meaning.
 *
 * The point of the page is the drill-down: clicking a row pins that value as
 * a filter and BOTH reads re-run with it, so "PR review" → "which repo" →
 * "which agent" is three clicks. The view (period, granularity, measure,
 * breakdown, filters) lives in the URL (`use-usage-view.ts`), so it survives
 * a reload and can be sent as a link.
 *
 * Cost honesty: OpenRouter reports the real charge; everything else is
 * priced from LiteLLM's table, so the cost tile says what share of the
 * number is an estimate. Subscription-billed calls (Claude Code sessions)
 * cost $0 per token, which is why the share column falls back to tokens
 * when nothing in the window is metered.
 *
 * The workspace budget is moving to Settings › Workspace › Budget. Until
 * that page exists it is a read-only chip in the header that opens the form
 * in a side panel (`budget.tsx`), so the report itself has no Save button.
 */

import { useCallback, useId, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { spendApi, type SpendBucket } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { LockedState } from "@/components/ui/locked-state";
import { Select } from "@/components/ui/select";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";

import { BreakdownTable } from "./breakdown-table";
import { BudgetChip, BudgetLeaveGuard, BudgetPanel, useBudgetDraft } from "./budget";
import { FilterChips } from "./filter-chips";
import { UsageChart } from "./usage-chart";
import {
  BUCKET_LABEL, billingRow, presetLabel, surfaceRow, type RowMeta, type Translate,
} from "./usage-labels";
import {
  BUCKETS, DIMENSION_FILTER, DIMENSION_KEYS, DIMENSION_ROWS, RANGE_PRESETS,
  activeFilterKeys, callsBlocked, isEmptyWindow, queryFor, removeFilter,
  toggleFilter, withRange, type Dimension, type FilterKey, type RangePreset,
} from "./usage-logic";
import { useHydrated, useUsageFormat, useUsageView } from "./use-usage-view";

/** The eight cuts of the same window. `nullHint` says what the "—" row
 *  means in THIS cut: under "By user" it is nobody recorded, which is a
 *  different fact from "no repository" (the default footnote). */
const DIMENSION_TEXT: Record<Dimension, {
  title: string;
  description: string;
  nullHint?: string;
  labelFor?: (key: string, t: Translate) => RowMeta;
}> = {
  surface: {
    title: "admin.usage.bySurface", description: "admin.usage.bySurfaceDesc",
    nullHint: "admin.usage.nullSurface", labelFor: surfaceRow,
  },
  repo: { title: "admin.usage.byRepo", description: "admin.usage.byRepoDesc" },
  agent: { title: "admin.usage.byAgent", description: "admin.usage.byAgentDesc" },
  operation: { title: "admin.usage.byOperation", description: "admin.usage.byOperationDesc" },
  model: { title: "admin.usage.byModel", description: "admin.usage.byModelDesc" },
  provider: { title: "admin.usage.byProvider", description: "admin.usage.byProviderDesc" },
  user: { title: "admin.usage.byUser", description: "admin.usage.byUserDesc", nullHint: "admin.usage.nullUser" },
  billing: { title: "admin.usage.byBilling", description: "admin.usage.byBillingDesc", labelFor: billingRow },
};

export default function UsagePage() {
  const t = useT();
  const f = useUsageFormat();
  const token = useToken();
  const hydrated = useHydrated();
  const [view, update] = useUsageView();
  const [budgetOpen, setBudgetOpen] = useState(false);

  // What a workspace spent, and its budget, are for the people who pay for
  // it: owner or admin of THIS workspace (or a global admin). The API
  // refuses everyone else, so the reads stay off and the page says so
  // instead of drawing three 403s.
  const canManage = useCanManageWorkspace();
  const canReadSpend = canManage === true;

  // One object drives both endpoints, so the series can never be answering
  // a different question from the tables.
  const query = useMemo(() => queryFor(view), [view]);

  const summary = useQuery({
    queryKey: ["spend", "summary", query],
    queryFn: () => spendApi.summary(token!, query),
    enabled: !!token && canReadSpend && hydrated,
  });
  const series = useQuery({
    queryKey: ["spend", "daily", query, view.bucket],
    queryFn: () => spendApi.daily(token!, query, view.bucket),
    enabled: !!token && canReadSpend && hydrated,
  });
  const budget = useQuery({
    queryKey: ["spend", "budget"],
    queryFn: () => spendApi.getBudget(token!),
    enabled: !!token && canReadSpend && hydrated,
  });

  // The draft outlives the panel; the chip and the leave guard read it.
  const draft = useBudgetDraft(budget.data);
  const unsaved = draft.dirty > 0;
  // Where focus goes when the last filter chip is removed.
  const breakdownId = useId();

  const pick = useCallback(
    (key: FilterKey, value: string) => update((v) => ({ ...v, filters: toggleFilter(v.filters, key, value) })),
    [update],
  );

  const title = t("admin.usage.pageTitle");
  const tabs = <SectionTabs set="usage" />;

  if (canManage === false) {
    return (
      <PageShell width="wide">
        <PageHeader variant="current" title={title} description={t("admin.usage.description")} tabs={tabs} />
        {/* No `role`: its "Only owners and admins can open it" would repeat
            the sentence above; the default line says what to do instead. */}
        <LockedState title={title} description={t("common.spendAdminOnly")} />
      </PageShell>
    );
  }

  const s = summary.data;
  const loading = !s && !summary.isError;
  const nothing = isEmptyWindow(s);
  const dash = (v: string) => (nothing ? "—" : v);
  const filtered = activeFilterKeys(view.filters).length > 0;
  const dimText = DIMENSION_TEXT[view.by];
  const filterKey = DIMENSION_FILTER[view.by];
  const rows = s ? DIMENSION_ROWS[view.by](s) : [];

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={title}
        description={t("admin.usage.description")}
        actions={
          /* A budget that failed to load is left out rather than drawn as
             "No budget set", and its form with it: saving a form filled
             from nothing would overwrite the real cap with 0. */
          canReadSpend && !budget.isError ? (
            <BudgetChip
              budget={budget.data}
              loading={budget.isLoading}
              unsaved={unsaved}
              onOpen={() => setBudgetOpen(true)}
            />
          ) : undefined
        }
        tabs={tabs}
      />

      {callsBlocked(budget.data) && (
        <Callout
          variant="soft"
          tone="danger"
          action={
            <Button variant="ghost" size="sm" onClick={() => setBudgetOpen(true)}>
              {t("admin.usage.editBudget")}
            </Button>
          }
        >
          {t("admin.usage.overCapBlocked")}
        </Callout>
      )}

      {/* The controls that decide every number, in their own row under the
          header so the title never gives up its width to them; the active
          filters share the row and wrap under it when there is no room. */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <PeriodControls
          range={view.range}
          since={view.since}
          until={view.until}
          bucket={view.bucket}
          onRange={(r) => update((v) => withRange(v, r))}
          onSince={(d) => update((v) => ({ ...v, since: d }))}
          onUntil={(d) => update((v) => ({ ...v, until: d }))}
          onBucket={(b) => update((v) => ({ ...v, bucket: b }))}
        />
        <FilterChips
          className="min-w-0 flex-1 basis-80"
          filters={view.filters}
          onRemove={(k) => update((v) => ({ ...v, filters: removeFilter(v.filters, k) }))}
          onClear={() => update((v) => ({ ...v, filters: {} }))}
          fallbackFocusId={breakdownId}
        />
      </div>

      {summary.isError ? (
        <ErrorState
          error={summary.error}
          onRetry={() => void summary.refetch()}
          retrying={summary.isFetching}
        />
      ) : (
        <>
          <StatTileGrid>
            <StatTile
              label={t("admin.usage.totalCost")}
              loading={loading}
              value={s ? dash(f.usd(s.cost_usd)) : "—"}
              note={s && !nothing
                ? (s.estimated_share_pct > 0
                  ? t("admin.usage.estimatedShare", { pct: s.estimated_share_pct })
                  : t("admin.usage.actualCost"))
                : undefined}
            />
            <StatTile
              label={t("admin.usage.calls")}
              loading={loading}
              value={s ? dash(f.int(s.calls)) : "—"}
              note={s && s.subscription_calls > 0
                ? t("admin.usage.subscriptionCalls", { n: f.int(s.subscription_calls) })
                : undefined}
            />
            <StatTile
              label={t("admin.usage.tokensIn")}
              loading={loading}
              value={s ? dash(f.int(s.tokens_in)) : "—"}
              note={s && !nothing ? t("admin.usage.cachedShare", { pct: s.cache_hit_pct }) : undefined}
            />
            <StatTile
              label={t("admin.usage.tokensOut")}
              loading={loading}
              value={s ? dash(f.int(s.tokens_out)) : "—"}
              note={s && s.cached_tokens_in > 0
                ? t("admin.usage.cachedTotal", { cached: f.int(s.cached_tokens_in) })
                : undefined}
            />
          </StatTileGrid>

          <UsageChart
            points={series.data ?? []}
            bucket={view.bucket}
            metric={view.metric}
            onMetric={(m) => update((v) => ({ ...v, metric: m }))}
            loading={loading || series.isPending}
            error={series.error ?? undefined}
            onRetry={() => void series.refetch()}
            empty={nothing}
            emptyMessage={t(filtered ? "admin.usage.noCallsFiltered" : "admin.usage.noCallsPeriod")}
            windowText={s ? `${f.dateTime(s.since)} → ${f.dateTime(s.until)}` : undefined}
          />

          <section aria-label={t("admin.usage.dimension")} className="space-y-3">
            <BreakdownPicker
              id={breakdownId}
              value={view.by}
              onChange={(d) => update((v) => ({ ...v, by: d }))}
              hint={(d) => {
                if (!s) return undefined;
                const n = f.int(DIMENSION_ROWS[d](s).length);
                const key = DIMENSION_FILTER[d];
                // This cut is narrowing the page even while another is read.
                return key && view.filters[key] ? `${n} · ${t("admin.usage.filterActive")}` : n;
              }}
              rowCount={s ? rows.length : undefined}
              showAll={view.all}
              onShowAll={() => update((v) => ({ ...v, all: !v.all }))}
            />
            <p className="text-sm text-[var(--color-muted-foreground)]">
              {t(dimText.description)}
              {filterKey && <> {t("admin.usage.clickToFilter")}</>}
            </p>
            <BreakdownTable
              label={t(dimText.title)}
              rows={rows}
              summary={s}
              loading={loading}
              filterKey={filterKey}
              active={filterKey ? view.filters[filterKey] : undefined}
              onPick={filterKey ? pick : undefined}
              labelFor={dimText.labelFor ? (k) => dimText.labelFor!(k, t) : undefined}
              nullHintKey={dimText.nullHint}
            />
          </section>
        </>
      )}

      <BudgetLeaveGuard active={unsaved && !budgetOpen} />
      {canReadSpend && budget.data && (
        <BudgetPanel
          open={budgetOpen}
          onClose={() => setBudgetOpen(false)}
          budget={budget.data}
          draft={draft}
        />
      )}
    </PageShell>
  );
}

/** The period (presets and a custom from–to) and the series granularity,
 *  in the header: they decide every number on the page. */
function PeriodControls({
  range, since, until, bucket, onRange, onSince, onUntil, onBucket,
}: {
  range: RangePreset;
  since: string;
  until: string;
  bucket: SpendBucket;
  onRange: (r: RangePreset) => void;
  onSince: (d: string) => void;
  onUntil: (d: string) => void;
  onBucket: (b: SpendBucket) => void;
}) {
  const t = useT();
  const id = useId();
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Label htmlFor={`${id}-range`} className="sr-only">{t("admin.usage.period")}</Label>
      <Select
        id={`${id}-range`}
        className="w-36"
        value={range}
        onChange={(v) => onRange(v as RangePreset)}
        options={RANGE_PRESETS.map((p) => ({ value: p, label: presetLabel(p, t) }))}
      />
      {range === "custom" && (
        <>
          <Label htmlFor={`${id}-since`} className="sr-only">{t("admin.usage.since")}</Label>
          <Input
            id={`${id}-since`}
            type="date"
            className="w-40"
            value={since}
            max={until || undefined}
            onChange={(e) => onSince(e.target.value)}
          />
          <span aria-hidden className="text-sm text-[var(--color-muted-foreground)]">–</span>
          <Label htmlFor={`${id}-until`} className="sr-only">{t("admin.usage.until")}</Label>
          <Input
            id={`${id}-until`}
            type="date"
            className="w-40"
            value={until}
            min={since || undefined}
            onChange={(e) => onUntil(e.target.value)}
          />
        </>
      )}
      <Label htmlFor={`${id}-bucket`} className="sr-only">{t("admin.usage.bucket")}</Label>
      <Select
        id={`${id}-bucket`}
        className="w-32"
        value={bucket}
        onChange={(v) => onBucket(v as SpendBucket)}
        options={BUCKETS.map((b) => ({ value: b, label: t(BUCKET_LABEL[b]) }))}
      />
    </div>
  );
}

/** "Breakdown [By surface ▾]", the eight cuts as one Select, with the row
 *  count and the way past the server's top 50. */
function BreakdownPicker({
  id, value, onChange, hint, rowCount, showAll, onShowAll,
}: {
  /** Lands on the Select's trigger. */
  id: string;
  value: Dimension;
  onChange: (d: Dimension) => void;
  hint: (d: Dimension) => string | undefined;
  rowCount?: number;
  showAll: boolean;
  onShowAll: () => void;
}) {
  const t = useT();
  const f = useUsageFormat();
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor={id} className="text-sm font-medium">{t("admin.usage.dimension")}</Label>
        <Select
          id={id}
          className="w-56"
          value={value}
          onChange={(v) => onChange(v as Dimension)}
          options={DIMENSION_KEYS.map((d) => ({ value: d, label: t(DIMENSION_TEXT[d].title), hint: hint(d) }))}
        />
      </div>
      <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-muted-foreground)]">
        {rowCount !== undefined && rowCount > 0 && (
          <span className="tabular-nums">{t("admin.usage.rowCount", { n: f.int(rowCount) })}</span>
        )}
        {/* The table shows the server's top 50: right for reading, wrong
            for hunting, since a repository ranked 51st could not be
            clicked into existence at all. */}
        <Button variant="link" size="xs" className="min-h-6" onClick={onShowAll}>
          {showAll ? t("admin.usage.showTop") : t("admin.usage.showAll")}
        </Button>
      </div>
    </div>
  );
}
