"use client";

/**
 * /admin/teams — RBAC management.
 *
 * A team groups users. Repos are granted to teams with a permission level
 * (read | review | admin). A user's effective permission on a repo is the
 * highest across every team they're in. `is_admin=True` on the user always
 * wins (see /api/teams/me).
 */

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  PlusIcon, Trash2Icon, UsersIcon, XIcon,
} from "lucide-react";

import {
  api, sharingApi, teamsApi, type ReceivedShare, type RepoOut, type Team, type TeamCandidate,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { selectAllState, toggleAllVisible } from "@/lib/pickers";
import { TEAM_ROLES } from "@/lib/roles";
import { PageHeader, PageShell } from "@/components/page-shell";
import { CheckList } from "@/components/check-list";
import { SectionTabs } from "@/components/section-tabs";
import { UnruledBanner } from "@/components/unruled-banner";
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";

/** How long typing pauses before the member list is asked again. */
const MEMBER_SEARCH_DEBOUNCE_MS = 250;

// One list for the API and the UI: TEAM_ROLES in src/users/roles.py.
const MEMBER_ROLE_OPTIONS = TEAM_ROLES.map((r) => ({ value: r, label: r }));
const REPO_PERM_OPTIONS = ["admin", "review", "read"].map((r) => ({ value: r, label: r }));

export default function TeamsPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");

  const list = useQuery({
    queryKey: ["teams"],
    queryFn: () => teamsApi.list(token!),
    enabled: !!token,
  });

  const create = useMutation({
    mutationFn: () => teamsApi.create(token!, newName.trim(), newDesc.trim()),
    onSuccess: () => {
      setNewName("");
      setNewDesc("");
      qc.invalidateQueries({ queryKey: ["teams"] });
      toast.success(t("admin.teams.teamCreated"));
    },
    onError: (e) => toast.error(t("admin.teams.createFailed", { message: (e as Error).message })),
  });

  return (
    <PageShell width="wide">
      <PageHeader
        icon={<UsersIcon className="h-6 w-6" />}
        title={t("admin.teams.title")}
        description={
          <>
            {t("admin.teams.description")} <code>is_admin</code>{" "}
            {t("admin.teams.descriptionSuffix")}
          </>
        }
        tabs={<SectionTabs set="team" />}
      />
      <UnruledBanner />

      <Card>
        <CardHeader>
          <CardTitle>{t("admin.teams.createTeamTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] items-end">
          <div>
            <Label>{t("admin.teams.nameLabel")}</Label>
            <Input value={newName} onChange={(e) => setNewName(e.target.value)}
                   placeholder={t("admin.teams.namePlaceholder")} />
          </div>
          <div>
            <Label>{t("admin.teams.descriptionLabel")}</Label>
            <Input value={newDesc} onChange={(e) => setNewDesc(e.target.value)}
                   placeholder={t("admin.teams.descriptionPlaceholder")} />
          </div>
          <Button onClick={() => create.mutate()}
                  disabled={create.isPending || !newName.trim()}>
            <PlusIcon className="h-4 w-4 mr-1" />
            {create.isPending ? "…" : t("admin.teams.add")}
          </Button>
        </CardContent>
      </Card>

      {list.isLoading && (
        <div className="text-sm text-[var(--color-muted-foreground)]">{t("admin.teams.loading")}</div>
      )}

      {(list.data ?? []).map((team) => (
        <TeamCard key={team.id} team={team} />
      ))}
    </PageShell>
  );
}


/** A row of the repository picker: one of the workspace's own repositories, or
 *  one that another workspace shares (shown, never granted: see `shared`). */
type RepoRow = { value: string; label: string; shared?: ReceivedShare };

function TeamCard({ team }: { team: Team }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [expanded, setExpanded] = useState(false);
  const [pickedPeople, setPickedPeople] = useState<TeamCandidate[]>([]);
  const [newUserRole, setNewUserRole] = useState("reviewer");
  const [pickedRepos, setPickedRepos] = useState<string[]>([]);
  const [newRepoPerm, setNewRepoPerm] = useState("review");

  const members = useQuery({
    queryKey: ["teams", team.id, "members"],
    queryFn: () => teamsApi.members(token!, team.id),
    enabled: !!token && expanded,
  });
  const repos = useQuery({
    queryKey: ["teams", team.id, "repos"],
    queryFn: () => teamsApi.repos(token!, team.id),
    enabled: !!token && expanded,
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
    enabled: !!token && expanded,
  });
  // What other workspaces share with this one. Shown in the picker so the admin
  // sees the whole list, but never granted: membership already opens a share to
  // every member, and the server refuses a grant on a repository it does not own.
  const received = useQuery({
    queryKey: ["sharing", "received"],
    queryFn: () => sharingApi.received(token!),
    enabled: !!token && expanded,
    retry: false,
  });

  const remove = useMutation({
    mutationFn: () => teamsApi.remove(token!, team.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["teams"] });
      toast.success(t("admin.teams.teamRemoved"));
    },
    onError: (e) => toast.error((e as Error).message),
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
  const toggleRepo = (slug: string) => setPickedRepos((cur) =>
    cur.includes(slug) ? cur.filter((x) => x !== slug) : [...cur, slug]);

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
        <Checkbox className="mt-0.5" checked disabled
                  aria-label={t("admin.teams.sharedOpen")} />
        <span className="min-w-0 flex flex-wrap items-center gap-x-2 gap-y-1">
          <code className="text-xs">{o.label}</code>
          <span className="text-xs text-[var(--color-muted-foreground)]">
            {t("repositories.sharedWithUs.from", { name: o.shared.owner_name })}
          </span>
          <Badge variant="info">{t("admin.teams.sharedOpen")}</Badge>
        </span>
      </div>
    ) : (
      <label className="flex cursor-pointer items-center gap-2 text-sm">
        <Checkbox checked={pickedRepos.includes(o.value)}
                  onChange={() => toggleRepo(o.value)} />
        <code className="text-xs">{o.label}</code>
      </label>
    ));

  const revokeRepo = useMutation({
    mutationFn: (slug: string) => teamsApi.revokeRepo(token!, team.id, slug),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["teams", team.id, "repos"] }),
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <Card>
      <CardHeader
        className="cursor-pointer"
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="flex justify-between items-center gap-3">
          <div>
            <CardTitle>{team.name}</CardTitle>
            {team.description && (
              <CardDescription className="mt-1">{team.description}</CardDescription>
            )}
          </div>
          <div className="flex gap-2 items-center">
            <Badge variant="outline">{t("admin.teams.membersCount", { count: team.member_count })}</Badge>
            <Button
              variant="ghost" size="icon"
              onClick={async (e) => {
                e.stopPropagation();
                const ok = await confirm({
                  title: t("admin.teams.deleteConfirm", { name: team.name }),
                  confirmLabel: t("common.delete"),
                  danger: true,
                });
                if (ok) remove.mutate();
              }}
              aria-label={t("admin.teams.deleteAriaLabel")}
            >
              <Trash2Icon className="h-4 w-4 text-[var(--color-destructive)]" />
            </Button>
          </div>
        </div>
      </CardHeader>
      {expanded && (
        <CardContent className="space-y-6">
          {/* Members */}
          <div>
            <h3 className="text-sm font-medium mb-2">{t("admin.teams.membersHeading")}</h3>
            <div className="space-y-1">
              {(members.data ?? []).map((m) => (
                <div key={m.user_id} className="flex justify-between items-center gap-2 text-sm">
                  <span className="min-w-0 truncate" title={m.user_id}>
                    {m.name || m.email || <code>{m.user_id}</code>}
                    {m.name && m.email && (
                      <span className="ml-1.5 text-xs text-[var(--color-muted-foreground)]">
                        {m.email}
                      </span>
                    )}
                    {" · "}<Badge variant="outline">{m.role}</Badge>
                  </span>
                  <Button
                    variant="ghost" size="icon"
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
                    <Trash2Icon className="h-3.5 w-3.5" />
                  </Button>
                </div>
              ))}
              {members.data?.length === 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("admin.teams.noMembers")}
                </p>
              )}
            </div>
            <div className="mt-3 space-y-2">
              <MemberPicker teamId={team.id} picked={pickedPeople} onChange={setPickedPeople} />
              <div className="flex flex-wrap items-center justify-end gap-2">
                <Select
                  className="h-11 sm:h-8 w-40"
                  value={newUserRole} onChange={(v) => setNewUserRole(v)}
                  options={MEMBER_ROLE_OPTIONS}
                />
                <Button onClick={() => addMembers.mutate()}
                        disabled={pickedPeople.length === 0 || addMembers.isPending}>
                  <PlusIcon className="h-4 w-4 mr-1" />
                  {t("admin.teams.addPicked", { count: String(pickedPeople.length) })}
                </Button>
              </div>
            </div>
          </div>

          {/* Repo grants */}
          <div>
            <h3 className="text-sm font-medium mb-2">{t("admin.teams.repoAccessHeading")}</h3>
            <div className="space-y-1">
              {(repos.data ?? []).map((r) => (
                <div key={r.repo_slug} className="flex justify-between items-center text-sm">
                  <span><code>{r.repo_slug}</code> · <Badge variant="outline">{r.permission}</Badge></span>
                  <Button
                    variant="ghost" size="icon"
                    onClick={async () => {
                      const ok = await confirm({
                        title: t("admin.teams.revokeRepoConfirm", { slug: r.repo_slug }),
                        confirmLabel: t("common.remove"),
                        danger: true,
                      });
                      if (ok) revokeRepo.mutate(r.repo_slug);
                    }}
                  >
                    <Trash2Icon className="h-3.5 w-3.5" />
                  </Button>
                </div>
              ))}
              {repos.data?.length === 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("admin.teams.noRepos")}
                </p>
              )}
            </div>
            <div className="mt-3 space-y-2">
              {workspaceRepos.isLoading && (
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.teams.loading")}</p>
              )}
              {workspaceRepos.isSuccess && ownRows.length === 0 && granted.size > 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("admin.teams.allReposGranted")}
                </p>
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
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("admin.teams.sharedHint")}
                </p>
              )}
              {ownRows.length > 0 && (
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Select
                    className="h-11 sm:h-8 w-40"
                    value={newRepoPerm} onChange={(v) => setNewRepoPerm(v)}
                    options={REPO_PERM_OPTIONS}
                  />
                  <Button onClick={() => grantRepos.mutate()}
                          disabled={toGrant.length === 0 || grantRepos.isPending}>
                    {t("admin.teams.grantPicked", { count: String(toGrant.length) })}
                  </Button>
                </div>
              )}
            </div>
          </div>
        </CardContent>
      )}
      {dialog}
    </Card>
  );
}


