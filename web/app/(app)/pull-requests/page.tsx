"use client";

/**
 * /pull-requests — the pull requests Celmis reviewed, and what became of them.
 *
 * A row per PR (not per run): how the last review went and why, how many
 * suggestions it carries by severity, how often it was reviewed, and whether
 * it was merged or closed (the state comes from the provider's webhook). The
 * three tiles filter the table; the filters and the open row live in the URL.
 * A row opens a side panel with the PR's facts, Pause / Resume and its
 * reviews with their stages.
 */

import { Suspense, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  CircleAlertIcon, ExternalLinkIcon, HandIcon, PauseIcon, PlayIcon, PanelRightOpenIcon,
} from "lucide-react";

import {
  pullRequestsApi,
  type PullRequestBucket,
  type ReviewedPullRequest,
} from "@/lib/api";
import { clampedOffset } from "@/lib/paging";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDate, formatDateTime } from "@/lib/format";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { NoReviewsYetHint } from "@/components/repo-webhook";
import { Tag } from "@/components/ui/badge";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { SidePanel } from "@/components/ui/side-panel";
import { StatTile } from "@/components/ui/stat-tile";
import { SEVERITIES, SeverityCounts, StatusPill, toRunStatus, type Severity } from "@/components/ui/status";

import { PrPanelBody, PrPanelFooter, PrResultPill } from "./_components/pr-panel";
import {
  PR_FILTER_SCHEMA, branchLabel, canPause, lastReviewKind, neighbour, tileValue, toBucket, toPrNumber,
} from "./_components/pr-logic";
import { usePauseChange } from "./_components/use-pause";
import { useSearchText } from "./_components/use-search-text";

const PAGE = 50;

export default function PullRequestsPage() {
  // The filters are read from the URL, which Next wants under a boundary.
  return (
    <Suspense fallback={null}>
      <PullRequests />
    </Suspense>
  );
}

