import type { RepoOut } from "@/lib/api";
import type { RunStatus } from "@/components/ui/status";

export type Provider = "github" | "gitlab" | "bitbucket";
export type Translate = (key: string, vars?: Record<string, string | number>) => string;

/** "26 min ago" from an ISO string, or null when there is nothing to say.
 *  Uses the same words as the freshness line so the two never disagree. */
export function agoLabel(iso: string | null | undefined, t: Translate): string | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return null;
  const mins = Math.max(0, Math.round((Date.now() - then) / 60000));
  if (mins < 1) return t("freshness.justNow");
  if (mins < 60) return t("freshness.minutesAgo", { n: mins });
  const hours = Math.round(mins / 60);
  if (hours < 24) return t("freshness.hoursAgo", { n: hours });
  return t("freshness.daysAgo", { n: Math.round(hours / 24) });
}

/** The newest moment the remote was asked about, or the graph was built.
 *  An upload has no remote, so it is never "checked": null. */
export function checkedAt(repo: RepoOut): string | null {
  if (repo.provider === "upload") return null;
  return repo.last_checked_at ?? repo.last_indexed_at ?? null;
}

export type IndexView = { status: RunStatus; labelKey: string };

/** One word for where a repository's index is, from the same fields the old
 *  row read (`indexed`, `last_index_error`) plus the page's own "a request is
 *  in flight" mark. */
export function indexView(repo: RepoOut, busy: boolean): IndexView {
  if (busy && !repo.indexed) return { status: "running", labelKey: "repositories.stateIndexing" };
  if (repo.indexed) return { status: "success", labelKey: "repositories.stateIndexed" };
  if (repo.last_index_error) return { status: "failed", labelKey: "repositories.stateFailed" };
  return { status: "skipped", labelKey: "repositories.stateNotIndexed" };
}

export type RepoProblem = {
  kind: "indexFailed" | "unreachable";
  /** What the server said, shown behind the sentence. */
  detail: string | null;
};

/** What is wrong with a repository, if anything — the second line of a row.
 *  An index that failed outranks a failed freshness check; neither is shown
 *  while a run is in flight, because the next answer replaces it. */
export function repoProblem(repo: RepoOut, busy: boolean): RepoProblem | null {
  if (busy) return null;
  if (!repo.indexed && repo.last_index_error) {
    return { kind: "indexFailed", detail: repo.last_index_error };
  }
  if (repo.last_check_error) {
    return { kind: "unreachable", detail: repo.last_check_error };
  }
  return null;
}

/** Host as a plain word, for filters and the detail rail. */
export const PROVIDER_LABEL: Record<string, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  bitbucket: "Bitbucket",
};

export function hostLabel(provider: string, t: Translate): string {
  return provider === "upload" ? t("repositories.hostUpload") : PROVIDER_LABEL[provider] ?? provider;
}

export type StateFilter = "all" | "indexed" | "notIndexed" | "indexing" | "failed";

export function matchesState(repo: RepoOut, busy: boolean, f: StateFilter): boolean {
  if (f === "all") return true;
  const v = indexView(repo, busy);
  if (f === "indexed") return v.status === "success";
  if (f === "indexing") return v.status === "running";
  if (f === "failed") return v.status === "failed" || repoProblem(repo, busy) !== null;
  return v.status === "skipped";
}

/** An archive upload: it has no git host, so no webhook, no pull requests and
 *  no branch to change. The old page keyed on the same field. */
export function isUpload(repo: Pick<RepoOut, "provider">): boolean {
  return repo.provider === "upload";
}

/** A date and time in the language the interface is shown in, not the
 *  browser's: "21.12.26, 14:32" in uk, "12/21/26, 2:32 PM" in en. "—" when
 *  there is nothing to show. */
export function formatWhen(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return d.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
  } catch {
    return d.toLocaleString();
  }
}

export const TABS = ["overview", "branches", "pulls", "webhook", "access"] as const;
export type Tab = (typeof TABS)[number];

/** The tabs a repository has. An archive upload has no host, so no pull
 *  requests and no webhook to offer. */
export function tabsFor(repo: { provider: string } | undefined): readonly Tab[] {
  return repo && isUpload(repo) ? TABS.filter((x) => x !== "pulls" && x !== "webhook") : TABS;
}

/** The tab to show for `?tab=`: the asked one when this repository has it. */
export function tabFor(asked: string | null, repo: { provider: string } | undefined): Tab {
  return tabsFor(repo).find((x) => x === asked) ?? "overview";
}
