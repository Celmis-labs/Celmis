// Page-local: no shared component for this yet.
"use client";

/**
 * What the next audit will run over: the scope the person picked (kept in
 * this browser), the branch override for ONE run (never kept), and the two
 * request fields the API understands (`repo_slugs`, `owner`) derived from them.
 *
 * Lives in the page, not in the dialog, because the dialog unmounts and the
 * choice has to survive it.
 */

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  api, branchesApi, projectsApi, depsApi,
  type ProjectOut, type RepoDeveloperItem, type RepoOut,
} from "@/lib/api";
import type { BranchSearchResult } from "@/components/branch-combobox";
import { useToken } from "@/lib/use-token";

export type ScopeMode = "all" | "project" | "repos" | "owner" | "developer";
export type AuditScope = NonNullable<Parameters<typeof depsApi.startAudit>[1]>;

const SCOPE_STORAGE_KEY = "celmis:deps:scope";

/** How many scoped repos are asked for their branch list.
 *
 *  One provider API call each, on a page the user is only passing through, so
 *  this is a suggestion list rather than a census. A team's branch names repeat
 *  across its repos — the first few name them all. */
const BRANCH_PROBE_REPOS = 6;

type StoredScope = {
  mode: ScopeMode;
  projectId: string;
  owner: string;
  developer: string[];
  repos: string[];
};

function loadScope(): StoredScope | null {
  try {
    const raw = localStorage.getItem(SCOPE_STORAGE_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw) as Partial<StoredScope>;
    const mode: ScopeMode =
      p.mode === "project" || p.mode === "repos" || p.mode === "owner"
      || p.mode === "developer" ? p.mode : "all";
    return {
      mode,
      projectId: typeof p.projectId === "string" ? p.projectId : "",
      owner: typeof p.owner === "string" ? p.owner : "",
      // Was a single string before multi-select — an old stored scope must
      // not throw the page, it just carries over as a one-person list.
      developer: Array.isArray(p.developer)
        ? p.developer.filter((d) => typeof d === "string")
        : typeof p.developer === "string" && p.developer ? [p.developer] : [],
      repos: Array.isArray(p.repos) ? p.repos.filter((r) => typeof r === "string") : [],
    };
  } catch {
    return null;
  }
}

