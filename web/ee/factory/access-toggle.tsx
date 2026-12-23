"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * One person's Software Factory access in one workspace, as a switch in a
 * members list (`PUT` / `DELETE /api/factory/access/{user_id}`).
 *
 * Drawn only where `canGrantFactory` says the viewer gives access there (the
 * workspace's owner, the superadmin anywhere), and only once the access list
 * of that workspace answered: with the factory off or unlicensed the route is
 * not there (404), and for anybody else it is 403, so nothing is drawn. The
 * server decides again on every change. A person who has access by role (the
 * owner, the superadmin) shows a switch that is on and cannot be moved. Both
 * directions ask first; each change is in the audit log.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { useConfirm } from "@/components/ui/confirm-dialog";
import { Switch } from "@/components/ui/switch";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** Who gives factory access in a workspace: its owner, and the superadmin in
 *  any workspace (src/factory/access.py `can_grant`). An admin does not. */
export function canGrantFactory(isSuperadmin: boolean, role: string | null | undefined): boolean {
  return isSuperadmin || role === "owner";
}

export const factoryAccessKey = (workspace: string) => ["factory-access", workspace] as const;

/** The workspace's factory access list, once it answered: undefined while it
 *  is loading, and for good when the route is not there (the factory off or
 *  unlicensed, 404) or not the viewer's to read (403). */
export function useFactoryPeople(workspace: string | undefined, enabled = true) {
  const token = useToken();
  return useQuery({
    queryKey: factoryAccessKey(workspace ?? ""),
    queryFn: () => factoryWriteApi.people(token!, workspace!),
    enabled: !!token && !!workspace && enabled,
    retry: false,
    staleTime: 30_000,
  });
}

export function FactoryAccessToggle({
  workspace, userId, email,
}: {
  /** The workspace's slug. */
  workspace: string;
  userId: string;
  email: string;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const people = useFactoryPeople(workspace);
  const change = useMutation({
    mutationFn: (on: boolean) => on
      ? factoryWriteApi.grantAccess(token!, workspace, userId)
      : factoryWriteApi.revokeAccess(token!, workspace, userId),
    onSuccess: (_, on) => {
      qc.invalidateQueries({ queryKey: factoryAccessKey(workspace) });
      toast.success(t(on ? "factory.access.granted" : "factory.access.revoked", { email }));
    },
    onError: (e) => toast.error(t("factory.access.failed", { message: (e as Error).message })),
  });

  const person = people.data?.people.find((p) => p.id === userId);
  if (!person) return null;
  const byRole = person.has_access && !person.granted_by;

  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-[var(--color-muted-foreground)]"
      title={byRole ? t("factory.access.byRole") : undefined}
    >
      <Switch
        checked={person.has_access}
        disabled={byRole || change.isPending}
        aria-label={t("factory.access.aria", { email })}
        onCheckedChange={async (on) => {
          const ok = await confirm({
            title: t(on ? "factory.access.grantConfirm" : "factory.access.revokeConfirm", { email }),
            description: t(on ? "factory.access.grantBody" : "factory.access.revokeBody"),
            confirmLabel: t(on ? "factory.access.grant" : "factory.access.revoke"),
            danger: !on,
          });
          if (ok) change.mutate(on);
        }}
      />
      {t("factory.title")}
      {dialog}
    </span>
  );
}
