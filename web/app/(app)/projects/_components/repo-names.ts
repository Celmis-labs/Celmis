"use client";

import { useCallback } from "react";
import { useQuery } from "@tanstack/react-query";

import { api, type RepoOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";

/**
 * `owner/name` for a repository slug.
 *
 * A slug is an internal key (`github_owner-name`) and is never shown. The
 * list is the same query `useQaRepos` runs, so it costs no extra request.
 * A slug the workspace no longer lists falls back to itself.
 */
export function useRepoNames(): (slug: string) => string {
  const token = useToken();
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token: token! }),
    enabled: !!token,
  });
  const data = repos.data;
  return useCallback(
    (slug: string) => {
      const r = data?.find((x) => x.slug === slug);
      return r?.display_name || r?.full_name || slug;
    },
    [data],
  );
}
