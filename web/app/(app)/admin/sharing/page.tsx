"use client";

/**
 * /admin/sharing — what this workspace lets another workspace read.
 *
 * AGPL. For the owner's administrators: the shares this workspace has made, who
 * holds a token for each, who read it, and the ways to make it smaller or end it
 * (narrow, block a person, revoke). Those are free in every build, because a build
 * that could not end a share would be less safe, not more.
 *
 * Making a share and giving more of one is the licensed feature `sharing`
 * (web/ee/sharing, LICENSE_EE; `POST /api/sharing-grants`). The dialogs are
 * imported statically, as the analytics dashboards are, and drawn only when
 * `/api/capabilities` says `repo_sharing_grant` is available. In a build without
 * the licence the page says so, once, and everything else keeps working.
 *
 * Nobody in the receiving workspace gets access from a share by itself: their
 * superadmin names it on a person's developer token (/admin/mcp-tokens).
 */

import { useState } from "react";
import Link from "next/link";
import { useSession } from "next-auth/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { PlusIcon, RotateCwIcon, Share2Icon } from "lucide-react";

import { CreateShareDialog, ExtendShareDialog } from "@/ee/sharing/create-share-dialog";
import { licenseApi, sharingApi, type ShareDetail, type ShareSummary } from "@/lib/api";
import { licenceHintKey, minuteOf, revokeReasonKey } from "@/lib/sharing";
import { useI18n, useT } from "@/lib/i18n";
import { featureOff, useCapabilities } from "@/lib/use-capabilities";
import { useToken } from "@/lib/use-token";
import { useWorkspaceManageState } from "@/lib/use-workspace-role";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { ShareDetailPanel, ShareStatusBadge } from "@/components/sharing/share-detail";
import { useUiVersion } from "@/components/ui-version";
import { Tag } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDay } from "../workspaces/_components/members-model";

export default function SharingPage() {
  const t = useT();
  const { v2 } = useUiVersion();
  // Owner or admin of the active workspace (`require_workspace_admin` on the list):
  // anybody else is told so instead of being handed a page that is one 403.
  // `undefined` = the membership is still loading; `failed` = it could not be read.
  const role = useWorkspaceManageState();

  if (role.canManage !== true) {
    return (
      <PageShell width="wide">
        <PageHeader
          variant="current"
          title={t("sharing.title")}
          description={t("sharing.subtitle")}
          tabs={!v2 ? <SectionTabs set="team" /> : undefined}
        />
        {role.failed ? (
          <ErrorState error={role.error} onRetry={role.retry} retrying={role.retrying} />
        ) : role.canManage === undefined ? (
          <Skeleton className="h-40 w-full" />
        ) : (
          // The page says whom to ask in its own words, in place of the generic line.
          <LockedState
            title={t("sharing.forbiddenTitle")}
            reason={t("sharing.forbiddenDesc")}
            backHref="/admin/workspaces"
            backLabel={t("admin.workspaces.pageTitle")}
          />
        )}
      </PageShell>
    );
  }
  return <SharingView />;
}

