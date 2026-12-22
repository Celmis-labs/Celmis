"use client";

/**
 * /issues — review findings followed across a pull request's pushes.
 *
 * One row per finding per PR, keyed by a line-free fingerprint, so the same
 * defect on push 1 and push 3 is one row seen twice. A finding the next
 * commit no longer produces, in a file that commit changed, is marked fixed
 * by the pipeline itself (src/review/issues.py); the rest is closed here.
 *
 * The state is the first control, the filters, the sort and the open finding
 * live in the URL, and a state changes from the row menu, the bulk bar or the
 * side panel, never from a control inside a cell. (The route keeps its old
 * name; the product calls these "findings".)
 */

import { Suspense, useCallback, useMemo, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLinkIcon, PanelRightOpenIcon, RefreshCwIcon } from "lucide-react";

import {
  issuesApi,
  type IssueStatus,
  type ReviewIssue,
} from "@/lib/api";
import { clampedOffset } from "@/lib/paging";
import { useToken } from "@/lib/use-token";
import { useCanEditIssues } from "@/lib/use-analytics-access";
import { useT } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { NoReviewsYetHint } from "@/components/repo-webhook";
import { Button } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SidePanel } from "@/components/ui/side-panel";
import { SeverityBadge, toSeverity } from "@/components/ui/status";

import { FindingBody, FindingFooter, FindingHeaderStatus, actionLabel } from "./_components/finding-panel";
import { FindingsFooter } from "./_components/findings-footer";
import {
  CATEGORIES, ISSUE_FILTER_SCHEMA, SEVERITY_WORDS, SORTS, STATUSES,
  age, bulkTargets, fileLabel, showRepoColumn, statusTargets, toScope, toSort, toStatus,
} from "./_components/issues-logic";
import { useSearchText } from "./_components/use-search-text";

const PAGE = 50;

export default function IssuesPage() {
  // The filters are read from the URL, which Next wants under a boundary.
  return (
    <Suspense fallback={null}>
      <Findings />
    </Suspense>
  );
}

