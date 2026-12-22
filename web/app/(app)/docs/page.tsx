"use client";

/**
 * /docs — the documentation the generator was already writing.
 *
 * One note per module, readable here and exportable. The segmented control
 * chooses what the tree lists: the generated modules, the knowledge cards
 * somebody imported (with their links and changes), the processes, and the
 * packs. A repository is always chosen: the one in the link, else the last one
 * used, else the first.
 *
 * PDF is the browser's, not the server's. The print stylesheet drops the app
 * chrome and prints this page, which means the PDF has the same typography the
 * reader just approved on screen — and no cairo/pango in the image.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { BookTextIcon, ChevronDownIcon, ListTreeIcon, RefreshCwIcon, SparklesIcon } from "lucide-react";

import {
  api, API_BASE, codebaseApi, docsApi, downloadWithAuth, kbApi, requestHeaders, type KbFilters, type RepoOut,
} from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { useFeatureOff } from "@/lib/use-capabilities";
import { cn } from "@/lib/utils";
import { Markdown } from "@/components/markdown";
import { PageHeader, PageShell, type PageHeaderMenuItem } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import {
  ancestorFolders, buildTree, filterNotes, initialOpenFolders, pickRepo, stillGenerating,
} from "@/components/docs/doc-tree";
import { Button, buttonVariants } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { ProgressLine } from "@/components/ui/progress";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  filtersActive, KbCardPanel, KbChangesView, KbFilterBar, KbGraphView, KbImportPanel,
} from "@/components/docs/knowledge-base";
import { focusWasLost } from "@/components/docs/note-focus";
import { ProcessesPanel } from "@/components/docs/processes";
import { DocTree, NoteButton, type DocTreeNote } from "./_components/doc-tree";

type NoteSummary = DocTreeNote & {
  updated_at?: string; words?: number;
  /** "generate": a process note Celmis wrote from the code. */
  origin?: string;
};
type Mode = "modules" | "knowledge" | "processes" | "packs";
type KnowledgeView = "notes" | "links" | "changes";
type DocsOverview = { repo_slug: string; notes: NoteSummary[]; omitted: number };
type NoteOut = { path: string; title: string; body: string; updated_at: string };

const LAST_REPO_KEY = "celmis.docs.repo";
const POLL_MS = 5000;

/** A card somebody imported, not a module the generator wrote. */
const isKnowledge = (n: NoteSummary) => n.origin !== "generate" && (n.path.startsWith("kb/") || !!n.card);

const validDate = (s: string | undefined) => (s && !Number.isNaN(Date.parse(s)) ? formatDate(s) : "");