/**
 * Who to add: members of THIS workspace, found by name or email, several at once.
 *
 * One field: what is typed is searched on the server (GET /api/teams/{id}/candidates:
 * the workspace's members not yet in the team), and the matches are ticked in the
 * list right under it. A large workspace is never shown as a silent first slice:
 * the list says how many more match. A tick survives a new search: the people
 * ticked so far stay above the field, each with a button that takes them off.
 *
 * This was first a free-text box for "email or internal id" (internal ids are shown
 * nowhere), then a search box beside a second dropdown, which took one person per
 * click.
 */
function MemberPicker({
  teamId,
  picked,
  onChange,
}: {
  teamId: string;
  picked: TeamCandidate[];
  onChange: (people: TeamCandidate[]) => void;
}) {
  const t = useT();
  const token = useToken();
  const [term, setTerm] = useState("");
  const [debounced, setDebounced] = useState("");
  const allRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(term.trim()), MEMBER_SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [term]);

  const candidates = useQuery({
    queryKey: ["teams", teamId, "candidates", debounced],
    queryFn: () => teamsApi.candidates(token!, teamId, debounced),
    enabled: !!token,
    placeholderData: (prev) => prev,
  });

  const rows = candidates.data?.members ?? [];
  const more = Math.max(0, (candidates.data?.total ?? 0) - rows.length);
  const pickedIds = picked.map((c) => c.user_id);
  const visible = rows.map((c) => c.user_id);
  const all = selectAllState(visible, pickedIds);

  useEffect(() => {
    if (allRef.current) allRef.current.indeterminate = all.state === "some";
  }, [all.state]);

  const known = new Map([...picked, ...rows].map((c) => [c.user_id, c]));
  const setIds = (ids: string[]) =>
    onChange(ids.flatMap((id) => { const c = known.get(id); return c ? [c] : []; }));
  const toggle = (id: string) =>
    setIds(pickedIds.includes(id) ? pickedIds.filter((x) => x !== id) : [...pickedIds, id]);
  const nameOf = (c: TeamCandidate) => c.name || c.email || c.user_id;

  return (
    <div className="space-y-2">
      <Label htmlFor={`team-${teamId}-people`}>{t("admin.teams.addMembersHeading")}</Label>
      {picked.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {picked.map((c) => (
            <Badge key={c.user_id} variant="outline" className="gap-1 pr-1">
              <span className="max-w-48 truncate">{nameOf(c)}</span>
              <button
                type="button"
                className="rounded p-0.5 hover:bg-[var(--color-muted)]"
                onClick={() => toggle(c.user_id)}
                aria-label={t("admin.teams.unpick", { name: nameOf(c) })}
              >
                <XIcon className="h-3 w-3" />
              </button>
            </Badge>
          ))}
        </div>
      )}
      <Input
        id={`team-${teamId}-people`}
        type="search"
        value={term}
        onChange={(e) => setTerm(e.target.value)}
        placeholder={t("admin.teams.memberSearchPlaceholder")}
        aria-label={t("admin.teams.memberSearchLabel")}
        autoComplete="off"
        spellCheck={false}
      />
      {rows.length > 0 && (
        <div className="space-y-1 rounded-md border border-[var(--color-border)] p-2">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-[var(--color-border)] pb-1.5">
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <Checkbox
                ref={allRef}
                checked={all.state === "all"}
                aria-checked={all.state === "some" ? "mixed" : all.state === "all"}
                onChange={() => setIds(toggleAllVisible(visible, pickedIds))}
              />
              <span>{t("mcpTokens.selectAll")}</span>
            </label>
            <span className="text-xs text-[var(--color-muted-foreground)]" aria-live="polite">
              {t("mcpTokens.selectedOf", { count: String(all.ticked), total: String(all.total) })}
            </span>
          </div>
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {rows.map((c) => (
              <label key={c.user_id} className="flex cursor-pointer items-center gap-2 text-sm">
                <Checkbox checked={pickedIds.includes(c.user_id)} onChange={() => toggle(c.user_id)} />
                <span className="min-w-0 truncate">{nameOf(c)}</span>
                {c.name && c.email && (
                  <span className="min-w-0 truncate text-xs text-[var(--color-muted-foreground)]">
                    {c.email}
                  </span>
                )}
                {c.workspace_role && (
                  <Badge variant="outline" className="ml-auto shrink-0">{c.workspace_role}</Badge>
                )}
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="text-xs text-[var(--color-muted-foreground)]" aria-live="polite">
        {candidates.data && rows.length === 0 && (debounced
          ? <p>{t("admin.teams.noCandidateMatches", { q: debounced })}</p>
          : <p>{t("admin.teams.noCandidates")}</p>)}
        {more > 0 && <p>{t("admin.teams.moreCandidates", { count: more })}</p>}
      </div>
    </div>
  );
}