function SharingView() {
  const t = useT();
  const { locale } = useI18n();
  const { v2 } = useUiVersion();
  const token = useToken();
  const qc = useQueryClient();
  const caps = useCapabilities();
  const { data: session } = useSession();
  const isAdmin = Boolean(session?.isAdmin);
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [extending, setExtending] = useState<ShareDetail | null>(null);

  // The licensed routes are drawn only when the document says they are mounted;
  // the note about the licence only when it says they are not. No document at all
  // draws neither: a button that may 404 is not offered, a note that may be wrong
  // is not written.
  const canGrant = caps.data?.features?.repo_sharing_grant?.available === true;
  const needsLicence = featureOff(caps.data, "repo_sharing_grant");

  // A global admin runs the installation, so is not told to ask an administrator,
  // and is sent to System status only where it can take a key (licenceHintKey).
  // Same query as the licence card there, so the two share it.
  const licenceRoutes = isAdmin && !featureOff(caps.data, "license");
  const licence = useQuery({
    queryKey: ["license"],
    queryFn: () => licenseApi.get(token!),
    enabled: !!token && licenceRoutes && needsLicence,
    retry: false,
  });
  const hint = licenceHintKey(isAdmin, licenceRoutes, licence.data?.managed_by_env);
  const licenceReason = hint
    ? t(hint, { variable: licence.data?.env_variable ?? "CELMIS_LICENSE_KEY" })
    : undefined;

  const list = useQuery({
    queryKey: ["sharing-shares"],
    queryFn: () => sharingApi.list(token!),
    enabled: !!token,
  });
  const shares = list.data ?? [];

  // Ended shares (expired, revoked) stay in the list, dimmed. The pill says which.
  const ended = (s: ShareSummary) => s.status !== "active";
  const dim = (s: ShareSummary, node: React.ReactNode) =>
    ended(s) ? <span className="opacity-60">{node}</span> : node;
  const never = t("sharing.neverRead");

  const columns: DataTableColumn<ShareSummary>[] = [
    {
      id: "repo", header: t("sharing.col.repo"), priority: 1, mono: true,
      cell: (s) => dim(s, <span className="break-all">{s.full_name || s.slug}</span>),
    },
    {
      id: "status", header: t("sharing.col.status"), priority: 2,
      cell: (s) => {
        const reason = s.status === "revoked" ? revokeReasonKey(s.revoke_reason) : null;
        return (
          <div className="space-y-0.5">
            <ShareStatusBadge status={s.status} />
            {reason && <div className="text-xs text-[var(--color-muted-foreground)]">{t(reason)}</div>}
          </div>
        );
      },
    },
    {
      id: "workspace", header: t("sharing.col.workspace"), priority: 3,
      cell: (s) => dim(s, s.grantee_name || s.grantee_workspace_id),
    },
    {
      id: "expires", header: t("sharing.col.expires"), priority: 4,
      cell: (s) => dim(s, formatDay(s.expires_at, locale)),
    },
    {
      id: "people", header: t("sharing.col.people"), priority: 5, numeric: true,
      cell: (s) => dim(s, t("sharing.people", { count: s.holders, max: s.max_people })),
    },
    {
      id: "ask", header: t("sharing.col.ask"), priority: 6,
      cell: (s) => dim(s, (
        <Tag>{s.allow_ask ? t("sharing.askOn") : t("sharing.askOff")}</Tag>
      )),
    },
    {
      id: "deny", header: t("sharing.col.deny"), priority: 7, numeric: true,
      cell: (s) => dim(s, s.deny_count),
    },
    {
      id: "lastUse", header: t("sharing.col.lastUse"), priority: 8,
      cell: (s) => dim(s, s.last_used_at ? minuteOf(s.last_used_at) : never),
    },
  ];

  const menu = (s: ShareSummary): RowMenuItem[] => [
    {
      id: "details", label: t("sharing.details"), icon: <Share2Icon aria-hidden />,
      onSelect: () => setSelected(s.share_id),
    },
    // An ended share cannot be extended, so "Share again" starts a new one
    // (the licensed dialog; the item is offered only where it works).
    ...(canGrant && s.status === "expired"
      ? [{
          id: "again", label: t("sharing.shareAgain"), icon: <RotateCwIcon aria-hidden />,
          onSelect: () => setCreating(true),
        }]
      : []),
  ];

  const shareButton = (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon aria-hidden />{t("sharing.create")}
    </Button>
  );

  const unlicensedAndEmpty = needsLicence && list.isSuccess && shares.length === 0;

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("sharing.title")}
        description={t("sharing.subtitle")}
        primary={canGrant && shares.length > 0 ? shareButton : undefined}
        tabs={!v2 ? <SectionTabs set="team" /> : undefined}
      />

      {needsLicence && !unlicensedAndEmpty && (
        <Callout tone="info" variant="soft">{t("sharing.licenceNeeded")}</Callout>
      )}

      {unlicensedAndEmpty ? (
        <LockedState
          variant="module"
          moduleName={t("sharing.title")}
          description={t("sharing.intro")}
          reason={licenceReason}
          action={hint === "sharing.licenceAddYourself" ? (
            <Link href="/admin/health" className={buttonVariants()}>{t("admin.health.heading")}</Link>
          ) : undefined}
          backHref="/admin/workspaces"
          backLabel={t("admin.workspaces.pageTitle")}
        />
      ) : (
        <DataTable
          label={t("sharing.listTitle")}
          columns={columns}
          rows={shares}
          rowId={(s) => s.share_id}
          rowLabel={(s) => `${s.full_name || s.slug} → ${s.grantee_name || s.grantee_workspace_id}`}
          onOpen={(s) => setSelected(s.share_id === selected ? null : s.share_id)}
          openId={selected}
          rowMenu={menu}
          loading={list.isLoading}
          error={list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : undefined}
          empty={(
            <EmptyState
              variant="first-use"
              title={t("sharing.empty")}
              description={t("sharing.emptyDescription")}
              action={canGrant ? shareButton : undefined}
            />
          )}
        />
      )}

      {selected && (
        <ShareDetailPanel
          key={selected}
          id={selected}
          canGrant={canGrant}
          onExtend={setExtending}
          onClose={() => setSelected(null)}
        />
      )}

      {canGrant && (
        <CreateShareDialog
          open={creating}
          onOpenChange={setCreating}
          onDone={(share) => setSelected(share.share_id)}
        />
      )}
      {canGrant && extending && (
        <ExtendShareDialog
          share={extending}
          open
          onOpenChange={(open) => { if (!open) setExtending(null); }}
          onDone={(updated) => {
            // The open panel shows the share as it was before it was extended.
            qc.setQueryData(["sharing-share", updated.share_id], updated);
            setExtending(null);
          }}
        />
      )}
    </PageShell>
  );
}
