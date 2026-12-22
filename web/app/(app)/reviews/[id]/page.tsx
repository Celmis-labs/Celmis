"use client";

/**
 * /reviews/<id> — one run: how it ended (Summary), what it found (Findings,
 * each opening beside the lines it points at) and what it read (Changes, the
 * diff with the findings marked on it). Beside it, the pull request, the
 * verdict and the stages the run went through.
 *
 * The tab is part of the URL (?tab=findings), so a link lands on the part of
 * the run it means and Back returns to the list with its filters.
 */

import { Suspense, useMemo, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeftIcon, FileSearchIcon, RefreshCwIcon } from "lucide-react";

import {
  ApiError, feedbackApi, findingsApi, pullRequestsApi, reviewRunsApi, type FindingOut,
} from "@/lib/api";
import { useT } from "@/lib/i18n";
import { settingsHref } from "@/lib/review-settings-routes";
import { useToken } from "@/lib/use-token";
import { cn } from "@/lib/utils";
import { DiffViewer } from "@/components/diff-viewer";
import { PageHeader, PageShell } from "@/components/page-shell";
import { WorkspaceBadge } from "@/components/workspace-badge";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { RunStatePill } from "@/components/ui/run-state";
import { Skeleton } from "@/components/ui/skeleton";
import { RUN_STATUS_LABEL_KEY, toRunStatus } from "@/components/ui/status";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ErrorState } from "../_components/error-state";
import type { FeedbackState } from "../_components/finding-card";
import { FindingsTab, marksOf } from "../_components/findings-tab";
import { ManualFixDialog } from "../_components/manual-fix-dialog";
import {
  RunMenu, canRerun, isRerunBlocked, useIsAdmin, useRerun,
} from "../_components/run-actions";
import {
  ACTIVE_STATES, LIST_KEY, hostUrl, noFindingsKey, prKey, runPr, runState, shortRef,
} from "../_components/run-helpers";
import { RunRail } from "../_components/run-rail";
import { SummaryTab } from "../_components/summary-tab";
import { useMediaQuery } from "../_components/use-media-query";

const TABS = ["summary", "findings", "changes"] as const;
type Tab = (typeof TABS)[number];
const PAGE = 50;

export default function RunPage() {
  // useSearchParams needs a Suspense boundary above it to prerender.
  return (
    <Suspense fallback={null}>
      <Run />
    </Suspense>
  );
}

function BackLink() {
  const t = useT();
  // The list's filters, as the list last wrote them; the plain list when
  // there are none (or storage is unavailable). Server and first paint agree
  // on the plain list.
  const remembered = useSyncExternalStore(
    () => () => {},
    () => {
      try { return sessionStorage.getItem(LIST_KEY) ?? ""; } catch { return ""; }
    },
    () => "",
  );
  const href = `/reviews${remembered}`;
  return (
    <Link
      href={href}
      className="inline-flex w-fit items-center gap-1 rounded text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
    >
      <ChevronLeftIcon aria-hidden className="size-4" />
      {t("reviews.run.back")}
    </Link>
  );
}

