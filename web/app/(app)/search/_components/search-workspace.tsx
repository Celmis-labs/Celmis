"use client";

// Page-local: no shared component for this yet.
//
// One search for code, documentation and packs. The query, the scope and the
// filters are in the URL, so a link, Back and the command palette all land on
// the same search. The box keeps its own text and writes it to the URL after a
// pause (see TextToUrl); what the URL says is what is searched.

import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { BookTextIcon, SearchIcon } from "lucide-react";

import { api, searchApi, type RepoOut, type SearchResult } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useFeatureOff } from "@/lib/use-capabilities";
import { useToken } from "@/lib/use-token";
import { Markdown } from "@/components/markdown";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { WorkspaceBadge } from "@/components/workspace-badge";
import {
  ConnectAgentHint, MIN_QUERY_HINT_KEY, PackHitOpen, PackHitPreview, PackTruncatedNotice, PackWhereField, packHitColumns,
  packHitId, usePackHits,
} from "@/components/codebase/pack-search";
import {
  fileAndLine, MIN_QUERY, parseRecent, parseScope, pushRecent, RECENT_STORAGE_KEY,
  searchableQuery, TextToUrl, type Scope,
} from "@/components/docs/search-logic";
import { Tag } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { KeyValueList } from "@/components/ui/key-value";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SidePanel } from "@/components/ui/side-panel";
import { Skeleton } from "@/components/ui/skeleton";

type Symbol = SearchResult["symbols"][number];
type Note = SearchResult["notes"][number];
type NoteBody = { path: string; title: string; body: string; updated_at: string };

/** The URL parameters this page owns. */
type Param = "q" | "scope" | "repo" | "kind" | "where";

// ─── the URL ─────────────────────────────────────────────────────────

/** Several parameters at once, from the address as it is right now (not as it
 *  was when a handler was made), so two quick changes do not undo each other. */
