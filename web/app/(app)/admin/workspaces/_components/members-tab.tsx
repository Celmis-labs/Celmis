"use client";

// Page-local: the Members tab of "Members and teams" (a DataTable of one workspace's people).

import { useMemo, useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRoundIcon, UserMinusIcon } from "lucide-react";
import { toast } from "sonner";

import {
  authApi, teamsApi, usersApi, workspacesApi, type Team, type WorkspaceMember,
} from "@/lib/api";
import { copyText } from "@/lib/copy";
import { useT } from "@/lib/i18n";
import { canChangeMember, roleLabel, roleOptions, WS_ROLES } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { Select } from "@/components/ui/select";
import { FactoryAccessToggle, canGrantFactory, useFactoryPeople } from "@/ee/factory/access-toggle";
import { filterMembers, memberTitle } from "./members-model";
import { useActiveWorkspace } from "./use-active-workspace";

type Active = ReturnType<typeof useActiveWorkspace>;

/** Which teams each person is in: one request per team, the same ones the Teams
 *  tab makes, so the answers are shared. A request that fails leaves its team
 *  out; the column then says less, never something wrong. */
function useTeamsOfMembers(teams: Team[] | undefined) {
  const token = useToken();
  const results = useQueries({
    queries: (teams ?? []).map((team) => ({
      queryKey: ["teams", team.id, "members"],
      queryFn: () => teamsApi.members(token!, team.id),
      enabled: !!token,
      retry: false,
    })),
  });
  return useMemo(() => {
    const by = new Map<string, Team[]>();
    (teams ?? []).forEach((team, i) => {
      for (const m of results[i]?.data ?? []) {
        by.set(m.user_id, [...(by.get(m.user_id) ?? []), team]);
      }
    });
    return by;
  }, [teams, results]);
}