function PullRequests() {
  const t = useT();
  const token = useToken();
  const { values, set, clear } = useUrlFilters(PR_FILTER_SCHEMA);
  const [openId, setOpenId] = useUrlParam("open");
  const [offset, setOffset] = useState(0);
  const change = usePauseChange();

  const q = values.q as string;
  const repo = values.repo as string;
  const state = values.state as string;
  const last = values.last as string;
  const bucket = toBucket(values.bucket as string);
  // Set by a link to one pull request (the command palette): exactly that
  // number, which the search text cannot say ("#42" also finds "v1.42").
  const number = toPrNumber(values.number as string);

  const filters = {
    q, repo, state, review_status: last, bucket, number: number ?? undefined, limit: PAGE, offset,
  };
  // The tiles follow the repository filter only: they are the overview, the
  // other filters narrow the list below them.
  const stats = useQuery({
    queryKey: ["pull-requests", "stats", repo],
    queryFn: () => pullRequestsApi.stats(token!, { repo }),
    enabled: !!token,
    placeholderData: keepPreviousData,
  });
  const list = useQuery({
    queryKey: ["pull-requests", filters],
    queryFn: () => pullRequestsApi.list(token!, filters),
    enabled: !!token,
    placeholderData: keepPreviousData,
  });

  // A page emptied under the reader (its last row closed, or a filter
  // elsewhere shrank the list) moves back to the last page that has rows,
  // instead of showing "nothing here" with no pager to leave by.
  const shrunkTo = list.data && !list.isPlaceholderData
    ? clampedOffset(list.data.offset, list.data.total, list.data.items.length, PAGE)
    : null;
  // Adjusted during render, not in an effect: the empty page is never
  // committed. `clampedOffset` only ever moves the offset down, and the next
  // render sees placeholder data, so this settles in one step.
  if (shrunkTo !== null) setOffset(shrunkTo);

  const pick = (key: keyof typeof PR_FILTER_SCHEMA) => (v: string) => {
    set({ [key]: v });
    setOffset(0);
  };
  const [searchText, setSearchText] = useSearchText(q, pick("q"));

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const anyFilter = Boolean(q || repo || state || last || bucket || number);
  const resetAll = () => {
    clear();
    setOffset(0);
  };

  const filterDefs: FilterDef[] = [
    {
      id: "repo", label: t("prs.col.repo"), value: repo, onChange: pick("repo"),
      allLabel: t("prs.anyRepo"),
      options: (list.data?.repos ?? []).map((r) => ({ value: r, label: r })),
    },
    {
      id: "state", label: t("prs.col.state"), value: state, onChange: pick("state"),
      allLabel: t("prs.anyState"),
      options: (["open", "merged", "closed"] as const).map((s) => ({ value: s, label: t(`prs.state.${s}`) })),
    },
    {
      id: "last", label: t("prs.filter.last"), value: last, onChange: pick("last"),
      allLabel: t("prs.anyReview"),
      options: (["complete", "partial", "skipped", "failed"] as const).map((s) => ({
        value: s, label: t(`prs.review.${s}`),
      })),
    },
  ];
  // Only while a link narrows the list to one pull request: its chip says
  // what hides the other rows, and removing it lists them again.
  if (number !== null) {
    filterDefs.push({
      id: "number", label: t("prs.col.pr"), value: String(number), onChange: pick("number"),
      allLabel: t("prs.anyPr"),
      options: [{ value: String(number), label: `#${number}` }],
    });
  }

  const severityLabels = useMemo(
    () => Object.fromEntries(SEVERITIES.map((s) => [s, t(`issues.severity.${s}`)])) as Record<Severity, string>,
    [t],
  );

  const columns: DataTableColumn<ReviewedPullRequest>[] = useMemo(() => [
    {
      id: "pr",
      header: t("prs.col.pr"),
      priority: 1,
      className: "w-full min-w-[14rem] max-w-0",
      cell: (pr) => (
        <span className="flex min-w-0 items-center gap-2">
          <span className="shrink-0 font-mono text-xs text-[var(--color-muted-foreground)]">#{pr.number}</span>
          <span className="min-w-0 truncate font-medium" title={pr.title || undefined}>{pr.title || "—"}</span>
          {pr.review_paused && pr.state === "open" && <Tag>{t("prs.pause.badge")}</Tag>}
        </span>
      ),
    },
    {
      id: "last",
      header: t("prs.col.status"),
      priority: 2,
      className: "whitespace-nowrap",
      cell: (pr) => {
        const kind = lastReviewKind(pr.last_review_status);
        if (kind === "awaiting") return <Tag>{t("prs.card.awaiting")}</Tag>;
        if (kind === "none") return "—";
        return (
          <StatusPill
            status={toRunStatus(pr.last_review_status)}
            label={t(`prs.review.${pr.last_review_status}`)}
            icon
          />
        );
      },
    },
    {
      id: "repo", header: t("prs.col.repo"), priority: 3, cards: "hide",
      className: "whitespace-nowrap",
      cell: (pr) => <span className="text-[var(--color-muted-foreground)]">{pr.repo}</span>,
    },
    {
      id: "author", header: t("prs.col.author"), priority: 4, cards: "hide",
      className: "whitespace-nowrap",
      cell: (pr) => pr.author ?? "—",
    },
    {
      id: "state", header: t("prs.col.state"), priority: 5, cards: "hide",
      className: "whitespace-nowrap",
      cell: (pr) => <Tag>{t(`prs.state.${pr.state}`)}</Tag>,
    },
    {
      id: "suggestions", header: t("prs.col.suggestions"), priority: 6, cards: "hide",
      className: "whitespace-nowrap",
      cell: (pr) => (
        <span
          className="inline-flex items-center gap-1.5"
          title={SEVERITIES.map((s) => `${severityLabels[s]}: ${pr.by_severity?.[s] ?? 0}`).join(" · ")}
        >
          <SeverityCounts counts={pr.by_severity ?? {}} labels={severityLabels} />
          <span className="tabular-nums">{pr.issues_total}</span>
          {pr.issues_open > 0 && pr.issues_open !== pr.issues_total && (
            <span className="text-xs text-[var(--color-muted-foreground)]">
              ({t("prs.openCount", { n: pr.issues_open })})
            </span>
          )}
        </span>
      ),
    },
    {
      id: "runs", header: t("prs.col.reviews"), priority: 7, numeric: true, cards: "hide",
      className: "whitespace-nowrap",
      cell: (pr) => pr.reviews_count,
    },
    {
      id: "opened", header: t("prs.col.opened"), priority: 8, cards: "hide",
      className: "whitespace-nowrap text-[var(--color-muted-foreground)]",
      cell: (pr) => <span title={formatDateTime(pr.opened_at)}>{formatDate(pr.opened_at)}</span>,
    },
  ], [t, severityLabels]);

  const rowMenu = (pr: ReviewedPullRequest): RowMenuItem[] => {
    const menu: RowMenuItem[] = [
      { id: "open", label: t("prs.menu.open"), icon: <PanelRightOpenIcon aria-hidden className="size-4" />, onSelect: () => setOpenId(pr.id) },
    ];
    if (canPause(pr)) {
      menu.push(pr.review_paused
        ? { id: "resume", label: t("prs.menu.resume"), icon: <PlayIcon aria-hidden className="size-4" />, disabled: change.isPending, onSelect: () => change.mutate(pr) }
        : { id: "pause", label: t("prs.menu.pause"), icon: <PauseIcon aria-hidden className="size-4" />, disabled: change.isPending, onSelect: () => change.mutate(pr) });
    }
    if (pr.url) {
      menu.push({
        id: "host", label: t("prs.menu.host"), separatorBefore: true,
        icon: <ExternalLinkIcon aria-hidden className="size-4" />,
        onSelect: () => window.open(pr.url!, "_blank", "noopener"),
      });
    }
    return menu;
  };

  const ids = items.map((p) => p.id);
  const selected = openId ? items.find((p) => p.id === openId) : undefined;
  // A pull request in the URL that is not on this page (a filter, a closed
  // PR) is said so, instead of showing another one.
  const panelState = !openId ? "ready"
    : selected ? "ready"
      : list.isPending || list.isPlaceholderData ? "loading" : "notFound";
  const prev = openId ? neighbour(ids, openId, -1) : null;
  const next = openId ? neighbour(ids, openId, 1) : null;

  const awaitingPartial = !!stats.data?.partial;
  const tiles: {
    bucket: PullRequestBucket; label: string; value: string; hint: string;
    tone?: "success" | "warning" | "neutral"; note?: string;
    status?: { icon: typeof HandIcon; word: string };
  }[] = [
    {
      bucket: "reviewed_today", label: t("prs.card.reviewedToday"),
      value: tileValue(stats.data?.reviewed_today), hint: t("prs.card.reviewedTodayHint"),
    },
    {
      bucket: "awaiting", label: t("prs.card.awaiting"),
      value: tileValue(stats.data?.awaiting, { partial: awaitingPartial }),
      hint: t("prs.card.awaitingHint") + (awaitingPartial
        ? ` ${t("prs.card.partialHint", { repos: (stats.data?.missing_repos ?? []).join(", ") })}`
        : ""),
      note: awaitingPartial ? t("prs.card.lowerBoundNote") : undefined,
    },
    {
      bucket: "attention", label: t("prs.card.attention"),
      value: tileValue(stats.data?.attention), hint: t("prs.card.attentionHint"),
      tone: (stats.data?.attention ?? 0) > 0 ? "warning" : "neutral",
      status: (stats.data?.attention ?? 0) > 0
        ? { icon: CircleAlertIcon, word: t("prs.card.attentionWord") } : undefined,
    },
  ];

  const total = list.data?.total ?? 0;
  const from = total ? (list.data?.offset ?? 0) + 1 : 0;
  const to = (list.data?.offset ?? 0) + items.length;

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("prs.title")}
        description={t("prs.subtitle")}
        tabs={<SectionTabs set="review" />}
        overflow={[{ key: "review-settings", label: t("prs.reviewSettings"), href: "/review-settings" }]}
      />

      <div
        role="group"
        aria-label={t("prs.title")}
        className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-1 sm:-mx-8 sm:px-8 md:mx-0 md:grid md:grid-cols-3 md:overflow-visible md:px-0 md:pb-0"
      >
        {tiles.map((tile) => {
          const on = bucket === tile.bucket;
          return (
            <div key={tile.bucket} title={on ? `${tile.hint} ${t("prs.card.filterOn")}` : tile.hint} className="min-w-[11.5rem] shrink-0 md:min-w-0">
              <StatTile
                label={tile.label}
                value={tile.value}
                note={tile.note}
                tone={tile.tone}
                status={tile.status}
                loading={stats.isPending}
                pressed={on}
                onPress={() => pick("bucket")(on ? "" : tile.bucket)}
                className="h-full"
              />
            </div>
          );
        })}
      </div>

      <FilterBar
        search={{ value: searchText, onChange: setSearchText, placeholder: t("prs.search"), label: t("prs.search") }}
        filters={filterDefs}
        onClearAll={resetAll}
      />

      <DataTable
        label={t("prs.tableLabel")}
        columns={columns}
        rows={items}
        rowId={(pr) => pr.id}
        rowLabel={(pr) => `#${pr.number} ${pr.title}`}
        onOpen={(pr) => setOpenId(pr.id)}
        openId={openId}
        rowMenu={rowMenu}
        rowDetail={(pr) => (pr.last_review_reason && pr.last_review_status && pr.last_review_status !== "complete"
          && pr.last_review_status !== "awaiting"
          ? <span className="line-clamp-1" title={pr.last_review_reason}>{pr.last_review_reason}</span>
          : null)}
        cardMeta={(pr) => (
          <>
            <span>{pr.repo}</span>
            {pr.author && <span>{pr.author}</span>}
            <span title={branchLabel(pr.base_ref, pr.head_ref)}>{formatDate(pr.opened_at)}</span>
          </>
        )}
        loading={list.isPending}
        filtered={anyFilter}
        error={list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
        ) : undefined}
        empty={(
          <EmptyState variant="first-use" title={t("prs.emptyTitle")} description={t("prs.emptyDesc")}>
            <NoReviewsYetHint />
          </EmptyState>
        )}
        filteredEmpty={(
          <EmptyState variant="compact" title={t("prs.noMatch")} onClearFilters={resetAll} />
        )}
        pagination={items.length > 0 ? {
          from, to, total,
          hasPrevious: offset > 0,
          hasNext: (list.data?.offset ?? 0) + items.length < total,
          onPrevious: () => setOffset(Math.max(0, offset - PAGE)),
          onNext: () => setOffset(offset + PAGE),
        } : undefined}
      />

      <SidePanel
        open={Boolean(openId)}
        onClose={() => setOpenId(null)}
        title={selected ? `#${selected.number} ${selected.title || ""}`.trim() : t("prs.title")}
        status={selected ? <PrResultPill pr={selected} /> : undefined}
        state={panelState}
        notFoundContent={(
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("prs.panel.notFound")}</p>
        )}
        onPrevious={prev ? () => setOpenId(prev) : undefined}
        onNext={next ? () => setOpenId(next) : undefined}
        footer={selected ? <PrPanelFooter pr={selected} /> : undefined}
      >
        {selected && <PrPanelBody pr={selected} />}
      </SidePanel>
    </PageShell>
  );
}
