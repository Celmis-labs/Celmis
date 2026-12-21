"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { api, type RepoOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";

/**
 * The repository list and the "which of these is indexing right now" state
 * that both the list and a repository's own page need.
 *
 * Indexing is synchronous on the API but can run for minutes. While a slug is
 * marked here the list polls every 5 seconds, so the Index pill still flips
 * when the POST itself dies on a proxy timeout. The wait has a 15-minute
 * ceiling, and a slug the list reports as indexed (or no longer carries) is
 * dropped, so a lost mutation callback cannot leave a poll running forever.
 */
export function useRepoList() {
  const token = useToken();
  const qc = useQueryClient();
  const [indexing, setIndexing] = useState<string[]>([]);

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
    refetchInterval: indexing.length > 0 ? 5_000 : false,
  });

  // Hands back the invalidation's promise on purpose. A repository that was
  // just registered may only be marked "indexing" once the list it is
  // reconciled against has refetched — the effect below drops any slug the
  // list does not carry, so marking it first would silently un-mark it.
  const refresh = useCallback(
    () => qc.invalidateQueries({ queryKey: ["repos"] }),
    [qc],
  );
  const startIndexing = useCallback(
    (slug: string) => setIndexing((prev) => (prev.includes(slug) ? prev : [...prev, slug])),
    [],
  );
  const stopIndexing = useCallback(
    (slug: string) => setIndexing((prev) => prev.filter((s) => s !== slug)),
    [],
  );

  useEffect(() => {
    if (indexing.length === 0) return;
    const id = setTimeout(() => setIndexing([]), 15 * 60_000);
    return () => clearTimeout(id);
  }, [indexing.length]);

  // Adjusted while rendering rather than in an effect: a slug the list reports
  // as indexed (or no longer carries) stops counting as "indexing" in the same
  // pass, with no extra render after the paint.
  const rows = repos.data;
  if (rows && indexing.length > 0) {
    const pending = new Set(rows.filter((r) => !r.indexed).map((r) => r.slug));
    const next = indexing.filter((s) => pending.has(s));
    if (next.length !== indexing.length) setIndexing(next);
  }

  return { repos, indexing, refresh, startIndexing, stopIndexing };
}

export type RepoListState = ReturnType<typeof useRepoList>;
