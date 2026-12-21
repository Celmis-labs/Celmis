"use client";

/**
 * /admin/teams — the Teams tab of Members and teams (RBAC management).
 *
 * A team groups users. Repos are granted to teams with a permission level
 * (read | review | admin). A user's effective permission on a repo is the
 * highest across every team they're in. A workspace owner or admin always
 * sees every repository (see /api/teams/me). Everybody may look; creating,
 * deleting and changing a team is for workspace administrators.
 */

import { useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PlusIcon, Trash2Icon, UsersIcon } from "lucide-react";

import {
  api, sharingApi, teamsApi, type ReceivedShare, type RepoOut, type Team, type TeamCandidate,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { roleLabel, TEAM_ROLES } from "@/lib/roles";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { CheckList } from "@/components/check-list";
import { Tag } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar } from "@/components/ui/filter-bar";
import { Select } from "@/components/ui/select";
import { SidePanel } from "@/components/ui/side-panel";
import { Skeleton } from "@/components/ui/skeleton";
import { MembersFrame } from "../workspaces/_components/members-frame";
import { UnruledNotice, useUnruled } from "../access/_components/unruled-notice";
import { MemberPicker } from "./_components/member-picker";
import { NewTeamDialog } from "./_components/new-team-dialog";
import { forgetDeletedTeam } from "./_components/teams-cache";

// One list for the API and the UI: TEAM_ROLES in src/users/roles.py.
const MEMBER_ROLE_OPTIONS = TEAM_ROLES.map((r) => ({ value: r, label: r }));
const REPO_PERM_OPTIONS = ["admin", "review", "read"].map((r) => ({ value: r, label: r }));

