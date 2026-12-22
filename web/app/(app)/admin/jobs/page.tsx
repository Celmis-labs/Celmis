"use client";

/**
 * /admin/jobs — Operations › Jobs: the background work of this workspace.
 *
 * Every durable async operation flows through one Postgres-backed queue: PR
 * reviews (webhook + poller), repo indexing, vault builds, ownership
 * rebuilds, cross-repo materialize, re-embedding. This page is where a person
 * finds out whether their own repository is still indexing, why a review has
 * not happened, and where a failed job is retried.
 *
 * The API scopes rows to the caller's active workspace (src/api/routers/
 * jobs.py), so what differs between people is which ROWS exist, not who is
 * trusted:
 *
 *   read   any member — their own workspace's rows, and nothing else
 *   write  useCanManageWorkspace() — owner/admin of the active workspace
 *
 * Rows with no workspace (queue-wide maintenance) stay global-admin-only.
 * That is said on the page rather than left as a silent omission.
 *
 * Layout: a segmented control (Active / Failed / Dead / Done / All, with
 * counts from /api/jobs/stats), a FilterBar (search, State, Kind,
 * Repository), the DataTable, and a SidePanel for one job. Filters and the
 * open job live in the URL. The list polls every five seconds.
 */

import { Suspense, useEffect, useRef } from "react";
import { useMutation, useQueries, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import { RotateCwIcon, SquareIcon, Trash2Icon, ZapIcon } from "lucide-react";

import { jobsApi } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SidePanel } from "@/components/ui/side-panel";
import { Button } from "@/components/ui/button";
import { StatusPill } from "@/components/ui/status";
import { useConfirm } from "@/components/ui/confirm-dialog";

import { JobPanelActions, JobPanelBody, type ScopedJob } from "./job-panel";
import {
  DEFAULT_VIEW,
  JOB_STATES,
  JOB_VIEWS,
  KIND_NAME_KEY,
  STATE_FILTER_LABEL_KEY,
  STATE_PILL,
  canRetry,
  canStop,
  errorLine,
  neighborAfterRemoval,
  formatWhen,
  hasNarrowing,
  isRedacted,
  searchFields,
  statusesToPoll,
  VIEW_EMPTY_KEY,
  humanizeKind,
  isJobState,
  jobRepository,
  kindOptions,
  matchesSearch,
  mergeJobs,
  paginate,
  parsePage,
  repoFilterValue,
  resolveSelection,
  stateCount,
  statusesToFetch,
  viewCount,
  viewHasState,
  viewOfState,
  type JobView,
  type RepoRef,
} from "./jobs-logic";

const POLL_MS = 5000;
const LIST_LIMIT = 200;

const FILTER_SCHEMA = {
  view: {},
  state: {},
  kind: {},
  repo: {},
  q: {},
  page: {},
};

const VIEW_LABEL_KEY: Record<JobView, string> = {
  active: "admin.jobs.view.active",
  failed: "admin.jobs.view.failed",
  dead: "admin.jobs.view.dead",
  done: "admin.jobs.view.done",
  all: "admin.jobs.view.all",
};

export default function JobsPage() {
  // useSearchParams (the URL filters) needs a Suspense boundary to prerender.
  return (
    <Suspense fallback={null}>
      <JobsView />
    </Suspense>
  );
}

/** The per-state lists as one result. Module-level, so TanStack memoises
 *  it: `jobs` keeps its identity until a list actually changes. */
function combineLists(results: UseQueryResult<ScopedJob[]>[]) {
  return {
    jobs: mergeJobs(results.map((r) => r.data)),
    error: results.find((r) => r.isError)?.error ?? null,
    loading: results.some((r) => r.isPending),
    fetching: results.some((r) => r.isFetching),
    refetch: () => results.forEach((r) => void r.refetch()),
  };
}

type Row = { job: ScopedJob; name: string; repo: RepoRef; repoLabel: string };

function one(v: string | string[]): string {
  return Array.isArray(v) ? (v[0] ?? "") : v;
}

