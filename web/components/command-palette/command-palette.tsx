"use client";

/**
 * The command palette: one field that finds a page, a repository or a recent
 * pull request and goes there. Cmd+K / Ctrl+K opens it from anywhere in the
 * signed-in app; so does `openCommandPalette()` (store.ts).
 *
 * It is a Radix dialog (focus is trapped in it and returns to where it was;
 * Escape and a press outside close it) holding an ARIA 1.2 combobox: the field
 * is the `combobox`, the results a `listbox` of `option`s in labelled `group`s,
 * and the highlighted row is named by `aria-activedescendant`, so focus never
 * leaves the field and typing never stops working.
 *
 * Where the rows come from:
 *   pages         SECTION_TABS, filtered for this person (pages.ts)
 *   repositories  GET /api/repos — the query the pickers already cache
 *   pull requests GET /api/pull-requests?q=…, searched by the server
 * Nothing is fetched until the palette is first opened.
 *
 * Each row opens the thing it names: a page, the repository's own page, or
 * the pull-request list narrowed to that one pull request (there is no page
 * per pull request; its reviews open from its row there).
 */

import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import {
  FileTextIcon, FolderGit2Icon, GitPullRequestIcon, Loader2Icon, SearchIcon, type LucideIcon,
} from "lucide-react";

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { api, pullRequestsApi, type RepoOut } from "@/lib/api";
import { pullRequestListHref } from "@/lib/pr-list-link";
import { useT } from "@/lib/i18n";
import { useUiVersion } from "@/components/ui-version";
import { useCanEditPrompts, useCanViewAnalytics } from "@/lib/use-analytics-access";
import { featureOff, useCapabilities } from "@/lib/use-capabilities";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { cn } from "@/lib/utils";

import { pageEntries, pageEntriesV2, paletteHint, type PaletteAccess } from "./pages";
import {
  activeIndex, buildGroups, enterAction, flattenGroups, GROUP_LIMIT, isComposingKey,
  paletteShortcutAction, paletteStep, repoHref, settledEnter, waitingEnter,
  type PaletteGroupId, type PaletteItem, type WaitingEnter,
} from "./search";
import {
  closeCommandPalette, isCommandPaletteOpen, subscribeCommandPalette, takeCommandPaletteOpener,
  toggleCommandPalette,
} from "./store";

/** How long the field has to be still before the server is asked. */
const SEARCH_DELAY_MS = 200;

const GROUP_ICON: Record<PaletteGroupId, LucideIcon> = {
  pages: FileTextIcon,
  repos: FolderGit2Icon,
  prs: GitPullRequestIcon,
};

/** Message key of each group's heading. Repositories and pull requests reuse the names the
 *  navigation already gives them. */
const GROUP_LABEL_KEY: Record<PaletteGroupId, string> = {
  pages: "palette.group.pages",
  repos: "nav.repositories",
  prs: "prs.navLabel",
};

export function CommandPalette() {
  const open = useSyncExternalStore(subscribeCommandPalette, isCommandPaletteOpen, () => false);
  const t = useT();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target instanceof HTMLElement ? e.target : null;
      const textField = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;
      const apple = /Mac|iPhone|iPad/.test(navigator.platform);
      const action = paletteShortcutAction(
        e, { apple, textField, richText: Boolean(el?.isContentEditable) },
      );
      if (!action) return;
      e.preventDefault();
      if (action === "toggle") toggleCommandPalette();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Leaving the signed-in layout (sign-out) unmounts this; the next mount
  // must not find the palette open.
  useEffect(() => closeCommandPalette, []);

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) closeCommandPalette(); }}>
      {/* Radix mounts the content only while open, so everything typed and
          highlighted starts fresh each time. */}
      <DialogContent
        onCloseAutoFocus={() => takeCommandPaletteOpener()?.focus()}
        className={cn(
          // Near the top and not centred: the list grows and shrinks as you
          // type, and a centred box would move its field with every key.
          "top-[12dvh] flex max-h-[76dvh] max-w-xl translate-y-0 flex-col gap-0 overflow-hidden p-0 sm:p-0",
          // No zoom for anyone who asked for less motion; the fade stays.
          "motion-reduce:data-[state=closed]:zoom-out-100 motion-reduce:data-[state=open]:zoom-in-100",
        )}
      >
        <DialogTitle className="sr-only">{t("palette.title")}</DialogTitle>
        <DialogDescription className="sr-only">{t("palette.description")}</DialogDescription>
        <PaletteBody />
      </DialogContent>
    </Dialog>
  );
}

