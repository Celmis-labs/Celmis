"use client";

/**
 * /dependencies — workspace-wide library version + vulnerability audit.
 *
 * Deterministic data (registries + OSV.dev), then a per-repo "Fix with
 * Claude" hand-off that pre-fills an agent session with the exact updates.
 *
 * One table of packages and findings, filtered in the URL; the run's scope,
 * branch override and AI-report choice live in the "Run audit" dialog; the
 * downloads are the "Export" menu.
 */

import { Suspense, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  BotIcon, CircleSlashIcon, GaugeIcon, PackageSearchIcon, PlayIcon, RefreshCwIcon, SearchXIcon,
  ShieldAlertIcon, WrenchIcon,
} from "lucide-react";

import { depsApi, type DepAuditRun, type DepFinding } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { PageHeader, PageShell, type PageHeaderMenuItem } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { ProgressLine } from "@/components/ui/progress";
import { SidePanel } from "@/components/ui/side-panel";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";
import { useI18n } from "@/lib/i18n";
import { useIsDesktop } from "@/lib/use-media-query";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { useToken } from "@/lib/use-token";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import type { FilterSchema } from "@/lib/url-filters";

import { AiReportDialog } from "./_components/ai-report-dialog";
import { ExportMenu, WhyExportDialog, exportItems, useAuditExports } from "./_components/export-menu";
import { HelpDialog } from "./_components/help-dialog";
import {
  PAGE_SIZE, agentHref, buildRows, filterRows, fixFromHerePrompt, fixOnePrompt, hasFilters,
  pageOf, type DepRow, type Group, type RowFilters,
} from "./_components/model";
import { FixFromHere, RowDetail } from "./_components/row-detail";
import { RunAuditDialog, type ReportEngineChoice } from "./_components/run-audit-dialog";
import { SeverityPill } from "./_components/severity-pill";
import { SummaryLine, summaryExtra } from "./_components/summary-line";
import { useAuditScope } from "./_components/use-audit-scope";
import { useSearchDraft } from "./_components/use-search-draft";

/** Minutes without a progress write after which a run is treated as stuck.
 * The auditor heartbeats every ~20 registry lookups / every OSV chunk, so a
 * healthy run touches `updated_at` far more often than this. */
const STUCK_MINUTES = 3;

/** "4:07" / "0:12" — locale-neutral elapsed time. */
function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** Everything the table is narrowed by lives in the URL, so a filtered view
 *  survives a reload, Back and a link pasted into chat. */
const FILTER_SCHEMA = {
  q: {},
  repo: {},
  eco: {},
  kind: {},
  sev: {},
  rec: {},
  group: { default: "finding" },
} satisfies FilterSchema;

const RESET_ON_FILTER = ["page", "open"] as const;

export default function DependenciesPage() {
  // `useSearchParams` (filters in the URL) needs a Suspense boundary on a
  // statically rendered page.
  return (
    <Suspense fallback={null}>
      <DependenciesView />
    </Suspense>
  );
}

