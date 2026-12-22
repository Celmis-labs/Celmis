"use client";

// Page-local: the Invitations tab of "Members and teams" (open invitations and links).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BanIcon, SendIcon } from "lucide-react";
import { toast } from "sonner";

import { invitesApi, type Invite } from "@/lib/api";
import { copyText } from "@/lib/copy";
import { useI18n, useT } from "@/lib/i18n";
import { roleLabel } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { StatusPill } from "@/components/ui/status";
import { InviteLinkDialog } from "./invite-dialog";
import {
  canSendAgain, formatDay, inviteState, neverExpires, openInvites, type InviteState,
} from "./members-model";
import { useActiveWorkspace } from "./use-active-workspace";

const PILL: Record<InviteState, { status: "waiting" | "failed" | "success"; key: string }> = {
  pending: { status: "waiting", key: "admin.workspaces.invitePending" },
  expired: { status: "failed", key: "admin.workspaces.inviteExpired" },
  used: { status: "success", key: "admin.workspaces.inviteUsed" },
};

export function InvitationsTab({ active }: { active: ReturnType<typeof useActiveWorkspace> }) {
  const t = useT();
  const { locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const { ws, canManage, loading } = active;
  const [link, setLink] = useState<string | null>(null);

  const invites = useQuery({
    queryKey: ["invites", ws?.id],
    queryFn: () => invitesApi.list(token!, ws!.slug),
    enabled: !!token && !!ws && canManage,
  });

  const revoke = useMutation({
    mutationFn: (id: string) => invitesApi.revoke(token!, id, ws!.slug),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["invites", ws?.id] }),
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });
  // An expired invitation is sent again as a new one to the same address, with
  // the same role: the old one stays expired and can be removed.
  const resend = useMutation({
    mutationFn: (i: Invite) =>
      invitesApi.create(token!, {
        email: i.email, role: i.role, ttl_days: 14, max_uses: 1,
      }, ws!.slug),
    onSuccess: (r, i) => {
      qc.invalidateQueries({ queryKey: ["invites", ws?.id] });
      if (r.emailed) {
        toast.success(t("admin.workspaces.inviteSentAgain", { email: i.email ?? "" }));
      } else if (r.invite_url) {
        // No mail server: the new link exists only in this response.
        const url = `${window.location.origin}${r.invite_url}`;
        void copyText(url).then((ok) => {
          toast.success(t(ok ? "invite.linkCopied" : "invite.linkReady"));
        });
        setLink(url);
      }
    },
    onError: (e) => toast.error((e as Error).message),
  });

  if (!loading && !canManage) {
    return (
      <LockedState
        title={t("admin.workspaces.invitationsLockedTitle")}
        description={t("admin.workspaces.invitationsLockedDescription")}
        role={t("admin.workspaces.adminsRole")}
        backHref="/admin/workspaces"
        backLabel={t("admin.workspaces.tabMembers")}
      />
    );
  }

  const rows = openInvites(invites.data ?? []);

  const statePill = (i: Invite) => {
    const p = PILL[inviteState(i)];
    return <StatusPill status={p.status} label={t(p.key)} />;
  };
  const usedText = (i: Invite) => `${i.used_count}/${i.max_uses}`;
  const expiresText = (i: Invite) => neverExpires(i.expires_at)
    ? t("admin.workspaces.neverExpires")
    : formatDay(i.expires_at, locale);

  const columns: DataTableColumn<Invite>[] = [
    {
      id: "who", header: t("admin.workspaces.colInvitation"), priority: 1,
      cell: (i) => <span className="font-medium">{i.email ?? t("invite.openLink")}</span>,
    },
    { id: "role", header: t("admin.workspaces.colRole"), priority: 2, cell: (i) => roleLabel(t, i.role) },
    {
      id: "state", header: t("admin.workspaces.colStatus"), priority: 3,
      cell: statePill,
    },
    {
      id: "used", header: t("admin.workspaces.colUsed"), priority: 4, numeric: true,
      cell: usedText,
    },
    {
      id: "expires", header: t("admin.workspaces.colExpires"), priority: 5,
      cell: expiresText,
    },
  ];

  const menu = (i: Invite): RowMenuItem[] => [
    ...(canSendAgain(i)
      ? [{
          id: "again", label: t("admin.workspaces.sendAgain"), icon: <SendIcon aria-hidden />,
          disabled: resend.isPending, onSelect: () => resend.mutate(i),
        }]
      : []),
    {
      id: "revoke",
      label: t("admin.workspaces.revokeInvite"),
      icon: <BanIcon aria-hidden />,
      destructive: true,
      separatorBefore: canSendAgain(i),
      onSelect: async () => {
        const ok = await confirm({
          title: t("admin.workspaces.revokeInviteConfirm"),
          description: i.email ?? undefined,
          confirmLabel: t("admin.workspaces.revokeInvite"),
          danger: true,
        });
        if (ok) revoke.mutate(i.id);
      },
    },
  ];

  return (
    <div>
      <DataTable
        label={t("admin.workspaces.invitationsTableLabel")}
        columns={columns}
        rows={rows}
        rowId={(i) => i.id}
        rowLabel={(i) => i.email ?? t("invite.openLink")}
        rowMenu={menu}
        // A phone card has room for two columns; the state, the uses and the
        // end go on its meta line, or an expired invitation looks pending.
        cardMeta={(i) => [statePill(i), usedText(i), expiresText(i)]}
        loading={invites.isLoading || loading}
        error={invites.isError ? <ErrorState error={invites.error} onRetry={() => invites.refetch()} /> : undefined}
        empty={(
          <EmptyState
            variant="first-use"
            title={t("admin.workspaces.noInvitationsTitle")}
            description={t("admin.workspaces.noInvitationsDescription")}
          />
        )}
      />
      {dialog}
      {link && <InviteLinkDialog open onOpenChange={(o) => { if (!o) setLink(null); }} link={link} />}
    </div>
  );
}