export function useAuditScope() {
  const token = useToken();
  const [scopeMode, setScopeMode] = useState<ScopeMode>("all");
  const [scopeProjectId, setScopeProjectId] = useState("");
  const [ownerScope, setOwnerScope] = useState("");
  // Who writes the code, as opposed to whose account it sits under. Read from
  // the ownership snapshots the intel builder writes, so it is real git
  // authorship rather than an organisation name. Several people, not one: a
  // change usually spans a team, and the same person can still arrive under
  // more than one git identity.
  const [developerScope, setDeveloperScope] = useState<string[]>([]);
  const [repoScope, setRepoScope] = useState<Set<string>>(new Set());
  // Deliberately NOT persisted with the rest of the scope: a branch override
  // that survives a reload would keep auditing `hotfix/x` weeks later while
  // the dialog says "this run only" — the same invisible-scope bug the picker
  // exists to prevent.
  const [branchOverride, setBranchOverride] = useState("");
  // Nothing is persisted until the stored scope has been read back, otherwise
  // the first render's empty defaults would overwrite it.
  const [scopeRestored, setScopeRestored] = useState(false);

  // After mount, never during the server render: localStorage is the
  // browser's. Deferred a tick so the restore is not a synchronous cascade.
  useEffect(() => {
    const id = setTimeout(() => {
      const saved = loadScope();
      if (saved) {
        setScopeMode(saved.mode);
        setScopeProjectId(saved.projectId);
        setOwnerScope(saved.owner);
        setDeveloperScope(saved.developer);
        setRepoScope(new Set(saved.repos));
      }
      setScopeRestored(true);
    }, 0);
    return () => clearTimeout(id);
  }, []);

  useEffect(() => {
    if (!scopeRestored) return;
    try {
      localStorage.setItem(SCOPE_STORAGE_KEY, JSON.stringify({
        mode: scopeMode, projectId: scopeProjectId,
        owner: ownerScope, developer: developerScope, repos: Array.from(repoScope),
      } satisfies StoredScope));
    } catch { /* private mode / quota — the scope just won't persist */ }
  }, [scopeRestored, scopeMode, scopeProjectId, ownerScope, developerScope, repoScope]);

  const registered = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(token!),
    enabled: !!token,
  });
  const developers = useQuery({
    queryKey: ["repo-developers"],
    queryFn: () => api<RepoDeveloperItem[]>("/api/repos/developers", { token }),
    enabled: !!token,
    staleTime: 5 * 60_000,
    retry: false,
  });

  // ── Scope → the two fields the API actually understands (repo_slugs+owner).
  // A project is just its repo list, expanded here.
  const selectedProject: ProjectOut | undefined =
    (projects.data ?? []).find((p) => p.id === scopeProjectId);
  const projectSlugs = selectedProject?.repos.map((r) => r.repo_slug) ?? [];
  const developerRepos = Array.from(new Set(
    (developers.data ?? [])
      .filter((d) => developerScope.includes(d.identity))
      .flatMap((d) => d.repos),
  ));

  const scopeSlugs: string[] | undefined =
    scopeMode === "project"
      ? projectSlugs
      : scopeMode === "repos" && repoScope.size
        ? Array.from(repoScope)
        // A developer resolves to explicit slugs, not to a filter the backend
        // would have to reimplement: ownership lives in a snapshot the API
        // already computed, and sending the result keeps one source of truth.
        : scopeMode === "developer" && developerRepos.length
          ? developerRepos
          : undefined;
  const scopeOwner = scopeMode === "owner" ? ownerScope.trim() || undefined : undefined;
  // A narrowing scope that resolves to "nothing" would fall through to the
  // whole workspace on the backend (`if repo_slugs:` / `if owner:`), i.e. the
  // opposite of what the user picked — block the run instead.
  const scopeIncomplete =
    (scopeMode === "project" && projectSlugs.length === 0) ||
    (scopeMode === "repos" && repoScope.size === 0) ||
    (scopeMode === "owner" && !scopeOwner) ||
    (scopeMode === "developer" && developerRepos.length === 0);

  const allRepos = registered.data ?? [];
  // Owners of REGISTERED repos, not of everything the provider token can see:
  // an audit only ever covers repos registered here, so offering an owner with
  // none of them would offer a scope that selects nothing.
  const ownerOptions = (() => {
    const counts = new Map<string, number>();
    for (const r of allRepos) {
      const i = r.full_name.lastIndexOf("/");
      if (i < 0) continue;
      const owner = r.full_name.slice(0, i);
      counts.set(owner, (counts.get(owner) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([owner, n]) => ({ value: owner, label: owner, hint: String(n) }));
  })();
  const ownerMatches = (r: RepoOut) =>
    r.full_name.toLowerCase().startsWith(`${(scopeOwner ?? "").toLowerCase().replace(/\/+$/, "")}/`);
  // How many repos the run will actually touch — shown next to the picker so
  // "0" can never be a silent surprise after the audit finishes.
  const scopeCount =
    scopeMode === "all" ? allRepos.length
      : scopeMode === "project" ? projectSlugs.length
        : scopeMode === "repos" ? repoScope.size
          : scopeMode === "developer" ? developerRepos.length
            : scopeOwner ? allRepos.filter(ownerMatches).length
              : allRepos.length;
  // The count answers "how many repos"; this answers "which ones, at which
  // branch" — and a wrong branch is exactly how a fixed vulnerability keeps
  // showing up in the findings.
  const scopedRepos: RepoOut[] =
    scopeMode === "project"
      ? allRepos.filter((r) => projectSlugs.includes(r.slug))
      : scopeMode === "developer"
        ? allRepos.filter((r) => developerRepos.includes(r.slug))
        : scopeMode === "repos"
          ? allRepos.filter((r) => repoScope.has(r.slug))
          : scopeMode === "owner"
            ? (scopeOwner ? allRepos.filter(ownerMatches) : allRepos)
            : allRepos;
  const branchForRun = branchOverride.trim();

  // Branch names the scoped repos actually have. Typing a branch that exists
  // in none of them is silently a no-op — every repo falls back to its own
  // ref and the run reads something other than what the field says.
  //
  // Capped at BRANCH_PROBE_REPOS: each entry is one provider API call, and a
  // union built from the first few repos already names every branch a team
  // uses. The count on each option says how many of the probed repos have it.
  // The search runs on the server, per repo, against each repo's FULL branch
  // listing.
  const probedSlugs = scopedRepos.slice(0, BRANCH_PROBE_REPOS).map((r) => r.slug);
  const branchUnionKey = ["deps-branch-union", ...probedSlugs] as const;
  const searchBranchUnion = async (q: string): Promise<BranchSearchResult> => {
    const answers = await Promise.all(probedSlugs.map((slug) =>
      branchesApi.forRepo(token!, slug, q, 50).catch(() => null)));
    const counts = new Map<string, number>();
    let more = 0;
    let truncated = false;
    let failed = 0;
    for (const a of answers) {
      if (!a || a.error) { failed += 1; continue; }
      for (const name of a.branches) counts.set(name, (counts.get(name) ?? 0) + 1);
      more = Math.max(more, a.total - a.branches.length);
      truncated ||= a.truncated;
    }
    const n = probedSlugs.length;
    const options = [...counts.entries()]
      // Branches every probed repo shares come first: those are the ones an
      // override can be applied to without silently missing repos.
      .sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0]))
      .map(([name, c]) => ({ value: name, hint: c === n ? undefined : `${c}/${n}` }));
    return {
      options,
      total: options.length + more,
      truncated,
      error: failed === n && n > 0 ? "provider_error" : null,
    };
  };
  // Does the typed override exist in any probed repo? Asked of the server
  // with the name as the search term, so it holds for branch #3000 too.
  const overrideCheck = useQuery({
    queryKey: [...branchUnionKey, branchOverride.trim()],
    queryFn: () => searchBranchUnion(branchOverride.trim()),
    enabled: !!token && !!branchOverride.trim() && probedSlugs.length > 0,
    staleTime: 60_000,
    retry: false,
  });
  const overrideUnknown = !!overrideCheck.data && !overrideCheck.data.error
    && !overrideCheck.data.options.some((o) => o.value === branchOverride.trim());

  return {
    scopeMode, setScopeMode, scopeProjectId, setScopeProjectId,
    ownerScope, setOwnerScope, developerScope, setDeveloperScope,
    repoScope, setRepoScope, branchOverride, setBranchOverride,
    projects, developers, registered, allRepos, ownerOptions,
    projectSlugs, developerRepos, scopeSlugs, scopeOwner, scopeIncomplete,
    scopeCount, scopedRepos, branchForRun, probedSlugs, branchUnionKey,
    searchBranchUnion, overrideUnknown,
  };
}

export type AuditScopeState = ReturnType<typeof useAuditScope>;
