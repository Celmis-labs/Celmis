"use client";

/**
 * /reviews — Review › Runs: what the reviewers did on each pull request.
 *
 * One table of runs, a search and three filters (all kept in the URL, so Back
 * from a run returns to the same list), and "Run review" as the one primary
 * action. A row opens its run at /reviews/<id>. The auto-review switch and the
 * webhook setup that used to be cards on this page are one step away in the
 * menu while they move to Repositories and Connections.
 */

import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  GitPullRequestIcon, MoreHorizontalIcon, SlidersHorizontalIcon, SparklesIcon,
  WebhookIcon, WorkflowIcon,
} from "lucide-react";

import { api, pullRequestsApi, type RepoOut, type ReviewRunOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { settingsHref } from "@/lib/review-settings-routes";
import { useToken } from "@/lib/use-token";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { WorkspaceBadge } from "@/components/workspace-badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { ErrorState } from "./_components/error-state";
import { FilterBar } from "./_components/filter-bar";
import { useIsAdmin } from "./_components/run-actions";
import { RunReviewDialog } from "./_components/run-review-dialog";
import {
  LIST_KEY, prKey, runHref, runPr, runState, verdictKey, type RunPr,
} from "./_components/run-helpers";
import { RunTable, type PrInfo } from "./_components/run-table";
import { AutoReviewDialog, WebhookDialog } from "./_components/setup-dialogs";

const ANY = "all";
const STATES = ["complete", "partial", "failed", "skipped", "running", "queued", "deferred"] as const;
const STATE_LABEL: Record<string, string> = {
  complete: "runState.passed", partial: "runState.partial", failed: "runState.failed",
  skipped: "runState.skipped", running: "runState.running", queued: "runState.queued",
  deferred: "runState.deferred",
};
const VERDICTS = ["approve", "comment", "changes"] as const;

export default function ReviewsPage() {
  // useSearchParams needs a Suspense boundary above it to prerender.
  return (
    <Suspense fallback={null}>
      <Runs />
    </Suspense>
  );
}

function repoOf(pr: RunPr): string {
  return pr.repo ?? "";
}

function Runs() {
  const token = useToken();
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const isAdmin = useIsAdmin();
  const [runOpen, setRunOpen] = useState(false);
  const [autoOpen, setAutoOpen] = useState(false);
  const [hookOpen, setHookOpen] = useState(false);
  // Who opened the open dialog: focus goes back to it when the dialog closes.
  const [opener, setOpener] = useState<HTMLElement | null>(null);
  const moreRef = useRef<HTMLButtonElement>(null);
  const openRun = (from: HTMLElement) => { setOpener(from); setRunOpen(true); };

  // Old links: /reviews?run=<id> (and ?id=) land on the run's own page.
  const legacyRun = params.get("run") ?? params.get("id");
  useEffect(() => {
    if (legacyRun) router.replace(runHref(legacyRun));
  }, [legacyRun, router]);

  const history = useQuery({
    queryKey: ["history", 50],
    queryFn: () => api<ReviewRunOut[]>("/api/reviews/history?limit=50", { token }),
    enabled: !!token,
    refetchInterval: 10_000, // pick up background poller results
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  // The titles of the pull requests the runs belong to. A run records the
  // reference, not the title; the reviewed-pull-requests list has both. If it
  // cannot be read the rows fall back to the reference alone.
  const prList = useQuery({
    queryKey: ["pr-titles"],
    queryFn: () => pullRequestsApi.list(token!, { limit: 200 }),
    enabled: !!token,
    staleTime: 60_000,
  });
  const prs = useMemo(() => {
    const m = new Map<string, PrInfo>();
    for (const p of prList.data?.items ?? []) {
      m.set(prKey(p.repo, p.number), { title: p.title, url: p.url });
    }
    return m;
  }, [prList.data]);

  const q = params.get("q") ?? "";
  const repo = params.get("repo") ?? ANY;
  const state = params.get("state") ?? ANY;
  const verdict = params.get("verdict") ?? ANY;
  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (!v || v === ANY) next.delete(k);
      else next.set(k, v);
    }
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };
  const search = params.toString();
  useEffect(() => {
    // A legacy ?run= link is on its way to the run's own page; it is not a list.
    if (legacyRun) return;
    try {
      sessionStorage.setItem(LIST_KEY, search ? `?${search}` : "");
    } catch { /* private mode: Back falls back to the plain list */ }
  }, [search, legacyRun]);

  const runs = history.data;
  const repoNames = useMemo(() => {
    const names = new Map<string, number>();
    for (const r of runs ?? []) {
      const n = repoOf(runPr(r));
      if (n) names.set(n, (names.get(n) ?? 0) + 1);
    }
    return [...names.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [runs]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (runs ?? []).filter((r) => {
      const pr = runPr(r);
      if (repo !== ANY && repoOf(pr) !== repo) return false;
      const st = runState(r);
      if (state !== ANY && st !== state) return false;
      if (verdict !== ANY) {
        const k = verdictKey(r);
        if (k !== `reviews.verdict.${verdict}`) return false;
      }
      if (needle) {
        const title = prs.get(prKey(pr.repo, pr.number))?.title ?? "";
        const hay = `${r.pr_ref} ${pr.repo ?? ""} ${pr.number ?? ""} ${title}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [runs, q, repo, state, verdict, prs]);

  const canClear = Boolean(q || repo !== ANY || state !== ANY || verdict !== ANY);
  const noRepos = repos.isSuccess && (repos.data?.length ?? 0) === 0;

  return (
    <PageShell width="wide">
      <PageHeader
        title={t("reviews.runs.title")}
        badge={<WorkspaceBadge />}
        description={t("reviews.runs.description")}
        tabs={<SectionTabs set="review" />}
        actions={(
          <>
            <Button onClick={(e) => openRun(e.currentTarget)}>
              <SparklesIcon aria-hidden />
              {t("reviews.runReview")}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button ref={moreRef} variant="outline" size="icon" aria-label={t("reviews.runs.moreActions")}>
                  <MoreHorizontalIcon aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="min-w-56">
                <DropdownMenuItem asChild className="gap-2">
                  <Link href={settingsHref({})}>
                    <SlidersHorizontalIcon aria-hidden className="size-4" />
                    {t("reviews.runs.reviewSettings")}
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => { setOpener(moreRef.current); setAutoOpen(true); }} className="gap-2">
                  <WorkflowIcon aria-hidden className="size-4" />
                  {t("reviews.runs.autoReviewMenu")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => { setOpener(moreRef.current); setHookOpen(true); }} className="gap-2">
                  <WebhookIcon aria-hidden className="size-4" />
                  {t("reviews.runs.webhookMenu")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        )}
      />

      <FilterBar
        search={{
          value: q,
          onChange: (v) => set({ q: v }),
          placeholder: t("reviews.runs.searchPlaceholder"),
          label: t("reviews.runs.searchLabel"),
        }}
        filters={[
          {
            id: "repo", label: t("reviews.runs.filterRepo"), value: repo,
            onChange: (v) => set({ repo: v }),
            options: [
              { value: ANY, label: t("reviews.runs.allRepos") },
              ...repoNames.map(([n, c]) => ({ value: n, label: n, hint: String(c) })),
            ],
          },
          {
            id: "state", label: t("reviews.runs.filterState"), value: state,
            onChange: (v) => set({ state: v }),
            options: [
              { value: ANY, label: t("reviews.runs.allStates") },
              ...STATES.map((s) => ({ value: s, label: t(STATE_LABEL[s]) })),
            ],
          },
          {
            id: "verdict", label: t("reviews.runs.filterVerdict"), value: verdict,
            onChange: (v) => set({ verdict: v }),
            options: [
              { value: ANY, label: t("reviews.runs.allVerdicts") },
              ...VERDICTS.map((v) => ({ value: v, label: t(`reviews.verdict.${v}`) })),
            ],
          },
        ]}
        canClear={canClear}
        onClear={() => set({ q: "", repo: ANY, state: ANY, verdict: ANY })}
      />

      {history.isError ? (
        <ErrorState
          title={t("common.loadError")}
          error={history.error}
          onRetry={() => history.refetch()}
        />
      ) : history.isPending || runs === undefined ? (
        <SkeletonRows rows={5} />
      ) : runs.length === 0 ? (
        <EmptyState
          icon={GitPullRequestIcon}
          title={t("reviews.runs.emptyTitle")}
          description={t("reviews.runs.emptyHint")}
          action={noRepos ? (
            <Link href="/repositories" className="text-sm font-medium text-[var(--color-primary)] underline-offset-4 hover:underline">
              {t("reviews.runs.addRepo")}
            </Link>
          ) : (
            <Button onClick={(e) => openRun(e.currentTarget)}>
              <SparklesIcon aria-hidden />
              {t("reviews.runReview")}
            </Button>
          )}
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={GitPullRequestIcon}
          title={t("reviews.runs.noMatch")}
          description={t("reviews.runs.noMatchHint")}
          action={(
            <Button variant="outline" size="sm"
              onClick={() => set({ q: "", repo: ANY, state: ANY, verdict: ANY })}>
              {t("reviews.runs.clearFilters")}
            </Button>
          )}
        />
      ) : (
        <div className="space-y-2">
          <RunTable runs={filtered} isAdmin={isAdmin} prs={prs} />
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("reviews.runs.count", { shown: filtered.length, total: runs.length })}
          </p>
        </div>
      )}

      {/* One status that outlives the branches above, so narrowing the list
          to nothing is said as clearly as narrowing it to three. */}
      <p role="status" className="sr-only">
        {runs && runs.length > 0 && canClear
          ? (filtered.length === 0
            ? t("reviews.runs.noMatch")
            : t("reviews.runs.count", { shown: filtered.length, total: runs.length }))
          : ""}
      </p>

      <RunReviewDialog open={runOpen} onOpenChange={setRunOpen} returnFocusTo={opener} />
      <AutoReviewDialog open={autoOpen} onOpenChange={setAutoOpen} returnFocusTo={opener} />
      <WebhookDialog open={hookOpen} onOpenChange={setHookOpen} returnFocusTo={opener} />
    </PageShell>
  );
}