function Run() {
  const { id: rawId } = useParams<{ id: string }>();
  const id = decodeURIComponent(rawId ?? "");
  const token = useToken();
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const isAdmin = useIsAdmin();
  const wide = useMediaQuery("(min-width: 1024px)");

  const tabParam = params.get("tab");
  const tab: Tab = (TABS as readonly string[]).includes(tabParam ?? "") ? (tabParam as Tab) : "summary";
  const setTab = (next: Tab) => {
    const qs = new URLSearchParams(params.toString());
    if (next === "summary") qs.delete("tab");
    else qs.set("tab", next);
    const s = qs.toString();
    router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
  };

  const [pages, setPages] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ file: string; line: number } | null>(null);
  const [fixOpen, setFixOpen] = useState(false);
  const [railOpen, setRailOpen] = useState(false);

  const runQ = useQuery({
    queryKey: ["review-run", id],
    queryFn: () => reviewRunsApi.get(token!, id),
    enabled: !!token && !!id,
    // A run in flight fills in as it goes.
    refetchInterval: (q) => (ACTIVE_STATES.has(runState(q.state.data ?? { verdict: "", status: "complete" })) ? 5000 : false),
  });
  const run = runQ.data;
  const state = run ? runState(run) : "";
  // The state the page opened with. A change from it (the poll above) is said
  // once in a polite status; the state it opened with is on the page already.
  const [openedIn, setOpenedIn] = useState<{ id: string; state: string } | null>(null);
  if (state && openedIn?.id !== id) setOpenedIn({ id, state });
  const stateChanged = openedIn?.id === id && state !== "" && state !== openedIn.state;
  // Drift is counted apart from the model's findings, so a run whose only
  // result is deterministic still opens its findings.
  const hasFindings = (run?.findings_count ?? 0) > 0 || (run?.drift_hits ?? 0) > 0;
  const pr = run ? runPr(run) : { provider: null, repo: null, number: null };

  const findingsQ = useQuery({
    queryKey: ["findings", id, pages],
    queryFn: () => findingsApi.list(token!, id, { limit: PAGE * pages, offset: 0 }),
    enabled: !!token && !!run && hasFindings,
    placeholderData: keepPreviousData,
  });
  const feedbackQ = useQuery({
    queryKey: ["feedback", id],
    queryFn: () => feedbackApi.forRun(token!, id),
    enabled: !!token && !!run && hasFindings,
  });
  // The diff is fetched when somebody asks for it: the Changes tab, or a
  // finding that shows its lines.
  const diffQ = useQuery({
    queryKey: ["diff", id],
    queryFn: () => findingsApi.diff(token!, id),
    enabled: !!token && !!run && (tab === "changes" || selectedId !== null),
  });
  // The title of the pull request: a run records the reference, not the title.
  const titleQ = useQuery({
    queryKey: ["pr-title", pr.repo, pr.number],
    queryFn: () => pullRequestsApi.list(token!, { repo: pr.repo ?? undefined, q: String(pr.number), limit: 100 }),
    enabled: !!token && !!pr.repo && !!pr.number,
    staleTime: 60_000,
  });
  const known = titleQ.data?.items.find(
    (p) => prKey(p.repo, p.number) === prKey(pr.repo, pr.number),
  ) ?? null;

  const feedback = useMemo(() => {
    const m = new Map<string, FeedbackState>();
    for (const f of feedbackQ.data ?? []) m.set(f.finding_key, f.state as FeedbackState);
    return m;
  }, [feedbackQ.data]);
  const findings = useMemo(() => findingsQ.data?.findings ?? [], [findingsQ.data]);
  const marks = useMemo(
    () => marksOf(findings, (s) => t(`reviews.sev.${s === "critical" || s === "error" || s === "warning" ? s : "info"}`)),
    [findings, t],
  );
  const rerun = useRerun({ pr_ref: run?.pr_ref ?? "" });
  const selected = findings.find((f) => f.id === selectedId) ?? null;

  const viewInChanges = (f: FindingOut) => {
    setFocus({ file: f.file_path, line: f.line });
    setSelectedId(null);
    setTab("changes");
  };

  // A failed background poll keeps the page that is already loaded.
  if (runQ.isError && !run) {
    const missing = runQ.error instanceof ApiError && runQ.error.status === 404;
    return (
      <PageShell width="wide">
        <BackLink />
        {missing ? (
          <EmptyState
            icon={FileSearchIcon}
            title={t("reviews.run.notFound")}
            description={t("reviews.run.notFoundHint")}
            action={<Link href="/reviews" className="text-sm font-medium text-[var(--color-primary)] hover:underline">{t("reviews.run.back")}</Link>}
          />
        ) : (
          <ErrorState title={t("reviews.run.loadFailed")} error={runQ.error} onRetry={() => runQ.refetch()} />
        )}
      </PageShell>
    );
  }
  if (!run) {
    return (
      <PageShell width="wide">
        <BackLink />
        <div role="status" aria-busy="true" className="space-y-4">
          <span className="sr-only">{t("common.loading")}</span>
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-9 w-72" />
          <Skeleton className="h-40 w-full" />
        </div>
      </PageShell>
    );
  }

  const ref = shortRef(pr, run.pr_ref || t("reviews.unknownRef"));
  const host = hostUrl(pr, known);
  const total = run.findings_count ?? 0;
  const rail = (
    <RunRail run={run} pr={pr} host={host} branch={findingsQ.data?.pr.head_ref ?? null} />
  );
  const fixInitial = {
    repo: findingsQ.data?.pr.repo ?? pr.repo,
    pr_number: findingsQ.data?.pr.number ?? pr.number,
    head_ref: findingsQ.data?.pr.head_ref,
    head_sha: findingsQ.data?.pr.head_sha,
    file_path: selected?.file_path,
    line_start: selected?.line,
    line_end: selected?.line,
    replacement: selected?.suggestion,
    finding_id: selected?.id,
  };

  return (
    <PageShell width="wide">
      <span role="status" className="sr-only">
        {stateChanged ? t(RUN_STATUS_LABEL_KEY[toRunStatus(state)]) : ""}
      </span>
      <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)} className="gap-6">
        <div className="space-y-3">
          <BackLink />
          <PageHeader
            title={(
              <>
                <span className="font-mono">{ref}</span>
                {known?.title && <span className="ml-2 font-normal">{known.title}</span>}
              </>
            )}
            badge={(
              <>
                <RunStatePill state={toRunStatus(state)}
                  title={(run.agents_failed ?? []).length > 0
                    ? t("reviews.agentsFailed", { agents: (run.agents_failed ?? []).join(", ") })
                    : undefined} />
                <WorkspaceBadge className="ml-2" />
              </>
            )}
            actions={(
              <>
                {canRerun(run, isAdmin) && (
                  <Button
                    variant="outline"
                    onClick={() => rerun.mutate()}
                    disabled={isRerunBlocked(run, rerun.isPending)}
                  >
                    <RefreshCwIcon aria-hidden className={rerun.isPending ? "animate-spin motion-reduce:animate-none" : ""} />
                    {rerun.isPending ? t("reviews.queueing") : t("reviews.rerun")}
                  </Button>
                )}
                <RunMenu run={run} isAdmin={false} hostUrl={host}
                  label={t("reviews.runs.moreActions")}>
                  <DropdownMenuItem onSelect={() => setFixOpen(true)}>
                    {t("reviews.run.manualFix")}
                  </DropdownMenuItem>
                  <DropdownMenuItem asChild>
                    <Link href={settingsHref({})}>{t("reviews.runs.reviewSettings")}</Link>
                  </DropdownMenuItem>
                </RunMenu>
              </>
            )}
            tabs={(
              <TabsList>
                <TabsTrigger value="summary">{t("reviews.run.tabSummary")}</TabsTrigger>
                <TabsTrigger value="findings">
                  {t("reviews.run.tabFindings")}
                  {hasFindings && (
                    <span className="ml-1.5 tabular-nums text-[var(--color-muted-foreground)]">{total}</span>
                  )}
                </TabsTrigger>
                <TabsTrigger value="changes">{t("reviews.run.tabChanges")}</TabsTrigger>
              </TabsList>
            )}
          />
        </div>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0">
            {!wide && (
              <div className="mb-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]">
                <Button
                  type="button"
                  variant="ghost"
                  aria-expanded={railOpen}
                  aria-controls="run-rail-details"
                  onClick={() => setRailOpen((v) => !v)}
                  className="w-full justify-between rounded-lg px-4 font-medium text-[var(--color-foreground)]"
                >
                  {t("reviews.run.railDetails")}
                  <ChevronLeftIcon aria-hidden className={cn("size-4 transition-transform", railOpen ? "rotate-90" : "-rotate-90")} />
                </Button>
                {railOpen && (
                  <div id="run-rail-details" className="border-t border-[var(--color-border)]">{rail}</div>
                )}
              </div>
            )}
            <TabsContent value="summary" className="mt-0">
              <SummaryTab run={run} findingsCount={total} onSeeFindings={() => setTab("findings")} />
            </TabsContent>
            <TabsContent value="findings" className="mt-0">
              {hasFindings ? (
                <FindingsTab
                  runId={id}
                  payload={findingsQ.data}
                  loading={findingsQ.isPending}
                  error={findingsQ.error}
                  onRetry={() => findingsQ.refetch()}
                  loadMore={() => setPages((p) => p + 1)}
                  selectedId={selectedId}
                  onSelect={setSelectedId}
                  feedback={feedback}
                  diff={{
                    diff: diffQ.data?.diff ?? null,
                    available: diffQ.data?.available ?? true,
                    loading: diffQ.isPending,
                    error: diffQ.isError ? (diffQ.error as Error).message : null,
                    retry: () => diffQ.refetch(),
                  }}
                  onViewInChanges={viewInChanges}
                />
              ) : (
                <p className="text-sm text-[var(--color-muted-foreground)]">
                  {t(noFindingsKey(state))}
                </p>
              )}
            </TabsContent>
            <TabsContent value="changes" className="mt-0">
              <DiffViewer
                diff={diffQ.data?.diff ?? null}
                available={diffQ.data?.available ?? true}
                loading={diffQ.isPending}
                error={diffQ.isError ? (diffQ.error as Error).message : null}
                onRetry={() => diffQ.refetch()}
                marks={marks}
                activePath={focus?.file ?? null}
                onActivePathChange={() => setFocus(null)}
                focusLine={focus?.line ?? null}
                onSelectMark={(m) => { setSelectedId(m.id); setTab("findings"); }}
              />
            </TabsContent>
          </div>
          {wide && <div className="min-w-0">{rail}</div>}
        </div>
      </Tabs>
      <ManualFixDialog
        key={`${fixOpen}-${selected?.id ?? ""}`}
        open={fixOpen}
        onOpenChange={setFixOpen}
        runId={id}
        initial={fixInitial}
      />
    </PageShell>
  );
}