function JobsView() {
  const token = useToken();
  const qc = useQueryClient();
  const { t, locale } = useI18n();
  const { confirm, dialog } = useConfirm();
  const { data: session } = useSession();
  // Both hooks run unconditionally, above every branch — a hook below an
  // early return has taken this app down before.
  const canManageRole = useCanManageWorkspace();
  // Owner/admin of the active workspace, or a global admin. While the role
  // loads (undefined) the controls stay hidden: they appear when it is known.
  const canManage = canManageRole === true;
  const isGlobalAdmin = Boolean(session?.isAdmin);
  // A member's rows come without payload and error; the page hides the
  // dedupe key as well, and searches none of the three.
  const redacted = isRedacted(canManageRole, isGlobalAdmin);
  const when = (iso: string | null | undefined) => formatWhen(iso, locale);

  const { values, set, clear } = useUrlFilters(FILTER_SCHEMA, { resetKeys: ["page"] });
  const { view, state } = resolveSelection(one(values.view), one(values.state));
  const kind = one(values.kind);
  const repo = one(values.repo);
  const query = one(values.q);
  const page = parsePage(one(values.page));
  const [openId, setOpenId] = useUrlParam("open");

  // ─── data ──────────────────────────────────────────────────────────
  const stats = useQuery({
    queryKey: ["jobs", "stats"],
    queryFn: () => jobsApi.stats(token!),
    enabled: !!token,
    refetchInterval: POLL_MS,
  });

  // One list per state with jobs in it; none for a state the counts say is
  // empty. An idle Active view polls only the counts.
  const statuses = statusesToPoll(statusesToFetch(view, state), stats.data);
  const list = useQueries({
    queries: statuses.map((status) => ({
      queryKey: ["jobs", "list", status ?? "", kind],
      queryFn: () => jobsApi.list(token!, { status, kind: kind || undefined, limit: LIST_LIMIT }) as Promise<ScopedJob[]>,
      enabled: !!token,
      refetchInterval: POLL_MS,
    })),
    combine: combineLists,
  });
  const jobs = list.jobs;

  // Memoisation is the React Compiler's: plain values and functions here.
  const kindName = (k: string) => (KIND_NAME_KEY[k] ? t(KIND_NAME_KEY[k]) : humanizeKind(k));
  const repoText = (ref: RepoRef) => {
    switch (ref.type) {
      case "one":
        return ref.name;
      case "group":
        return t("admin.jobs.repoGroup", { name: ref.name });
      case "many":
        return t("admin.jobs.repoMany", { count: ref.count });
      default:
        return "—";
    }
  };

  const allRows: Row[] = jobs.map((job) => {
    const ref = jobRepository(job.payload);
    return { job, name: kindName(job.kind), repo: ref, repoLabel: repoText(ref) };
  });
  const rows = allRows.filter((r) => {
    if (!viewHasState(view, r.job.status)) return false;
    if (state && r.job.status !== state) return false;
    if (repo && repoFilterValue(r.repo) !== repo) return false;
    return matchesSearch(searchFields(r.job, r.name, r.repoLabel, redacted), query);
  });
  const paged = paginate(rows, page);
  const pagedIds = paged.rows.map((r) => r.job.id);

  // ─── focus after a removal ─────────────────────────────────────────
  const listRef = useRef<HTMLDivElement>(null);
  const panelReturn = useRef<HTMLElement | null>(null);
  const afterRemoval = useRef<{ removed: string; neighbor: string | null } | null>(null);
  const pagedKey = pagedIds.join(",");
  useEffect(() => {
    const p = afterRemoval.current;
    const list = listRef.current;
    if (!p || !list || pagedKey.split(",").includes(p.removed)) return;
    afterRemoval.current = null;
    panelReturn.current = null;
    // Only when focus has nowhere better to be: on the page itself, or still
    // inside the list. Someone who has moved on keeps their place.
    const active = document.activeElement;
    if (active && active !== document.body && active !== list && !list.contains(active)) return;
    const row = p.neighbor ? list.querySelector<HTMLElement>(`[data-row-id="${CSS.escape(p.neighbor)}"]`) : null;
    (row ?? list).focus({ preventScroll: true });
  }, [pagedKey]);

  // ─── actions ───────────────────────────────────────────────────────
  const invalidate = () => qc.invalidateQueries({ queryKey: ["jobs"] });

  const retry = useMutation({
    mutationFn: (id: string) => jobsApi.retry(token!, id),
    onSuccess: () => { toast.success(t("admin.jobs.toastRequeued")); invalidate(); },
    onError: (e: Error) => toast.error(e.message),
  });
  const remove = useMutation({
    mutationFn: (id: string) => jobsApi.remove(token!, id),
    onSuccess: (_d, id) => {
      toast.success(t("admin.jobs.toastDeleted"));
      // Focus must not fall to the page when the row (and its menu button,
      // or the panel showing it) goes: it lands on the list now and on the
      // neighbouring row once the refetch has taken the removed one away.
      afterRemoval.current = { removed: id, neighbor: neighborAfterRemoval(pagedIds, id) };
      if (openId === id) {
        panelReturn.current = listRef.current;
        setOpenId(null);
      }
      invalidate();
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const cancel = useMutation({
    mutationFn: (id: string) => jobsApi.cancel(token!, id),
    onSuccess: () => { toast.success(t("admin.jobs.toastCancelRequested")); invalidate(); },
    onError: (e: Error) => toast.error(e.message),
  });
  const busy = retry.isPending || remove.isPending || cancel.isPending;

  const askRemove = async (r: Row) => {
    const ok = await confirm({
      title: t("admin.jobs.confirmRemove"),
      description: t("admin.jobs.confirmRemoveBody"),
      subject: r.repo.type === "none" ? r.name : `${r.name} · ${r.repoLabel}`,
      confirmLabel: t("admin.jobs.remove"),
      danger: true,
    });
    if (ok) remove.mutate(r.job.id);
  };

  const rowMenu = (r: Row): RowMenuItem[] => {
    const items: RowMenuItem[] = [];
    if (canStop(r.job.status)) {
      items.push({ id: "stop", label: t("admin.jobs.cancel"), icon: <SquareIcon aria-hidden className="size-4" />, onSelect: () => cancel.mutate(r.job.id) });
    }
    if (canRetry(r.job.status)) {
      items.push({ id: "retry", label: t("admin.jobs.retry"), icon: <RotateCwIcon aria-hidden className="size-4" />, onSelect: () => retry.mutate(r.job.id) });
    }
    items.push({
      id: "remove",
      label: t("admin.jobs.remove"),
      icon: <Trash2Icon aria-hidden className="size-4" />,
      onSelect: () => void askRemove(r),
      separatorBefore: items.length > 0,
    });
    return items;
  };

  // ─── table ─────────────────────────────────────────────────────────
  const pill = (j: ScopedJob) => {
    const p = STATE_PILL[j.status] ?? STATE_PILL.failed;
    return <StatusPill status={p.status} label={t(p.labelKey)} icon />;
  };

  const columns: DataTableColumn<Row>[] = [
    { id: "job", header: t("admin.jobs.col.job"), cell: (r) => <span className="font-medium">{r.name}</span>, priority: 1, className: "min-w-[12rem]" },
    { id: "repo", header: t("admin.jobs.col.repository"), cell: (r) => (
        <span title={r.repoLabel} className="block max-w-xs truncate whitespace-nowrap text-[var(--color-muted-foreground)]">
          {r.repoLabel}
        </span>
      ),
      priority: 2,
    },
    { id: "state", header: t("admin.jobs.col.state"), cell: (r) => pill(r.job), priority: 3 },
    {
      id: "tries",
      header: t("admin.jobs.col.tries"),
      cell: (r) => t("admin.jobs.triesValue", { attempts: r.job.attempts, max: r.job.max_attempts }),
      numeric: true,
      priority: 4,
      className: "w-20",
    },
    {
      id: "finished",
      header: t("admin.jobs.col.finished"),
      cell: (r) => <span className="whitespace-nowrap text-[var(--color-muted-foreground)]">{when(r.job.finished_at)}</span>,
      priority: 5,
      className: "w-40",
    },
  ];

  const rowDetail = (r: Row) => {
    const j = r.job;
    if (j.status === "failed" || j.status === "dead") {
      const line = errorLine(j.last_error);
      return line ? <span className="break-words font-mono text-[var(--color-status-failed)]">{line}</span> : null;
    }
    if (j.status === "deferred") {
      return <span>{t("admin.jobs.waitingForSlot")}{j.defer_reason ? <> · {j.defer_reason}</> : null}</span>;
    }
    if (j.status === "running" && j.cancel_requested) return <span>{t("admin.jobs.stopRequested")}</span>;
    return null;
  };

  const cardMeta = (r: Row) => (
    <>
      {pill(r.job)}
      <span>{t("admin.jobs.triesValue", { attempts: r.job.attempts, max: r.job.max_attempts })}</span>
      {r.job.finished_at && <span>{when(r.job.finished_at)}</span>}
    </>
  );

  // ─── filters ───────────────────────────────────────────────────────
  const stateLabel = (s: (typeof JOB_STATES)[number]) => t(STATE_FILTER_LABEL_KEY[s]);
  const repoNames = new Set<string>();
  for (const r of allRows) {
    const v = repoFilterValue(r.repo);
    if (v) repoNames.add(v);
  }
  if (repo) repoNames.add(repo);
  const repoOptions = [...repoNames].sort((a, b) => a.localeCompare(b)).map((n) => ({ value: n, label: n }));

  const filters: FilterDef[] = [
    {
      id: "state",
      label: t("admin.jobs.filterState"),
      value: state ?? "",
      options: JOB_STATES.map((s) => ({ value: s, label: stateLabel(s), hint: String(stateCount(stats.data, s)) })),
      onChange: (v) => {
        const next = isJobState(v) ? v : null;
        const nextView = next && !viewHasState(view, next) ? viewOfState(next) : view;
        set({ state: next ?? undefined, view: nextView === DEFAULT_VIEW ? undefined : nextView });
      },
    },
    {
      id: "kind",
      label: t("admin.jobs.filterKind"),
      value: kind,
      options: kindOptions(jobs.map((j) => j.kind), kind, kindName),
      onChange: (v) => set({ kind: v || undefined }),
    },
    {
      id: "repo",
      label: t("admin.jobs.filterRepository"),
      value: repo,
      options: repoOptions,
      onChange: (v) => set({ repo: v || undefined }),
    },
  ];

  const segments = JOB_VIEWS.map((v) => ({
    value: v,
    label: t(VIEW_LABEL_KEY[v]),
    count: v === "all" ? undefined : stats.data ? viewCount(stats.data, v) : undefined,
  }));

  // A view on its own is not a filter: an empty Failed view says "No failed
  // jobs", and only a narrowed list offers to clear.
  const filtered = hasNarrowing({ state, kind, repo, query });

  // ─── side panel ────────────────────────────────────────────────────
  const openIndex = openId ? paged.rows.findIndex((r) => r.job.id === openId) : -1;
  const openRow = openIndex >= 0 ? paged.rows[openIndex] : (openId ? allRows.find((r) => r.job.id === openId) : undefined);
  const panelState = openRow ? "ready" : list.loading ? "loading" : list.error ? "error" : "notFound";

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        // The tab's own word for this page, so the title and the tab agree.
        title={t("nav2.jobs")}
        description={t("admin.jobs.pageDescription")}
        tabs={<SectionTabs set="monitoring" />}
      />

      <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
        <SegmentedControl
          value={view}
          onValueChange={(v) => set({ view: v === DEFAULT_VIEW ? undefined : v, state: state && viewHasState(v, state) ? state : undefined })}
          segments={segments}
          label={t("admin.jobs.viewLabel")}
          semantics="tabs"
          size="sm"
          tone="neutral"
          className="shrink-0 self-start"
        />
        <FilterBar
          className="min-w-0 flex-1"
          search={{
            value: query,
            onChange: (v) => set({ q: v || undefined }),
            placeholder: t("admin.jobs.searchPlaceholder"),
            label: t("admin.jobs.searchLabel"),
          }}
          filters={filters}
          onClearAll={clear}
        />
      </div>

      {/* Focusable only from script: where focus waits after a removal. */}
      <div ref={listRef} tabIndex={-1} aria-label={t("admin.jobs.tableLabel")} role="group" className="outline-none">
      <DataTable
          label={t("admin.jobs.tableLabel")}
          columns={columns}
          rows={paged.rows}
          rowId={(r) => r.job.id}
          rowLabel={(r) => (r.repo.type === "none" ? r.name : `${r.name}, ${r.repoLabel}`)}
          onOpen={(r) => setOpenId(r.job.id)}
          openId={openId}
          rowMenu={canManage ? rowMenu : undefined}
          rowDetail={rowDetail}
          cardMeta={cardMeta}
          loading={list.loading}
          filtered={filtered}
          empty={view === "all"
            ? <EmptyState icon={ZapIcon} title={t("admin.jobs.emptyTitle")} description={t("admin.jobs.emptyBody")} />
            : <EmptyState variant="compact" title={t(VIEW_EMPTY_KEY[view])} />}
          filteredEmpty={
            <EmptyState variant="compact" title={t("admin.jobs.filteredEmpty")} onClearFilters={clear} />
          }
          error={list.error ? (
            <ErrorState
              error={list.error}
              onRetry={list.refetch}
              retrying={list.fetching}
            />
          ) : undefined}
          pagination={paged.total > paged.rows.length || paged.page > 1 ? {
            from: paged.from,
            to: paged.to,
            total: paged.total,
            hasPrevious: paged.hasPrevious,
            hasNext: paged.hasNext,
            onPrevious: () => set({ page: paged.page - 1 > 1 ? String(paged.page - 1) : undefined }),
            onNext: () => set({ page: String(paged.page + 1) }),
          } : undefined}
        />
      </div>

      <div className="space-y-1 text-xs text-[var(--color-muted-foreground)]">
        {!isGlobalAdmin && <p>{t("admin.jobs.scopeNotice")}</p>}
        {canManageRole === false && <p>{t("admin.jobs.readOnlyNotice")}</p>}
      </div>

      <SidePanel
        open={Boolean(openId)}
        returnFocusRef={panelReturn}
        onClose={() => setOpenId(null)}
        title={openRow ? openRow.name : t("admin.jobs.panelTitle")}
        status={openRow ? pill(openRow.job) : undefined}
        state={panelState}
        notFoundContent={view !== "all" || filtered ? (
          <div className="space-y-3 text-sm text-[var(--color-muted-foreground)]">
            <p>{t("admin.jobs.panelNotInView")}</p>
            <Button variant="outline" size="sm" onClick={clear}>{t("admin.jobs.showAll")}</Button>
          </div>
        ) : (
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.jobs.panelNotFound")}</p>
        )}
        onPrevious={openIndex > 0 ? () => setOpenId(paged.rows[openIndex - 1].job.id) : undefined}
        onNext={openIndex >= 0 && openIndex < paged.rows.length - 1 ? () => setOpenId(paged.rows[openIndex + 1].job.id) : undefined}
        footer={canManage && (openRow ? (
          <JobPanelActions
            job={openRow.job}
            busy={busy}
            onStop={() => cancel.mutate(openRow.job.id)}
            onRetry={() => retry.mutate(openRow.job.id)}
            onRemove={() => void askRemove(openRow)}
          />
        ) : null)}
      >
        {openRow && <JobPanelBody job={openRow.job} repository={openRow.repoLabel} showWorkspace={isGlobalAdmin} redacted={redacted} locale={locale} />}
      </SidePanel>

      {dialog}
    </PageShell>
  );
}
