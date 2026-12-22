"use client";

import { useQuery } from "@tanstack/react-query";
import { useSession } from "next-auth/react";

import { workspacesApi, type MyWorkspaces } from "@/lib/api";
import { useToken } from "@/lib/use-token";

/**
 * May the signed-in person change this workspace's settings?
 *
 * Owner or admin OF THE ACTIVE WORKSPACE — or a global admin, who can reach
 * every workspace by construction. Everyone owns their personal workspace, so
 * in the common case this is true for the person's own things and false for
 * somebody else's.
 *
 * It exists because the same three lines had been written inline on the LLM
 * settings page and NOT on the pages beside it, which is how the budget cap
 * and the reindex button ended up gated on global admin: a workspace owner
 * could choose the models but not cap what they cost.
 *
 * `undefined` while the membership is still loading, so a caller can avoid
 * flashing a refusal at somebody who turns out to be allowed. The API
 * enforces the real rule either way; this only decides what to draw.
 */
export function useCanManageWorkspace(): boolean | undefined {
  return useWorkspaceManageState().canManage;
}

/**
 * `useCanManageWorkspace`, plus what a page needs when the membership cannot
 * be read: `failed` is true when GET /api/workspaces/me answered with an
 * error (`canManage` stays `undefined` then, which is not "still loading"),
 * `retry` asks again and `retrying` is true while it does. A page that gates on the role draws an error with a
 * retry for `failed` instead of a skeleton that never ends.
 */
export function useWorkspaceManageState(): {
  canManage: boolean | undefined;
  failed: boolean;
  error: unknown;
  retry: () => void;
  retrying: boolean;
} {
  const { data: session } = useSession();
  const token = useToken();
  const me = useQuery({
    queryKey: ["workspaces-me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  return {
    ...manageStateOf(Boolean(session?.isAdmin), me),
    retry: () => void me.refetch(),
    retrying: me.isFetching,
  };
}

/** The rule of `useWorkspaceManageState`, without React: what the person may
 *  do, given whether they are a global admin and the GET /api/workspaces/me
 *  query as it stands. */
export function manageStateOf(
  isAdmin: boolean,
  me: { data?: MyWorkspaces; isError: boolean; error: unknown },
): { canManage: boolean | undefined; failed: boolean; error: unknown } {
  if (isAdmin) return { canManage: true, failed: false, error: null };
  if (!me.data) return { canManage: undefined, failed: me.isError, error: me.isError ? me.error : null };
  const role = me.data.workspaces.find((w) => w.id === me.data?.active_id)?.role;
  return { canManage: role === "owner" || role === "admin", failed: false, error: null };
}
