"use client";

/**
 * Home › Overview.
 *
 * What needs the signed-in person first, then four numbers that each open the
 * list they count, then the latest review runs as a table. While Setup is not
 * complete a strip at the top says how far it is. Each block loads on its own:
 * one that fails shows its own error and the others stay.
 *
 * Data: the review history (also Review › Runs' cache entry), plus a read of
 * what the tiles count (open findings, the last dependency audit, spend) and,
 * for the people who act on them, pending access requests and rule proposals.
 */

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import { CircleAlertIcon, TriangleAlertIcon } from "lucide-react";

import {
  accessRequestsApi, api, issuesApi, memoriesApi, spendApi, type ReviewRunOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useStoredString } from "@/lib/use-stored-string";
import { useI18n } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { takeFlash } from "@/lib/flash-toast";
import { startMainTour } from "@/lib/tour";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { useCanEditPrompts } from "@/lib/use-analytics-access";
import { buttonVariants } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { classifyError } from "@/components/ui/error-sentence";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";
import { Badge } from "@/components/ui/badge";
import { StatusPill } from "@/components/ui/status";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { AccessRequestBanner } from "@/components/access-request";
import { useSetupProgress } from "@/app/(app)/onboarding/_components/use-setup-progress";
import { SetupStrip } from "./_components/setup-strip";
import { WaitingList, type WaitingRow } from "./_components/waiting-list";
import {
  pickWaitingRuns, prParts, runPill, runsWithinDays, summaryLine,
} from "./_components/dashboard-logic";

const HISTORY_LIMIT = 50;
const TABLE_ROWS = 10;
const TIPS_KEY = "celmis:tips";

