"use client";

/**
 * /claude — Factory › Sessions.
 *
 * The list of agent sessions, with the one action this page exists for in the
 * header: "Start a session", a dialog. A session is one conversation with a
 * coding agent in a clone of a repository, ending in a branch and a pull
 * request link; it keeps running on the server after the tab closes.
 *
 * The Claude account connection is a block that is moving to Models and
 * providers and to the Account page: it stays here, working, below the list,
 * with a link to where it is going. "Check a 1C file" has its own view
 * (/claude/check), reached from the header's overflow menu.
 */

import { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { BotIcon, ExternalLinkIcon, PlugZapIcon } from "lucide-react";

import {
  claudeApi, projectsApi, api, type AgentSession, type RepoOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useFeatureOff } from "@/lib/use-capabilities";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useSpotlightOnMount } from "@/lib/tour";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { ClaudeConnection } from "./_components/claude-connection";
import { SessionStatePill } from "./_components/session-state-pill";
import { StartSessionDialog, type Prefill } from "./_components/start-session-dialog";
import {
  STATE_FILTERS, absoluteTime, filterSessions, hasOthers, relativeTime, repoName, sessionPill,
} from "./_components/session-state";

const FILTERS = { q: {}, repo: {}, state: {}, who: { default: "all" } } as const;

export default function ClaudePage() {
  // `useSearchParams` (the filters live in the URL) needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <Sessions />
    </Suspense>
  );
}