export default function DocsPage() {
  const t = useT();
  const token = useToken();
  const packsOff = useFeatureOff("codebase");
  const [repo, setRepo] = useState("");
  const [named, setNamed] = useState<{ repo: string | null; note: string | null; stored: string | null }>(
    { repo: null, note: null, stored: null },
  );
  const [open, setOpen] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("modules");
  const [kbView, setKbView] = useState<KnowledgeView>("notes");
  const [showImport, setShowImport] = useState(false);
  const [filters, setFilters] = useState<KbFilters>({});
  const [filter, setFilter] = useState("");
  const [contentsOpen, setContentsOpen] = useState(false);
  const [folders, setFolders] = useState<Set<string> | null>(null);
  const [generation, setGeneration] = useState<{ repo: string; startedAt: number; lastChangeAt: number; lastCount: number } | null>(null);
  const [now, setNow] = useState(0);
  // Opening a note can take the focused control away: below lg the contents
  // close around the note button, and the graph or the changes list is
  // replaced by the note. The note's title then takes the focus.
  const noteTitle = useRef<HTMLHeadingElement>(null);
  const focusPending = useRef(false);
  const [focusRequest, setFocusRequest] = useState(0);
  const requestNoteFocus = () => {
    focusPending.current = true;
    setFocusRequest((n) => n + 1);
  };

  // The link (?repo=&note=) and the last repository used, read after the first
  // paint so the server and the client render the same thing first.
  useEffect(() => {
    const timer = setTimeout(() => {
      const search = new URLSearchParams(window.location.search);
      let stored: string | null = null;
      try { stored = window.localStorage.getItem(LAST_REPO_KEY); } catch { /* private mode */ }
      setNamed({ repo: search.get("repo"), note: search.get("note"), stored });
      setNow(Date.now());
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const repoList = repos.data ?? [];
  const slug = repo || pickRepo(repoList.map((r) => r.slug), named.repo, named.stored);

  // The note named in the link opens once, with its repository.
  const [linked, setLinked] = useState(false);
  if (!linked && named.note && slug && (!named.repo || named.repo === slug)) {
    setLinked(true);
    setOpen(named.note);
  }

  const generating = generation?.repo === slug ? generation : null;
  const docs = useQuery({
    queryKey: ["docs", slug],
    queryFn: () => api<DocsOverview>(`/api/docs/${slug}`, { token }),
    enabled: !!token && !!slug,
    refetchInterval: generating ? POLL_MS : false,
  });

  // The list narrowed by front matter (type, status, a 1C object, any key):
  // the knowledge-base route, which reads the same vault with the cards' fields.
  const filtering = filtersActive(filters);
  const kbList = useQuery({
    queryKey: ["kb", slug, filters],
    queryFn: () => kbApi.list(token!, slug, filters),
    enabled: !!token && !!slug,
  });

  const note = useQuery({
    queryKey: ["docs-note", slug, open],
    queryFn: () => api<NoteOut>(`/api/docs/${slug}/note?path=${encodeURIComponent(open!)}`, { token }),
    enabled: !!token && !!slug && !!open,
    retry: false,
  });

  const allNotes: NoteSummary[] = useMemo(() => docs.data?.notes ?? [], [docs.data]);
  const modules = useMemo(() => allNotes.filter((n) => !isKnowledge(n)), [allNotes]);
  const knowledge = useMemo(() => allNotes.filter(isKnowledge), [allNotes]);
  const kbNotes: NoteSummary[] = filtering ? (kbList.data?.notes ?? []) : knowledge;
  const types = kbList.data?.types ?? [];

  // A generation that was started is followed by the notes that appear. The
  // server reports no progress, so "still running" is judged from them.
  if (generating && allNotes.length !== generating.lastCount) {
    setGeneration({ ...generating, lastCount: allNotes.length, lastChangeAt: now });
  }
  useEffect(() => {
    if (!generating) return;
    const id = setInterval(() => setNow(Date.now()), POLL_MS);
    return () => clearInterval(id);
  }, [generating]);
  const runningNow = !!generating && stillGenerating({
    startedAt: generating.startedAt, lastChangeAt: generating.lastChangeAt, now, count: allNotes.length,
  });
  // Once the run is judged finished (or stalled) polling and the clock stop.
  if (generating && !runningNow) setGeneration(null);

  const pickRepoSlug = (v: string) => {
    setRepo(v); setOpen(null); setFilters({}); setFilter(""); setFolders(null); setContentsOpen(false);
    try { window.localStorage.setItem(LAST_REPO_KEY, v); } catch { /* private mode */ }
  };
  const openFromPanel = (path: string) => { requestNoteFocus(); setOpen(path); setMode("modules"); };

  const visible = mode === "knowledge" ? kbNotes : modules;
  const shown = filterNotes(visible, filter);
  const tree = useMemo(() => buildTree(modules), [modules]);
  const openFolders = useMemo(
    () => folders ?? initialOpenFolders(tree, modules.length, open),
    [folders, tree, modules.length, open],
  );
  // A note opened from the list, a link in a note or a search result: its
  // folders open so it can be seen in the tree.
  const openNote = (path: string) => {
    requestNoteFocus();
    setOpen(path);
    setContentsOpen(false);
    setFolders(new Set([...openFolders, ...ancestorFolders(path)]));
  };
  const toggleFolder = (path: string) => {
    const next = new Set(openFolders);
    if (next.has(path)) next.delete(path); else next.add(path);
    setFolders(next);
  };
  // A note Celmis generated from the code (a process note) is a card in shape only:
  // it keeps the regenerate controls an imported card does not have.
  const openSummary = allNotes.find((n) => n.path === open);
  const openIsCard = !!open && openSummary?.origin !== "generate"
    && (open.startsWith("kb/") || !!openSummary?.card);

  const download = async (format: "md" | "docx") => {
    try {
      // Not a plain <a href>: the endpoint needs the bearer token, so the file
      // is fetched and handed to the browser as a blob.
      const resp = await fetch(`${API_BASE}/api/docs/${slug}/export?format=${format}`, {
        headers: requestHeaders(token),
      });
      if (!resp.ok) throw new Error(await resp.text());
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${slug}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const downloadAll = async () => {
    try {
      await downloadWithAuth(docsApi.exportAllUrl(), "celmis-documentation.zip", token);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const onQueued = (r: Awaited<ReturnType<typeof docsApi.generateBulk>>, here: boolean) => {
    if (!r.queued.length) {
      // Every repository was skipped. Saying which and why beats a spinner
      // that stops and a list that does not change.
      toast.info(t("docs.generateNothing", {
        detail: r.skipped.slice(0, 3).map((s) => `${s.repo}: ${s.reason}`).join("; ") || "—",
      }));
      return;
    }
    toast.success(t("docs.generateQueued", {
      count: String(r.queued.length),
      skipped: String(r.skipped.length),
    }));
    const at = Date.now();
    setNow(at);
    if (here || r.queued.some((q) => q.repo === slug)) {
      setGeneration({ repo: slug, startedAt: at, lastChangeAt: at, lastCount: allNotes.length });
    }
  };
  // "Generate for everything that has none" — the request a form answers
  // badly, because the set is defined by a condition rather than enumerated.
  const generateMissing = useMutation({
    mutationFn: () => docsApi.generateBulk(token!, { missing_only: true }),
    onSuccess: (r) => onQueued(r, false),
    onError: (e) => toast.error((e as Error).message),
  });
  // The empty page's own action: this repository only.
  const generateHere = useMutation({
    mutationFn: () => docsApi.generateBulk(token!, { repo_slugs: [slug], missing_only: true }),
    onSuccess: (r) => onQueued(r, true),
    onError: (e) => toast.error((e as Error).message),
  });

  // Redo THIS document, optionally with the other engine.
  //
  // A vault build is dozens of documents and many minutes, so without this the
  // only way to improve one weak PRD — to have the agent research it properly
  // instead of the API model summarising the code it was handed — was to run
  // the whole thing again.
  const [regenEngine, setRegenEngine] = useState<string>("claude_code");
  const regenerate = useMutation({
    mutationFn: () => docsApi.regenerate(token!, slug, { note_paths: [open!], engine: regenEngine }),
    onSuccess: (r) => {
      // The endpoint answers 202 whether or not anything was enqueued —
      // `enqueue` returns None on a dedup hit. Reporting both as success made
      // pressing the button twice look like it worked twice.
      if (r.queued === false) toast.info(r.detail);
      else toast.success(r.detail);
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const shownNotePath = note.data?.path;
  useEffect(() => {
    if (!focusRequest || !focusPending.current || !shownNotePath) return;
    const frame = requestAnimationFrame(() => {
      focusPending.current = false;
      if (focusWasLost(document.activeElement, document.body)) noteTitle.current?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [focusRequest, shownNotePath]);

  const noNotes = !!slug && docs.isSuccess && allNotes.length === 0;
  const hasNotes = allNotes.length > 0;

  const overflow: PageHeaderMenuItem[] = [
    { key: "import", label: t("docs.importCards"), disabled: !slug, onSelect: () => setShowImport(true) },
    ...(hasNotes
      ? [{ key: "missing", label: t("docs.generateMissingShort"), disabled: generateMissing.isPending, onSelect: () => generateMissing.mutate() }]
      : []),
  ];

  const exportMenu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" disabled={!slug && repos.isSuccess}>
          {t("docs.export")}<ChevronDownIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem disabled={!hasNotes} onSelect={() => void download("md")}>{t("docs.exportMd")}</DropdownMenuItem>
        <DropdownMenuItem disabled={!hasNotes} onSelect={() => void download("docx")}>{t("docs.exportDocx")}</DropdownMenuItem>
        <DropdownMenuItem disabled={!hasNotes} onSelect={() => window.print()}>{t("docs.exportPdf")}</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void downloadAll()}>{t("docs.exportAll")}</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const repoSelect = (
    <>
      <Label htmlFor="docs-repo" className="sr-only">{t("admin.intel.repoLabel")}</Label>
      <Select
        id="docs-repo"
        value={slug}
      onChange={pickRepoSlug}
        options={repoList.map((r) => ({ value: r.slug, label: r.full_name }))}
        className="w-full min-w-[12rem] sm:w-60"
        placeholder={t("docs.pickRepo")}
      />
    </>
  );

  const segments: { value: Mode; label: string; count?: number }[] = [
    { value: "modules", label: t("docs.view.modules"), count: hasNotes ? modules.length : undefined },
    { value: "knowledge", label: t("docs.view.knowledge"), count: knowledge.length || undefined },
    { value: "processes", label: t("docs.view.processes") },
    ...(packsOff ? [] : [{ value: "packs" as Mode, label: t("docs.view.packs") }]),
  ];

  return (
    <PageShell width="wide">
      {/* The printed PDF is the document: no buttons, no tabs. */}
      <div className="print:hidden">
        <PageHeader
          variant="current"
          title={t("docs.title")}
          description={t("docs.lead")}
          secondary={[repoSelect, exportMenu]}
          overflow={overflow}
          tabs={<SectionTabs set="sources" />}
        />
      </div>

      <Dialog open={showImport} onOpenChange={setShowImport}>
        <DialogContent className="max-h-[88dvh] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("docs.importCards")}</DialogTitle>
            <DialogDescription className="sr-only">{t("docs.importCards")}</DialogDescription>
          </DialogHeader>
          {showImport && slug && <KbImportPanel token={token} slug={slug} repos={repoList} />}
        </DialogContent>
      </Dialog>

      {repos.isError ? (
        <ErrorState error={repos.error} onRetry={() => void repos.refetch()} retrying={repos.isFetching} />
      ) : repos.isSuccess && repoList.length === 0 ? (
        <EmptyState
          variant="first-use"
          icon={BookTextIcon}
          title={t("admin.intel.noRepos")}
          description={t("docs.noRepos")}
          action={<Link href="/repositories" className={buttonVariants({ variant: "default" })}>{t("admin.intel.addRepoCta")}</Link>}
        />
      ) : (
        <>
          <SegmentedControl<Mode>
            value={mode}
            onValueChange={setMode}
            label={t("docs.view.label")}
            semantics="tabs"
            className="self-start print:hidden"
            segments={segments}
          />

          {runningNow && (
            <ProgressLine
              sentence={allNotes.length > 0 ? t("docs.generatingCount", { count: allNotes.length }) : t("docs.generating")}
            />
          )}

          {mode === "processes" && slug && <ProcessesPanel key={slug} token={token} slug={slug} onOpen={openFromPanel} />}

          {mode === "packs" && <PacksList />}

          {(mode === "modules" || mode === "knowledge") && docs.isError && (
            <ErrorState error={docs.error} onRetry={() => void docs.refetch()} retrying={docs.isFetching} />
          )}

          {mode === "modules" && noNotes && !runningNow && (
            <EmptyState
              variant="first-use"
              icon={BookTextIcon}
              title={t("docs.emptyTitle")}
              description={t("docs.emptyNote")}
              action={
                <Button onClick={() => generateHere.mutate()} loading={generateHere.isPending}>
                  <SparklesIcon />{t("docs.generateEmpty")}
                </Button>
              }
            />
          )}

          {mode === "knowledge" && noNotes && (
            <EmptyState
              variant="first-use"
              icon={BookTextIcon}
              title={t("docs.noKnowledge")}
              action={<Button onClick={() => setShowImport(true)}>{t("docs.importCards")}</Button>}
            />
          )}

          {mode === "knowledge" && kbView !== "notes" && hasNotes && (
            <KnowledgeViews view={kbView} onView={setKbView}>
              {kbView === "links" ? <KbGraphView token={token} slug={slug} onOpen={(p) => { setKbView("notes"); openNote(p); }} />
                : <KbChangesView token={token} slug={slug} onOpen={(p) => { setKbView("notes"); openNote(p); }} />}
            </KnowledgeViews>
          )}

          {(mode === "modules" || (mode === "knowledge" && kbView === "notes")) && (hasNotes || docs.isPending) && (
            <div className="space-y-3">
              {mode === "knowledge" && hasNotes && (
                <KnowledgeViewSwitch view={kbView} onView={setKbView} />
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="lg:hidden print:hidden"
                aria-expanded={contentsOpen}
                aria-controls="docs-contents"
                onClick={() => setContentsOpen((v) => !v)}
              >
                <ListTreeIcon />{t("docs.contents")}
              </Button>
              <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
                <nav
                  id="docs-contents"
                  aria-label={t("docs.contents")}
                  className={cn("min-w-0 space-y-3 print:hidden", contentsOpen ? "block" : "hidden lg:block")}
                >
                  {docs.isPending ? (
                    <div className="space-y-2" role="status">
                      <span className="sr-only">{t("common.loading")}</span>
                      {Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-7 w-full" />)}
                    </div>
                  ) : (
                    <>
                      <SearchField
                        value={filter}
                        onChange={setFilter}
                        placeholder={t("docs.filter")}
                        label={t("docs.filter")}
                      />
                      {mode === "knowledge" && <KbFilterBar value={filters} onChange={setFilters} types={types} />}
                      <p className="text-xs text-[var(--color-muted-foreground)]">
                        {mode === "knowledge" && filtering
                          ? t("kb.matching", { count: kbNotes.length, total: knowledge.length })
                          : t("docs.notesCount", { count: shown.length })}
                      </p>
                      <div className="max-h-[calc(100dvh-20rem)] min-h-40 overflow-y-auto pr-1">
                        {(filter.trim() || mode === "knowledge") ? (
                          <ul role="list" className="m-0 list-none space-y-0.5 p-0">
                            {shown.map((n) => (
                              <li key={n.path}><NoteButton note={n} current={open} onPick={openNote} /></li>
                            ))}
                          </ul>
                        ) : (
                          <DocTree nodes={tree} open={openFolders} onToggle={toggleFolder} current={open} onPick={openNote} />
                        )}
                        {shown.length === 0 && mode === "modules" && modules.length === 0 && !filter.trim() && !runningNow && (
                          <div className="flex flex-col items-start gap-2 px-2 py-2 text-xs text-[var(--color-muted-foreground)]">
                            <span>{t("docs.emptyTitle")}</span>
                            <Button size="sm" onClick={() => generateHere.mutate()} loading={generateHere.isPending}>
                              <SparklesIcon />{t("docs.generateEmpty")}
                            </Button>
                          </div>
                        )}
                        {shown.length === 0 && !(mode === "modules" && modules.length === 0 && !filter.trim() && !runningNow) && (
                          <p className="px-2 py-1.5 text-xs text-[var(--color-muted-foreground)]">
                            {mode === "knowledge" && !filtering && !filter.trim() ? t("docs.noKnowledge") : t("kb.noMatch")}
                          </p>
                        )}
                        {!filtering && docs.data && docs.data.omitted > 0 && (
                          // Never a silent cap: a partial list that looks complete is
                          // how someone concludes a module was never documented.
                          <p className="px-2 pt-2 text-xs text-[var(--color-muted-foreground)]">
                            {t("docs.omitted", { count: docs.data.omitted })}
                          </p>
                        )}
                      </div>
                    </>
                  )}
                </nav>

                <article className="min-w-0">
                  {!open ? (
                    <p className="text-sm text-[var(--color-muted-foreground)]">{t("docs.pickNote")}</p>
                  ) : note.isPending && !note.isError ? (
                    <div className="space-y-3" role="status">
                      <span className="sr-only">{t("common.loading")}</span>
                      <Skeleton className="h-7 w-72 max-w-full" />
                      <Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-5/6" /><Skeleton className="h-4 w-2/3" />
                    </div>
                  ) : note.isError ? (
                    <ErrorState
                      error={note.error}
                      onRetry={() => void note.refetch()}
                      retrying={note.isFetching}
                      notFound={{ object: t("docs.noun"), backHref: "/docs", backLabel: t("docs.title") }}
                    />
                  ) : (
                    <div className="max-w-[760px]">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <h2 ref={noteTitle} tabIndex={-1} className="break-words text-lg font-semibold leading-7 focus:outline-none">{note.data.title}</h2>
                          <p className="font-mono text-xs text-[var(--color-muted-foreground)]">
                            {note.data.path}
                            {validDate(note.data.updated_at) && <span className="font-sans"> · {t("docs.updated", { date: validDate(note.data.updated_at) })}</span>}
                          </p>
                        </div>
                        {/* Per-document, and the engine is picked here rather than
                            inherited: the reason to redo one PRD is usually that
                            this particular one came out thin, which is an argument
                            about the engine, not about the workspace. */}
                        {!openIsCard && (
                          <div className="flex items-center gap-2 print:hidden">
                            <Label htmlFor="docs-regen-engine" className="sr-only">{t("proc.engine")}</Label>
                            <Select
                              id="docs-regen-engine"
                              value={regenEngine}
                              onChange={setRegenEngine}
                              className="w-44"
                              options={[
                                { value: "claude_code", label: t("repositories.vaultEngineAgent") },
                                { value: "api", label: t("repositories.vaultEngineApi") },
                              ]}
                            />
                            <Button size="sm" variant="outline" disabled={regenerate.isPending} onClick={() => regenerate.mutate()}>
                              <RefreshCwIcon className={cn(regenerate.isPending && "animate-spin")} />
                              {t("docs.regenerate")}
                            </Button>
                          </div>
                        )}
                      </div>
                      <div className="mt-3 space-y-3">
                        <KbCardPanel token={token} slug={slug} path={note.data.path} onOpen={openNote} />
                        <Markdown text={note.data.body} baseLevel={3} />
                      </div>
                    </div>
                  )}
                </article>
              </div>
            </div>
          )}
        </>
      )}
    </PageShell>
  );
}

function KnowledgeViewSwitch({ view, onView }: { view: KnowledgeView; onView: (v: KnowledgeView) => void }) {
  const t = useT();
  return (
    <SegmentedControl<KnowledgeView>
      value={view}
      onValueChange={onView}
      label={t("kb.views")}
      semantics="tabs"
      size="sm"
      className="print:hidden"
      segments={[
        { value: "notes", label: t("kb.viewNotes") },
        { value: "links", label: t("kb.viewLinks") },
        { value: "changes", label: t("kb.viewChanges") },
      ]}
    />
  );
}

function KnowledgeViews({
  view, onView, children,
}: { view: KnowledgeView; onView: (v: KnowledgeView) => void; children: React.ReactNode }) {
  return (
    <div className="space-y-3">
      <KnowledgeViewSwitch view={view} onView={onView} />
      {children}
    </div>
  );
}

/** The packs of this workspace, each at its own page. */
function PacksList() {
  const t = useT();
  const token = useToken();
  const packs = useQuery({
    queryKey: ["codebase", "packs"],
    queryFn: () => codebaseApi.list(token!),
    enabled: !!token,
  });
  type Row = NonNullable<typeof packs.data>["packs"][number];
  const columns: DataTableColumn<Row>[] = [
    { id: "pack", header: t("codebase.pack.title"), cell: (p) => p.title, priority: 1, link: true },
    {
      id: "version", header: t("codebase.col.version"), mono: true, priority: 2, className: "w-32",
      cell: (p) => (p.current_version ? `v${p.current_version.number}` : t("codebase.card.noVersion")),
    },
    { id: "updated", header: t("codebase.col.updated"), mono: true, priority: 3, className: "w-36", cell: (p) => formatDate(p.updated_at) },
  ];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("docs.packs.blurb")}</p>
        <Link href="/codebase" className={buttonVariants({ variant: "outline", size: "sm" })}>{t("docs.packs.open")}</Link>
      </div>
      {packs.isError ? (
        <ErrorState error={packs.error} onRetry={() => void packs.refetch()} retrying={packs.isFetching} />
      ) : (
        <DataTable<Row>
          label={t("docs.view.packs")}
          columns={columns}
          rows={packs.data?.packs ?? []}
          rowId={(p) => p.id}
          rowLabel={(p) => p.title}
          rowHref={(p) => `/codebase/packs/${p.id}`}
          loading={packs.isPending}
          empty={<EmptyState icon={BookTextIcon} title={t("codebase.empty.titleReader")} description={t("docs.packs.blurb")} />}
        />
      )}
    </div>
  );
}
