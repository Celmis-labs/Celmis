"use client";

/**
 * /admin/workspaces — workspace hierarchy + membership (Stage 22).
 *
 * Hierarchy: workspace → members (people) and workspace → teams → repos.
 * Members are managed here; team→repo research access lives in /admin/access;
 * team→repo review permission lives in /admin/teams (both scoped to the
 * active workspace via the sidebar switcher).
 *
 * Every control here is drawn only for someone the API would let use it
 * (`grantableRoles` / `canChangeMember` in lib/roles.ts, the copy of
 * `can_change` in src/users/roles.py): a workspace owner/admin manages members
 * and viewers, the owner also admins and editors; owner is the superadmin's to
 * hand out, and only the superadmin creates a shared workspace.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import Link from "next/link";
import {
  BuildingIcon, CopyIcon, PlusIcon, Trash2Icon, UsersIcon, ShieldHalfIcon, LayersIcon, MailIcon, LinkIcon,
  KeyRoundIcon,
} from "lucide-react";

import {
  workspacesApi, usersApi, invitesApi, authApi,
  type WorkspaceSummary,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { invalidateWorkspaceLists } from "@/lib/workspace-cache";
import { canChangeMember, grantableRoles, roleLabel, roleOptions } from "@/lib/roles";
import { copyText } from "@/lib/copy";
import { PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { FactoryAccessToggle, canGrantFactory } from "@/ee/factory/access-toggle";


/**
 * Copies a short-lived password-reset link to the clipboard.
 *
 * There is no mail server in a local-first install, so an admin is the
 * delivery channel — the same "copy this link and pass it on" idiom as the
 * workspace invite below.
 */