/** Everything the server is asked for, as palette rows. */
function usePaletteSources(query: string) {
  const t = useT();
  const token = useToken();
  const { data: session } = useSession();
  const capabilities = useCapabilities().data;
  // The same answers the tab row filters on, read the same way: `undefined`
  // while loading counts as no, so a page appears late rather than appearing
  // and being taken away.
  const canAnalyticsRole = useCanViewAnalytics() === true;
  const canEditor = useCanEditPrompts() === true;
  const canManage = useCanManageWorkspace() === true;
  const isAdmin = Boolean(session?.isAdmin);
  const isSuperadmin = Boolean(session?.isSuperadmin);
  // Pages are listed under the names of the navigation that is on.
  const { v2 } = useUiVersion();

  const pages = useMemo<{ all: PaletteItem[]; landing: PaletteItem[] }>(() => {
    const access: PaletteAccess = {
      isAdmin,
      isSuperadmin,
      canAnalytics: canAnalyticsRole && !featureOff(capabilities, "review_analytics"),
      canEditor,
      canManage,
      featureOff: (feature) => featureOff(capabilities, feature),
    };
    const entries = v2 ? pageEntriesV2(access) : pageEntries(access);
    const toItem = (e: (typeof entries)[number]): PaletteItem => {
      const label = t(e.labelKey);
      const section = t(e.sectionLabelKey);
      return {
        id: `page:${e.href}`,
        group: "pages",
        label,
        hint: paletteHint(section, e.groupLabelKey ? t(e.groupLabelKey) : undefined, label),
        // Typing "settings" has to find the page the Settings entry opens,
        // which is called Account.
        aliases: e.landing ? [section] : undefined,
        keywords: [e.href],
        href: e.href,
      };
    };
    return {
      all: entries.map(toItem),
      // Before anything is typed: the sidebar's own entries, under the
      // sidebar's names.
      landing: entries.filter((e) => e.landing).map((e) => ({
        ...toItem(e), label: t(e.sectionLabelKey), hint: undefined,
      })),
    };
  }, [t, v2, isAdmin, isSuperadmin, canAnalyticsRole, canEditor, canManage, capabilities]);

  // The key and the call the Q&A pickers use, so an open palette costs no
  // second request for the list.
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token: token! }),
    enabled: !!token,
  });
  const repoItems = useMemo<PaletteItem[]>(
    () => (repos.data ?? []).map((r) => ({
      id: `repo:${r.slug}`,
      group: "repos",
      label: r.full_name || r.slug,
      hint: r.provider,
      keywords: [r.slug],
      href: repoHref(r.slug),
    })),
    [repos.data],
  );

  // Under the "pull-requests" key, so whatever invalidates the list page's
  // data (a pause, a resume) refreshes these rows too.
  const prs = useQuery({
    queryKey: ["pull-requests", "palette", query],
    queryFn: () => pullRequestsApi.list(token!, { q: query, limit: GROUP_LIMIT.prs }),
    enabled: !!token,
    placeholderData: keepPreviousData,
  });
  const prItems = useMemo<PaletteItem[]>(
    () => (prs.data?.items ?? []).map((pr) => ({
      id: `pr:${pr.id}`,
      group: "prs",
      label: `#${pr.number} ${pr.title}`,
      hint: pr.repo,
      href: pullRequestListHref(pr),
    })),
    [prs.data],
  );

  return {
    pages,
    repos: { items: repoItems, loading: repos.isLoading, failed: repos.isError },
    prs: {
      items: prItems,
      // Also while a newer search is on its way and the rows shown are the
      // previous answer.
      loading: prs.isLoading || prs.isPlaceholderData,
      failed: prs.isError,
    },
  };
}