export default function TeamsPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const manage = useCanManageWorkspace();
  const canManage = manage === true;
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["teams"],
    queryFn: () => teamsApi.list(token!),
    enabled: !!token,
  });
  const teams = list.data ?? [];
  // How many repositories each team holds: the same request the panel makes.
  const grants = useQueries({
    queries: teams.map((team) => ({
      queryKey: ["teams", team.id, "repos"],
      queryFn: () => teamsApi.repos(token!, team.id),
      enabled: !!token,
      retry: false,
    })),
  });
  const grantCount = (id: string): number | undefined => {
    const i = teams.findIndex((x) => x.id === id);
    return grants[i]?.data?.length;
  };
  const unruled = useUnruled();

  const remove = useMutation({
    mutationFn: (id: string) => teamsApi.remove(token!, id),
    onSuccess: (_r, id) => {
      if (openId === id) setOpenId(null);
      forgetDeletedTeam(qc, id);
      toast.success(t("admin.teams.teamRemoved"));
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const askRemove = async (team: Team) => {
    const ok = await confirm({
      title: t("admin.teams.deleteConfirm", { name: team.name }),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) remove.mutate(team.id);
  };

  const needle = q.trim().toLowerCase();
  const rows = needle
    ? teams.filter((x) => `${x.name} ${x.description}`.toLowerCase().includes(needle))
    : teams;
  const open = teams.find((x) => x.id === openId) ?? null;

  const columns: DataTableColumn<Team>[] = [
    {
      id: "team", header: t("admin.teams.colTeam"), priority: 1,
      cell: (x) => (
        <div className="min-w-0">
          <div className="truncate font-medium text-[var(--color-foreground)]">{x.name}</div>
          {x.description && (
            <div className="truncate text-xs text-[var(--color-muted-foreground)]">{x.description}</div>
          )}
        </div>
      ),
    },
    {
      id: "members", header: t("admin.teams.colMembers"), priority: 2, numeric: true,
      cell: (x) => t("admin.teams.membersCount", { count: x.member_count }),
    },
    {
      id: "repos", header: t("admin.teams.colRepos"), priority: 3, numeric: true,
      cell: (x) => {
        const n = grantCount(x.id);
        return n === undefined
          ? <span className="text-[var(--color-subtle-foreground)]">—</span>
          : t("admin.teams.reposCount", { count: n });
      },
    },
  ];
  const menu = (x: Team): RowMenuItem[] => [
    { id: "open", label: t("admin.teams.openTeam"), icon: <UsersIcon aria-hidden />, onSelect: () => setOpenId(x.id) },
    ...(canManage
      ? [{
          id: "delete", label: t("admin.teams.deleteTeam"), icon: <Trash2Icon aria-hidden />,
          destructive: true, separatorBefore: true, onSelect: () => void askRemove(x),
        }]
      : []),
  ];

  const newTeamButton = (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon aria-hidden />{t("admin.teams.newTeam")}
    </Button>
  );

  return (
    <MembersFrame active="teams">
      {manage === false && (
        <Callout tone="info" variant="soft">{t("admin.workspaces.adminsCanChange")}</Callout>
      )}
      {canManage && unruled.data && (
        <UnruledNotice count={unruled.data.count} />
      )}
      <DataTable
        label={t("admin.teams.tableLabel")}
        columns={columns}
        rows={rows}
        rowId={(x) => x.id}
        rowLabel={(x) => x.name}
        onOpen={(x) => setOpenId(x.id)}
        openId={openId}
        rowMenu={menu}
        loading={list.isLoading}
        filtered={needle !== ""}
        error={list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : undefined}
        empty={(
          <EmptyState
            variant="first-use"
            title={t("admin.teams.emptyTitle")}
            description={t("admin.teams.emptyDescription")}
            action={canManage ? newTeamButton : undefined}
          />
        )}
        filteredEmpty={<EmptyState variant="compact" title={t("admin.teams.noMatches")} onClearFilters={() => setQ("")} />}
        toolbar={teams.length > 0 || list.isLoading ? (
          <FilterBar
            className="w-full"
            search={{
              value: q, onChange: setQ, label: t("admin.teams.searchLabel"),
              placeholder: t("admin.teams.searchPlaceholder"),
            }}
            onClearAll={() => setQ("")}
            actions={canManage && teams.length > 0 ? newTeamButton : undefined}
          />
        ) : undefined}
      />
      {open && (
        <TeamPanel
          key={open.id}
          team={open}
          canManage={canManage}
          onClose={() => setOpenId(null)}
          onDelete={() => void askRemove(open)}
        />
      )}
      {canManage && (
        <NewTeamDialog open={creating} onOpenChange={setCreating} onCreated={setOpenId} />
      )}
      {dialog}
    </MembersFrame>
  );
}


/** A row of the repository picker: one of the workspace's own repositories, or
 *  one that another workspace shares (shown, never granted: see `shared`). */
type RepoRow = { value: string; label: string; shared?: ReceivedShare };

function TeamPanel({
  team, canManage, onClose, onDelete,
}: { team: Team; canManage: boolean; onClose: () => void; onDelete: () => void }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [pickedPeople, setPickedPeople] = useState<TeamCandidate[]>([]);
  const [newUserRole, setNewUserRole] = useState("reviewer");
  const [pickedRepos, setPickedRepos] = useState<string[]>([]);
  const [newRepoPerm, setNewRepoPerm] = useState("review");

  const members = useQuery({
    queryKey: ["teams", team.id, "members"],
    queryFn: () => teamsApi.members(token!, team.id),
    enabled: !!token,
  });
  const repos = useQuery({
    queryKey: ["teams", team.id, "repos"],
    queryFn: () => teamsApi.repos(token!, team.id),
    enabled: !!token,
  });
  // A GRANT IS ADDRESSED, NOT DESCRIBED. This was a free-text box whose
  // placeholder read "owner/repo", while the sibling Access page next door
  // binds the same kind of grant to r.slug — the indexed slug that every
  // {repo_slug} route, the filesystem and five tables are keyed on. So which
  // enforcement saw a grant depended on which admin page it was typed into.
  // The list is the same one the Access page uses.
  const workspaceRepos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token && canManage,
  });
  // What other workspaces share with this one. Shown in the picker so the admin
  // sees the whole list, but never granted: membership already opens a share to
  // every member, and the server refuses a grant on a repository it does not own.
  const received = useQuery({
    queryKey: ["sharing", "received"],
    queryFn: () => sharingApi.received(token!),
    enabled: !!token && canManage,
    retry: false,
  });

  const addMembers = useMutation({
    mutationFn: () => teamsApi.addMembers(
      token!, team.id, pickedPeople.map((c) => c.user_id), newUserRole),
    onSuccess: (rows) => {
      setPickedPeople([]);
      qc.invalidateQueries({ queryKey: ["teams", team.id, "members"] });
      qc.invalidateQueries({ queryKey: ["teams", team.id, "candidates"] });
      qc.invalidateQueries({ queryKey: ["teams"] });
      toast.success(t("admin.teams.membersAdded", { count: String(rows.length) }));
    },
    onError: (e) => toast.error(t("admin.teams.addFailed", { message: (e as Error).message })),
  });

  const removeMember = useMutation({
    mutationFn: (uid: string) => teamsApi.removeMember(token!, team.id, uid),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["teams", team.id, "members"] });
      qc.invalidateQueries({ queryKey: ["teams", team.id, "candidates"] });
      qc.invalidateQueries({ queryKey: ["teams"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const granted = new Set((repos.data ?? []).map((g) => g.repo_slug));
  const ownRows: RepoRow[] = (workspaceRepos.data ?? [])
    .filter((r) => !granted.has(r.slug) && !(r.full_name && granted.has(r.full_name)))
    .map((r) => ({ value: r.slug, label: r.full_name || r.slug }));
  const ownIds = new Set(ownRows.map((r) => r.value));
  const sharedRows: RepoRow[] = (received.data ?? []).map((s) => ({
    value: `share:${s.share_id}`, label: s.full_name || s.slug, shared: s,
  }));
  const repoRows = [...ownRows, ...sharedRows];
  const toGrant = pickedRepos.filter((id) => ownIds.has(id));

  const grantRepos = useMutation({
    mutationFn: () => teamsApi.grantRepos(token!, team.id, toGrant, newRepoPerm),
    onSuccess: (rows) => {
      setPickedRepos([]);
      qc.invalidateQueries({ queryKey: ["teams", team.id, "repos"] });
      toast.success(t("admin.teams.reposGranted", { count: String(rows.length) }));
    },
    onError: (e) => toast.error(t("admin.teams.grantFailed", { message: (e as Error).message })),
  });

  const renderRepoRow = (o: RepoRow) => (o.shared ? (
    <div className="flex items-start gap-2 text-sm">
      <Checkbox className="mt-0.5" checked disabled aria-label={t("admin.teams.sharedOpen")} />
      <span className="min-w-0 flex flex-wrap items-center gap-x-2 gap-y-1">
        <code className="text-xs">{o.label}</code>
        <span className="text-xs text-[var(--color-muted-foreground)]">
          {t("repositories.sharedWithUs.from", { name: o.shared.owner_name })}
        </span>
        <Tag>{t("admin.teams.sharedOpen")}</Tag>
      </span>
    </div>
  ) : (
    <label className="flex cursor-pointer items-center gap-2 py-1 text-sm">
      <Checkbox
        checked={pickedRepos.includes(o.value)}
        onChange={() => setPickedRepos((cur) =>
          cur.includes(o.value) ? cur.filter((x) => x !== o.value) : [...cur, o.value])}
      />
      <code className="text-xs">{o.label}</code>
    </label>
  ));

  const revokeRepo = useMutation({
    mutationFn: (slug: string) => teamsApi.revokeRepo(token!, team.id, slug),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["teams", team.id, "repos"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const heading = "text-sm font-semibold";
  const rowLine = "flex items-center justify-between gap-2 border-b border-[var(--color-border)] py-2 text-sm last:border-0";

  return (
    <SidePanel
      open
      onClose={onClose}
      title={team.name}
      footer={canManage ? (
        <Button variant="outline" onClick={onDelete}>
          <Trash2Icon aria-hidden />{t("admin.teams.deleteTeam")}
        </Button>
      ) : undefined}
    >
      <div className="space-y-8">
        {team.description && (
          <p className="text-sm text-[var(--color-muted-foreground)]">{team.description}</p>
        )}

        {/* Members */}
        <section className="space-y-3" aria-labelledby={`team-${team.id}-members`}>
          <h3 id={`team-${team.id}-members`} className={heading}>{t("admin.teams.membersHeading")}</h3>
          {members.isLoading && <Skeleton className="h-16 w-full" />}
          {members.isError && <ErrorState error={members.error} onRetry={() => members.refetch()} />}
          <ul>
            {(members.data ?? []).map((m) => (
              <li key={m.user_id} className={rowLine}>
                <span className="min-w-0 truncate" title={m.user_id}>
                  {m.name || m.email || <code>{m.user_id}</code>}
                  {m.name && m.email && (
                    <span className="ml-1.5 text-xs text-[var(--color-muted-foreground)]">{m.email}</span>
                  )}
                </span>
                <span className="flex shrink-0 items-center gap-1">
                  <Tag>{roleLabel(t, m.role)}</Tag>
                  {canManage && (
                    <Button
                      variant="ghost" size="icon-sm"
                      aria-label={t("admin.teams.removeMemberAria", { name: m.name || m.email || m.user_id })}
                      onClick={async () => {
                        const ok = await confirm({
                          title: t("admin.teams.removeMemberConfirm"),
                          description: m.name || m.email || m.user_id,
                          confirmLabel: t("common.remove"),
                          danger: true,
                        });
                        if (ok) removeMember.mutate(m.user_id);
                      }}
                    >
                      <Trash2Icon aria-hidden />
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {members.data?.length === 0 && (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.teams.noMembers")}</p>
          )}
          {canManage && (
            <div className="space-y-2 rounded-lg border border-[var(--color-border)] p-3">
              <MemberPicker teamId={team.id} picked={pickedPeople} onChange={setPickedPeople} />
              <div className="flex flex-wrap items-center justify-end gap-2">
                <Select
                  className="w-40"
                  value={newUserRole} onChange={(v) => setNewUserRole(v)}
                  options={MEMBER_ROLE_OPTIONS}
                />
                <Button
                  onClick={() => addMembers.mutate()}
                  loading={addMembers.isPending}
                  disabled={pickedPeople.length === 0}
                >
                  {t("admin.teams.addPicked", { count: String(pickedPeople.length) })}
                </Button>
              </div>
            </div>
          )}
        </section>

        {/* Repo grants */}
        <section className="space-y-3" aria-labelledby={`team-${team.id}-repos`}>
          <h3 id={`team-${team.id}-repos`} className={heading}>{t("admin.teams.repoAccessHeading")}</h3>
          {repos.isLoading && <Skeleton className="h-16 w-full" />}
          {repos.isError && <ErrorState error={repos.error} onRetry={() => repos.refetch()} />}
          <ul>
            {(repos.data ?? []).map((r) => (
              <li key={r.repo_slug} className={rowLine}>
                <code className="min-w-0 truncate text-xs">{r.repo_slug}</code>
                <span className="flex shrink-0 items-center gap-1">
                  <Tag>{r.permission}</Tag>
                  {canManage && (
                    <Button
                      variant="ghost" size="icon-sm"
                      aria-label={t("admin.teams.revokeRepoAria", { slug: r.repo_slug })}
                      onClick={async () => {
                        const ok = await confirm({
                          title: t("admin.teams.revokeRepoConfirm", { slug: r.repo_slug }),
                          confirmLabel: t("common.remove"),
                          danger: true,
                        });
                        if (ok) revokeRepo.mutate(r.repo_slug);
                      }}
                    >
                      <Trash2Icon aria-hidden />
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {repos.data?.length === 0 && (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.teams.noRepos")}</p>
          )}
          {canManage && (
            <div className="space-y-2 rounded-lg border border-[var(--color-border)] p-3">
              {workspaceRepos.isLoading && (
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.teams.loading")}</p>
              )}
              {workspaceRepos.isSuccess && ownRows.length === 0 && granted.size > 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.teams.allReposGranted")}</p>
              )}
              {ownRows.length > 0 ? (
                <CheckList
                  items={repoRows}
                  getId={(o) => o.value}
                  searchText={(o) => (o.shared ? `${o.label} ${o.shared.owner_name}` : `${o.label} ${o.value}`)}
                  picked={pickedRepos}
                  onChange={setPickedRepos}
                  canAdd={(o) => !o.shared}
                  maxHeightClass="max-h-72"
                  selectAllLabel={t("mcpTokens.selectAll")}
                  counterLabel={(n) => t("mcpTokens.selectedOf", {
                    count: String(n), total: String(ownRows.length),
                  })}
                  filterPlaceholder={t("mcpTokens.filterRepos")}
                  noMatchText={t("mcpTokens.noRepoMatch")}
                  renderItem={renderRepoRow}
                />
              ) : sharedRows.length > 0 && (
                <div className="space-y-1 rounded-md border border-[var(--color-border)] p-2">
                  {sharedRows.map((o) => <div key={o.value}>{renderRepoRow(o)}</div>)}
                </div>
              )}
              {sharedRows.length > 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.teams.sharedHint")}</p>
              )}
              {ownRows.length > 0 && (
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Select
                    className="w-40"
                    value={newRepoPerm} onChange={(v) => setNewRepoPerm(v)}
                    options={REPO_PERM_OPTIONS}
                  />
                  <Button
                    onClick={() => grantRepos.mutate()}
                    loading={grantRepos.isPending}
                    disabled={toGrant.length === 0}
                  >
                    {t("admin.teams.grantPicked", { count: String(toGrant.length) })}
                  </Button>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
      {dialog}
    </SidePanel>
  );
}