function ResetLinkButton({ wsId, userId, email }: { wsId: string; userId: string; email: string }) {
  const token = useToken();
  const t = useT();
  const issue = useMutation({
    mutationFn: () => authApi.createWsResetLink(token!, wsId, userId),
    onSuccess: async (r) => {
      const url = `${window.location.origin}${r.url}`;
      // Same non-secure-origin trap as the invite link: writeText is absent
      // over plain HTTP, and the throw used to leave the admin with a link
      // they never received and no sign anything went wrong.
      if (await copyText(url)) {
        toast.success(t("admin.workspaces.resetLinkCopied", { email }));
      } else {
        toast.error(t("common.copyFailed"));
      }
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Button
      variant="ghost" size="icon" title={t("admin.workspaces.resetLinkTitle")}
      disabled={issue.isPending} onClick={() => issue.mutate()}
    >
      <KeyRoundIcon className="h-3.5 w-3.5" />
    </Button>
  );
}

export default function WorkspacesPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const { data: session } = useSession();
  const isSuperadmin = Boolean(session?.isSuperadmin);

  const me = useQuery({
    queryKey: ["workspaces", "me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });

  const create = useMutation({
    mutationFn: () => {
      const slug = name.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "");
      return workspacesApi.create(token!, name.trim(), slug, desc.trim());
    },
    onSuccess: () => {
      setName(""); setDesc("");
      invalidateWorkspaceLists(qc);
      toast.success(t("admin.workspaces.workspaceCreated"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });

  return (
    <PageShell width="wide">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight flex items-center gap-2">
          <BuildingIcon className="h-6 w-6" /> {t("admin.workspaces.heading")}
        </h1>
        <p className="text-sm text-[var(--color-muted-foreground)] mt-1">
          {t("admin.workspaces.descHierarchyLabel")}
          <b>{t("admin.workspaces.descPeopleBranch")}</b>
          {t("admin.workspaces.descMiddle1")}
          <b>{t("admin.workspaces.descTeamsBranch")}</b>
          {t("admin.workspaces.descMiddle2")}
          <Link href="/admin/teams" className="underline">/admin/teams</Link>
          {t("admin.workspaces.descMiddle3")}
          <Link href="/admin/access" className="underline">/admin/access</Link>
          {t("admin.workspaces.descTail")}
        </p>
      </div>

      <SectionTabs set="team" />

      {isSuperadmin ? (
      <Card>
        <CardHeader><CardTitle>{t("admin.workspaces.createTitle")}</CardTitle></CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] items-end">
          <div>
            <Label>{t("admin.workspaces.nameLabel")}</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("admin.workspaces.namePlaceholder")} />
          </div>
          <div>
            <Label>{t("admin.workspaces.descLabel")}</Label>
            <Input value={desc} onChange={(e) => setDesc(e.target.value)} placeholder={t("admin.workspaces.descPlaceholder")} />
          </div>
          <Button onClick={() => create.mutate()} disabled={create.isPending || !name.trim()}>
            <PlusIcon className="h-4 w-4 mr-1" />
            {create.isPending ? "…" : t("admin.workspaces.createButton")}
          </Button>
        </CardContent>
      </Card>
      ) : (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("admin.workspaces.createSuperadminOnly")}
        </p>
      )}

      {me.isLoading && (
        <div className="text-sm text-[var(--color-muted-foreground)]">{t("admin.workspaces.loading")}</div>
      )}
      {(me.data?.workspaces ?? []).map((w) => (
        <WorkspaceCard
          key={w.id} ws={w} activeId={me.data?.active_id ?? null}
          isSuperadmin={isSuperadmin} myId={session?.user?.id ?? ""}
        />
      ))}
    </PageShell>
  );
}


function WorkspaceCard({ ws, activeId, isSuperadmin, myId }: {
  ws: WorkspaceSummary; activeId: string | null; isSuperadmin: boolean; myId: string;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [expanded, setExpanded] = useState(false);
  const [pickUser, setPickUser] = useState("");
  // What this person may hand out HERE — their own role in this workspace,
  // not their role somewhere else.
  const grantable = grantableRoles(isSuperadmin, ws.role);
  const canManage = grantable.length > 0;
  const canDelete = ws.slug !== "default" && (isSuperadmin || ws.role === "owner");
  // The Software Factory grant: the owner here, the superadmin anywhere (never
  // an admin); drawn only when the factory answers for this workspace.
  const grantsFactory = canGrantFactory(isSuperadmin, ws.role);
  const [pickRole, setPickRole] = useState(
    grantable.includes("member") ? "member" : (grantable[0] ?? "member"));

  const members = useQuery({
    queryKey: ["workspaces", ws.id, "members"],
    queryFn: () => workspacesApi.members(token!, ws.id),
    enabled: !!token && expanded,
  });
  const users = useQuery({
    queryKey: ["users", "directory"],
    queryFn: () => usersApi.directory(token!),
    enabled: !!token && expanded && canManage,
  });

  const emailById = (id: string) =>
    (users.data ?? []).find((u) => u.id === id)?.email ?? id;

  const addMember = useMutation({
    mutationFn: () => workspacesApi.upsertMember(token!, ws.id, pickUser, pickRole),
    onSuccess: () => {
      setPickUser("");
      qc.invalidateQueries({ queryKey: ["workspaces", ws.id, "members"] });
      toast.success(t("admin.workspaces.memberAdded"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  const changeRole = useMutation({
    mutationFn: ({ uid, role }: { uid: string; role: string }) =>
      workspacesApi.upsertMember(token!, ws.id, uid, role),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["workspaces", ws.id, "members"] });
      toast.success(t("admin.workspaces.roleChanged"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  const removeMember = useMutation({
    mutationFn: (uid: string) => workspacesApi.removeMember(token!, ws.id, uid),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspaces", ws.id, "members"] }),
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  const del = useMutation({
    mutationFn: () => workspacesApi.remove(token!, ws.id),
    onSuccess: () => {
      invalidateWorkspaceLists(qc);
      toast.success(t("admin.workspaces.workspaceDeleted"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });

  const memberIds = new Set((members.data ?? []).map((m) => m.user_id));
  const candidates = (users.data ?? []).filter((u) => !memberIds.has(u.id));

  return (
    <Card>
      <CardHeader className="cursor-pointer" onClick={() => setExpanded((v) => !v)}>
        <div className="flex justify-between items-center gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              {ws.name}
              {ws.id === activeId && <Badge variant="outline">{t("admin.workspaces.activeBadge")}</Badge>}
            </CardTitle>
            <CardDescription className="mt-1">
              <code>{ws.slug}</code>{ws.role ? t("admin.workspaces.yourRole", { role: roleLabel(t, ws.role) }) : ""}
            </CardDescription>
          </div>
          {canDelete && (
            <Button
              variant="ghost" size="icon"
              onClick={async (e) => {
                e.stopPropagation();
                const ok = await confirm({
                  title: t("admin.workspaces.deleteConfirm", { name: ws.name }),
                  confirmLabel: t("common.delete"),
                  danger: true,
                });
                if (ok) del.mutate();
              }}
              aria-label={t("admin.workspaces.deleteAriaLabel")}
            >
              <Trash2Icon className="h-4 w-4 text-[var(--color-destructive)]" />
            </Button>
          )}
        </div>
      </CardHeader>
      {expanded && (
        <CardContent className="space-y-5">
          <div>
            <h3 className="text-sm font-medium mb-2 flex items-center gap-1.5">
              <UsersIcon className="h-4 w-4" /> {t("admin.workspaces.membersHeading")}
            </h3>
            <div className="space-y-1">
              {(members.data ?? []).map((m) => (
                <div key={m.user_id} className="flex justify-between items-center text-sm">
                  <span>
                    {m.email || emailById(m.user_id)}
                    {m.name ? (
                      <span className="ml-1 text-xs text-[var(--color-muted-foreground)]">{m.name}</span>
                    ) : null}
                    {" · "}
                    {canChangeMember(isSuperadmin, ws.role, m.role, m.role) && m.user_id !== myId ? (
                      <Select
                        className="inline-flex h-7 w-auto text-xs"
                        value={m.role}
                        disabled={changeRole.isPending}
                        onChange={(v) => { if (v !== m.role) changeRole.mutate({ uid: m.user_id, role: v }); }}
                        options={roleOptions(t, grantable)}
                      />
                    ) : (
                      <Badge variant="outline">{roleLabel(t, m.role)}</Badge>
                    )}
                  </span>
                  <div className="flex items-center gap-2">
                  {grantsFactory && (
                    <FactoryAccessToggle workspace={ws.slug} userId={m.user_id} email={m.email || emailById(m.user_id)} />
                  )}
                  {canChangeMember(isSuperadmin, ws.role, m.role, null) && (
                  <div className="flex items-center">
                    <ResetLinkButton wsId={ws.id} userId={m.user_id} email={m.email || emailById(m.user_id)} />
                    <Button
                      variant="ghost" size="icon"
                      onClick={async () => {
                        const ok = await confirm({
                          title: t("admin.workspaces.removeMemberConfirm", {
                            email: m.email || emailById(m.user_id),
                          }),
                          confirmLabel: t("common.remove"),
                          danger: true,
                        });
                        if (ok) removeMember.mutate(m.user_id);
                      }}
                    >
                      <Trash2Icon className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                  )}
                  </div>
                </div>
              ))}
              {members.data?.length === 0 && (
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.workspaces.noMembers")}</p>
              )}
            </div>
            {canManage && (
            <div className="grid grid-cols-[1fr_auto_auto] gap-2 mt-2 items-end">
              <Select
                value={pickUser} onChange={(v) => setPickUser(v)}
                options={candidates.map((u) => ({
                  value: u.id,
                  label: u.name ? `${u.name} — ${u.email}` : u.email,
                }))}
                placeholder={t("admin.workspaces.selectUser")}
              />
              <Select
                value={pickRole} onChange={(v) => setPickRole(v)}
                options={roleOptions(t, grantable)}
              />
              <Button onClick={() => addMember.mutate()} disabled={!pickUser || addMember.isPending}>
                {t("admin.workspaces.addButton")}
              </Button>
            </div>
            )}
            {!canManage && (
              <p className="mt-2 text-xs text-[var(--color-muted-foreground)]">
                {t("admin.workspaces.readOnlyHint")}
              </p>
            )}
          </div>

          {canManage && <InviteSection wsId={ws.id} wsSlug={ws.slug} grantable={grantable} />}

          <div className="flex flex-wrap gap-2 pt-1">
            <Link href="/admin/teams" className="inline-flex items-center gap-1.5 rounded-md border border-[var(--color-border)] px-3 py-1.5 text-xs hover:bg-[var(--color-accent)]">
              <LayersIcon className="h-3.5 w-3.5" /> {t("admin.workspaces.teamsLink")}
            </Link>
            <Link href="/admin/access" className="inline-flex items-center gap-1.5 rounded-md border border-[var(--color-border)] px-3 py-1.5 text-xs hover:bg-[var(--color-accent)]">
              <ShieldHalfIcon className="h-3.5 w-3.5" /> {t("admin.workspaces.accessLink")}
            </Link>
          </div>
        </CardContent>
      )}
      {dialog}
    </Card>
  );
}


function InviteSection({ wsId, wsSlug, grantable }: {
  wsId: string; wsSlug: string; grantable: string[];
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState(
    grantable.includes("member") ? "member" : (grantable[0] ?? "member"));
  const [lastLink, setLastLink] = useState<string | null>(null);
  // Links only — see the mutation. Five minutes is the default because the
  // common case is reading a link out loud on a call.
  const [expiry, setExpiry] = useState<"5m" | "never">("5m");

  const invites = useQuery({
    queryKey: ["invites", wsId],
    queryFn: () => invitesApi.list(token!, wsSlug),
    enabled: !!token,
  });
  // Room for a person who has no account yet? The link below is issued either
  // way; what it can do depends on this (src/users/seats.py): an account that
  // exists joins whatever the seats say, a newcomer has to sign up first.
  const seat = useQuery({
    queryKey: ["invite-seats", wsId],
    queryFn: () => invitesApi.freeSeat(token!, wsSlug),
    enabled: !!token,
    retry: false,
  });
  const noFreeSeat = seat.data?.has_free_seat === false;

  const create = useMutation({
    mutationFn: (mode: "email" | "link") =>
      invitesApi.create(token!, {
        email: mode === "email" ? email.trim() : null,
        role,
        // The expiry choice governs links only. An emailed invite that dies in
        // five minutes expires before it is read, and one that never dies is a
        // standing credential in a mailbox — neither is a useful offer.
        ...(mode === "link"
          ? expiry === "never"
            ? { never_expires: true }
            : { ttl_minutes: 5 }
          : { ttl_days: 14 }),
        max_uses: mode === "link" ? 25 : 1,
      }, wsSlug),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["invites", wsId] });
      if (r.added_directly) {
        toast.success(t("invite.addedDirectly", { email: r.email ?? "" }));
      } else if (r.invite_url) {
        const url = `${window.location.origin}${r.invite_url}`;
        setLastLink(url);
        // Best effort: the link is on screen and selectable either way, so a
        // failure here is not worth an error toast at creation time.
        void copyText(url).then((ok) => {
          toast.success(t(ok ? "invite.linkCopied" : "invite.linkReady"));
        });
        // SMTP configured: the API mailed the same link. Without it the link
        // above is the only delivery — the inviter passes it on themselves.
        if (r.emailed) toast.success(t("invite.emailSent", { email: r.email ?? "" }));
      }
      setEmail("");
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const revoke = useMutation({
    mutationFn: (id: string) => invitesApi.revoke(token!, id, wsSlug),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["invites", wsId] }),
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });

  const active = (invites.data ?? []).filter((i) => !i.revoked);

  return (
    <div>
      <h3 className="text-sm font-medium mb-2 flex items-center gap-1.5">
        <MailIcon className="h-4 w-4" /> {t("invite.sectionTitle")}
      </h3>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_auto_auto_auto] sm:items-end">
        <Input value={email} placeholder={t("invite.emailPlaceholder")}
               onChange={(e) => setEmail(e.target.value)} />
        <Select
          value={role} onChange={(v) => setRole(v)}
          options={roleOptions(t, grantable)}
        />
        <Button size="sm" disabled={!email.trim() || create.isPending}
                onClick={() => create.mutate("email")}>
          {t("invite.byEmail")}
        </Button>
        <Button size="sm" variant="outline" disabled={create.isPending}
                onClick={() => create.mutate("link")}>
          <LinkIcon className="h-3.5 w-3.5 mr-1" /> {t("invite.byLink")}
        </Button>
      </div>
      {noFreeSeat && (
        <div className="mt-2">
          <Callout tone="warning">{t("invite.noFreeSeat")}</Callout>
        </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Label htmlFor={`invite-expiry-${wsId}`} className="text-xs">
          {t("invite.expiryLabel")}
        </Label>
        <Select
          id={`invite-expiry-${wsId}`}
          value={expiry}
          onChange={(v) => setExpiry(v as "5m" | "never")}
          options={[
            { value: "5m", label: t("invite.expiry5m") },
            { value: "never", label: t("invite.expiryNever") },
          ]}
        />
      </div>

      {lastLink && (
        <div className="mt-2 flex items-center gap-2">
          <p className="min-w-0 flex-1 break-all rounded border border-[var(--color-border)] bg-[var(--color-muted)]/40 px-2 py-1.5 font-mono text-2xs">
            {lastLink}
          </p>
          <Button size="sm" variant="ghost" title={t("invite.copyLink")} onClick={() => {
            void copyText(lastLink).then((ok) => {
              // Never claim success blind: on a non-secure origin both paths
              // can refuse, and a green toast over an empty clipboard is worse
              // than no toast at all — the link box above stays selectable.
              if (ok) toast.success(t("invite.linkCopied"));
              else toast.error(t("common.copyFailed"));
            });
          }}>
            <CopyIcon className="h-3.5 w-3.5" />
          </Button>
        </div>
      )}

      {active.length > 0 && (
        <div className="mt-2 space-y-1">
          {active.map((i) => (
            <div key={i.id} className="flex items-center justify-between text-xs">
              <span>
                {i.email ?? t("invite.openLink")} · <Badge variant="outline">{roleLabel(t, i.role)}</Badge>
                <span className="ml-1 text-2xs text-[var(--color-muted-foreground)]">
                  {i.used_count}/{i.max_uses}
                </span>
              </span>
              <Button
                variant="ghost" size="icon"
                onClick={async () => {
                  const ok = await confirm({
                    title: t("admin.workspaces.revokeInviteConfirm"),
                    description: i.email ?? undefined,
                    confirmLabel: t("common.remove"),
                    danger: true,
                  });
                  if (ok) revoke.mutate(i.id);
                }}
              >
                <Trash2Icon className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
      )}
      {dialog}
    </div>
  );
}
