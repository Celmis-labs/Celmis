"use client";

/**
 * What is done in Setup, read live from the product (never from a flag
 * somebody has to remember to set). Used by the Setup page and by the
 * Overview's setup strip, which share every query key with the pages that own
 * the data, so opening one after the other costs no second request.
 */

import { useQuery } from "@tanstack/react-query";

import {
  api, claudeApi, depsApi, llmApi, qaApi, workspacesApi, isGitConnection,
  type AvailableRepo, type ConnectionStatus, type RepoOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useStoredString } from "@/lib/use-stored-string";
import { countDone, firstOpenStep } from "./setup-logic";

export const CLAUDE_SKIP_KEY = "celmis:onboarding-claude-skipped";

export function useSetupProgress() {
  const token = useToken();

  const ws = useQuery({
    queryKey: ["workspaces"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  const llm = useQuery({
    queryKey: ["llm-config"],
    queryFn: () => llmApi.getConfig(token!),
    enabled: !!token,
  });
  const conns = useQuery({
    queryKey: ["connections"],
    queryFn: () => api<ConnectionStatus[]>("/api/connections", { token }),
    enabled: !!token,
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const qaRepos = useQuery({
    queryKey: ["qa-available-repos"],
    queryFn: () => qaApi.availableRepos(token!) as Promise<AvailableRepo[]>,
    enabled: !!token,
  });
  const claude = useQuery({
    queryKey: ["claude-connection"],
    queryFn: () => claudeApi.connection(token!),
    enabled: !!token,
  });
  // Step 7 is done once an audit has actually finished and read something, not
  // once the card was looked at. The step's own component shares this key, so
  // the two are one request.
  const depsRun = useQuery({
    queryKey: ["deps-latest-onboarding"],
    queryFn: () => depsApi.latest(token!),
    enabled: !!token,
  });

  const workspaces = ws.data?.workspaces ?? [];
  const active = workspaces.find((w) => w.id === ws.data?.active_id);
  const hasOwnWorkspace = workspaces.some((w) => w.slug !== "default");
  const keySet = (llm.data?.provider_keys ?? []).some((k) => k.connected);
  const gitConnected = (conns.data ?? []).some(isGitConnection);
  const repoAdded = (repos.data ?? []).length > 0;
  const repoIndexed = (repos.data ?? []).some((r) => r.indexed);
  const vaultReady = (qaRepos.data ?? []).some((r) => r.is_ready);
  const claudeConnected = Boolean(claude.data?.personal || claude.data?.workspace);

  // Claude is optional: the step counts as done when connected OR explicitly
  // skipped. Skipping is persisted so the checklist stays complete on revisits.
  const [skipFlag, setSkipFlag] = useStoredString(CLAUDE_SKIP_KEY);
  const claudeSkipped = skipFlag === "1";
  const skipClaude = () => setSkipFlag("1");
  const claudeDone = claudeConnected || claudeSkipped;

  // "done" is not "worked". The auditor writes done even when every
  // repository failed to clone, so the tick needs a repository actually read.
  const proofScanned =
    ((depsRun.data?.summary as { repos_scanned?: number } | undefined)
      ?.repos_scanned ?? 0) > 0;
  const proofDone = depsRun.data?.status === "done" && proofScanned;

  const steps = [hasOwnWorkspace, keySet, gitConnected, repoIndexed, vaultReady,
                 claudeDone, proofDone];
  const doneCount = countDone(steps);
  const allDone = doneCount === steps.length;
  const loading = [ws, llm, conns, repos, qaRepos, claude, depsRun].some((q) => q.isPending);

  return {
    ws, llm, conns, repos, qaRepos, claude, depsRun,
    active, hasOwnWorkspace, keySet, gitConnected, repoAdded, repoIndexed, vaultReady,
    claudeConnected, claudeSkipped, claudeDone, skipClaude, proofDone,
    steps, doneCount, total: steps.length, allDone, loading,
    nextStep: firstOpenStep(steps),
  };
}