function useParamWriter() {
  const router = useRouter();
  const pathname = usePathname();
  return useMemo(
    () => (patch: Partial<Record<Param, string | null>>) => {
      const next = new URLSearchParams(window.location.search);
      for (const [key, value] of Object.entries(patch)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      const qs = next.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [router, pathname],
  );
}

/** A box whose text is also a URL parameter. See TextToUrl for the rules. */
function useUrlText(key: Param, urlValue: string, write: ReturnType<typeof useParamWriter>) {
  const [text, setText] = useState(urlValue);
  const [sync] = useState(() => new TextToUrl((v) => write({ [key]: v })));
  const [seen, setSeen] = useState(urlValue);
  if (seen !== urlValue) {
    setSeen(urlValue);
    const adopt = sync.observe(urlValue, text);
    if (adopt !== null) setText(adopt);
  }
  useEffect(() => () => sync.cancel(), [sync]);
  return {
    text,
    onChange: (v: string) => { setText(v); sync.schedule(v); },
    flush: (v: string) => { setText(v); sync.flush(v); },
  };
}

// ─── the searches kept in this browser ───────────────────────────────

const recentListeners = new Set<() => void>();
const subscribeRecent = (fn: () => void) => {
  recentListeners.add(fn);
  window.addEventListener("storage", fn);
  return () => { recentListeners.delete(fn); window.removeEventListener("storage", fn); };
};
const readRecent = () => {
  try { return window.localStorage.getItem(RECENT_STORAGE_KEY) ?? ""; } catch { return ""; }
};
function useRecent(): { list: string[]; remember: (q: string) => void } {
  const raw = useSyncExternalStore(subscribeRecent, readRecent, () => "");
  const list = useMemo(() => parseRecent(raw), [raw]);
  const remember = useMemo(() => (q: string) => {
    try {
      window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(pushRecent(parseRecent(readRecent()), q)));
    } catch { /* private mode: the list is only a convenience */ }
    recentListeners.forEach((fn) => fn());
  }, []);
  return { list, remember };
}

// ─── rows ────────────────────────────────────────────────────────────

type CodeRow = Symbol & { id: string };
type DocRow = Note & { id: string };

const codeId = (s: Symbol) => `c:${s.repo_slug}:${s.file}:${s.line}:${s.name}`;
const docId = (n: Note) => `d:${n.repo}:${n.note_path}`;

export function SearchWorkspace({
  defaultScope,
  tabsSet,
  tour,
}: {
  defaultScope: Scope;
  tabsSet: "qa" | "codebase";
  tour?: string;
}) {
  const t = useT();
  const token = useToken();
  const params = useSearchParams();
  const write = useParamWriter();
  const packsOff = useFeatureOff("codebase");

  const urlQ = params?.get("q") ?? "";
  const urlWhere = params?.get("where") ?? "";
  const repo = params?.get("repo") ?? "";
  const kind = params?.get("kind") ?? "";
  // The Packs scope is not offered when the feature is off; a link to it shows Code.
  const asked = parseScope(params?.get("scope"), defaultScope);
  const scope: Scope = asked === "packs" && packsOff ? "code" : asked;

  const box = useUrlText("q", urlQ, write);
  const whereBox = useUrlText("where", urlWhere, write);
  const query = searchableQuery(urlQ);
  const { list: recentList, remember } = useRecent();

  // A search is kept when it is asked for (Enter, a recent one, a link that
  // arrives with it), not for every pause while typing: that would fill the
  // list with the first letters of the same word.
  const [arrivedWith] = useState(query);
  useEffect(() => { if (arrivedWith) remember(arrivedWith); }, [arrivedWith, remember]);

  const [openId, setOpenId] = useState<string | null>(null);

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const indexedCount = (repos.data ?? []).filter((r) => r.indexed).length;
  const nothingIndexed = repos.isSuccess && indexedCount === 0;

  // Code and Documentation come from one request, so switching between them
  // does not ask again.
  const found = useQuery({
    queryKey: ["search", query, repo],
    queryFn: () => searchApi.search(token!, query, { repo: repo || undefined }),
    enabled: !!token && !!query && scope !== "packs",
  });
  const packs = usePackHits(query, urlWhere, scope === "packs");

  const codeRows: CodeRow[] = useMemo(
    () => (found.data?.symbols ?? []).filter((s) => !kind || s.kind === kind).map((s) => ({ ...s, id: codeId(s) })),
    [found.data, kind],
  );
  const docRows: DocRow[] = useMemo(
    () => (found.data?.notes ?? []).filter((n) => !kind || n.type === kind).map((n) => ({ ...n, id: docId(n) })),
    [found.data, kind],
  );
  const packRows = packs.data?.hits ?? [];

  const kindOptions = useMemo(() => {
    const values = scope === "docs"
      ? (found.data?.notes ?? []).map((n) => n.type)
      : (found.data?.symbols ?? []).map((s) => s.kind);
    return [...new Set(values.filter(Boolean))].sort().map((v) => ({ value: v, label: v }));
  }, [found.data, scope]);

  const changeScope = (next: Scope) => {
    setOpenId(null);
    write({ scope: next, kind: null });
  };
  const clearAll = () => { setOpenId(null); write({ repo: null, kind: null }); };

  const filters: FilterDef[] = scope === "packs" ? [] : [
    {
      id: "repo", label: t("search.filter.repository"), value: repo,
      options: (repos.data ?? []).map((r) => ({ value: r.slug, label: r.full_name })),
      onChange: (v) => { setOpenId(null); write({ repo: v || null }); },
    },
    {
      id: "kind", label: scope === "docs" ? t("search.filter.type") : t("search.filter.kind"), value: kind,
      options: kindOptions, onChange: (v) => { setOpenId(null); write({ kind: v || null }); },
    },
  ];
  const filtered = !!repo || !!kind;

  const scopeLabel = (s: Scope) => t(`search.scope.${s}`);
  const segments = (["code", "docs", "packs"] as Scope[])
    .filter((s) => s !== "packs" || !packsOff)
    .map((s) => ({
      value: s,
      label: scopeLabel(s),
      count: !query ? undefined
        : s === "code" ? found.data?.symbol_count
        : s === "docs" ? found.data?.note_count
        : packs.data?.hits.length,
    }));

  // ─── the table of the active scope ─────────────────────────────────

  const labels = { name: t("search.col.name"), kind: t("search.filter.kind"), file: t("search.col.location") };
  const codeColumns: DataTableColumn<CodeRow>[] = [
    { id: "name", header: labels.name, cell: (r) => <span className="font-mono">{r.name}</span>, priority: 1, className: "min-w-[10rem]" },
    { id: "kind", header: labels.kind, cell: (r) => <Tag>{r.kind}</Tag>, priority: 2, cards: "hide", className: "w-32" },
    { id: "location", header: labels.file, cell: (r) => fileAndLine(r.file, r.line), mono: true, priority: 3 },
  ];
  const docColumns: DataTableColumn<DocRow>[] = [
    { id: "note", header: t("search.col.note"), cell: (r) => r.module || r.note_path, priority: 1, className: "min-w-[10rem]" },
    { id: "type", header: t("search.filter.type"), cell: (r) => <Tag>{r.type}</Tag>, priority: 2, cards: "hide", className: "w-32" },
    { id: "path", header: t("search.col.location"), cell: (r) => r.note_path, mono: true, priority: 3 },
  ];

  const noneFound = (
    <EmptyState
      icon={SearchIcon}
      title={t("search.none.title")}
      description={t("search.none.description", { scope: scopeLabel(scope), query })}
      action={
        <div className="flex flex-wrap justify-center gap-2">
          {segments.filter((s) => s.value !== scope).map((s) => (
            <Button key={s.value} type="button" variant="outline" size="sm" onClick={() => changeScope(s.value)}>
              {s.label}
            </Button>
          ))}
        </div>
      }
    />
  );

  // The selected result, wherever it comes from.
  const selectedCode = codeRows.find((r) => r.id === openId);
  const selectedDoc = docRows.find((r) => r.id === openId);
  const selectedPack = packRows.find((h) => packHitId(h) === openId);
  const rowsForPanel: string[] = scope === "code" ? codeRows.map((r) => r.id)
    : scope === "docs" ? docRows.map((r) => r.id) : packRows.map(packHitId);
  const at = openId ? rowsForPanel.indexOf(openId) : -1;
  const step = (d: number) => { const next = rowsForPanel[at + d]; if (next) setOpenId(next); };
  const panelOpen = !!(selectedCode || selectedDoc || selectedPack);

  const active = scope === "packs" ? packs : found;
  const waiting = !!query && active.isPending && !active.isError;

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        tour={tour}
        title={t("search.title")}
        description={t("search.subtitle")}
        badge={<WorkspaceBadge />}
        tabs={<SectionTabs set={tabsSet} />}
      />

      <form
        className="flex flex-col gap-2 md:flex-row md:items-center"
        onSubmit={(e) => {
          e.preventDefault();
          box.flush(box.text.trim());
          const typed = searchableQuery(box.text);
          if (typed) remember(typed);
        }}
      >
        <SearchField
          value={box.text}
          onChange={box.onChange}
          placeholder={t("search.field.placeholder")}
          label={t("search.field.label")}
          className="md:flex-1"
        />
        <SegmentedControl<Scope>
          value={scope}
          onValueChange={changeScope}
          label={t("search.scope.label")}
          segments={segments}
          className="self-start"
        />
      </form>

      {scope === "packs" ? (
        <div className="flex flex-wrap items-center gap-2">
          <PackWhereField value={whereBox.text} onChange={whereBox.onChange} />
        </div>
      ) : (
        <FilterBar filters={filters} onClearAll={clearAll} />
      )}

      {!query ? (
        <BeforeQuery
          recent={recentList}
          onPick={(q) => { box.flush(q); remember(q); }}
          scope={scope}
          indexedCount={indexedCount}
          reposLoaded={repos.isSuccess}
          nothingIndexed={nothingIndexed}
          typed={box.text.trim().length > 0 && box.text.trim().length < MIN_QUERY}
        />
      ) : active.isError ? (
        <ErrorState error={active.error} onRetry={() => void active.refetch()} retrying={active.isFetching} />
      ) : (
        <div className="space-y-3">
          {scope === "docs" && found.data?.notes_error === "vault-not-generated" && (
            <Callout tone="info" className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>{t("search.docsMissing")}</span>
              <Link href="/docs" className="underline underline-offset-2">{t("search.docsMissingLink")}</Link>
            </Callout>
          )}
          {scope === "docs" && found.data?.notes_error && found.data.notes_error !== "vault-not-generated" && (
            <Callout tone="danger">{t("search.docsError", { error: found.data.notes_error })}</Callout>
          )}
          {scope === "code" && found.data?.symbols_error && (
            <Callout tone="danger">{t("search.symbolsError", { error: found.data.symbols_error })}</Callout>
          )}
          {scope === "packs" && packs.data?.truncated && <PackTruncatedNotice />}
          {nothingIndexed && scope !== "packs" && (
            <Callout tone="warning" className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>{t("search.notIndexed")}</span>
              <Link href="/repositories" className="underline underline-offset-2">{t("admin.intel.addRepoCta")}</Link>
            </Callout>
          )}

          {scope === "code" && (
            <DataTable<CodeRow>
              label={scopeLabel("code")}
              columns={codeColumns}
              rows={codeRows}
              rowId={(r) => r.id}
              rowLabel={(r) => r.name}
              onOpen={(r) => setOpenId(r.id)}
              openId={openId}
              groupBy={(r) => r.repo_slug}
              groupLabel={(key, rows) => <span className="font-mono">{key} <span className="text-[var(--color-muted-foreground)]">({rows.length})</span></span>}
              loading={waiting}
              empty={noneFound}
              filtered={filtered}
              filteredEmpty={<EmptyState variant="compact" title={t("search.none.title")} onClearFilters={clearAll} />}
              toolbar={<ResultCount n={codeRows.length} show={!waiting} />}
            />
          )}
          {scope === "docs" && (
            <DataTable<DocRow>
              label={scopeLabel("docs")}
              columns={docColumns}
              rows={docRows}
              rowId={(r) => r.id}
              rowLabel={(r) => r.module || r.note_path}
              onOpen={(r) => setOpenId(r.id)}
              openId={openId}
              groupBy={(r) => r.repo || "-"}
              groupLabel={(key, rows) => <span className="font-mono">{key} <span className="text-[var(--color-muted-foreground)]">({rows.length})</span></span>}
              loading={waiting}
              empty={noneFound}
              filtered={filtered}
              filteredEmpty={<EmptyState variant="compact" title={t("search.none.title")} onClearFilters={clearAll} />}
              toolbar={<ResultCount n={docRows.length} show={!waiting} />}
            />
          )}
          {scope === "packs" && (
            <>
              <DataTable
                label={scopeLabel("packs")}
                columns={packHitColumns(t, labels)}
                rows={packRows}
                rowId={packHitId}
                rowLabel={(h) => h.name}
                onOpen={(h) => setOpenId(packHitId(h))}
                openId={openId}
                groupBy={(h) => h.pack_title}
                groupLabel={(key, rows) => <span>{key} <span className="text-[var(--color-muted-foreground)]">({rows.length})</span></span>}
                loading={waiting}
                empty={noneFound}
                toolbar={<ResultCount n={packRows.length} show={!waiting} />}
              />
              <ConnectAgentHint />
            </>
          )}
        </div>
      )}

      <SidePanel
        open={panelOpen}
        onClose={() => setOpenId(null)}
        title={
          <span className="font-mono text-sm">
            {selectedCode?.name ?? (selectedDoc ? selectedDoc.module || selectedDoc.note_path : selectedPack?.name)}
          </span>
        }
        onPrevious={at > 0 ? () => step(-1) : undefined}
        onNext={at >= 0 && at < rowsForPanel.length - 1 ? () => step(1) : undefined}
        footer={
          selectedCode?.web_url ? (
            <a href={selectedCode.web_url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "default" })}>
              {t("search.openFile")}
            </a>
          ) : selectedDoc ? (
            <div className="flex flex-wrap items-center gap-2">
              <Link
                href={`/docs?repo=${encodeURIComponent(selectedDoc.repo)}&note=${encodeURIComponent(selectedDoc.note_path)}`}
                className={buttonVariants({ variant: "default" })}
              >
                {t("search.openInDocs")}
              </Link>
              {selectedDoc.web_url && (
                <a href={selectedDoc.web_url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "outline" })}>
                  {t("search.openFile")}
                </a>
              )}
            </div>
          ) : selectedPack ? <PackHitOpen hit={selectedPack} /> : undefined
        }
      >
        {selectedCode && <CodePreview row={selectedCode} />}
        {selectedDoc && <DocPreview row={selectedDoc} />}
        {selectedPack && <PackHitPreview hit={selectedPack} />}
      </SidePanel>
    </PageShell>
  );
}

