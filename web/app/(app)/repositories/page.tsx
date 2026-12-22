"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useSession } from "next-auth/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CpuIcon, FileTextIcon, FolderGit2Icon, MoreHorizontalIcon, PlusIcon, SearchXIcon, XIcon } from "lucide-react";

import {
  accessApi,
  api,
  ApiError,
  isGitConnection,
  sharingApi,
  type ConnectionStatus,
  type RepoOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDate } from "@/lib/format";
import { filterRepos } from "@/lib/repo-filter";
import { useSpotlightOnMount } from "@/lib/tour";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SkeletonRows } from "@/components/ui/skeleton";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { RepairOutdatedHooks } from "@/components/repo-webhook";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";

import { AddRepoDialog } from "./_components/add-repo-dialog";
import { FilterBar, type FilterDef } from "./_components/filter-bar";
import {
  useAutoReview, useCheckFreshness, useIndexNow, useRebuildOwnership,
} from "./_components/repo-actions";
import { GenerateDocsDialog, RemoveDialog, type DocsTarget, type RemoveTarget } from "./_components/repo-dialogs";
import { hostLabel, matchesState, type StateFilter } from "./_components/repo-model";
import type { RowAction } from "./_components/repo-menu";
import { RepoTable, repoHref } from "./_components/repo-table";
import { useRepoList } from "./_components/use-repo-list";

/** True once `on` has been true for `ms` — loading shows nothing for the first
 *  second, so a fast answer never flashes a skeleton. */
function useAfter(on: boolean, ms: number): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!on) return;
    const id = setTimeout(() => setLate(true), ms);
    return () => { clearTimeout(id); setLate(false); };
  }, [on, ms]);
  return on && late;
}

