"use client";

// Page-local: no shared component for this yet (the repositories other
// workspaces share with a workspace, as its superadmin sees them).

/**
 * The repositories other workspaces share with a workspace, as its superadmin sees
 * them: who gave them, until when, whether questions are allowed, how many of the
 * owner's places are taken, and who holds them. Ending one here is the superadmin's
 * way to stop a share on the platform's side; the owner's own page is
 * /admin/sharing. The receiving workspace's other administrators never see this
 * tab (the page is the superadmin's) and are not told about shares at all.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { adminUsersApi, mcpTokensApi, sharingApi, workspacesApi, type McpShare } from "@/lib/api";
import { dayOf } from "@/lib/sharing";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { type PickerOption } from "@/lib/pickers";
import { Combobox } from "@/components/combobox";
import { PersonCell } from "@/components/sharing/share-detail";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { SidePanel } from "@/components/ui/side-panel";

export function SharedTab() {
  const { t } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [holdersOf, setHoldersOf] = useState<McpShare | null>(null);
  const me = useQuery({
    queryKey: ["workspaces-me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  const workspaces = useQuery({
    queryKey: ["mcp-token-workspaces"],
    queryFn: () => adminUsersApi.workspaces(token!),
    enabled: !!token,
  });
  const [chosen, setChosen] = useState<PickerOption | null>(null);
  const workspaceOptions: PickerOption[] = useMemo(
    () => (workspaces.data ?? []).map((w) => ({
      value: w.id, label: w.name,
      hint: w.kind === "personal" ? t("mcpTokens.workspacePersonal") : w.slug,
      keywords: [w.slug],
    })),
    [workspaces.data, t],
  );
  // The workspace the superadmin is in unless they pick another one.
  const active = workspaceOptions.find((o) => o.value === me.data?.active_id) ?? null;
  const shown = chosen ?? active;
  const workspace = shown?.value ?? me.data?.active_id ?? "";
  const workspaceName = shown?.label ?? workspace;
  const shares = useQuery({
    queryKey: ["mcp-shares", workspace],
    queryFn: () => mcpTokensApi.shares(token!, workspace),
    enabled: !!token && !!workspace,
  });
  const revoke = useMutation({
    mutationFn: (id: string) => sharingApi.revoke(token!, id),
    onSuccess: () => {
      toast.success(t("sharing.revoked"));
      qc.invalidateQueries({ queryKey: ["mcp-shares"] });
      qc.invalidateQueries({ queryKey: ["mcp-tokens"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const askRevoke = async (s: McpShare) => {
    const ok = await confirm({
      title: t("sharing.revoke"),
      description: t("sharing.revokeConfirm", {
        repo: s.full_name || s.slug, workspace: workspaceName,
      }),
      confirmLabel: t("sharing.revoke"),
      danger: true,
    });
    if (ok) revoke.mutate(s.share_id);
  };

  const columns: DataTableColumn<McpShare>[] = [
    {
      id: "repo",
      header: t("mcpTokens.repos"),
      priority: 1,
      cell: (s) => <code className="block truncate font-mono text-xs">{s.full_name || s.slug}</code>,
    },
    {
      id: "from",
      header: t("mcpTokens.colFrom"),
      priority: 2,
      cell: (s) => s.owner_name,
    },
    {
      id: "until",
      header: t("mcpTokens.colUntil"),
      priority: 3,
      className: "w-36",
      cell: (s) => <span className="text-[var(--color-muted-foreground)]">{dayOf(s.expires_at)}</span>,
    },
    {
      id: "ask",
      header: t("mcpTokens.colQa"),
      priority: 5,
      className: "w-40",
      cell: (s) => (
        <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">
          {s.allow_ask ? t("mcpTokens.shared.askOn") : t("mcpTokens.shared.askOff")}
        </span>
      ),
    },
    {
      id: "places",
      header: t("mcpTokens.colPlaces"),
      priority: 4,
      cell: (s) => (
        <span className="text-[var(--color-muted-foreground)]">
          {t("mcpTokens.shared.places", { count: s.holders, max: s.max_people })}
          {s.deny_count > 0 && ` · ${t("mcpTokens.shared.hidden", { count: s.deny_count })}`}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-3">
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcpTokens.shared.hint")}</p>
      <div className="max-w-xs">
        <Field label={t("mcpTokens.workspace")}>
          {(p) => (
            <Combobox id={p.id} options={workspaceOptions} selected={shown}
                      onSelect={setChosen} loading={workspaces.isLoading}
                      placeholder={t("mcpTokens.workspacePick")}
                      emptyText={t("mcpTokens.workspaceNone")} clearLabel={t("mcpTokens.clear")}
                      moreText={(n) => t("mcpTokens.moreMatches", { count: String(n) })} />
          )}
        </Field>
      </div>
      <Callout variant="soft" tone="info">{t("mcpTokens.shared.untrusted")}</Callout>
      <DataTable
        label={t("mcpTokens.shared.title")}
        columns={columns}
        rows={shares.data ?? []}
        rowId={(s) => s.share_id}
        rowLabel={(s) => s.full_name || s.slug}
        onOpen={setHoldersOf}
        openId={holdersOf?.share_id}
        cardMeta={(s) => t("mcpTokens.shared.from", { name: s.owner_name })}
        rowMenu={(s) => [
          { id: "holders", label: t("sharing.detail.holders"), onSelect: () => setHoldersOf(s) },
          {
            id: "revoke", label: t("sharing.revoke"), destructive: true, separatorBefore: true,
            disabled: revoke.isPending, onSelect: () => void askRevoke(s),
          },
        ]}
        loading={shares.isLoading || (!workspace && me.isLoading)}
        empty={<EmptyState variant="compact" title={t("mcpTokens.shared.none")} />}
        error={shares.isError
          ? <ErrorState error={shares.error} onRetry={() => shares.refetch()} retrying={shares.isFetching} />
          : undefined}
      />
      <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.shared.audit")}</p>
      <HoldersPanel share={holdersOf} onClose={() => setHoldersOf(null)} />
      {dialog}
    </div>
  );
}

function HoldersPanel({ share, onClose }: { share: McpShare | null; onClose: () => void }) {
  const { t } = useI18n();
  const token = useToken();
  // The people who hold it, by name: asked for only when the panel is opened.
  const people = useQuery({
    queryKey: ["sharing-share", share?.share_id],
    queryFn: () => sharingApi.get(token!, share!.share_id),
    enabled: !!token && !!share,
  });
  return (
    <SidePanel
      open={share !== null}
      onClose={onClose}
      title={share ? share.full_name || share.slug : t("sharing.detail.holders")}
      state={people.isLoading ? "loading" : people.isError ? "error" : "ready"}
      errorContent={<ErrorState error={people.error} onRetry={() => people.refetch()} retrying={people.isFetching} />}
    >
      {share && people.data && (
        <div className="space-y-3">
          <h3 className="text-sm font-semibold">{t("sharing.detail.holders")}</h3>
          {people.data.people.length === 0 && (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("sharing.detail.noHolders")}</p>
          )}
          {people.data.people.map((p) => (
            <div key={p.user_id} className="flex items-center gap-3">
              <div className="min-w-0 flex-1"><PersonCell person={p} /></div>
              <span className="text-xs text-[var(--color-muted-foreground)]">
                {t("sharing.holder.tokens")}: {p.tokens}
              </span>
            </div>
          ))}
        </div>
      )}
    </SidePanel>
  );
}
