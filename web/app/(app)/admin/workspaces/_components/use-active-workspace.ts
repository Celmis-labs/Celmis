"use client";

// Page-local: no shared hook for "the workspace the switcher shows, and what I may do in it".

import { useQuery } from "@tanstack/react-query";
import { useSession } from "next-auth/react";

import { workspacesApi, type WorkspaceSummary } from "@/lib/api";
import { grantableRoles } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { isOwnPersonalWorkspace } from "./members-model";

/**
 * The current workspace (the one in the switcher), the person's role in it and
 * what that role lets them hand out. The same rules the page always drew its
 * controls by: `grantableRoles` and `canChangeMember` in lib/roles.ts, copies
 * of `can_change` on the server. The API enforces them again.
 */
export function useActiveWorkspace() {
  const token = useToken();
  const { data: session } = useSession();
  const isSuperadmin = Boolean(session?.isSuperadmin);
  const me = useQuery({
    queryKey: ["workspaces", "me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  const list = me.data?.workspaces ?? [];
  const ws: WorkspaceSummary | undefined =
    list.find((w) => w.id === me.data?.active_id) ?? list[0];
  const grantable = grantableRoles(isSuperadmin, ws?.role);
  const myId = session?.user?.id ?? "";
  return {
    me,
    ws,
    isSuperadmin,
    myId,
    /** The person's own personal workspace: nobody else has a seat to take here. */
    personal: isOwnPersonalWorkspace(ws?.slug, myId),
    grantable,
    /** May invite, change roles and remove (an owner or admin, or the superadmin). */
    canManage: grantable.length > 0,
    canDelete: !!ws && ws.slug !== "default" && (isSuperadmin || ws.role === "owner"),
    loading: me.isLoading,
  };
}