export default function DashboardPage() {
  const { t, locale } = useI18n();
  const token = useToken();
  const { data: session } = useSession();
  const isSuperadmin = Boolean(session?.isSuperadmin);
  const canManage = useCanManageWorkspace();
  const canEditRules = useCanEditPrompts();
  const setup = useSetupProgress();

  // "Joined Acme as Member": kept by the invitation page across its full load.
  useEffect(() => {
    const message = takeFlash(window.sessionStorage);
    if (message) toast.success(message);
  }, []);

  // Same entry as Review › Runs, so arriving from either costs one request.
  const history = useQuery({
    queryKey: ["history", HISTORY_LIMIT],
    queryFn: () => api<ReviewRunOut[]>(`/api/reviews/history?limit=${HISTORY_LIMIT}`, { token }),
    enabled: !!token,
  });
  const findings = useQuery({
    queryKey: ["home-issues-summary"],
    queryFn: () => issuesApi.summary(token!),
    enabled: !!token,
    retry: false,
  });
  // Same entry as the Setup step that runs the audit.
  const audit = setup.depsRun;
  const spend = useQuery({
    queryKey: ["home-spend-30"],
    queryFn: () => spendApi.summary(token!, 30),
    enabled: !!token && canManage === true,
    retry: false,
  });
  const accessPending = useQuery({
    queryKey: ["home-access-pending"],
    queryFn: () => accessRequestsApi.list(token!, "pending"),
    enabled: !!token && isSuperadmin,
    retry: false,
  });
  const proposals = useQuery({
    queryKey: ["home-memories-pending"],
    queryFn: () => memoriesApi.list(token!, { status: "pending" }),
    enabled: !!token && canEditRules === true,
    retry: false,
  });

  const [tips, setTips] = useStoredString(TIPS_KEY);
  const dismissed = tips === "off";
  const dismissSetup = () => setTips("off");
  // Read once per visit: "the last 7 days" does not need to tick while open.
  const [now] = useState(() => Date.now());

  const runs = history.data ?? [];
  // A workspace with nothing in it: no code host, no repository, no run.
  const emptyWorkspace =
    !setup.loading && !history.isPending && !setup.gitConnected && !setup.repoAdded && runs.length === 0;
  // Viewers and members cannot configure anything, so no setup strip for them.
  const showSetup = canManage === true && !setup.allDone && !setup.loading && (emptyWorkspace || !dismissed);

  // ── Waiting for you ──
  const waiting: WaitingRow[] = [];
  for (const { run, kind } of pickWaitingRuns(runs, 5)) {
    const { repo, number } = prParts(run);
    waiting.push({
      id: `run-${run.id || run.pr_ref}`,
      href: "/reviews",
      title: number != null ? `${repo} #${number}` : (repo || t("reviews.unknownRef")),
      sub: summaryLine(run.summary) || undefined,
      pill: kind === "failed"
        ? { status: "failed", label: "dashboard.waiting.failed" }
        : { status: "waiting", label: "dashboard.waiting.changes" },
      action: t("dashboard.waiting.openRun"),
    });
  }
  const accessCount = accessPending.data?.length ?? 0;
  if (accessCount > 0) {
    waiting.push({
      id: "access", href: "/admin/access-requests",
      title: t("dashboard.waiting.access", { count: accessCount }),
      pill: { status: "waiting", label: "runState.waiting" },
      action: t("dashboard.waiting.reviewAccess"),
    });
  }
  const proposalCount = proposals.data?.counts?.pending ?? 0;
  if (proposalCount > 0) {
    waiting.push({
      id: "proposals", href: "/memories",
      title: t("dashboard.waiting.proposals", { count: proposalCount }),
      pill: { status: "waiting", label: "runState.waiting" },
      action: t("dashboard.waiting.reviewProposals"),
    });
  }

  // A source that failed (other than "you may not see that", which hides its
  // rows by design) must not read as "nothing is waiting".
  const waitingSources = [history, accessPending, proposals];
  const failedSource = waitingSources.find(
    (q) => q.isError && classifyError(q.error).kind !== "forbidden",
  );
  const waitingError = failedSource?.error;

  // ── Tiles: each is a link to the list it counts, and absent when the
  //    person cannot open that list. ──
  const forbidden = (q: { isError: boolean; error: unknown }) =>
    q.isError && classifyError(q.error).kind === "forbidden";
  const failedStatus = { icon: CircleAlertIcon, word: t("dashboard.stat.error") };
  const money = (usd: number) =>
    new Intl.NumberFormat(locale, { style: "currency", currency: "USD" }).format(usd);
  const vulnerable = (audit.data?.summary as { vulnerable?: number } | undefined)?.vulnerable;
  const runCount = runsWithinDays(runs, 7, now);

  const tiles: React.ReactNode[] = [];
  if (!forbidden(findings)) {
    tiles.push(
      <TileLink key="findings" href="/issues">
        <StatTile
          label={t("dashboard.stat.findings")}
          value={findings.data?.backlog_open ?? "—"}
          loading={findings.isPending}
          status={findings.isError ? failedStatus : undefined}
          tone="danger"
        />
      </TileLink>,
    );
  }
  tiles.push(
    <TileLink key="runs" href="/reviews">
      <StatTile
        label={t("dashboard.stat.runs")}
        value={runs.length >= HISTORY_LIMIT && runCount >= HISTORY_LIMIT ? `${runCount}+` : runCount}
        loading={history.isPending}
        status={history.isError ? failedStatus : undefined}
        tone="danger"
      />
    </TileLink>,
  );
  if (!forbidden(audit)) {
    tiles.push(
      <TileLink key="vuln" href="/dependencies">
        <StatTile
          label={t("dashboard.stat.vulnerable")}
          value={vulnerable ?? "—"}
          loading={audit.isPending}
          note={!audit.isPending && !audit.isError && !audit.data ? t("dashboard.stat.noAudit") : undefined}
          status={audit.isError
            ? failedStatus
            : (vulnerable ?? 0) > 0
              ? { icon: TriangleAlertIcon, word: t("dashboard.stat.needsFix") }
              : undefined}
          tone={audit.isError ? "danger" : "warning"}
        />
      </TileLink>,
    );
  }
  if (canManage === true && !forbidden(spend)) {
    tiles.push(
      <TileLink key="spend" href="/admin/usage">
        <StatTile
          label={t("dashboard.stat.spend")}
          value={spend.data ? money(spend.data.cost_usd) : "—"}
          loading={spend.isPending}
          status={spend.isError ? failedStatus : undefined}
          tone="danger"
        />
      </TileLink>,
    );
  }

  // ── Recent review runs ──
  const columns: DataTableColumn<ReviewRunOut>[] = [
    {
      id: "pr", header: t("dashboard.col.pr"), priority: 1, link: true,
      cell: (r) => {
        const { repo, number } = prParts(r);
        const line = summaryLine(r.summary, 90);
        return (
          <span className="block min-w-0">
            <span className="block truncate font-medium">
              {number != null ? `#${number}` : (repo || t("reviews.unknownRef"))}
            </span>
            {line && <span className="block truncate text-xs text-[var(--color-muted-foreground)]">{line}</span>}
            {r.cross_repo_callers > 0 && (
              <Badge variant="brand" className="mt-1">{t("dashboard.crossRepoCallers", { count: r.cross_repo_callers })}</Badge>
            )}
          </span>
        );
      },
    },
    {
      id: "repo", header: t("dashboard.col.repo"), priority: 4, mono: true,
      cell: (r) => <span className="block truncate">{prParts(r).repo}</span>,
    },
    {
      id: "verdict", header: t("dashboard.col.verdict"), priority: 2,
      cell: (r) => { const p = runPill(r); return <StatusPill status={p.status} label={t(p.label)} icon />; },
    },
    {
      id: "findings", header: t("dashboard.col.findings"), priority: 3, numeric: true,
      cell: (r) => r.findings_count,
    },
    {
      id: "when", header: t("dashboard.col.when"), priority: 5,
      cell: (r) => (
        <span className="whitespace-nowrap tabular-nums text-[var(--color-muted-foreground)]">
          {formatDateTime(r.started_at)}
          {r.elapsed_seconds != null && ` · ${Math.round(r.elapsed_seconds)}s`}
        </span>
      ),
    },
  ];

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("dashboard.homeTitle")}
        description={t("dashboard.homeDescription")}
        tabs={<SectionTabs set="dashboard" />}
        /* The product tour stays reachable, from the menu instead of a lone
           help button beside the title. */
        overflow={[{ key: "tour", label: t("tour.start"), onSelect: () => startMainTour(t) }]}
      />

      {/* Only for an account whose one workspace is its personal one. */}
      <AccessRequestBanner />

      {showSetup && (
        <SetupStrip
          steps={setup.steps}
          next={setup.nextStep}
          expanded={emptyWorkspace}
          onDismiss={emptyWorkspace ? undefined : dismissSetup}
        />
      )}

      {emptyWorkspace ? (
        <EmptyState
          variant="first-use"
          title={t("dashboard.empty.title")}
          description={t(canManage === true ? "dashboard.empty.body" : "dashboard.empty.bodyViewer")}
          action={canManage === true ? (
            <Link href="/onboarding" className={buttonVariants({ size: "default" })}>
              {t("dashboard.empty.cta")}
            </Link>
          ) : undefined}
        />
      ) : (
        <>
          <WaitingList
            rows={waiting}
            loading={history.isPending}
            error={waitingError}
            onRetry={() => { for (const q of waitingSources) if (q.isError) void q.refetch(); }}
            retrying={waitingSources.some((q) => q.isFetching)}
          />

          <StatTileGrid>{tiles}</StatTileGrid>

          <section aria-labelledby="home-runs" className="space-y-2">
            <div className="flex items-baseline justify-between gap-3">
              <h2 id="home-runs" className="font-mono text-2xs font-medium uppercase tracking-wider text-[var(--color-muted-foreground)]">
                {t("dashboard.runs.title")}
              </h2>
              <Link href="/reviews" className="rounded-sm text-sm font-medium text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
                {t("dashboard.runs.viewAll")} →
              </Link>
            </div>
            <DataTable
              label={t("dashboard.runs.title")}
              columns={columns}
              rows={runs.slice(0, TABLE_ROWS)}
              rowId={(r) => r.id || `${r.pr_ref}-${r.started_at}`}
              rowLabel={(r) => r.pr_ref}
              rowHref={() => "/reviews"}
              loading={history.isPending}
              loadingDelayMs={1000}
              error={history.isError ? (
                <ErrorState error={history.error} onRetry={() => history.refetch()} retrying={history.isFetching} />
              ) : undefined}
              empty={
                <EmptyState
                  variant="compact"
                  title={t("dashboard.runs.none")}
                />
              }
            />
          </section>
        </>
      )}
    </PageShell>
  );
}

/** A tile that is a link: a visible focus ring on the tile itself; its label
 *  and number are its accessible name. */
function TileLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className="block min-w-0 rounded-xl transition-shadow hover:shadow-[var(--shadow-sm)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] [&>div]:transition-colors [&>div]:hover:bg-[var(--color-accent)]"
    >
      {children}
    </Link>
  );
}
