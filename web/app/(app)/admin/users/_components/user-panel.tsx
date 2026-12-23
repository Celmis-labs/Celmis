"use client";

// Page-local: no shared component for this yet (the body of the Users side panel:
// one person's account state and their workspace roles).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PlusIcon, Trash2Icon } from "lucide-react";

import { adminUsersApi, type AdminUser } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { roleOptions } from "@/lib/roles";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { KeyValueList } from "@/components/ui/key-value";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { FactoryAccessToggle } from "@/ee/factory/access-toggle";
import { formatDay } from "../../_instance/format";

export function methodLabel(t: (k: string) => string, m: string): string {
  return ["password", "google", "oidc"].includes(m) ? t(`admin.accessRequests.method.${m}`) : m;
}

export function UserPanelBody({
  user, onToggleActive, toggling,
}: {
  user: AdminUser;
  /** Deactivate or reactivate (the page asks first). */
  onToggleActive: () => void;
  toggling: boolean;
}) {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [addWs, setAddWs] = useState("");
  const [addRole, setAddRole] = useState("member");

  const memberships = useQuery({
    queryKey: ["admin-users", user.id, "memberships"],
    queryFn: () => adminUsersApi.memberships(token!, user.id),
    enabled: !!token,
  });
  const workspaces = useQuery({
    queryKey: ["admin-workspaces"],
    queryFn: () => adminUsersApi.workspaces(token!),
    enabled: !!token,
  });

  const refresh = (rows: unknown) => {
    qc.setQueryData(["admin-users", user.id, "memberships"], rows);
    qc.invalidateQueries({ queryKey: ["admin-users"], exact: false });
  };
  const onError = (e: unknown) =>
    toast.error(t("admin.users.error", { message: (e as Error).message }));

  const setRole = useMutation({
    mutationFn: ({ wsId, role }: { wsId: string; role: string }) =>
      adminUsersApi.setRole(token!, user.id, wsId, role),
    onSuccess: (rows) => { refresh(rows); toast.success(t("admin.users.saved")); },
    onError,
  });
  const remove = useMutation({
    mutationFn: (wsId: string) => adminUsersApi.remove(token!, user.id, wsId),
    onSuccess: (rows) => { refresh(rows); toast.success(t("admin.users.removed")); },
    onError,
  });

  const mine = new Set((memberships.data ?? []).map((m) => m.workspace_id));
  const addable = (workspaces.data ?? []).filter((w) => !mine.has(w.id));
  const options = roleOptions(t);

  const facts = [
    { key: t("admin.users.colEmail"), value: user.email, mono: true, copy: true as const },
    ...(user.sign_in_methods?.length
      ? [{ key: t("admin.users.colSignIn"), value: user.sign_in_methods.map((m) => methodLabel(t, m)).join(", ") }]
      : []),
    ...(user.created_at ? [{ key: t("admin.users.colJoined"), value: formatDay(user.created_at, locale) }] : []),
  ];

  return (
    <div className="space-y-6">
      <KeyValueList items={facts} />

      <section className="space-y-2 rounded-lg border border-[var(--color-border)] p-3">
        <p className="text-sm text-[var(--color-muted-foreground)]">
          {user.is_active ? t("admin.users.activeHint") : t("admin.users.inactiveHint")}
        </p>
        <Button variant="outline" disabled={toggling} onClick={onToggleActive}>
          {user.is_active ? t("admin.users.deactivate") : t("admin.users.reactivate")}
        </Button>
      </section>

      <section className="space-y-3" aria-labelledby={`memberships-${user.id}`}>
        <div>
          <h3 id={`memberships-${user.id}`} className="text-sm font-semibold">{t("admin.users.workspacesHeading")}</h3>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.users.membershipsHint")}</p>
        </div>
        {memberships.isLoading && <Skeleton className="h-10 w-full rounded-lg" />}
        <ul className="space-y-2">
          {(memberships.data ?? []).map((m) => (
            <li key={m.workspace_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="min-w-0">
                <span className="block truncate font-medium">{m.workspace_name}</span>
                <span className="block truncate font-mono text-xs text-[var(--color-muted-foreground)]">{m.workspace_slug}</span>
              </span>
              <span className="flex items-center gap-1">
                {/* This page is the superadmin's, who gives factory access in any workspace. */}
                <FactoryAccessToggle workspace={m.workspace_slug} userId={user.id} email={user.email} />
                <Select
                  className="w-auto"
                  value={m.role}
                  disabled={setRole.isPending}
                  onChange={(v) => { if (v !== m.role) setRole.mutate({ wsId: m.workspace_id, role: v }); }}
                  options={options}
                />
                <Button
                  variant="ghost" size="icon"
                  aria-label={t("admin.users.removeAria", { ws: m.workspace_name })}
                  disabled={remove.isPending}
                  onClick={async () => {
                    const ok = await confirm({
                      title: t("admin.users.removeConfirm", { email: user.email, ws: m.workspace_name }),
                      confirmLabel: t("common.remove"),
                      danger: true,
                    });
                    if (ok) remove.mutate(m.workspace_id);
                  }}
                >
                  <Trash2Icon aria-hidden />
                </Button>
              </span>
            </li>
          ))}
        </ul>
        {memberships.data?.length === 0 && (
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.users.noMemberships")}</p>
        )}

        <div className="space-y-2 border-t border-[var(--color-border)] pt-3">
          <Select
            className="w-full"
            value={addWs} onChange={(v) => setAddWs(v)}
            options={addable.map((w) => ({ value: w.id, label: `${w.name} (${w.slug})` }))}
            placeholder={t("admin.users.pickWorkspace")}
          />
          <div className="flex gap-2">
            <Select className="flex-1" value={addRole} onChange={(v) => setAddRole(v)} options={options} />
            <Button
              disabled={!addWs || setRole.isPending || !user.is_active}
              onClick={() => setRole.mutate(
                { wsId: addWs, role: addRole },
                { onSuccess: () => setAddWs("") },
              )}
            >
              <PlusIcon aria-hidden /> {t("admin.users.addMembership")}
            </Button>
          </div>
        </div>
      </section>
      {dialog}
    </div>
  );
}
