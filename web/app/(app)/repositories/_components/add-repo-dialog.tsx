"use client";

import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { useSession } from "next-auth/react";
import { PlusIcon, RefreshCwIcon, SearchIcon, UsersIcon } from "lucide-react";

import {
  api,
  type RepoAddRequest,
  type RepoBrowseItem,
  type RepoOut,
  type RepoOwnerItem,
  type RepoDeveloperScan,
  uploadRepoArchive,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { SegmentedControl, segmentedPanelProps } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import type { Provider, Translate } from "./repo-model";

/**
 * The message catalogs are maintained outside this file and the keys for the
 * repo search do not exist there yet — `t()` echoes an unknown key straight
 * back, which would ship literal "repositories.browseSearch" as UI text.
 * English stands in until the keys land, then they take over untouched.
 */
function withFallback(t: Translate) {
  return (key: string, english: string, vars?: Record<string, string | number>) => {
    const translated = t(key, vars);
    if (translated !== key) return translated;
    return english.replace(/\{(\w+)\}/g, (_m, name: string) =>
      vars && name in vars ? String(vars[name]) : `{${name}}`);
  };
}

/**
 * "Add repository": the three ways the page always had — by URL, browsing a
 * connected host, and (superadmin only) an archive — in a dialog instead of a
 * permanent form beside the list. Browsing is unavailable, with the reason and
 * the way to fix it, while no code host is connected.
 */
export function AddRepoDialog({
  open, onOpenChange, onAdded, onIndexStart, noHostConnected,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdded: () => Promise<unknown>;
  onIndexStart: (slug: string) => void;
  noHostConnected: boolean;
}) {
  const t = useT();
  const { data: session } = useSession();
  const canUpload = Boolean(session?.isSuperadmin);
  const [way, setWay] = useState<"url" | "browse" | "archive">("url");
  const baseId = useId();
  const panelId = `${baseId}-way`;
  const close = () => onOpenChange(false);
  const segments = [
    { value: "url" as const, label: t("repositories.tabByUrl") },
    { value: "browse" as const, label: t("repositories.tabBrowse") },
    ...(canUpload ? [{ value: "archive" as const, label: t("repositories.tabArchive") }] : []),
  ];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("repositories.addRepoTitle")}</DialogTitle>
          <DialogDescription>{t("repositories.addRepoDescription")}</DialogDescription>
        </DialogHeader>
        <SegmentedControl
          value={way}
          onValueChange={setWay}
          segments={segments}
          label={t("repositories.addRepoTitle")}
          semantics="tabs"
          panelId={panelId}
          className="w-full [&>button]:flex-1 [&>button]:justify-center"
        />
        {/* The one panel the three tabs swap: each tab names it, and it is
            labelled by the tab chosen. */}
        <div {...segmentedPanelProps(panelId, way)}>
          {way === "url" && (
            <AddByUrl onAdded={onAdded} onIndexStart={onIndexStart} onDone={close} />
          )}
          {way === "browse" && (noHostConnected ? (
            <Callout tone="info">
              <p className="font-medium">{t("repositories.noHostTitle")}</p>
              <p className="mt-1">
                {t("repositories.noHostBrowse")}{" "}
                <Link href="/connections" className="underline underline-offset-2">
                  {t("repositories.noHostLink")}
                </Link>
              </p>
            </Callout>
          ) : (
            <BrowseRepos onAdded={onAdded} onIndexStart={onIndexStart} />
          ))}
          {way === "archive" && canUpload && (
            <UploadArchive onAdded={onAdded} onIndexStart={onIndexStart} onDone={close} />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function UploadArchive({ onAdded, onIndexStart, onDone }: {
  onAdded: () => Promise<unknown>;
  onIndexStart: (slug: string) => void;
  /** Called once the repository is registered, so the dialog can close. */
  onDone?: () => void;
}) {
  const token = useToken();
  const t = useT();
  const [progress, setProgress] = useState<number | null>(null);
  const [abort, setAbort] = useState<AbortController | null>(null);
  const upload = useMutation({
    mutationFn: async (v: { slug: string; name: string; file: File }) => {
      const ctl = new AbortController();
      setAbort(ctl);
      setProgress(0);
      try {
        return await uploadRepoArchive(token!, v, {
          onProgress: setProgress, signal: ctl.signal,
        });
      } finally {
        setAbort(null);
        setProgress(null);
      }
    },
    onSuccess: async (r) => {
      toast.success(t("repositories.archiveDone"));
      await onAdded();
      if (indexInFlight(r)) onIndexStart(r.slug);
      onDone?.();
    },
    onError: (e: Error) => {
      if (e.name !== "AbortError") toast.error(e.message);
    },
  });

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const file = fd.get("file");
        const slug = String(fd.get("slug") || "").trim();
        if (file instanceof File && file.size > 0 && slug) {
          upload.mutate({ slug, name: String(fd.get("name") || "").trim(), file });
        }
      }}
    >
      <p className="text-xs text-[var(--color-muted-foreground)]">
        {t("repositories.archiveHint")}
      </p>
      <div>
        <Label htmlFor="archive-slug">{t("repositories.archiveSlug")}</Label>
        <Input id="archive-slug" name="slug" required pattern="[A-Za-z0-9._-]+" />
      </div>
      <div>
        <Label htmlFor="archive-name">{t("repositories.archiveName")}</Label>
        <Input id="archive-name" name="name" />
      </div>
      <div>
        <Label htmlFor="archive-file">{t("repositories.archiveFile")}</Label>
        <Input id="archive-file" name="file" type="file" required
          accept=".zip,.tar.gz,.tgz" />
      </div>
      {progress !== null && (
        <div role="progressbar" aria-valuenow={Math.round(progress * 100)}
          aria-valuemin={0} aria-valuemax={100} aria-label={t("repositories.archiveUploading")}
          className="h-2 w-full overflow-hidden rounded bg-[var(--color-muted)]">
          <div className="h-full bg-[var(--color-primary)] transition-all"
            style={{ width: `${Math.round(progress * 100)}%` }} />
        </div>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={upload.isPending || !token}>
          <PlusIcon className="h-4 w-4" />
          {upload.isPending ? t("repositories.archiveUploading") : t("repositories.archiveUpload")}
        </Button>
        {abort && (
          <Button type="button" variant="outline" onClick={() => abort.abort()}>
            {t("repositories.archiveCancel")}
          </Button>
        )}
      </div>
    </form>
  );
}

/** Will this repo's badge move on its own?
 *
 *  Both "we queued one just now" and "one was already queued" mean a worker
 *  is going to write the graph, so both start the 5-second poll. The other
 *  three statuses mean nothing is running and polling would spin forever. */
function indexInFlight(repo: RepoOut): boolean {
  return repo.index_status === "queued" || repo.index_status === "already_queued";
}

/** What was added, AND what that did about its graph.
 *
 *  Saying only "Added" is the bug this screen is being fixed for: fifty
 *  repositories were registered, every one of them reported success, none of
 *  them was ever cloned, and the reviews that followed ran with no graph. */
function addedMessage(t: Translate, repo: RepoOut, name: string): string {
  switch (repo.index_status) {
    case "queued":
      return t("repositories.addedIndexing", { name });
    case "already_queued":
      return t("repositories.addedIndexPending", { name });
    case "already_indexed":
      return t("repositories.addedIndexed", { name });
    default:
      // not_requested / queue_unavailable / a server too old to answer.
      return t("repositories.addedNotIndexed", { name });
  }
}

function AddByUrl({ onAdded, onIndexStart, onDone }: {
  onAdded: () => Promise<unknown>;
  onIndexStart: (slug: string) => void;
  /** Called once the repository is registered, so the dialog can close. */
  onDone?: () => void;
}) {
  const token = useToken();
  const t = useT();
  const add = useMutation({
    mutationFn: async (payload: { url: string; branch: string | null }) => {
      const body: RepoAddRequest = {
        url: payload.url, auto_review: false, branch: payload.branch,
      };
      return api<RepoOut>("/api/repos", { method: "POST", token, json: body });
    },
    onSuccess: async (r) => {
      toast[indexInFlight(r) || r.index_status === "already_indexed"
        ? "success" : "info"](addedMessage(t, r, r.full_name));
      await onAdded();
      if (indexInFlight(r)) onIndexStart(r.slug);
      onDone?.();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const url = String(fd.get("url") || "").trim();
        const branch = String(fd.get("branch") || "").trim();
        if (url) add.mutate({ url, branch: branch || null });
      }}
    >
      <div>
        <Label htmlFor="repo-url">{t("repositories.urlOrSlug")}</Label>
        <Input
          id="repo-url"
          name="url"
          placeholder="https://github.com/owner/repo"
          required
        />
        <p className="text-xs text-[var(--color-muted-foreground)] mt-1">
          {t("repositories.urlHint")} {t("repositories.urlHintSelfHosted")}
        </p>
      </div>
      {/* Free text, not a Select: the repo does not exist for us yet, so
          there is no branch list to fetch until after it is added. */}
      <div>
        <Label htmlFor="repo-branch">{t("repositories.branchLabel")}</Label>
        <Input
          id="repo-branch"
          name="branch"
          placeholder={t("repositories.branchPlaceholder")}
        />
        <p className="text-xs text-[var(--color-muted-foreground)] mt-1">
          {t("repositories.branchAddHint")}
        </p>
      </div>
      <Button type="submit" disabled={add.isPending}>
        <PlusIcon className="h-4 w-4" />
        {add.isPending ? t("repositories.adding") : t("repositories.addButton")}
      </Button>
    </form>
  );
}

const BROWSE_PAGE_SIZE = 20;

/** The `owner/` part of what is typed in the browse filter, or "". */
function ownerOf(search: string): string {
  const i = search.lastIndexOf("/");
  return i < 0 ? "" : search.slice(0, i);
}

/** What is typed minus any `owner/` prefix. */
function bareName(search: string): string {
  const i = search.lastIndexOf("/");
  return i < 0 ? search : search.slice(i + 1);
}

function BrowseRepos({ onAdded, onIndexStart }: {
  onAdded: () => Promise<unknown>;
  onIndexStart: (slug: string) => void;
}) {
  const token = useToken();
  const t = useT();
  const tf = withFallback(t);
  const [provider, setProvider] = useState<Provider>("github");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");

  // The provider does the searching (see the browse endpoint): an account with
  // dozens of repos hides the wanted one on page 4, where a filter over the
  // loaded page would never find it. Debounced, because otherwise every
  // keystroke would spend a provider API call — and GitHub's is the expensive
  // one, it scans several pages per query.
  const typed = search.trim();
  useEffect(() => {
    if (typed === query) return;
    const id = setTimeout(() => {
      setQuery(typed);
      // The query re-slices the whole result set, so whatever page 3 meant a
      // moment ago it does not mean now.
      setPage(1);
    }, 350);
    return () => clearTimeout(id);
  }, [typed, query]);

  // Owners the token can actually see. Typing one by hand is the step people
  // get wrong — a Bitbucket workspace id is not its display name, and an org
  // is not the user who belongs to it — so the ones that exist are offered.
  const owners = useQuery({
    queryKey: ["browse-owners", provider],
    queryFn: () => api<RepoOwnerItem[]>(`/api/repos/browse/${provider}/owners`, { token }),
    enabled: !!token,
    // The scan pages the provider; it must not re-run on every tab focus.
    staleTime: 5 * 60_000,
    retry: false,
  });

  // Who writes the code, not whose account it sits under. One provider request
  // per repository, so this runs only when asked for — never on page load.
  const [devScanOn, setDevScanOn] = useState(false);
  const [showBots, setShowBots] = useState(false);
  // Several developers at once: "everything the backend team touches" is one
  // question, not four.
  const [developer, setDeveloper] = useState<string[]>([]);
  const devs = useQuery({
    queryKey: ["browse-developers", provider],
    queryFn: () =>
      api<RepoDeveloperScan>(`/api/repos/browse/${provider}/developers`, { token }),
    enabled: !!token && devScanOn,
    staleTime: 30 * 60_000,
    retry: false,
  });
  const botCount = (devs.data?.developers ?? []).filter((d) => d.is_robot).length;
  const devRepos = Array.from(new Set(
    (devs.data?.developers ?? [])
      .filter((d) => developer.includes(d.identity))
      .flatMap((d) => d.repos),
  ));

  const list = useQuery({
    queryKey: ["browse", provider, page, query],
    queryFn: () => {
      const qs = new URLSearchParams({
        page: String(page), per_page: String(BROWSE_PAGE_SIZE),
      });
      if (query) qs.set("q", query);
      return api<RepoBrowseItem[]>(
        `/api/repos/browse/${provider}?${qs.toString()}`, { token },
      );
    },
    enabled: !!token,
    // Typing must not blank the list on every keystroke — the previous rows
    // stay put and get filtered client-side (below) until the answer arrives.
    placeholderData: keepPreviousData,
  });

  // Instant-feedback layer only: as long as the rows on screen are not yet the
  // provider's answer for what is typed, filter them locally. Once the answer
  // lands it wins outright — a client filter cannot know about repos it never
  // loaded, and a provider match need not be a substring of the full name
  // (GitLab searches the project name, Bitbucket the repo name).
  // A picked developer replaces the listing outright: the scan already knows
  // exactly which repos they touch, so there is nothing to search for.
  // A picked developer replaces the listing outright rather than filtering it.
  // The scan already knows every repo they touch, and those repos are spread
  // across the provider's pages — filtering the page on screen answered
  // "nothing found" for a repo that simply sits on page three.
  const rows: RepoBrowseItem[] = developer.length
    ? devRepos.map((full_name) => {
      const known = (list.data ?? []).find((r) => r.full_name === full_name);
      return known ?? {
        full_name,
        // Not in the loaded page, so the details are unknown. `provider:owner/name`
        // is what the add endpoint parses, so the row is still addable.
        url: `${provider}:${full_name}`,
        description: "",
        private: false,
        default_branch: "",
        already_added: false,
      };
    })
    : (list.data ?? []);
  const settled = typed === query && !list.isFetching;
  const visible = !settled && typed
    ? rows.filter((r) => r.full_name.toLowerCase().includes(typed.toLowerCase()))
    : rows;

  const add = useMutation({
    mutationFn: async (item: RepoBrowseItem) => {
      const body: RepoAddRequest = { url: item.url, auto_review: false };
      return api<RepoOut>("/api/repos", { method: "POST", token, json: body });
    },
    onSuccess: async (r, item) => {
      toast[indexInFlight(r) || r.index_status === "already_indexed"
        ? "success" : "info"](addedMessage(t, r, item.full_name));
      await onAdded();
      if (indexInFlight(r)) onIndexStart(r.slug);
      list.refetch();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-2" role="group" aria-label={t("repositories.railHost")}>
        {(["github", "gitlab", "bitbucket"] as const).map((p) => (
          <Button
            key={p}
            type="button"
            variant={provider === p ? "secondary" : "outline"}
            aria-pressed={provider === p}
            size="sm"
            onClick={() => {
              setProvider(p);
              setPage(1);
              // Logins do not carry across providers, and neither does the scan.
              setDeveloper([]);
              setDevScanOn(false);
            }}
          >
            {p}
          </Button>
        ))}
      </div>

      {/* Above the list, not below it: the list scrolls inside its own box, so
          a filter under it would be off-screen exactly when it is needed. */}
      <div className="relative">
        <SearchIcon aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--color-muted-foreground)]" />
        <Input
          type="search"
          autoComplete="off"
          spellCheck={false}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="pl-8"
          placeholder={tf("repositories.browseSearchPlaceholder", "Filter by name — e.g. web-ui")}
          aria-label={tf("repositories.browseSearchLabel", "Search repositories by name")}
        />
      </div>
      {(owners.data?.length ?? 0) > 1 && (
        <div role="group" aria-label={tf("repositories.browseOwnerLabel", "Owner")}>
        <Select
          value={ownerOf(search)}
          onChange={(v) => {
            // The owner IS the search: the browse endpoint matches the full
            // name, so "acme/" narrows to that account and keeps whatever
            // repo name was already typed.
            setSearch(v ? `${v}/${bareName(search)}` : bareName(search));
            setPage(1);
          }}
          options={[
            { value: "", label: tf("repositories.browseAnyOwner", "Any owner") },
            ...(owners.data ?? []).map((o) => ({
              value: o.owner,
              label: o.owner,
              hint: String(o.repo_count),
            })),
          ]}
          className="w-full"
          placeholder={tf("repositories.browseOwnerPlaceholder", "Owner…")}
        />
        </div>
      )}
      {!devScanOn ? (
        <Button
          type="button" size="sm" variant="outline"
          onClick={() => setDevScanOn(true)}
        >
          <UsersIcon aria-hidden className="mr-1 h-3.5 w-3.5" />
          {tf("repositories.browseFindDevelopers", "Find developers")}
        </Button>
      ) : devs.isLoading ? (
        <p role="status" className="text-xs text-[var(--color-muted-foreground)]">
          {tf("repositories.browseDevelopersScanning", "Reading contributors from {provider}…", { provider })}
        </p>
      ) : devs.isError ? (
        <p role="alert" className="text-xs text-[var(--color-destructive)]">
          {(devs.error as Error).message}
        </p>
      ) : (
        <div className="space-y-1">
          <div className="flex flex-wrap gap-1.5">
            {(devs.data?.developers ?? [])
              .filter((d) => showBots || !d.is_robot)
              .map((d) => {
              const on = developer.includes(d.identity);
              return (
                <Button
                  key={d.identity}
                  type="button"
                  size="sm"
                  variant={on ? "secondary" : "outline"}
                  aria-pressed={on}
                  className="max-w-full"
                  title={d.aliases.length ? [d.identity, ...d.aliases].join("\n") : d.identity}
                  onClick={() =>
                    setDeveloper((cur) =>
                      on ? cur.filter((x) => x !== d.identity) : [...cur, d.identity],
                    )
                  }
                >
                  <span className="truncate">{d.display_name || d.identity}</span>
                  <span className="ml-1.5 shrink-0 text-[var(--color-muted-foreground)]">{d.repo_count}</span>
                </Button>
              );
            })}
          </div>
          {/* The scan is bounded, so say what it covered — a short list from a
              partial read is otherwise indistinguishable from a short team. */}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {tf("repositories.browseDevelopersScanned",
                "Read the first {scanned} of {total} repositories.",
                { scanned: devs.data?.scanned ?? 0, total: devs.data?.total ?? 0 })}
            </p>
            {botCount > 0 && (
              // Real commits, made by servers and CI. Reported, not dropped —
              // but they do not belong between two colleagues in a people list.
              <Button
                type="button"
                variant="link"
                size="xs"
                className="h-auto text-xs"
                onClick={() => setShowBots((v) => !v)}
              >
                {tf(showBots
                  ? "repositories.browseHideBots"
                  : "repositories.browseShowBots",
                  showBots ? "Hide {count} machine accounts" : "Show {count} machine accounts",
                  { count: botCount })}
              </Button>
            )}
          </div>
          {developer.length > 0 && (
            <p role="status" className="text-xs text-[var(--color-primary)]">
              {tf("repositories.browseDeveloperPicked",
                "Showing {repos} repositories from {people} developer(s) — every page, not just this one.",
                { repos: devRepos.length, people: developer.length })}
            </p>
          )}
        </div>
      )}
      {query && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {tf(
            "repositories.browseSearchScope",
            "Searching every page of {provider}, not just the one below.",
            { provider },
          )}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-[var(--color-muted-foreground)]">{t("repositories.pageLabel", { page })}</span>
        <div className="flex gap-1">
          <Button
            variant="ghost"
            size="sm"
            disabled={page <= 1 || list.isFetching}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            {t("repositories.prev")}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            disabled={list.isFetching || rows.length < BROWSE_PAGE_SIZE}
            onClick={() => setPage((p) => p + 1)}
          >
            {t("repositories.next")}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => list.refetch()}
            disabled={list.isFetching}
            aria-label={t("repositories.refreshList")}
          >
            <RefreshCwIcon aria-hidden className="h-3 w-3" />
          </Button>
        </div>
      </div>

      {list.isLoading ? (
        <div role="status" className="text-sm text-[var(--color-muted-foreground)] py-6 text-center">{t("repositories.loading")}</div>
      ) : list.error ? (
        <div role="alert" className="text-sm text-[var(--color-destructive)] py-6 text-center">
          {(list.error as Error).message}
          <p className="text-[var(--color-muted-foreground)] mt-2">
            {t("repositories.connectHint", { provider })}
          </p>
        </div>
      ) : (
        <ul className="flex flex-col gap-1 max-h-[420px] overflow-y-auto">
          {visible.map((item) => (
            <li
              key={item.full_name}
              className="flex items-center justify-between gap-2 rounded p-2 hover:bg-[var(--color-accent)]"
            >
              <div className="min-w-0">
                <div className="text-sm font-medium truncate">{item.full_name}</div>
                {item.description && (
                  <div className="text-xs text-[var(--color-muted-foreground)] truncate">
                    {item.description}
                  </div>
                )}
              </div>
              {item.already_added ? (
                <Badge variant="outline">{t("repositories.addedBadge")}</Badge>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={add.isPending}
                  onClick={() => add.mutate(item)}
                >
                  <PlusIcon className="h-3 w-3" />
                  {t("repositories.addButton")}
                </Button>
              )}
            </li>
          ))}
          {visible.length === 0 && (
            <li className="text-center text-sm text-[var(--color-muted-foreground)] py-6">
              {typed
                ? tf("repositories.browseSearchEmpty",
                  "No repository on {provider} matches “{query}”.",
                  { provider, query: typed })
                : t("repositories.noReposFound")}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