export function MembersTab({ active }: { active: Active }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const { ws, isSuperadmin, myId, grantable, canManage } = active;
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [teamId, setTeamId] = useState("");

  const members = useQuery({
    queryKey: ["workspaces", ws?.id, "members"],
    queryFn: () => workspacesApi.members(token!, ws!.id),
    enabled: !!token && !!ws,
  });
  const teams = useQuery({
    queryKey: ["teams"],
    queryFn: () => teamsApi.list(token!),
    enabled: !!token,
  });
  const teamsOf = useTeamsOfMembers(teams.data);
  // The directory fills in an address the member row did not carry.
  const directory = useQuery({
    queryKey: ["users", "directory"],
    queryFn: () => usersApi.directory(token!),
    enabled: !!token && canManage,
  });
  const emailById = (id: string) => (directory.data ?? []).find((u) => u.id === id)?.email ?? id;

  const changeRole = useMutation({
    mutationFn: ({ uid, role: next }: { uid: string; role: string }) =>
      workspacesApi.upsertMember(token!, ws!.id, uid, next),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["workspaces", ws?.id, "members"] });
      toast.success(t("admin.workspaces.roleChanged"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  const removeMember = useMutation({
    mutationFn: (uid: string) => workspacesApi.removeMember(token!, ws!.id, uid),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspaces", ws?.id, "members"] }),
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  // There is no mail server in a local-first install, so an administrator is
  // the delivery channel: the link is copied and passed on.
  const resetLink = useMutation({
    mutationFn: ({ uid }: { uid: string; email: string }) =>
      authApi.createWsResetLink(token!, ws!.id, uid),
    onSuccess: async (r, { email }) => {
      const url = `${window.location.origin}${r.url}`;
      if (await copyText(url)) toast.success(t("admin.workspaces.resetLinkCopied", { email }));
      else toast.error(t("common.copyFailed"));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const rows = filterMembers(
    members.data ?? [],
    { q, role, teamId },
    (uid) => (teamsOf.get(uid) ?? []).map((x) => x.id),
  );
  const filtered = q.trim() !== "" || role !== "" || teamId !== "";
  const clear = () => { setQ(""); setRole(""); setTeamId(""); };
  const emailOf = (m: WorkspaceMember) => m.email || emailById(m.user_id);

  const filters: FilterDef[] = [
    {
      id: "role", label: t("admin.workspaces.colRole"), value: role, onChange: setRole,
      options: WS_ROLES.map((r) => ({ value: r, label: roleLabel(t, r) })),
      allLabel: t("admin.workspaces.allRoles"),
    },
    ...((teams.data ?? []).length > 0 ? [{
      id: "team", label: t("admin.workspaces.colTeams"), value: teamId, onChange: setTeamId,
      options: (teams.data ?? []).map((x) => ({ value: x.id, label: x.name })),
      allLabel: t("admin.workspaces.allTeams"),
    }] : []),
  ];

  // The factory column only where the factory answers for this workspace and
  // the viewer gives its access (nothing at all on a community build).
  const grantsFactory = !!ws && canGrantFactory(isSuperadmin, ws.role);
  const factoryPeople = useFactoryPeople(ws?.slug, grantsFactory);

  const columns: DataTableColumn<WorkspaceMember>[] = [
    {
      id: "person", header: t("admin.workspaces.colPerson"), priority: 1,
      cell: (m) => (
        <div className="min-w-0">
          <div className="truncate font-medium text-[var(--color-foreground)]">
            {m.name || emailOf(m)}
            {m.user_id === myId && (
              <span className="ml-1.5 text-xs font-normal text-[var(--color-muted-foreground)]">
                {t("admin.workspaces.you")}
              </span>
            )}
          </div>
          {m.name && (
            <div className="truncate text-xs text-[var(--color-muted-foreground)]">{emailOf(m)}</div>
          )}
        </div>
      ),
    },
    {
      id: "role", header: t("admin.workspaces.colRole"), priority: 2, className: "w-44",
      cell: (m) =>
        canChangeMember(isSuperadmin, ws?.role, m.role, m.role) && m.user_id !== myId ? (
          <Select
            className="w-36"
            value={m.role}
            disabled={changeRole.isPending}
            onChange={(v) => { if (v !== m.role) changeRole.mutate({ uid: m.user_id, role: v }); }}
            options={roleOptions(t, grantable)}
          />
        ) : (
          <span>{roleLabel(t, m.role)}</span>
        ),
    },
    {
      id: "teams", header: t("admin.workspaces.colTeams"), priority: 3,
      cell: (m) => {
        const names = (teamsOf.get(m.user_id) ?? []).map((x) => x.name);
        return names.length > 0
          ? <span>{names.join(", ")}</span>
          : <span className="text-[var(--color-subtle-foreground)]">—</span>;
      },
    },
    // The Software Factory grant: the owner here, the superadmin anywhere (never
    // an admin); the switch draws itself only once the factory answers for this
    // workspace.
    ...(ws && grantsFactory && factoryPeople.data ? [{
      id: "factory", header: t("factory.title"), priority: 4, className: "w-40",
      cell: (m: WorkspaceMember) => (
        <FactoryAccessToggle workspace={ws.slug} userId={m.user_id} email={emailOf(m)} />
      ),
    }] : []),
  ];

  const menu = (m: WorkspaceMember): RowMenuItem[] => {
    if (!canChangeMember(isSuperadmin, ws?.role, m.role, null)) return [];
    return [
      {
        id: "reset",
        label: t("admin.workspaces.resetLinkMenu"),
        icon: <KeyRoundIcon aria-hidden />,
        disabled: resetLink.isPending,
        onSelect: () => resetLink.mutate({ uid: m.user_id, email: emailOf(m) }),
      },
      {
        id: "remove",
        label: t("admin.workspaces.removeMember"),
        icon: <UserMinusIcon aria-hidden />,
        destructive: true,
        separatorBefore: true,
        onSelect: async () => {
          const ok = await confirm({
            title: t("admin.workspaces.removeMemberConfirm", { email: emailOf(m) }),
            confirmLabel: t("common.remove"),
            danger: true,
          });
          if (ok) removeMember.mutate(m.user_id);
        },
      },
    ];
  };

  const alone = members.isSuccess && (members.data?.length ?? 0) === 1 && canManage;

  return (
    <div className="space-y-4">
      {!active.loading && !canManage && (
        <Callout tone="info" variant="soft">{t("admin.workspaces.adminsCanChange")}</Callout>
      )}
      <DataTable
        label={t("admin.workspaces.membersTableLabel")}
        columns={columns}
        rows={rows}
        rowId={(m) => m.user_id}
        rowLabel={(m) => memberTitle({ ...m, email: emailOf(m) })}
        rowMenu={canManage ? menu : undefined}
        loading={members.isLoading || active.loading}
        filtered={filtered}
        error={members.isError ? <ErrorState error={members.error} onRetry={() => members.refetch()} /> : undefined}
        empty={<EmptyState variant="compact" title={t("admin.workspaces.noMembers")} />}
        filteredEmpty={<EmptyState variant="compact" title={t("admin.workspaces.noMatches")} onClearFilters={clear} />}
        toolbar={(
          <FilterBar
            className="w-full"
            search={{
              value: q, onChange: setQ, label: t("admin.workspaces.searchLabel"),
              placeholder: t("admin.workspaces.searchPlaceholder"),
            }}
            filters={filters}
            onClearAll={clear}
          />
        )}
      />
      {alone && (
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.workspaces.inviteYourTeam")}</p>
      )}
      {dialog}
    </div>
  );
}