function Sessions() {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const { data: auth } = useSession();
  const me = auth?.user?.email ?? null;
  // The 1C check rides on the MCP module's upload endpoint; hide the way in
  // only when the server says that module is off.
  const checkOff = useFeatureOff("mcp");

  const conn = useQuery({
    queryKey: ["claude-connection"],
    queryFn: () => claudeApi.connection(token!),
    enabled: !!token,
  });
  const sessions = useQuery({
    queryKey: ["agent-sessions"],
    queryFn: () => claudeApi.sessions(token!),
    enabled: !!token,
    refetchInterval: (q) =>
      (q.state.data ?? []).some((s) => s.status === "running" || s.status === "queued")
        ? 5000 : false,
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  // Projects already group the repos that belong together for Q&A. A session
  // asks the same question of the same set, so it offers them as picks rather
  // than making the user re-assemble the group by hand.
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(token!),
    enabled: !!token,
  });

  const connected = Boolean(conn.data?.personal || conn.data?.workspace);

  // Onboarding "show me where" lands here for the connection block.
  useSpotlightOnMount();

  const [startOpen, setStartOpen] = useState(false);
  const [connectOpen, setConnectOpen] = useState(false);

  // "Fix from here" hand-off: /claude?prompt=…&repo=…&alert=… opens the start
  // dialog with the alert's context in it. The parameters are read once and
  // then taken out of the address, so a reload does not start it again.
  const search = useSearchParams();
  const incoming = search?.get("prompt") ?? null;
  const [prefill, setPrefill] = useState<Prefill | null>(null);
  if (incoming && !prefill) {
    setPrefill({ prompt: incoming, repo: search?.get("repo") ?? "", alert: search?.get("alert") ?? "" });
  }
  useEffect(() => {
    if (prefill) window.history.replaceState(null, "", "/claude");
  }, [prefill]);
  // The dialog opens once, when the connection is known and there is a
  // hand-off to act on. Not connected, the callout below keeps the text.
  const [prefillShown, setPrefillShown] = useState(false);
  if (prefill && connected && !prefillShown) {
    setPrefillShown(true);
    setStartOpen(true);
  }

  const { values, set, clear } = useUrlFilters(FILTERS);
  const q = String(values.q);
  // `repo` is also the hand-off's parameter: while one is being taken out of
  // the address it is not a filter.
  const repoFilter = incoming ? "" : String(values.repo);
  const stateFilter = String(values.state);
  const who = String(values.who);

  // slug → owner/name: the registered repositories are labelled by what the
  // host calls them, not by the internal slug.
  const names = useMemo(
    () => new Map((repos.data ?? []).map((r) => [r.slug, r.full_name] as const)),
    [repos.data],
  );
  const all = useMemo(() => sessions.data ?? [], [sessions.data]);
  const rows = useMemo(
    () => filterSessions(all, { q, repo: repoFilter, state: stateFilter, who, me }, names),
    [all, q, repoFilter, stateFilter, who, me, names],
  );
  const filtered = Boolean(q || repoFilter || stateFilter || who === "mine");
  const offerWho = hasOthers(all, me);

  const filters: FilterDef[] = [
    {
      id: "repo",
      label: t("claude.filter.repo"),
      value: repoFilter,
      onChange: (v) => set({ repo: v }),
      options: [...new Set(all.flatMap((s) => (s.repo_slugs?.length ? s.repo_slugs : [s.repo_slug])))]
        .map((slug) => ({ value: slug, label: repoName(slug, names) }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    },
    {
      id: "state",
      label: t("claude.filter.state"),
      value: stateFilter,
      onChange: (v) => set({ state: v }),
      options: STATE_FILTERS.map((s) => ({ value: s, label: t(sessionPill(s).labelKey) })),
    },
  ];

  const columns: DataTableColumn<AgentSession>[] = [
    {
      id: "session",
      header: t("claude.col.session"),
      priority: 1,
      link: true,
      className: "min-w-[14rem]",
      cell: (s) => (
        <span className="flex min-w-0 items-center gap-2">
          <span className="min-w-0 truncate">{s.title || s.prompt}</span>
          {/* On a phone the state column is dropped; the pill rides with the title. */}
          <span className="shrink-0 md:hidden"><SessionStatePill status={s.status} /></span>
        </span>
      ),
    },
    {
      id: "repo",
      header: t("claude.col.repo"),
      priority: 2,
      mono: true,
      cell: (s) => repoName(s.repo_slug, names),
    },
    {
      id: "state",
      header: t("claude.col.state"),
      priority: 3,
      cards: "hide",
      cell: (s) => <SessionStatePill status={s.status} />,
    },
    {
      id: "result",
      header: t("claude.col.result"),
      priority: 4,
      cards: "hide",
      cell: (s) => {
        const href = s.result?.pr_url || s.result?.compare_url;
        if (!href) return <span aria-label={t("claude.noResult")}>—</span>;
        return (
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-sm font-medium text-[var(--color-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
          >
            {t(s.result?.pr_url ? "claude.col.pr" : "claude.col.compare")}
            <ExternalLinkIcon aria-hidden className="size-3.5" />
            <span className="sr-only">{t("claude.opensInNewTab")}</span>
          </a>
        );
      },
    },
    {
      id: "when",
      header: t("claude.col.when"),
      priority: 5,
      mono: true,
      cell: (s) => (
        <time dateTime={s.created_at} title={absoluteTime(s.created_at, locale)}>
          {relativeTime(s.created_at, locale)}
        </time>
      ),
    },
  ];

  const menu = (s: AgentSession): RowMenuItem[] => [
    { id: "open", label: t("claude.menu.open"), onSelect: () => router.push(`/claude/${s.id}`) },
    ...(s.result?.pr_url
      ? [{ id: "pr", label: t("claude.openPr"), onSelect: () => window.open(s.result.pr_url, "_blank", "noopener") }]
      : s.result?.compare_url
        ? [{ id: "compare", label: t("claude.menu.compare"), onSelect: () => window.open(s.result.compare_url, "_blank", "noopener") }]
        : []),
  ];

  const startButton = (
    <Button type="button" onClick={() => setStartOpen(true)}>
      <BotIcon aria-hidden /> {t("claude.start.button")}
    </Button>
  );

  const firstUse = !sessions.isPending && !sessions.isError && all.length === 0;
  const connectButton = (
    <Button type="button" onClick={() => setConnectOpen(true)}>
      <PlugZapIcon aria-hidden /> {t("claude.connect.cta")}
    </Button>
  );

  let content: React.ReactNode;
  if (conn.isError) {
    content = <ErrorState error={conn.error} onRetry={() => conn.refetch()} retrying={conn.isFetching} />;
  } else if (conn.data && !connected && firstUse) {
    content = (
      <EmptyState
        variant="first-use"
        title={t("claude.notConnected.title")}
        description={t("claude.notConnected.body")}
        action={connectButton}
      />
    );
  } else if (firstUse && connected) {
    content = (
      <EmptyState
        variant="first-use"
        title={t("claude.noSessions")}
        description={t("claude.empty.body")}
        action={startButton}
      />
    );
  } else {
    content = (
      <div className="space-y-4">
        {conn.data && !connected && (
          <Callout tone="info" variant="soft" action={<Button type="button" variant="outline" size="sm" onClick={() => setConnectOpen(true)}>{t("claude.connect.cta")}</Button>}>
            {t("claude.notConnected.short")}
          </Callout>
        )}
        <FilterBar
          search={{
            value: q,
            onChange: (v) => set({ q: v }),
            placeholder: t("claude.search"),
            label: t("claude.search"),
            shortcut: true,
          }}
          filters={filters}
          onClearAll={clear}
          actions={
            offerWho ? (
              <SegmentedControl
                label={t("claude.who.label")}
                size="sm"
                tone="neutral"
                value={who === "mine" ? "mine" : "all"}
                onValueChange={(v) => set({ who: v })}
                segments={[
                  { value: "mine", label: t("claude.who.mine") },
                  { value: "all", label: t("claude.who.all") },
                ]}
              />
            ) : undefined
          }
        />
        <DataTable
          label={t("claude.sessionsTitle")}
          columns={columns}
          rows={rows}
          rowId={(s) => s.id}
          rowLabel={(s) => s.title || s.prompt}
          rowHref={(s) => `/claude/${s.id}`}
          rowMenu={menu}
          loading={sessions.isPending}
          filtered={filtered}
          error={sessions.isError
            ? <ErrorState error={sessions.error} onRetry={() => sessions.refetch()} retrying={sessions.isFetching} />
            : undefined}
          filteredEmpty={<EmptyState variant="compact" title={t("claude.noMatch")} onClearFilters={clear} />}
        />
      </div>
    );
  }

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("claude.pageTitle")}
        description={t("claude.subtitle")}
        tabs={<SectionTabs set="agent" />}
        primary={connected && !firstUse ? startButton : undefined}
        overflow={checkOff ? undefined : [{ key: "check", label: t("claude.menu.check1c"), href: "/claude/check" }]}
      />

      {prefill && conn.data && !connected && (
        <Callout tone="warning" variant="soft">
          <p className="font-medium">{t("claude.prefillNeedsConnection")}</p>
          <p className="mt-1 break-words text-[var(--color-muted-foreground)]">
            {prefill.prompt.length > 240 ? `${prefill.prompt.slice(0, 240)}…` : prefill.prompt}
          </p>
        </Callout>
      )}

      {content}

      {!conn.isError && (
        <ClaudeConnection
          status={conn.data}
          onChanged={() => qc.invalidateQueries({ queryKey: ["claude-connection"] })}
          open={connectOpen}
          onOpenChange={setConnectOpen}
        />
      )}

      <StartSessionDialog
        open={startOpen}
        onOpenChange={setStartOpen}
        repos={(repos.data ?? []).map((r) => ({
          value: r.slug, label: r.full_name, readOnly: r.provider === "upload",
        }))}
        projects={projects.data ?? []}
        prefill={prefill}
        onCreated={() => qc.invalidateQueries({ queryKey: ["agent-sessions"] })}
      />
    </PageShell>
  );
}
