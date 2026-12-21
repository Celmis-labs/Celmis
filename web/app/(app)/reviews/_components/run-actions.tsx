"use client";

/**
 * The actions of a run, shared by a list row and the run's own header: who
 * may re-run it, the re-run itself, and the menu that carries Open on host,
 * Copy link and (on the run page) the rest.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import {
  CopyIcon, ExternalLinkIcon, MoreHorizontalIcon, RefreshCwIcon,
} from "lucide-react";

import { api, safeHttpUrl, workspacesApi, type ReviewRunOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ACTIVE_STATES, runHref, runState } from "./run-helpers";

/** Same gate as Settings → LLM (owner/admin of the active workspace, or a
 *  global admin) and the same cache key, so the two pages share one fetch.
 *  Gated because a re-run spends the workspace's LLM budget: the action is
 *  offered only to the people who can see and change that budget. */
export function useIsAdmin(): boolean {
  const token = useToken();
  const { data: session } = useSession();
  const wsMe = useQuery({
    queryKey: ["workspaces-me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  const activeRole =
    wsMe.data?.workspaces.find((w) => w.id === wsMe.data?.active_id)?.role;
  return Boolean(session?.isAdmin) || activeRole === "owner" || activeRole === "admin";
}

/** Whole-review re-run, same call the manual trigger makes. post_comments
 *  stays false: a re-run from history is an inspection, and posting is a
 *  decision the Run review dialog exists to make explicitly. */
export function useRerun(run: Pick<ReviewRunOut, "pr_ref">) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api<ReviewRunOut>("/api/reviews/trigger", {
        method: "POST", token,
        json: { pr_ref: run.pr_ref, post_comments: false },
      }),
    onSuccess: (r) => {
      toast.success(t("reviews.rerunQueued", { id: r.id.slice(0, 8) }));
      // The queued row must appear now, not on the next 10s poll.
      qc.invalidateQueries({ queryKey: ["history"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
}

/** A run in flight is already the re-run: queueing a second copy from its own
 *  row only doubles the bill. */
export function canRerun(run: Pick<ReviewRunOut, "pr_ref" | "status" | "verdict">, isAdmin: boolean) {
  return isAdmin && Boolean(run.pr_ref);
}

export function isRerunBlocked(run: Pick<ReviewRunOut, "status" | "verdict">, pending: boolean) {
  return pending || ACTIVE_STATES.has(runState(run));
}

export async function copyRunLink(id: string, t: (k: string) => string) {
  try {
    await navigator.clipboard.writeText(`${window.location.origin}${runHref(id)}`);
    toast.success(t("reviews.runs.linkCopied"));
  } catch {
    toast.error(t("common.copyFailed"));
  }
}

export function RunMenu({
  run, isAdmin, hostUrl, label, children, align = "end",
}: {
  run: ReviewRunOut;
  isAdmin: boolean;
  hostUrl: string | null;
  /** Names the button for assistive technology ("Actions for sandbox#6"). */
  label: string;
  /** Items after the shared ones, e.g. the run page's own. */
  children?: React.ReactNode;
  align?: "start" | "end";
}) {
  const t = useT();
  const rerun = useRerun(run);
  const host = safeHttpUrl(hostUrl);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="icon-sm" aria-label={label}
          onClick={(e) => e.stopPropagation()}>
          <MoreHorizontalIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align={align} className="min-w-48" onClick={(e) => e.stopPropagation()}>
        {canRerun(run, isAdmin) && (
          <DropdownMenuItem
            disabled={isRerunBlocked(run, rerun.isPending)}
            onSelect={() => rerun.mutate()}
            className="gap-2"
          >
            <RefreshCwIcon aria-hidden className="size-4" />
            {rerun.isPending ? t("reviews.queueing") : t("reviews.rerunReview")}
          </DropdownMenuItem>
        )}
        {host && (
          <DropdownMenuItem asChild className="gap-2">
            <a href={host} target="_blank" rel="noreferrer">
              <ExternalLinkIcon aria-hidden className="size-4" />
              {t("reviews.runs.openOnHost")}
            </a>
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => copyRunLink(run.id, t)} className="gap-2">
          <CopyIcon aria-hidden className="size-4" />
          {t("reviews.runs.copyLink")}
        </DropdownMenuItem>
        {children && <DropdownMenuSeparator />}
        {children}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