function DependenciesView() {
  const { t } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const desktop = useIsDesktop();
  // A viewer reads the audit but does not start, restart or cancel one.
  // `undefined` (still loading) keeps the buttons so they do not flash away.
  const canRun = useCanManageWorkspace() !== false;

  const [runOpen, setRunOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);
  const [autoReport, setAutoReport] = useState<ReportEngineChoice>("none");
  const scope = useAuditScope();

  const url = useUrlFilters(FILTER_SCHEMA, { resetKeys: RESET_ON_FILTER });
  const [pageParam, setPageParam] = useUrlParam("page");
  const [openId, setOpenId] = useUrlParam("open");
  const filters: RowFilters = {
    q: url.values.q as string,
    repo: url.values.repo as string,
    eco: url.values.eco as string,
    kind: url.values.kind as string,
    sev: url.values.sev as string,
    rec: url.values.rec as string,
  };
  const group = (url.values.group === "repository" ? "repository" : "finding") as Group;
  const [searchDraft, setSearchDraft] = useSearchDraft(filters.q, (q) => url.set({ q }));

  // Report generation blocks its own request for minutes — a Claude Code
  // session start to finish — and the server SAVES the result onto the run
  // before replying. So the poll is not decoration: if the POST dies at a
  // proxy or the tab is reloaded, this is what makes the finished report
  // appear anyway.
  const [reportStartedAt, setReportStartedAt] = useState<number | null>(null);

  const run = useQuery({
    queryKey: ["deps-latest"],
    queryFn: () => depsApi.latest(token!),
    enabled: !!token,
    refetchInterval: (q) =>
      q.state.data?.status === "running" || q.state.data?.status === "queued"
        ? 4000
        : reportStartedAt !== null ? 10_000 : false,
  });

  // While a new audit runs the API only knows the new run, which has no
  // findings yet. The last finished one stays on screen, marked as such.
  const [previousDone, setPreviousDone] = useState<DepAuditRun | null>(null);
  if (run.data?.status === "done" && previousDone !== run.data) setPreviousDone(run.data);
  const viewRun: DepAuditRun | null =
    run.data?.status === "done" ? run.data : previousDone;
  const showingPrevious = !!viewRun && run.data?.status !== "done";

  const findings = useQuery({
    queryKey: ["deps-findings", viewRun?.id],
    queryFn: () => depsApi.findings(token!, viewRun!.id),
    enabled: !!token && !!viewRun?.id,
  });

  const start = useMutation({
    mutationFn: (opts: { force?: boolean } = {}) => {
      // `branch` is not part of the shared audit-scope type yet — the API
      // model still has to grow the field. Sending it only when the user set
      // one keeps today's backend happy (it drops unknown keys) instead of
      // failing every run for a feature nobody asked for.
      const body: NonNullable<Parameters<typeof depsApi.startAudit>[1]> & { branch?: string } = {
        owner: scope.scopeOwner,
        repo_slugs: scope.scopeSlugs,
        report_engine: autoReport,
        force: opts.force,
      };
      if (scope.branchForRun) body.branch = scope.branchForRun;
      return depsApi.startAudit(token!, body);
    },
    onSuccess: () => {
      toast.success(t("deps.auditStarted"));
      // The override is for THIS run only; leaving it set would audit the
      // same branch again next time while nothing on the page says so.
      scope.setBranchOverride("");
      setRunOpen(false);
      void qc.invalidateQueries({ queryKey: ["deps-latest"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const cancel = useMutation({
    mutationFn: () => depsApi.cancel(token!, run.data!.id),
    onSuccess: () => {
      toast.success(t("deps.cancelled"));
      void qc.invalidateQueries({ queryKey: ["deps-latest"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const [reportEngine, setReportEngine] = useState<"api" | "claude_code">("api");
  const [reportTemp, setReportTemp] = useState("0.2");
  // `|| 0.2` would silently rewrite a deliberate 0 — and 0 is exactly what the
  // field's hint recommends for a strictly factual report.
  const parsedTemp = Number(reportTemp);
  const temperature =
    reportTemp.trim() === "" || Number.isNaN(parsedTemp)
      ? 0.2
      : Math.min(2, Math.max(0, parsedTemp));
  const report = useMutation({
    mutationFn: () => depsApi.report(token!, viewRun!.id, reportEngine, temperature),
    onMutate: () => setReportStartedAt(Date.now()),
    onSuccess: () => {
      toast.success(t("deps.reportDone"));
      void qc.invalidateQueries({ queryKey: ["deps-latest"] });
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => setReportStartedAt(null),
  });

  const exports = useAuditExports(viewRun?.id);

  // ── the table ────────────────────────────────────────────────────────
  const allFindings: DepFinding[] = useMemo(() => findings.data ?? [], [findings.data]);
  const hygieneItems = useMemo(
    () => viewRun?.summary.hygiene?.items ?? [],
    [viewRun],
  );
  const allRows = useMemo(
    () => buildRows(allFindings, hygieneItems, group),
    [allFindings, hygieneItems, group],
  );
  const { q, repo, eco, kind, sev, rec } = filters;
  const rows = filterRows(allRows, { q, repo, eco, kind, sev, rec });
  const filtered = hasFilters(filters);
  const paged = pageOf(rows, Number(pageParam ?? "1"));

  const openRow = openId ? allRows.find((r) => r.id === openId) : undefined;
  const openIndex = openRow ? rows.findIndex((r) => r.id === openRow.id) : -1;

  const fixOne = (f: DepFinding) => router.push(agentHref(fixOnePrompt(f), f.repo_slug));
  const fixFromHere = (repoSlug: string) =>
    router.push(agentHref(fixFromHerePrompt(allFindings, repoSlug), repoSlug));

  // ── the live run ─────────────────────────────────────────────────────
  const live = run.data;
  const running = live?.status === "running" || live?.status === "queued";
  // Live clock, only while a run (or the report) is in flight: drives the
  // elapsed timers and the stuck detection (a plain render would freeze them).
  const [now, setNow] = useState(() => Date.now());
  const ticking = running || reportStartedAt !== null;
  useEffect(() => {
    if (!ticking) return;
    const first = setTimeout(() => setNow(Date.now()), 0);
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => { clearTimeout(first); clearInterval(id); };
  }, [ticking]);
  const reportElapsed = reportStartedAt === null
    ? 0 : Math.max(0, Math.round((now - reportStartedAt) / 1000));

  const startedAt = live ? new Date(live.created_at).getTime() : NaN;
  const updatedAt = live ? new Date(live.updated_at).getTime() : NaN;
  const elapsed = Number.isNaN(startedAt) ? 0 : Math.max(0, now - startedAt);
  const silentMs = Number.isNaN(updatedAt) ? 0 : Math.max(0, now - updatedAt);
  // Stuck = in flight but no progress write for STUCK_MINUTES. The run is not
  // finished and not failed, so nothing else would ever tell the user.
  const stuck = running && silentMs > STUCK_MINUTES * 60_000;
  const silentMinutes = Math.floor(silentMs / 60_000);
  const ls = live?.summary;
  const phase = ls?.phase ?? "starting";
  const repoProgress =
    typeof ls?.repos_done === "number" && typeof ls?.repos_total === "number"
      ? { value: ls.repos_done, max: ls.repos_total }
      : typeof ls?.done === "number" && typeof ls?.total === "number"
        ? { value: ls.done, max: ls.total }
        : null;
  const progressText = repoProgress
    ? `${repoProgress.value}/${repoProgress.max}${ls?.current ? ` · ${ls.current}` : ""}`
    : "";
  const timing = live
    ? `${t("deps.startedAt", { time: formatDateTime(live.created_at) })} · ${
        t("deps.elapsed", { duration: formatElapsed(elapsed) })}`
    : "";
  const cancelledByUser = /cancel/i.test(live?.error ?? "");

  // ── the summary of the run on screen ─────────────────────────────────
  const s = viewRun?.summary;
  const extra = summaryExtra(viewRun);
  const groups = extra.groups ?? {};
  const drift = extra.drift ?? {};
  const loadingSummary = run.isPending;

  // A tile is a filter: pressing it narrows the table to what it counts,
  // pressing it again lifts the filter.
  const isPressed = (k: string, r: string) => filters.kind === k && filters.rec === r;
  const toggleTile = (k: string, r: string) =>
    isPressed(k, r) ? url.set({ kind: "", rec: "" }) : url.set({ kind: k, rec: r });

  // ── filter bar ───────────────────────────────────────────────────────
  const repoOptions = useMemo(
    () => Array.from(new Set(allRows.flatMap((r) => r.repos))).sort().map((v) => ({ value: v, label: v })),
    [allRows],
  );
  const ecoOptions = useMemo(
    () => Array.from(new Set(allRows.map((r) => r.ecosystem).filter(Boolean))).sort().map((v) => ({ value: v, label: v })),
    [allRows],
  );
  const filterDefs: FilterDef[] = [
    {
      id: "repo", label: t("deps.col.repos"), value: filters.repo,
      onChange: (v) => url.set({ repo: v }), options: repoOptions,
      allLabel: t("deps.allRepos"),
    },
    {
      id: "eco", label: t("deps.col.ecosystem"), value: filters.eco,
      onChange: (v) => url.set({ eco: v }), options: ecoOptions,
    },
    {
      id: "kind", label: t("deps.col.kind"), value: filters.kind,
      onChange: (v) => url.set({ kind: v }),
      options: (["vulnerable", "outdated", "hygiene", "current"] as const)
        .map((k) => ({ value: k, label: t(`deps.kind.${k}`) })),
    },
    {
      id: "sev", label: t("deps.col.severity"), value: filters.sev,
      onChange: (v) => url.set({ sev: v }),
      options: (["critical", "high", "medium", "low"] as const)
        .map((k) => ({ value: k, label: t(`deps.sev.${k}`) })),
    },
    {
      id: "rec", label: t("deps.col.action"), value: filters.rec,
      onChange: (v) => url.set({ rec: v }),
      options: [
        { value: "update_now", label: t("deps.groupUpdateNow") },
        { value: "plan_major", label: t("deps.groupPlanMajor") },
        { value: "update_safe", label: t("deps.groupUpdateSafe") },
      ],
    },
  ];

  // ── table columns ────────────────────────────────────────────────────
  const rowName = (r: DepRow): string => {
    if (r.kind !== "hygiene") return r.name;
    const kind = t(`deps.hygieneKind.${r.hygieneKind}`);
    return r.count > 1
      ? t("deps.hygieneMany", { kind, n: String(r.count) })
      : t("deps.hygieneOne", { kind, package: r.hygiene[0]?.package ?? "" });
  };

  const columns: DataTableColumn<DepRow>[] = [
    {
      id: "package",
      header: t("deps.col.package"),
      priority: 1,
      className: "min-w-[14rem]",
      cell: (r) => (
        <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className={r.kind === "hygiene" ? "font-medium" : "break-all font-mono text-sm font-medium"}>
            {rowName(r)}
          </span>
          {r.ecosystem && <Tag>{r.ecosystem}</Tag>}
          {r.dev && <Tag>{t("deps.dev")}</Tag>}
          {r.transitive && <Tag>{t("deps.transitive")}</Tag>}
        </span>
      ),
    },
    {
      id: "severity",
      header: t("deps.col.severity"),
      priority: 2,
      className: "w-28",
      cell: (r) => <SeverityPill sev={r.sev} />,
    },
    {
      id: "versions",
      header: t("deps.col.versions"),
      priority: 3,
      mono: true,
      cell: (r) => {
        if (r.kind === "hygiene") {
          const h = r.hygiene[0];
          return <span className="break-all">{h ? `${h.location}${h.line ? `:${h.line}` : ""}` : ""}</span>;
        }
        const latest = r.findings[0]?.outdated === "none" || !r.target ? null : r.target;
        return latest
          ? <span>{r.installed} <span aria-hidden>→</span><span className="sr-only">{t("deps.detail.to")}</span> {latest}</span>
          : <span>{r.installed}</span>;
      },
    },
    {
      id: "kind",
      header: t("deps.col.kind"),
      priority: 4,
      cards: "hide",
      className: "w-32",
      cell: (r) => <Tag>{t(`deps.kind.${r.kind}`)}</Tag>,
    },
    {
      id: "repos",
      header: t("deps.col.repos"),
      priority: 5,
      mono: true,
      className: "max-w-[16rem]",
      cell: (r) => r.repos.length === 1
        ? <span className="block truncate" title={r.repos[0]}>{r.repos[0]}</span>
        : <span>{t("deps.repoCount", { n: String(r.repos.length) })}</span>,
    },
  ];

  const rowMenu = (r: DepRow): RowMenuItem[] => {
    const items: RowMenuItem[] = [
      { id: "open", label: t("deps.menu.open"), onSelect: () => setOpenId(r.id) },
    ];
    if (r.kind !== "hygiene" && r.recommendation !== "ok" && r.findings.length === 1) {
      items.push({
        id: "fix", label: t("deps.fixOne"), icon: <BotIcon aria-hidden />,
        onSelect: () => fixOne(r.findings[0]),
      });
    }
    return items;
  };

  // ── header ───────────────────────────────────────────────────────────
  const hasDoneRun = viewRun?.status === "done";
  const items = exportItems(t, exports, hasDoneRun, () => setWhyOpen(true));
  const overflow: PageHeaderMenuItem[] = [
    ...(desktop ? [] : items.map((i) => ({
      key: i.key, label: i.label, disabled: i.disabled, href: i.href, onSelect: i.onSelect,
    }))),
    { key: "report", label: t("deps.menu.aiReport"), disabled: !hasDoneRun, onSelect: () => setReportOpen(true) },
    { key: "help", label: t("deps.helpTitle"), onSelect: () => setHelpOpen(true) },
  ];

  const runButton = !canRun ? undefined : (
    <Button
      onClick={() => (stuck ? start.mutate({ force: true }) : setRunOpen(true))}
      disabled={start.isPending || (running && !stuck)}
    >
      {running && !stuck
        ? <RefreshCwIcon aria-hidden className="animate-spin" />
        : stuck
          ? <RefreshCwIcon aria-hidden />
          : <PlayIcon aria-hidden />}
      {stuck ? t("deps.restartAudit") : running ? t("deps.running") : t("deps.runAudit")}
    </Button>
  );

  const neverAudited = run.isSuccess && !live && !viewRun;

  return (
    <PageShell width="wide" className="deps-page">
      <PageHeader
        variant="current"
        title={t("deps.title")}
        description={t("deps.subtitle")}
        tabs={<SectionTabs set="sources" />}
        secondary={desktop ? [<ExportMenu key="export" items={items} hasRun={hasDoneRun} />] : []}
        primary={runButton}
        overflow={overflow}
      />

      {run.isError ? (
        <ErrorState error={run.error} onRetry={() => void run.refetch()} retrying={run.isFetching} />
      ) : neverAudited ? (
        <EmptyState
          variant="first-use"
          icon={PackageSearchIcon}
          title={t("deps.emptyTitle")}
          description={t("deps.empty")}
          action={canRun
            ? <Button onClick={() => setRunOpen(true)}><PlayIcon aria-hidden />{t("deps.runAudit")}</Button>
            : undefined}
        >
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.exportNeedRun")}</p>
        </EmptyState>
      ) : (
        <>
          {running && live && (
            <ProgressLine
              sentence={t(`deps.phase.${phase}`)}
              value={repoProgress?.value}
              max={repoProgress?.max}
              estimate={[progressText, timing, t("deps.lastProgress", { time: formatDateTime(live.updated_at) })]
                .filter(Boolean).join(" · ")}
            />
          )}

          {stuck && (
            <Callout tone="warning">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">{t("deps.stuckTitle", { minutes: String(silentMinutes) })}</p>
                  <p className="mt-0.5 opacity-90">{t("deps.stuckBody")}</p>
                  <p className="mt-0.5 opacity-80">{timing}</p>
                </div>
                {canRun && <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                  <Button size="sm" className="h-11 sm:h-8" disabled={start.isPending}
                    onClick={() => start.mutate({ force: true })}>
                    <RefreshCwIcon aria-hidden className={`mr-1 h-3.5 w-3.5 ${start.isPending ? "animate-spin" : ""}`} />
                    {t("deps.restartAudit")}
                  </Button>
                  <Button size="sm" variant="outline" className="h-11 sm:h-8" disabled={cancel.isPending}
                    onClick={() => cancel.mutate()}>
                    <CircleSlashIcon aria-hidden className="mr-1 h-3.5 w-3.5" />
                    {t("deps.cancelAudit")}
                  </Button>
                </div>}
              </div>
            </Callout>
          )}

          {live?.status === "error" && (
            <Callout tone={cancelledByUser ? "warning" : "danger"}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">
                    {cancelledByUser ? t("deps.cancelledTitle") : t("deps.errorTitle")}
                  </p>
                  <p className="mt-0.5 whitespace-pre-wrap break-words opacity-90">
                    {live.error || t("deps.errorUnknown")}
                  </p>
                  <p className="mt-0.5 opacity-80">
                    {t("deps.startedAt", { time: formatDateTime(live.created_at) })}
                    {" · "}
                    {t("deps.lastProgress", { time: formatDateTime(live.updated_at) })}
                  </p>
                </div>
                {canRun && <Button size="sm" variant="outline" className="h-11 sm:h-8" disabled={start.isPending}
                  onClick={() => start.mutate({ force: true })}>
                  <RefreshCwIcon aria-hidden className={`mr-1 h-3.5 w-3.5 ${start.isPending ? "animate-spin" : ""}`} />
                  {t("deps.restartAudit")}
                </Button>}
              </div>
            </Callout>
          )}

          {viewRun && s && (
            <>
              <SummaryLine run={viewRun} previous={showingPrevious} />

              {(s.vuln_check_errors ?? 0) > 0 && (
                <Callout tone="warning">{t("deps.vulnCheckFailed")}</Callout>
              )}
              {(s.repos_total ?? 0) === 0 && (
                <Callout tone="info">{t("deps.noReposInScope")}</Callout>
              )}

              <StatTileGrid>
                <StatTile
                  label={t("deps.tile.vulnerable")}
                  value={s.vulnerable ?? 0}
                  status={(s.vulnerable ?? 0) > 0
                    ? { icon: ShieldAlertIcon, word: t("deps.tile.needsFix") }
                    : undefined}
                  tone="danger"
                  note={(extra.transitive_vulnerable ?? 0) > 0
                    ? t("deps.tile.transitiveNote", { n: String(extra.transitive_vulnerable ?? 0) })
                    : undefined}
                  pressed={isPressed("vulnerable", "")}
                  onPress={() => toggleTile("vulnerable", "")}
                />
                <StatTile
                  label={t("deps.groupUpdateNow")}
                  value={groups.update_now ?? 0}
                  status={(groups.update_now ?? 0) > 0
                    ? { icon: WrenchIcon, word: t("deps.tile.fixExists") }
                    : undefined}
                  tone="warning"
                  pressed={isPressed("", "update_now")}
                  onPress={() => toggleTile("", "update_now")}
                />
                <StatTile
                  label={t("deps.groupPlanMajor")}
                  value={drift.major ?? 0}
                  status={(drift.major ?? 0) > 0
                    ? { icon: GaugeIcon, word: t("deps.tile.plan") }
                    : undefined}
                  tone="info"
                  pressed={isPressed("", "plan_major")}
                  onPress={() => toggleTile("", "plan_major")}
                />
                <StatTile
                  label={t("deps.kind.hygiene")}
                  value={extra.hygiene?.total ?? 0}
                  pressed={isPressed("hygiene", "")}
                  onPress={() => toggleTile("hygiene", "")}
                />
              </StatTileGrid>
            </>
          )}
          {loadingSummary && !viewRun && (
            <StatTileGrid>
              {[0, 1, 2, 3].map((i) => <StatTile key={i} label="" value="" loading />)}
            </StatTileGrid>
          )}

          {(viewRun || loadingSummary) && (
            <div className="space-y-3">
              <FilterBar
                search={{
                  value: searchDraft,
                  onChange: setSearchDraft,
                  placeholder: t("deps.search.placeholder"),
                  label: t("deps.search.label"),
                }}
                filters={filterDefs}
                maxVisible={5}
                sort={{
                  value: group,
                  onChange: (v) => url.set({ group: v }),
                  label: t("deps.group.label"),
                  options: [
                    { value: "finding", label: t("deps.group.finding") },
                    { value: "repository", label: t("deps.group.repository") },
                  ],
                }}
                onClearAll={url.clear}
                actions={filters.repo ? (
                  <Button size="sm" onClick={() => fixFromHere(filters.repo)}>
                    <BotIcon aria-hidden />{t("deps.fixFromHere")}
                  </Button>
                ) : undefined}
              />

              <DataTable
                label={t("deps.table.label")}
                columns={columns}
                rows={paged.rows}
                rowId={(r) => r.id}
                rowLabel={rowName}
                onOpen={(r) => setOpenId(r.id)}
                openId={openId}
                rowMenu={rowMenu}
                groupBy={group === "repository" ? (r) => r.repos[0] ?? "" : undefined}
                groupLabel={(key, groupRows) => (
                  <span className="inline-flex items-baseline gap-2">
                    <span className="font-mono">{key}</span>
                    <span className="text-[var(--color-muted-foreground)]">{groupRows.length}</span>
                  </span>
                )}
                loading={run.isPending || findings.isLoading}
                error={findings.isError ? (
                  <ErrorState
                    error={findings.error}
                    onRetry={() => void findings.refetch()}
                    retrying={findings.isFetching}
                  />
                ) : undefined}
                filtered={filtered}
                // Zero rows with no filter can only mean nothing was found to
                // audit — no manifests (or no repos) in scope.
                empty={
                  <EmptyState
                    variant="first-use"
                    icon={PackageSearchIcon}
                    title={t("deps.noPackages")}
                    description={t("deps.noPackagesDesc")}
                  />
                }
                filteredEmpty={
                  <EmptyState
                    variant="compact"
                    icon={SearchXIcon}
                    title={t("deps.noMatch")}
                    onClearFilters={url.clear}
                  />
                }
                pagination={rows.length > PAGE_SIZE || paged.page > 1 ? {
                  from: paged.from, to: paged.to, total: paged.total,
                  hasPrevious: paged.hasPrevious, hasNext: paged.hasNext,
                  onPrevious: () => setPageParam(String(paged.page - 1)),
                  onNext: () => setPageParam(String(paged.page + 1)),
                } : undefined}
              />

              {(extra.hygiene?.total ?? 0) > hygieneItems.length && (
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("deps.hygieneTruncated", {
                    shown: String(hygieneItems.length),
                    total: String(extra.hygiene?.total ?? 0),
                  })}
                </p>
              )}
            </div>
          )}
        </>
      )}

      <SidePanel
        open={!!openId}
        onClose={() => setOpenId(null)}
        title={openRow ? <span className={openRow.kind === "hygiene" ? "" : "font-mono"}>{rowName(openRow)}</span> : t("deps.title")}
        status={openRow ? <SeverityPill sev={openRow.sev} /> : undefined}
        state={openRow ? "ready" : findings.isLoading || run.isPending ? "loading" : "notFound"}
        notFoundContent={<p className="text-sm text-[var(--color-muted-foreground)]">{t("deps.detail.notFound")}</p>}
        onPrevious={openIndex > 0 ? () => setOpenId(rows[openIndex - 1].id) : undefined}
        onNext={openIndex >= 0 && openIndex < rows.length - 1 ? () => setOpenId(rows[openIndex + 1].id) : undefined}
        footer={openRow ? <FixFromHere row={openRow} onFix={fixOne} /> : undefined}
      >
        {openRow && <RowDetail row={openRow} />}
      </SidePanel>

      <RunAuditDialog
        open={runOpen}
        onOpenChange={setRunOpen}
        scope={scope}
        autoReport={autoReport}
        onAutoReportChange={setAutoReport}
        submitting={start.isPending}
        restart={stuck}
        onRun={() => start.mutate({ force: stuck })}
      />
      <AiReportDialog
        open={reportOpen}
        onOpenChange={setReportOpen}
        engine={reportEngine}
        onEngineChange={setReportEngine}
        temperature={reportTemp}
        onTemperatureChange={setReportTemp}
        pending={report.isPending}
        elapsed={reportElapsed}
        onGenerate={() => report.mutate()}
        report={viewRun?.summary.ai_report}
        reportEngine={viewRun?.summary.ai_report_engine}
        reportError={viewRun?.summary.ai_report_error}
        canGenerate={hasDoneRun}
      />
      <HelpDialog open={helpOpen} onOpenChange={setHelpOpen} />
      <WhyExportDialog
        open={whyOpen}
        onOpenChange={setWhyOpen}
        repoCount={viewRun?.summary.repos_scanned ?? 0}
      />
    </PageShell>
  );
}