function PaletteBody() {
  const t = useT();
  const router = useRouter();
  const baseId = useId();
  const listId = `${baseId}-list`;
  const [query, setQuery] = useState("");
  const [searched, setSearched] = useState("");
  // The highlighted row, by id (activeIndex): null is the first row.
  const [activeKey, setActiveKey] = useState<string | null>(null);
  // Enter was pressed before the rows were the answer to what was typed
  // (enterAction): the row it was pressed on, opened once they are
  // (settledEnter). Null when no Enter is waiting.
  const pickWhenSettled = useRef<WaitingEnter | null>(null);

  // The server is asked once typing pauses, not on every key.
  useEffect(() => {
    const timer = setTimeout(() => setSearched(query.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [query]);

  const source = usePaletteSources(searched);
  const typed = query.trim().length > 0;
  const groups = buildGroups(
    {
      pages: typed ? source.pages.all : source.pages.landing,
      repos: source.repos.items,
      prs: source.prs.items,
    },
    query,
  );
  const options = flattenGroups(groups);
  const current = activeIndex(options, activeKey);
  const optionId = (item: PaletteItem) => `${baseId}-opt-${options.indexOf(item)}`;
  const activeId = options.length > 0 ? `${baseId}-opt-${current}` : undefined;

  // A pull-request search still under way counts: "nothing found" must not
  // be said before the answer is in.
  const prsSettled = !source.prs.loading && searched === query.trim();
  const reposSettled = !source.repos.loading;
  const pending = !prsSettled || !reposSettled;
  const failed = [
    source.repos.failed ? t(GROUP_LABEL_KEY.repos) : null,
    source.prs.failed ? t(GROUP_LABEL_KEY.prs) : null,
  ].filter((name): name is string => name !== null);

  // Keep the highlighted row in view as the arrows move it.
  useEffect(() => {
    if (!activeId) return;
    document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  const go = (item: PaletteItem) => {
    closeCommandPalette();
    router.push(item.href);
  };

  const highlight = (index: number) => {
    pickWhenSettled.current = null;
    setActiveKey(options[index]?.id ?? null);
  };

  // A waiting Enter, once the answer is in: the row it was pressed on, if
  // the answer still has it, or the answer's first row if none was chosen.
  // Every render, not on a dependency list: it does nothing unless Enter is
  // waiting.
  useEffect(() => {
    const waiting = pickWhenSettled.current;
    if (!waiting || pending) return;
    pickWhenSettled.current = null;
    const item = settledEnter(options, waiting);
    if (item) go(item);
  });

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    // An IME composing a word uses Enter and the arrows for itself, including
    // the Enter that Safari sends after the composition has ended.
    if (isComposingKey(e.nativeEvent)) return;
    // Home and End alone move the caret in the field; with Ctrl or Cmd they
    // jump to the first and the last result.
    const jump = e.key === "Home" || e.key === "End";
    if (jump && !(e.ctrlKey || e.metaKey)) return;
    if (!jump && (e.ctrlKey || e.metaKey || e.altKey)) return;
    // Enter is decided here, not by paletteStep: with no rows drawn yet
    // there is nothing for the list to pick, but an answer may be coming,
    // and Enter then waits for it.
    if (e.key === "Enter") {
      e.preventDefault();
      const item = options[current];
      const action = enterAction(item, { prsSettled, reposSettled });
      pickWhenSettled.current = action === "wait" ? waitingEnter(options, activeKey) : null;
      if (action === "go" && item) go(item);
      return;
    }
    const step = paletteStep(e.key, current, options.length);
    if (!step.handled) return;
    e.preventDefault();
    highlight(step.active);
  };

  const status = pending
    ? t("common.loading")
    : options.length === 0
      ? t("palette.empty", { query: query.trim() })
      : t("palette.count", { count: options.length });

  return (
    <>
      {/* pr-12 leaves room for the dialog's own close button. */}
      <div className="flex items-center gap-2 border-b border-[var(--color-border)] pl-4 pr-12">
        {pending
          ? <Loader2Icon aria-hidden className="size-4 shrink-0 text-[var(--color-muted-foreground)] motion-safe:animate-spin" />
          : <SearchIcon aria-hidden className="size-4 shrink-0 text-[var(--color-muted-foreground)]" />}
        <input
          role="combobox"
          aria-expanded="true"
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          aria-label={t("palette.title")}
          placeholder={t("palette.placeholder")}
          value={query}
          onChange={(e) => { setQuery(e.target.value); pickWhenSettled.current = null; setActiveKey(null); }}
          onKeyDown={onKeyDown}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          spellCheck={false}
          enterKeyHint="go"
          // 16px on a phone: a smaller field makes iOS zoom the page on focus.
          className="h-12 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-[var(--color-muted-foreground)] sm:text-sm"
        />
      </div>

      <div
        id={listId}
        role="listbox"
        aria-label={t("palette.results")}
        aria-busy={pending}
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-1.5"
      >
        {groups.map((group) => {
          const Icon = GROUP_ICON[group.id];
          const headingId = `${baseId}-group-${group.id}`;
          return (
            <div key={group.id} role="group" aria-labelledby={headingId} className="pb-1">
              <div
                id={headingId}
                role="presentation"
                className="px-2.5 pb-1 pt-2 text-2xs font-medium uppercase tracking-wide text-[var(--color-muted-foreground)]"
              >
                {t(GROUP_LABEL_KEY[group.id])}
              </div>
              {group.items.map((item) => {
                const id = optionId(item);
                const selected = id === activeId;
                return (
                  <div
                    key={item.id}
                    id={id}
                    role="option"
                    aria-selected={selected}
                    // Movement, not entry: a list scrolling under a resting
                    // pointer must not steal the highlight from the keyboard.
                    onMouseMove={() => { if (!selected) highlight(options.indexOf(item)); }}
                    // The field keeps focus; a press on a row must not take it.
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => go(item)}
                    className={cn(
                      "flex min-h-11 cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm sm:min-h-9",
                      selected && "bg-[var(--color-accent)] text-[var(--color-accent-foreground)]",
                    )}
                  >
                    <Icon aria-hidden className="size-4 shrink-0 text-[var(--color-muted-foreground)]" />
                    <span className="min-w-0 truncate">{item.label}</span>
                    {item.hint && (
                      <span className="ml-auto shrink-0 truncate pl-3 text-xs text-[var(--color-muted-foreground)]">
                        {item.hint}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          );
        })}
        {options.length === 0 && (
          <p role="presentation" className="px-3 py-8 text-center text-sm text-[var(--color-muted-foreground)]">
            {pending ? t("common.loading") : t("palette.empty", { query: query.trim() })}
          </p>
        )}
        {failed.length > 0 && (
          <p role="presentation" className="px-2.5 py-2 text-xs text-[var(--color-muted-foreground)]">
            {t("palette.loadFailed", { what: failed.join(", ") })}
          </p>
        )}
      </div>

      {/* Said to a screen reader as the results change; the list itself is
          not a live region, or every keystroke would read it out. */}
      <div role="status" aria-live="polite" className="sr-only">{status}</div>

      <div
        aria-hidden
        className="hidden items-center gap-4 border-t border-[var(--color-border)] px-4 py-2 text-2xs text-[var(--color-muted-foreground)] sm:flex"
      >
        <span><Kbd>↑</Kbd> <Kbd>↓</Kbd> {t("palette.hint.move")}</span>
        <span><Kbd>↵</Kbd> {t("palette.hint.open")}</span>
        <span><Kbd>Esc</Kbd> {t("palette.hint.close")}</span>
      </div>
    </>
  );
}

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <kbd className="rounded border border-[var(--color-border)] bg-[var(--color-muted)] px-1 font-mono text-2xs">
      {children}
    </kbd>
  );
}