function ResultCount({ n, show }: { n: number; show: boolean }) {
  const t = useT();
  if (!show) return null;
  return <span className="text-xs text-[var(--color-muted-foreground)]" role="status">{t("search.results", { count: n })}</span>;
}

/** Before a query: what was searched last, and how much there is to search. */
function BeforeQuery({
  recent, onPick, scope, indexedCount, reposLoaded, nothingIndexed, typed,
}: {
  recent: string[];
  onPick: (q: string) => void;
  scope: Scope;
  indexedCount: number;
  reposLoaded: boolean;
  nothingIndexed: boolean;
  typed: boolean;
}) {
  const t = useT();
  return (
    <section aria-label={t("search.recent.title")} className="space-y-4 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
      {typed && <p className="text-sm text-[var(--color-muted-foreground)]">{t(MIN_QUERY_HINT_KEY)}</p>}
      {nothingIndexed && scope !== "packs" ? (
        <Callout tone="warning" className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>{t("search.notIndexed")}</span>
          <Link href="/repositories" className="underline underline-offset-2">{t("admin.intel.addRepoCta")}</Link>
        </Callout>
      ) : (
        scope !== "packs" && (
          <div className="text-sm text-[var(--color-muted-foreground)]">
            {reposLoaded ? t("search.indexed", { count: indexedCount }) : <Skeleton className="h-4 w-40" />}
          </div>
        )
      )}
      {recent.length > 0 && (
        <div className="space-y-2">
          <h2 className="text-xs font-medium uppercase tracking-wide text-[var(--color-muted-foreground)]">{t("search.recent.title")}</h2>
          <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
            {recent.map((q) => (
              <li key={q}>
                <Button type="button" variant="outline" size="sm" className="font-mono" onClick={() => onPick(q)}>
                  <SearchIcon aria-hidden />{q}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function CodePreview({ row }: { row: CodeRow }) {
  const t = useT();
  return (
    <div className="space-y-4">
      <KeyValueList
        items={[
          { key: t("search.filter.repository"), value: row.repo_slug, mono: true },
          { key: t("search.col.location"), value: fileAndLine(row.file, row.line), mono: true, copy: true },
          { key: t("search.filter.kind"), value: row.kind },
          ...(row.language ? [{ key: t("search.key.language"), value: row.language }] : []),
        ]}
      />
    </div>
  );
}

function DocPreview({ row }: { row: DocRow }) {
  const t = useT();
  const token = useToken();
  const note = useQuery({
    queryKey: ["docs-note", row.repo, row.note_path],
    queryFn: () => api<NoteBody>(`/api/docs/${row.repo}/note?path=${encodeURIComponent(row.note_path)}`, { token }),
    enabled: !!token && !!row.repo,
    retry: false,
  });
  return (
    <div className="space-y-4">
      <KeyValueList
        items={[
          { key: t("search.filter.repository"), value: row.repo, mono: true },
          { key: t("search.col.note"), value: row.note_path, mono: true, copy: true },
          { key: t("search.filter.type"), value: row.type },
          { key: t("search.col.score"), value: String(row.score), mono: true },
          ...(row.keywords?.length ? [{ key: t("search.key.keywords"), value: row.keywords.join(" · ") }] : []),
        ]}
      />
      {note.isPending && !note.isError && (
        <div className="space-y-2" aria-busy="true"><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-5/6" /><Skeleton className="h-4 w-2/3" /></div>
      )}
      {note.data && (
        <div className="min-w-0 border-t border-[var(--color-border)] pt-4 text-sm">
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold"><BookTextIcon aria-hidden className="size-4" />{note.data.title}</h3>
          <Markdown text={note.data.body} />
        </div>
      )}
    </div>
  );
}
