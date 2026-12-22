"use client";

/**
 * /admin/intel — Architecture: what a repository is made of and who owns it.
 *
 * Three read-only views over one repository, each computed from the index and
 * the git history: the summary of the architecture, who owns what, and which
 * documentation notes point at each source file ("Used by"). The route keeps
 * its old address; the page is open to every member.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import Link from "next/link";
import { FileTextIcon, FolderGit2Icon, NetworkIcon, RefreshCwIcon, UsersIcon } from "lucide-react";

import { api, intelApi, type RepoOut, type ReverseIndexOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { CodeViewer } from "@/components/code-viewer";
import { Markdown } from "@/components/markdown";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Tag } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Label } from "@/components/ui/label";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { ProgressLine } from "@/components/ui/progress";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";

type View = "summary" | "ownership" | "usedBy";

export default function IntelPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [chosen, setChosen] = useState("");
  const [view, setView] = useState<View>("summary");
  const [lookback, setLookback] = useState("90");

  // The picker used to list /api/qa/available-repos, which only returns repos
  // that already have documentation points in the index — so it was empty for
  // everyone who had added and indexed repos but never generated any. These
  // views only need a registered repo, so list those.
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const repoList = useMemo(() => repos.data ?? [], [repos.data]);

  // Never a dead end: with nothing chosen, an indexed repository is shown
  // (un-indexed ones have nothing to show), else the first.
  const slug = chosen || (repoList.find((r) => r.indexed) ?? repoList[0])?.slug || "";
  const setSlug = setChosen;
  const selected = repoList.find((r) => r.slug === slug);

  const arch = useQuery({
    queryKey: ["intel", "arch", slug],
    queryFn: () => intelApi.architecture(token!, slug),
    enabled: !!token && !!slug && view === "summary",
  });
  const own = useQuery({
    queryKey: ["intel", "own", slug],
    queryFn: () => intelApi.ownership(token!, slug),
    enabled: !!token && !!slug && view === "ownership",
  });
  const rev = useQuery({
    queryKey: ["intel", "rev", slug],
    queryFn: () => intelApi.reverseIndex(token!, slug),
    enabled: !!token && !!slug && view === "usedBy",
  });

  const rebuildArch = useMutation({
    mutationFn: () => intelApi.rebuildArchitecture(token!, slug),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["intel", "arch", slug] });
      toast.success(t("admin.intel.archRebuilt"));
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const rebuildOwn = useMutation({
    mutationFn: () => intelApi.rebuildOwnership(token!, slug, Number(lookback)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["intel", "own", slug] });
      toast.success(t("admin.intel.ownRebuilt"));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const hasSummary = !!arch.data?.summary_md;
  const building = rebuildArch.isPending;

  // Rebuild sits in the header once there is something to rebuild; before
  // that, the empty state holds the one action.
  const rebuild = view === "summary" && hasSummary ? (
    <Button variant="outline" loading={building} onClick={() => rebuildArch.mutate()}>
      <RefreshCwIcon />{t("admin.intel.rebuild")}
    </Button>
  ) : view === "ownership" && own.data ? (
    <Button variant="outline" loading={rebuildOwn.isPending} onClick={() => rebuildOwn.mutate()}>
      <RefreshCwIcon />{t("admin.intel.rebuild")}
    </Button>
  ) : null;

  const repoSelect = (
    <>
      <Label htmlFor="intel-repo" className="sr-only">{t("admin.intel.repoLabel")}</Label>
      <Select
        id="intel-repo"
        value={slug}
        onChange={setSlug}
        placeholder={t("admin.intel.selectPlaceholder")}
        className="w-full min-w-[12rem] sm:w-64"
        options={repoList.map((r) => ({
          value: r.slug,
          label: r.indexed ? r.full_name : `${r.full_name} · ${t("admin.intel.notIndexedSuffix")}`,
        }))}
      />
    </>
  );

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("admin.intel.architectureTitle")}
        description={t("admin.intel.lead")}
        secondary={repoList.length > 0 ? [repoSelect, ...(rebuild ? [rebuild] : [])] : undefined}
        tabs={<SectionTabs set="sources" />}
      />

      {repos.isError ? (
        <ErrorState error={repos.error} onRetry={() => void repos.refetch()} retrying={repos.isFetching} />
      ) : repos.isSuccess && repoList.length === 0 ? (
        <EmptyState
          variant="first-use"
          icon={FolderGit2Icon}
          title={t("admin.intel.noRepos")}
          description={t("admin.intel.noReposDescription")}
          action={<Link href="/repositories" className={buttonVariants({ variant: "default" })}>{t("admin.intel.addRepoCta")}</Link>}
        />
      ) : (
        <>
          <div className="space-y-2">
            <SegmentedControl<View>
              value={view}
              onValueChange={setView}
              label={t("admin.intel.views")}
              semantics="tabs"
              className="max-w-full self-start overflow-x-auto"
              segments={[
                { value: "summary", label: t("admin.intel.view.summary") },
                { value: "ownership", label: t("admin.intel.view.ownership") },
                { value: "usedBy", label: t("admin.intel.view.usedBy") },
              ]}
            />
            <p className="text-sm text-[var(--color-muted-foreground)]">{t(`admin.intel.explain.${view}`)}</p>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.intel.helpRebuild")}</p>
          </div>

          {selected && !selected.indexed && (
            <Callout tone="warning">
              {t("admin.intel.notIndexedWarning", { name: selected.full_name })}{" "}
              <Link href="/repositories" className="underline underline-offset-2">
                {t("admin.intel.addRepoCta")}
              </Link>
            </Callout>
          )}

          {repos.isPending || (!slug && repoList.length > 0) ? (
            <div className="space-y-2" role="status"><span className="sr-only">{t("admin.intel.loading")}</span><Skeleton className="h-5 w-64" /><Skeleton className="h-5 w-full" /><Skeleton className="h-5 w-5/6" /></div>
          ) : view === "summary" ? (
            <SummaryView
              arch={arch}
              building={building}
              onBuild={() => rebuildArch.mutate()}
            />
          ) : view === "ownership" ? (
            <OwnershipView own={own} lookback={lookback} onLookback={setLookback} />
          ) : (
            <UsedByView rev={rev} />
          )}
        </>
      )}
    </PageShell>
  );
}

function SummaryView({
  arch, building, onBuild,
}: { arch: ReturnType<typeof useQuery<import("@/lib/api").Architecture>>; building: boolean; onBuild: () => void }) {
  const t = useT();
  if (building) {
    return <ProgressLine sentence={t("admin.intel.building")} estimate={t("admin.intel.buildingNote")} />;
  }
  if (arch.isError) return <ErrorState error={arch.error} onRetry={() => void arch.refetch()} retrying={arch.isFetching} />;
  if (arch.isPending) {
    return <div className="space-y-2" role="status"><span className="sr-only">{t("admin.intel.loading")}</span><Skeleton className="h-5 w-48" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-5/6" /><Skeleton className="h-4 w-2/3" /></div>;
  }
  if (!arch.data?.summary_md) {
    return (
      <EmptyState
        variant="first-use"
        icon={NetworkIcon}
        title={t("admin.intel.noSummaryTitle")}
        description={t("admin.intel.noSummaryBody")}
        action={<Button onClick={onBuild}><RefreshCwIcon />{t("admin.intel.buildSummary")}</Button>}
      />
    );
  }
  return (
    <div className="max-w-[760px] space-y-3">
      {arch.data.computed_at && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("admin.intel.computedAt", { time: formatDateTime(arch.data.computed_at) })}
          {arch.data.model_used ? ` · ${arch.data.model_used}` : ""}
        </p>
      )}
      <Markdown text={arch.data.summary_md} baseLevel={2} />
    </div>
  );
}

type Owner = { identity: string; commits: number };

function OwnershipView({
  own, lookback, onLookback,
}: { own: ReturnType<typeof useQuery<import("@/lib/api").Ownership>>; lookback: string; onLookback: (v: string) => void }) {
  const t = useT();
  const owners: Owner[] = own.data?.stats?.top_owners ?? [];
  const columns: DataTableColumn<Owner>[] = [
    { id: "owner", header: t("admin.intel.col.owner"), cell: (o) => o.identity, priority: 1, className: "min-w-[14rem]" },
    { id: "commits", header: t("admin.intel.col.commits"), cell: (o) => o.commits, numeric: true, priority: 2, className: "w-32" },
  ];
  if (own.isError) return <ErrorState error={own.error} onRetry={() => void own.refetch()} retrying={own.isFetching} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label className="flex items-center gap-2 text-sm">
          <span className="text-[var(--color-muted-foreground)]">{t("admin.intel.lookbackField")}</span>
          <Select
            className="w-24"
            value={lookback}
            onChange={onLookback}
            options={["30", "90", "180", "365"].map((d) => ({ value: d, label: d }))}
          />
        </label>
        {own.data?.computed_at ? (
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("admin.intel.computedAt", { time: formatDateTime(own.data.computed_at) })}
            {" · "}
            {t("admin.intel.lookbackLabel", { days: String(own.data.lookback_days) })}
          </p>
        ) : own.data ? (
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.intel.neverComputed")}</p>
        ) : null}
      </div>
      <StatTileGrid className="max-w-xl">
        <StatTile label={t("admin.intel.stat.files")} value={own.data?.stats?.files_total ?? "—"} loading={own.isPending} />
        <StatTile label={t("admin.intel.stat.authors")} value={own.data?.stats?.distinct_authors ?? "—"} loading={own.isPending} />
      </StatTileGrid>
      <DataTable<Owner>
        label={t("admin.intel.view.ownership")}
        columns={columns}
        rows={owners}
        rowId={(o) => o.identity}
        rowLabel={(o) => o.identity}
        loading={own.isPending}
        empty={<EmptyState icon={UsersIcon} title={t("admin.intel.noOwners")} description={t("admin.intel.neverComputed")} />}
      />
    </div>
  );
}

type Used = { file: string; notes: string[] };

function UsedByView({ rev }: { rev: ReturnType<typeof useQuery<ReverseIndexOut>> }) {
  const t = useT();
  const [filter, setFilter] = useState("");
  const data = rev.data;
  const idx = data?.index;
  const structured =
    !!idx && typeof idx === "object" && !Array.isArray(idx) &&
    Object.values(idx).every((v) => Array.isArray(v) && v.every((n) => typeof n === "string"));

  const rows: Used[] = useMemo(() => {
    if (!structured) return [];
    const needle = filter.trim().toLowerCase();
    return Object.entries(idx as Record<string, string[]>)
      .sort(([a], [b]) => a.localeCompare(b))
      .filter(([file, notes]) => !needle || file.toLowerCase().includes(needle) || notes.some((n) => n.toLowerCase().includes(needle)))
      .map(([file, notes]) => ({ file, notes }));
  }, [idx, structured, filter]);

  if (rev.isError) return <ErrorState error={rev.error} onRetry={() => void rev.refetch()} retrying={rev.isFetching} />;
  if (!rev.isPending && !structured) {
    // Any payload that does not match the expected shape stays readable.
    return <CodeViewer code={JSON.stringify(data ?? {}, null, 2)} language="json" maxHeightClass="max-h-[28rem]" label={t("admin.intel.view.usedBy")} />;
  }

  const columns: DataTableColumn<Used>[] = [
    { id: "file", header: t("codebase.col.file"), cell: (r) => r.file, mono: true, priority: 1, className: "min-w-[16rem]" },
    { id: "notes", header: t("admin.intel.col.notes"), cell: (r) => r.notes.length, numeric: true, priority: 2, className: "w-28" },
  ];
  const total = structured ? Object.keys(idx as object).length : 0;
  return (
    <div className="space-y-3">
      <SearchField value={filter} onChange={setFilter} placeholder={t("admin.intel.usedByFilter")} label={t("admin.intel.usedByFilter")} className="md:max-w-sm" />
      {structured && total > 0 && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("admin.intel.revCounts", { files: data?.source_file_count ?? total, notes: data?.note_count ?? 0 })}
        </p>
      )}
      <DataTable<Used>
        label={t("admin.intel.view.usedBy")}
        columns={columns}
        rows={rows}
        rowId={(r) => r.file}
        rowLabel={(r) => r.file}
        rowDetail={(r) => (
          <span className="flex flex-wrap gap-1.5">
            {r.notes.map((n) => <Tag key={n} className="font-mono"><FileTextIcon aria-hidden />{n}</Tag>)}
          </span>
        )}
        loading={rev.isPending}
        filtered={filter.trim().length > 0}
        filteredEmpty={<EmptyState variant="compact" title={t("kb.noMatch")} onClearFilters={() => setFilter("")} />}
        empty={<EmptyState icon={FileTextIcon} title={t("admin.intel.usedByEmpty")} />}
      />
    </div>
  );
}