export default function RepositoriesPage() {
  const token = useToken();
  const t = useT();
  const router = useRouter();
  const { data: session } = useSession();
  const canManage = useCanManageWorkspace();
  const isSuperadmin = Boolean(session?.isSuperadmin);
  const { repos, indexing, refresh, startIndexing, stopIndexing } = useRepoList();

  const [search, setSearch] = useState("");
  const [host, setHost] = useState("all");
  const [state, setState] = useState<StateFilter>("all");
  const [view, setView] = useState<"owned" | "shared">("owned");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  // Every row whose auto-review switch is in flight, not just the latest one.
  const [autoPending, setAutoPending] = useState<ReadonlySet<string>>(new Set());
  const [addOpen, setAddOpen] = useState(false);
  const [docsTarget, setDocsTarget] = useState<DocsTarget | null>(null);
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  const [editingBranch, setEditingBranch] = useState<string | null>(null);

  // Onboarding "show me where" lands here for add-repo / generate-vault.
  useSpotlightOnMount();

  const list = useMemo(() => repos.data ?? [], [repos.data]);
  const unindexed = list.filter((r) => !r.indexed).length;

  // Which code hosts are connected: only owners and admins can read that, and
  // only they can do anything about it.
  const conns = useQuery({
    queryKey: ["connections"],
    queryFn: () => api<ConnectionStatus[]>("/api/connections", { token }),
    enabled: !!token && canManage === true,
    retry: false,
  });
  const noHostConnected = conns.data !== undefined && !conns.data.some(isGitConnection);

  // Repositories that carry an access rule, with how many teams: the row says
  // so only then. No rule is the default and gets no mark. Admin-only list.
  const rules = useQuery({
    queryKey: ["access", "rules"],
    queryFn: () => accessApi.listRules(token!),
    enabled: !!token && canManage === true,
    retry: false,
  });
  const restricted = useMemo(() => {
    const teams = new Map<string, Set<string>>();
    for (const r of rules.data ?? []) {
      teams.set(r.repo_slug, (teams.get(r.repo_slug) ?? new Set()).add(r.team_id));
    }
    return new Map([...teams].map(([slug, set]) => [slug, set.size]));
  }, [rules.data]);

  const received = useQuery({
    queryKey: ["sharing", "received"],
    queryFn: () => sharingApi.received(token!),
    enabled: !!token,
    retry: false,
  });
  const shared = received.data ?? [];
  const showingShared = view === "shared" && shared.length > 0;

  const marks = { onChange: refresh, onIndexStart: startIndexing, onIndexEnd: stopIndexing };
  const indexNow = useIndexNow(marks);
  const autoReview = useAutoReview();
  const ownership = useRebuildOwnership();
  const freshness = useCheckFreshness();

  // Queued, not synchronous: nine repos at 5-60s each is far past a request's
  // patience. The queue gives retries and a cancel button, and the list
  // already polls while anything is indexing.
  const indexAll = useMutation({
    mutationFn: async () =>
      api<{ queued: number; skipped: number; already_indexed: string[] }>(
        "/api/repos/index-all", { method: "POST", token }),
    onSuccess: (r) => {
      // "queued === 0" has two very different causes: nothing needed doing, or
      // every job was rejected because an earlier index is still in the queue.
      if (r.queued > 0) toast.success(t("repositories.indexAllQueued", { count: r.queued }));
      else if (r.skipped > 0) toast.info(t("repositories.indexAllSkipped", { count: r.skipped }));
      else toast.info(t("repos.allIndexed"));
      // Only repos whose jobs were accepted get the spinner: one marked
      // "indexing" that nothing will un-mark would poll every 5s forever.
      if (r.queued > 0) list.filter((x) => !x.indexed).forEach((x) => startIndexing(x.slug));
      void refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const hostOptions = useMemo(() => {
    const seen = Array.from(new Set(list.map((r) => r.provider)));
    return [
      { value: "all", label: t("repositories.filterAllHosts") },
      ...seen.map((p) => ({ value: p, label: hostLabel(p, t) })),
    ];
  }, [list, t]);

  const shown = useMemo(
    () => filterRepos(list, search).filter((r) =>
      (host === "all" || r.provider === host)
      && matchesState(r, indexing.includes(r.slug), state)),
    [list, search, host, state, indexing],
  );
  const filtering = search.trim() !== "" || host !== "all" || state !== "all";
  const clearFilters = () => { setSearch(""); setHost("all"); setState("all"); };

  // Selection only ever holds repositories that are still in the list.
  const chosen = shown.filter((r) => selected.has(r.slug));
  const toggle = (slug: string, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(slug); else next.delete(slug);
      return next;
    });
  const toggleAll = (on: boolean) =>
    setSelected(on ? new Set(shown.map((r) => r.slug)) : new Set());
  // The bulk bar, and the button that was pressed, go away with the
  // selection; the search field comes back in its place and takes the focus.
  const clearSelection = () => {
    setSelected(new Set());
    requestAnimationFrame(() =>
      document.querySelector<HTMLInputElement>('input[name="repo-search"]')?.focus());
  };

  const onAction = (a: RowAction, repo: RepoOut) => {
    switch (a) {
      case "index": indexNow.mutate(repo.slug); break;
      case "docs": setDocsTarget({ slugs: [repo.slug], label: repo.full_name }); break;
      case "branch": setEditingBranch(repo.slug); break;
      case "pulls": router.push(repoHref(repo.slug, "pulls")); break;
      case "access": router.push(repoHref(repo.slug, "access")); break;
      case "webhook": router.push(repoHref(repo.slug, "webhook")); break;
      case "versions": router.push(repoHref(repo.slug, "branches")); break;
      case "ownership": ownership.mutate(repo.slug); break;
      case "check": freshness.mutate(repo.slug); break;
      case "remove": setRemoveTarget({ slug: repo.slug, name: repo.full_name, purge: false }); break;
      case "purge": setRemoveTarget({ slug: repo.slug, name: repo.full_name, purge: true }); break;
    }
  };

  const bulk = useMutation({
    mutationFn: async (job: { kind: "index" } | { kind: "auto"; enabled: boolean }) => {
      const slugs = chosen.map((r) => r.slug);
      // A request that died on the proxy (gateway status, or no answer at all)
      // says nothing about the server, which keeps indexing: those stay marked
      // so the 5s poll flips the pill when the index lands. Only an answer from
      // the API itself is a failure.
      const lost = (e: unknown) =>
        !(e instanceof ApiError) || [408, 502, 503, 504].includes(e.status);
      const results = await Promise.allSettled(slugs.map((slug) => {
        if (job.kind === "index") {
          startIndexing(slug);
          return api<RepoOut>(`/api/repos/${slug}/index`, { method: "POST", token });
        }
        return api<RepoOut>(`/api/repos/${slug}/auto-review`, {
          method: "PATCH", token, json: { enabled: job.enabled, mode: "polling" },
        });
      }));
      if (job.kind === "index") {
        results.forEach((r, i) => {
          if (r.status === "rejected" && !lost(r.reason)) stopIndexing(slugs[i]);
        });
      }
      const failed = results.filter((r) =>
        r.status === "rejected" && !(job.kind === "index" && lost(r.reason))).length;
      return { done: results.length - failed, failed, job };
    },
    onSuccess: ({ done, failed, job }) => {
      const key = job.kind === "index"
        ? "repositories.bulkIndexed"
        : job.enabled ? "repositories.bulkAutoOn" : "repositories.bulkAutoOff";
      (failed > 0 ? toast.error : toast.success)(
        failed > 0 ? t("repositories.bulkPartial", { done, failed }) : t(key, { count: done }));
      setSelected(new Set());
      void refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const filters: FilterDef[] = [
    {
      id: "host", label: t("repositories.filterHost"), value: host, onChange: setHost,
      options: hostOptions, neutral: "all",
    },
    {
      id: "state", label: t("repositories.filterState"), value: state,
      onChange: (v) => setState(v as StateFilter), neutral: "all",
      options: [
        { value: "all", label: t("repositories.filterAllStates") },
        { value: "indexed", label: t("repositories.stateIndexed") },
        { value: "indexing", label: t("repositories.stateIndexing") },
        { value: "notIndexed", label: t("repositories.stateNotIndexed") },
        { value: "failed", label: t("repositories.filterNeedsAttention") },
      ],
    },
  ];

  const loadingLate = useAfter(repos.data === undefined && !repos.isError, 1000);
  const showAdd = canManage !== false;
  const showIndexAll = showAdd && unindexed > 0 && list.length > 0 && !showingShared;
  const indexAllLabel = t("repositories.indexAllButton", { count: unindexed });

  const viewSwitch = shared.length > 0 && (
    <SegmentedControl
      value={view}
      onValueChange={(v) => { setView(v); setSelected(new Set()); }}
      label={t("repositories.viewLabel")}
      size="sm"
      segments={[
        { value: "owned", label: t("repositories.viewOwned"), count: list.length },
        { value: "shared", label: t("repositories.viewShared"), count: shared.length },
      ]}
    />
  );

  return (
    <PageShell width="wide" className="space-y-4">
      <PageHeader
        title={t("repositories.title")}
        description={t("repositories.pageSubtitle")}
        tabs={<SectionTabs set="sources" />}
        variant="current"
        secondary={showAdd && showIndexAll ? [
              <Button
                key="index-all"
                variant="outline"
                className="hidden sm:inline-flex"
                loading={indexAll.isPending}
                title={t("repositories.graphOnlyNote")}
                onClick={() => indexAll.mutate()}
              >
                <CpuIcon />
                {indexAllLabel}
              </Button>,
        ] : undefined}
        primary={showAdd ? (
            <Button data-tour="add-repo" onClick={() => setAddOpen(true)}>
              <PlusIcon />
              {t("repositories.addRepoTitle")}
            </Button>
        ) : undefined}
        // On a phone Index all moves into this menu; from 640px it is a secondary button.
        actions={showAdd && showIndexAll && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="icon" className="sm:hidden"
                    aria-label={t("repositories.moreActions")}>
                    <MoreHorizontalIcon aria-hidden />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem className="gap-2" onSelect={() => indexAll.mutate()}>
                    <CpuIcon aria-hidden className="size-4" />
                    {indexAllLabel}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
        )}
      />

      {noHostConnected && canManage && (
        <Callout tone="info" className="flex flex-wrap items-center justify-between gap-2">
          <span>{t("repositories.noHostBanner")}</span>
          <Link href="/connections" className="font-medium underline underline-offset-2">
            {t("repositories.noHostLink")}
          </Link>
        </Callout>
      )}
      {repos.data && <RepairOutdatedHooks repos={list} />}

      {showingShared ? (
        <>
          <div className="flex flex-wrap items-center gap-2">{viewSwitch}</div>
          <SharedTable search={search} onSearch={setSearch} />
        </>
      ) : chosen.length > 0 ? (
        <div
          role="region"
          aria-label={t("repositories.bulkBar")}
          onKeyDown={(e) => { if (e.key === "Escape" && !e.defaultPrevented) clearSelection(); }}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-[var(--color-border-strong)] bg-[var(--color-selected)] px-3 py-2"
        >
          <span className="mr-1 text-sm font-medium" aria-live="polite">
            {t("repositories.selectedCount", { count: chosen.length })}
          </span>
          <Button variant="secondary" size="sm" loading={bulk.isPending}
            onClick={() => bulk.mutate({ kind: "index" })}>
            <CpuIcon />{t("repositories.bulkIndex")}
          </Button>
          <Button variant="secondary" size="sm"
            onClick={() => setDocsTarget({
              slugs: chosen.map((r) => r.slug),
              label: chosen.length === 1 ? chosen[0].full_name : "",
            })}>
            <FileTextIcon />{t("repositories.menuGenerateDocs")}
          </Button>
          <Button variant="secondary" size="sm" disabled={bulk.isPending}
            onClick={() => bulk.mutate({ kind: "auto", enabled: true })}>
            {t("repositories.bulkAutoOnButton")}
          </Button>
          <Button variant="secondary" size="sm" disabled={bulk.isPending}
            onClick={() => bulk.mutate({ kind: "auto", enabled: false })}>
            {t("repositories.bulkAutoOffButton")}
          </Button>
          <Button variant="ghost" size="sm" className="ml-auto" onClick={clearSelection}>
            <XIcon />{t("repositories.clearSelection")}
          </Button>
        </div>
      ) : list.length === 0 && repos.data !== undefined && viewSwitch ? (
        // No repositories of our own, but some shared with us: the switch is
        // the only way to reach them.
        <div className="flex flex-wrap items-center gap-2">{viewSwitch}</div>
      ) : (list.length > 0 || filtering) && (
        <FilterBar
          search={search}
          onSearch={setSearch}
          searchLabel={t("repositories.listSearchLabel")}
          searchPlaceholder={t("repositories.listSearchPlaceholder")}
          filters={filters}
          trailing={viewSwitch || undefined}
        />
      )}

      {!showingShared && (
        repos.isError ? (
          <Callout tone="danger">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                {t("common.loadError")}
                {repos.error instanceof Error && repos.error.message ? `: ${repos.error.message}` : ""}
              </span>
              <Button size="sm" variant="outline" onClick={() => repos.refetch()}>
                {t("common.retry")}
              </Button>
            </div>
          </Callout>
        ) : repos.data === undefined ? (
          <div className="min-h-40">{loadingLate && <SkeletonRows rows={8} />}</div>
        ) : list.length === 0 ? (
          <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
            <EmptyState
              icon={FolderGit2Icon}
              title={t("repositories.emptyTitle")}
              description={t("repositories.emptyDescription")}
              action={showAdd ? (
                <Button variant="outline" onClick={() => setAddOpen(true)}>
                  <PlusIcon />{t("repositories.addRepoTitle")}
                </Button>
              ) : undefined}
            />
          </div>
        ) : shown.length === 0 ? (
          <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
            <EmptyState
              icon={SearchXIcon}
              title={t("repositories.nothingMatches")}
              description={search.trim()
                ? t("repositories.listSearchNone", { q: search.trim() })
                : undefined}
              action={<Button variant="outline" onClick={clearFilters}>{t("repositories.clearFilters")}</Button>}
            />
          </div>
        ) : (
          <>
            <RepoTable
              repos={shown}
              indexing={indexing}
              selected={selected}
              onToggle={toggle}
              onToggleAll={toggleAll}
              canManage={canManage}
              isSuperadmin={isSuperadmin}
              restricted={restricted}
              editingBranch={editingBranch}
              onEditBranchDone={() => setEditingBranch(null)}
              onAction={onAction}
              onAutoReview={(repo, enabled) => {
                setAutoPending((prev) => new Set(prev).add(repo.slug));
                autoReview.mutateAsync({ slug: repo.slug, enabled }).catch(() => undefined).finally(() =>
                  setAutoPending((prev) => { const n = new Set(prev); n.delete(repo.slug); return n; }));
              }}
              autoReviewPending={autoPending}
              onChange={refresh}
            />
            {filtering && (
              <p className="text-xs tabular-nums text-[var(--color-muted-foreground)]">
                {t("repositories.listSearchCount", { shown: shown.length, total: list.length })}
              </p>
            )}
          </>
        )
      )}

      {/* Outlives the branches above: "nothing matches" is said as well as "3 of 9". */}
      <p role="status" className="sr-only">
        {!showingShared && repos.data && list.length > 0 && filtering
          ? (shown.length === 0
            ? t("repositories.nothingMatches")
            : t("repositories.listSearchCount", { shown: shown.length, total: list.length }))
          : ""}
      </p>

      <AddRepoDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        onAdded={refresh}
        onIndexStart={startIndexing}
        noHostConnected={noHostConnected}
      />
      <GenerateDocsDialog target={docsTarget} onClose={() => setDocsTarget(null)} />
      <RemoveDialog
        target={removeTarget}
        onClose={() => setRemoveTarget(null)}
        onChange={() => { setSelected(new Set()); return refresh(); }}
      />
    </PageShell>
  );
}

/** "Shared with us" is a view of the same table: the repositories other
 *  workspaces share with this one, read through the same row shape. Nothing
 *  here can be changed, so there are no switches or menus. */
function SharedTable({ search, onSearch }: { search: string; onSearch: (v: string) => void }) {
  const t = useT();
  const token = useToken();
  const received = useQuery({
    queryKey: ["sharing", "received"],
    queryFn: () => sharingApi.received(token!),
    enabled: !!token,
    retry: false,
  });
  const q = search.trim().toLowerCase();
  const rows = (received.data ?? []).filter((r) =>
    !q || `${r.full_name} ${r.slug} ${r.owner_name}`.toLowerCase().includes(q));
  return (
    <div className="space-y-3" data-testid="shared-with-workspace">
      <FilterBar
        search={search}
        onSearch={onSearch}
        searchLabel={t("repositories.listSearchLabel")}
        searchPlaceholder={t("repositories.listSearchPlaceholder")}
        filters={[]}
      />
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("repositories.sharedWithUs.desc")}</p>
      {rows.length === 0 ? (
        <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
          <EmptyState icon={SearchXIcon} title={t("repositories.nothingMatches")} />
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
          <Table>
            <THead>
              <TR>
                <TH>{t("repositories.colRepository")}</TH>
                <TH className="hidden md:table-cell">{t("repositories.colFrom")}</TH>
                <TH>{t("repositories.colQuestions")}</TH>
                <TH className="hidden md:table-cell">{t("repositories.colHidden")}</TH>
                <TH className="hidden md:table-cell">{t("repositories.colUntil")}</TH>
              </TR>
            </THead>
            <TBody>
              {rows.map((row) => (
                <TR key={row.share_id}>
                  <TD className="min-w-0 align-middle">
                    <div className="truncate font-medium">{row.full_name || row.slug}</div>
                    <div className="truncate font-mono text-2xs text-[var(--color-muted-foreground)] md:hidden">
                      {t("repositories.sharedWithUs.from", { name: row.owner_name || "—" })}
                      {" · "}
                      {t("repositories.sharedWithUs.until", { date: formatDate(row.expires_at) })}
                    </div>
                  </TD>
                  <TD className="hidden align-middle text-[var(--color-muted-foreground)] md:table-cell">
                    {row.owner_name || "—"}
                  </TD>
                  <TD className="align-middle">
                    <Badge variant={row.allow_ask ? "success" : "outline"}>
                      {row.allow_ask ? t("repositories.sharedWithUs.askOn") : t("repositories.sharedWithUs.askOff")}
                    </Badge>
                  </TD>
                  <TD className="hidden align-middle font-mono text-xs md:table-cell">
                    {row.deny_count > 0 ? row.deny_count : "—"}
                  </TD>
                  <TD className="hidden align-middle font-mono text-xs md:table-cell">{formatDate(row.expires_at)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </div>
      )}
    </div>
  );
}