function Findings() {
  const t = useT();
  const token = useToken();
  const canEdit = useCanEditIssues() !== false;
  const qc = useQueryClient();

  const { values, set, clear } = useUrlFilters(ISSUE_FILTER_SCHEMA);
  const [openId, setOpenId] = useUrlParam("open");
  const [offset, setOffset] = useState(0);

  const q = values.q as string;
  const status = toStatus(values.status as string);
  const severity = values.severity as string;
  const category = values.category as string;
  const repo = values.repo as string;
  const scope = toScope(values.scope as string);
  const resolution = values.resolution as string;
  const outcome = values.outcome as string;
  const repeats = values.repeats === "show";
  const sort = toSort(values.sort as string);

  const filters = {
    status, severity, category, repo, q, sort, limit: PAGE, offset,
    scope: scope || undefined, resolution, outcome,
    include_duplicates: repeats || undefined,
  };
  const list = useQuery({
    queryKey: ["issues", filters],
    queryFn: () => issuesApi.list(token!, filters),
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

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["issues"] });
    qc.invalidateQueries({ queryKey: ["issues-summary"] });
  };

  const setIssueStatus = useMutation({
    mutationFn: ({ id, next }: { id: string; next: IssueStatus }) =>
      issuesApi.setStatus(token!, id, next),
    onSuccess: () => {
      refresh();
      toast.success(t("issues.statusSaved"));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  // Several findings at once: one request each (the API changes one), the
  // outcome reported once.
  const setMany = useMutation({
    mutationFn: async ({ ids, next }: { ids: string[]; next: IssueStatus }) => {
      const results = await Promise.allSettled(ids.map((id) => issuesApi.setStatus(token!, id, next)));
      const ok = results.filter((r) => r.status === "fulfilled").length;
      const firstError = results.find((r): r is PromiseRejectedResult => r.status === "rejected");
      return { ok, total: ids.length, error: firstError?.reason as Error | undefined };
    },
    onSuccess: ({ ok, total, error }) => {
      refresh();
      if (ok === total) toast.success(t("issues.findings.bulkDone", { n: ok }));
      else toast.error(t("issues.findings.bulkPartial", { ok, total }) + (error?.message ? `: ${error.message}` : ""));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const recheck = useMutation({
    mutationFn: () => issuesApi.recheck(token!, repo || undefined),
    onSuccess: ({ queued }) => {
      toast.success(queued ? t("issues.recheckQueued", { n: queued }) : t("issues.recheckNone"));
      // The rechecks run in the background: look again after they had time.
      window.setTimeout(refresh, 4000);
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const pick = (key: keyof typeof ISSUE_FILTER_SCHEMA) => (v: string) => {
    set({ [key]: v });
    setOffset(0);
  };
  const [searchText, setSearchText] = useSearchText(q, pick("q"));

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const counts = list.data?.status_counts;
  const totalAll = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : undefined;
  const narrowed = Boolean(q || severity || category || repo || scope || resolution || outcome || repeats);
  // Nothing was ever found: no state has a finding and no filter is on.
  const firstUse = !narrowed && totalAll === 0;
  // Only the default state is narrowing (Open, with no open finding while
  // others exist): "clear filters" would change nothing, so offer All.
  const nothingInState = !narrowed && status !== "" && (totalAll ?? 0) > 0;
  const resetAll = () => {
    clear();
    setOffset(0);
  };

  const filterDefs: FilterDef[] = [
    {
      id: "severity", label: t("issues.col.severity"), value: severity, onChange: pick("severity"),
      allLabel: t("issues.anySeverity"),
      options: SEVERITY_WORDS.map((s) => ({ value: s, label: t(`issues.severity.${s}`) })),
    },
    {
      id: "category", label: t("issues.col.category"), value: category, onChange: pick("category"),
      allLabel: t("issues.anyCategory"),
      options: CATEGORIES.map((c) => ({ value: c, label: t(`issues.category.${c}`) })),
    },
    {
      id: "repo", label: t("issues.col.repo"), value: repo, onChange: pick("repo"),
      allLabel: t("issues.anyRepo"),
      options: (list.data?.repos ?? []).map((r) => ({ value: r, label: r })),
    },
    {
      id: "scope", label: t("issues.findings.where"), value: scope, onChange: pick("scope"),
      allLabel: t("issues.findings.whereAny"),
      options: (["pr", "backlog"] as const).map((s) => ({ value: s, label: t(`issues.scope.${s}`) })),
    },
    {
      id: "resolution", label: t("issues.findings.resolvedBy"), value: resolution, onChange: pick("resolution"),
      allLabel: t("issues.resolvedBy.any"),
      options: (["auto", "manual", "feedback", "pr_closed"] as const).map((r) => ({
        value: r, label: t(`issues.resolvedBy.${r}`),
      })),
    },
    {
      id: "outcome", label: t("issues.findings.outcome"), value: outcome, onChange: pick("outcome"),
      allLabel: t("issues.outcome.any"),
      options: (["implemented", "unimplemented", "dismissed", "abandoned"] as const).map((o) => ({
        value: o, label: t(`issues.outcome.${o}`),
      })),
    },
    {
      id: "repeats", label: t("issues.findings.repeats"), value: repeats ? "show" : "", onChange: pick("repeats"),
      allLabel: t("issues.findings.repeatsHide"),
      options: [{ value: "show", label: t("issues.showRepeats") }],
    },
  ];

  const ageLabel = useCallback(
    (iso: string) => age(iso, Date.now(), (unit, n) => t(`issues.findings.age.${unit}`, { n })),
    [t],
  );

  const showRepo = showRepoColumn(repo, items.map((i) => i.pr_repo || i.repo_slug));

  const columns: DataTableColumn<ReviewIssue>[] = useMemo(() => {
    const cols: DataTableColumn<ReviewIssue>[] = [
      {
        id: "severity", header: t("issues.col.severity"), priority: 3, cards: "hide",
        className: "w-px whitespace-nowrap",
        cell: (i) => <SeverityBadge severity={toSeverity(i.severity)} label={t(`issues.severity.${i.severity}`)} />,
      },
      {
        id: "title", header: t("issues.findings.col.finding"), priority: 1,
        className: "w-full min-w-[14rem] max-w-0",
        cell: (i) => (
          <span className="flex min-w-0 items-center gap-2">
            <SeverityBadge severity={toSeverity(i.severity)} label={t(`issues.severity.${i.severity}`)} className="md:hidden" />
            <span className="min-w-0 truncate font-medium" title={i.title}>{i.title}</span>
            {i.duplicates_count > 0 && (
              <Tag>{i.duplicates_count === 1
                ? t("issues.dupBadgeOne")
                : t("issues.dupBadge", { n: i.duplicates_count })}</Tag>
            )}
          </span>
        ),
      },
    ];
    if (status === "") {
      cols.push({
        id: "status", header: t("issues.col.status"), priority: 4, cards: "hide",
        className: "whitespace-nowrap",
        cell: (i) => <Tag>{t(`issues.status.${i.status}`)}</Tag>,
      });
    }
    cols.push({
      id: "category", header: t("issues.col.category"), priority: 5, cards: "hide",
      className: "whitespace-nowrap text-[var(--color-muted-foreground)]",
      cell: (i) => t(`issues.category.${i.category}`),
    });
    if (showRepo) {
      cols.push({
        id: "repo", header: t("issues.col.repo"), priority: 6, cards: "hide",
        className: "whitespace-nowrap text-[var(--color-muted-foreground)]",
        cell: (i) => i.pr_repo || i.repo_slug,
      });
    }
    cols.push(
      {
        id: "file", header: t("issues.col.file"), priority: 2, mono: true,
        className: "max-w-[16rem] whitespace-nowrap",
        cell: (i) => (
          <span className="block truncate" title={i.line ? `${i.file_path}:${i.line}` : i.file_path}>
            {fileLabel(i.file_path, i.line)}
          </span>
        ),
      },
      {
        id: "pr", header: t("issues.col.pr"), priority: 7, mono: true,
        className: "whitespace-nowrap",
        cell: (i) => (
          <span title={[i.pr_repo, i.pr_title].filter(Boolean).join(" · ") || undefined}>#{i.pr_number}</span>
        ),
      },
      {
        id: "age", header: t("issues.col.age"), priority: 8, mono: true, numeric: true,
        className: "whitespace-nowrap text-[var(--color-muted-foreground)]",
        cell: (i) => <span title={formatDateTime(i.first_seen_at)}>{ageLabel(i.first_seen_at)}</span>,
      },
    );
    return cols;
  }, [t, status, showRepo, ageLabel]);

  const rowMenu = (i: ReviewIssue): RowMenuItem[] => {
    const menu: RowMenuItem[] = [
      { id: "open", label: t("issues.findings.menu.open"), icon: <PanelRightOpenIcon aria-hidden className="size-4" />, onSelect: () => setOpenId(i.id) },
    ];
    if (canEdit) {
      statusTargets(i.status).forEach((s, n) => menu.push({
        id: `to-${s}`, label: actionLabel(t, s), separatorBefore: n === 0,
        disabled: setIssueStatus.isPending,
        onSelect: () => setIssueStatus.mutate({ id: i.id, next: s }),
      }));
    }
    if (i.pr_url) {
      menu.push({
        id: "pr", label: t("issues.findings.openPr", { n: i.pr_number }), separatorBefore: true,
        icon: <ExternalLinkIcon aria-hidden className="size-4" />,
        onSelect: () => window.open(i.pr_url!, "_blank", "noopener"),
      });
    }
    return menu;
  };

  const ids = items.map((i) => i.id);
  const at = openId ? ids.indexOf(openId) : -1;
  const selected = at >= 0 ? items[at] : undefined;
  // A finding in the URL that is not on this page (another state, another
  // page, a filter) is said so, instead of showing another one.
  const panelState = !openId ? "ready"
    : selected ? "ready"
      : list.isPending || list.isPlaceholderData ? "loading" : "notFound";

  const total = list.data?.total ?? 0;
  const from = total ? (list.data?.offset ?? 0) + 1 : 0;
  const to = (list.data?.offset ?? 0) + items.length;

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("issues.findings.title")}
        description={t("issues.findings.subtitle")}
        tabs={<SectionTabs set="review" />}
        secondary={canEdit ? [
          <Button
            key="recheck"
            variant="outline"
            disabled={!token}
            loading={recheck.isPending}
            onClick={() => recheck.mutate()}
          >
            <RefreshCwIcon aria-hidden />
            {t("issues.recheck")}
          </Button>,
        ] : undefined}
        overflow={[{ key: "review-settings", label: t("issues.findings.reviewSettings"), href: "/review-settings" }]}
      />

      {/* State is the first control, with the counts over the other filters. */}
      <SegmentedControl
        semantics="tabs"
        tone="neutral"
        label={t("issues.col.status")}
        value={status || "all"}
        onValueChange={(v) => pick("status")(v === "all" ? "" : v)}
        segments={[...STATUSES, "all" as const].map((s) => ({
          value: s,
          label: s === "all" ? t("issues.findings.all") : t(`issues.status.${s}`),
          count: s === "all" ? totalAll : counts?.[s],
        }))}
        className="self-start"
      />

      <FilterBar
        search={{ value: searchText, onChange: setSearchText, placeholder: t("issues.findings.search"), label: t("issues.findings.search") }}
        filters={filterDefs}
        maxVisible={4}
        sort={{
          value: sort, onChange: pick("sort"), label: t("issues.findings.sort"),
          options: SORTS.map((s) => ({ value: s, label: t(`issues.sort.${s}`) })),
        }}
        onClearAll={resetAll}
      />

      <DataTable
        label={t("issues.findings.tableLabel")}
        columns={columns}
        rows={items}
        rowId={(i) => i.id}
        rowLabel={(i) => i.title}
        onOpen={(i) => setOpenId(i.id)}
        openId={openId}
        rowMenu={rowMenu}
        selectable={canEdit}
        bulkActions={({ ids: picked, clear: clearSelection }) => (
          <>
            {(["open", "dismissed", "fixed"] as const).map((target) => {
              const todo = bulkTargets(items, picked, target);
              return (
                <Button
                  key={target}
                  variant="secondary"
                  size="sm"
                  disabled={setMany.isPending || todo.length === 0}
                  onClick={() => setMany.mutate({ ids: todo, next: target }, { onSuccess: clearSelection })}
                >
                  {actionLabel(t, target)}
                </Button>
              );
            })}
          </>
        )}
        cardMeta={(i) => (
          <>
            <span title={i.line ? `${i.file_path}:${i.line}` : i.file_path}>{fileLabel(i.file_path, i.line)}</span>
            <span>#{i.pr_number}</span>
            <span>{ageLabel(i.first_seen_at)}</span>
          </>
        )}
        loading={list.isPending}
        filtered={!firstUse}
        error={list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
        ) : undefined}
        empty={(
          <EmptyState variant="first-use" title={t("issues.findings.emptyTitle")} description={t("issues.findings.emptyDesc")}>
            <NoReviewsYetHint />
          </EmptyState>
        )}
        filteredEmpty={nothingInState ? (
          <div
            data-state="empty-compact"
            className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 px-4 py-6 text-center text-sm text-[var(--color-muted-foreground)]"
          >
            <span>{t("issues.findings.nothingInState", { state: t(`issues.status.${status}`).toLowerCase() })}</span>
            <Button type="button" variant="ghost" size="xs" onClick={() => pick("status")("")}>
              {t("issues.findings.showAll")}
            </Button>
          </div>
        ) : (
          <EmptyState variant="compact" title={t("issues.findings.noMatch")} onClearFilters={resetAll} />
        )}
        pagination={items.length > 0 ? {
          from, to, total,
          hasPrevious: offset > 0,
          hasNext: (list.data?.offset ?? 0) + items.length < total,
          onPrevious: () => setOffset(Math.max(0, offset - PAGE)),
          onNext: () => setOffset(offset + PAGE),
        } : undefined}
      />

      <FindingsFooter repo={repo} />

      <SidePanel
        open={Boolean(openId)}
        onClose={() => setOpenId(null)}
        title={selected?.title ?? t("issues.findings.title")}
        status={selected ? <FindingHeaderStatus issue={selected} /> : undefined}
        state={panelState}
        notFoundContent={(
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("issues.findings.panelNotFound")}</p>
        )}
        onPrevious={at > 0 ? () => setOpenId(ids[at - 1]) : undefined}
        onNext={at >= 0 && at < ids.length - 1 ? () => setOpenId(ids[at + 1]) : undefined}
        footer={selected ? (
          <FindingFooter
            issue={selected}
            canEdit={canEdit}
            busy={setIssueStatus.isPending}
            onStatus={(next) => {
              // The finding leaves this list when the state filter no longer
              // fits it: carry on with its neighbour (or close the panel).
              const leaves = status !== "" && status !== next;
              const neighbour = ids[at + 1] ?? ids[at - 1] ?? null;
              setIssueStatus.mutate(
                { id: selected.id, next },
                { onSuccess: () => { if (leaves) setOpenId(neighbour); } },
              );
            }}
          />
        ) : undefined}
      >
        {selected && <FindingBody issue={selected} />}
      </SidePanel>
    </PageShell>
  );
}
