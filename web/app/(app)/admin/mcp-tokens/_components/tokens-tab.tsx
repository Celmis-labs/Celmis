"use client";

// Page-local: no shared component for this yet (the list of issued editor
// tokens: filters, table, row menu, and the side panel for one token).

import { useMemo, useState } from "react";
import { useMutation, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { toast } from "sonner";

import { adminUsersApi, mcpTokensApi, type McpTokenRow } from "@/lib/api";
import { heldBy } from "@/lib/sharing";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { StatusPill } from "@/components/ui/status";
import { formatDay, sentenceCase } from "../../_instance/format";
import { useSearchBox } from "../../_instance/use-search-box";
import { TokenPanel } from "./token-panel";
import { filterTokens, previewList, tokenPill } from "./token-logic";

const SCHEMA = { q: {}, workspace: {}, state: {} } as const;

export function TokensTab({
  list, onIssue,
}: {
  list: UseQueryResult<McpTokenRow[]>;
  onIssue: () => void;
}) {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const { values, set, clear } = useUrlFilters(SCHEMA);
  const [openId, setOpenId] = useUrlParam("open");
  const [editFirst, setEditFirst] = useState(false);
  const [box, onType] = useSearchBox(values.q as string, (v) => set({ q: v }));

  const workspaces = useQuery({
    queryKey: ["mcp-token-workspaces"],
    queryFn: () => adminUsersApi.workspaces(token!),
    enabled: !!token,
  });
  const wsName = useMemo(
    () => new Map((workspaces.data ?? []).map((w) => [w.id, w.name])),
    [workspaces.data],
  );

  const revoke = useMutation({
    mutationFn: (id: string) => mcpTokensApi.revoke(token!, id),
    onSuccess: () => {
      toast.success(t("mcpTokens.revoked"));
      qc.invalidateQueries({ queryKey: ["mcp-tokens"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const askRevoke = async (row: McpTokenRow) => {
    const ok = await confirm({
      title: t("mcpTokens.revokeTitle"),
      description: t("mcpTokens.revokeBody", { user: row.user_email || row.user_id }),
      subject: row.user_email || row.user_id,
      confirmLabel: t("mcpTokens.revoke"),
      danger: true,
    });
    if (ok) revoke.mutate(row.id);
  };

  const all = useMemo(() => list.data ?? [], [list.data]);
  const q = values.q as string;
  const workspace = values.workspace as string;
  const state = values.state as string;
  const rows = useMemo(() => filterTokens(all, { q, workspace, state }), [all, q, workspace, state]);
  const filtered = Boolean(q || workspace || state);
  const workspaceIds = [...new Set(all.map((r) => r.workspace_id))];

  const filters: FilterDef[] = [
    {
      id: "workspace",
      label: t("mcpTokens.workspace"),
      value: workspace,
      options: workspaceIds.map((id) => ({ value: id, label: wsName.get(id) ?? id })),
      onChange: (v) => set({ workspace: v }),
    },
    {
      id: "state",
      label: t("admin.users.colState"),
      value: state,
      options: ["active", "expired", "revoked"].map((s) => ({
        value: s, label: sentenceCase(t(`mcpTokens.status.${s}`), locale),
      })),
      onChange: (v) => set({ state: v }),
    },
  ];

  const columns: DataTableColumn<McpTokenRow>[] = [
    {
      id: "person",
      header: t("mcpTokens.person"),
      priority: 1,
      cell: (r) => (
        <div className="min-w-0">
          <div className="truncate font-medium">{r.user_email || r.user_id}</div>
          {r.allow_write && (
            <div className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.canWrite")}</div>
          )}
        </div>
      ),
    },
    {
      id: "workspace",
      header: t("mcpTokens.workspace"),
      priority: 4,
      className: "w-40",
      cell: (r) => <span className="block truncate">{wsName.get(r.workspace_id) ?? "—"}</span>,
    },
    {
      id: "repos",
      header: t("mcpTokens.repos"),
      priority: 3,
      cell: (r) => {
        const shared = (r.shares ?? []).length;
        const { shown, more } = previewList(r.repos, 2);
        return r.repos.length === 0 && shared === 0 ? "—" : (
          <span className="flex min-w-0 max-w-[40ch] flex-wrap items-center gap-1">
            {shown.map((e) => (
              <code key={e} className="max-w-[16ch] truncate rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 font-mono text-xs" title={e}>{e}</code>
            ))}
            {more > 0 && <span className="text-xs text-[var(--color-muted-foreground)]">+{more}</span>}
            {shared > 0 && (
              <span className="rounded-sm bg-[var(--color-info-soft)] px-1.5 py-0.5 text-xs">
                {t("mcpTokens.shared.chip", { count: shared })}
              </span>
            )}
          </span>
        );
      },
    },
    {
      id: "expires",
      header: t("mcpTokens.colExpires"),
      priority: 5,
      className: "w-36",
      cell: (r) => <span className="text-[var(--color-muted-foreground)]">{formatDay(r.expires_at, locale)}</span>,
    },
    {
      id: "state",
      header: t("admin.users.colState"),
      priority: 2,
      className: "w-36",
      cell: (r) => (
        <StatusPill status={tokenPill(r.status)} icon label={sentenceCase(t(`mcpTokens.status.${r.status}`), locale)} />
      ),
    },
    {
      id: "last",
      header: t("mcpTokens.colLastUsed"),
      priority: 6,
      className: "w-36",
      cell: (r) => (
        <span className="text-[var(--color-muted-foreground)]">
          {r.last_used_at ? formatDay(r.last_used_at, locale) : t("mcpTokens.neverUsed")}
        </span>
      ),
    },
  ];

  const open = (r: McpTokenRow, edit = false) => {
    setEditFirst(edit);
    setOpenId(r.id);
  };
  const rowMenu = (r: McpTokenRow): RowMenuItem[] => [
    { id: "open", label: t("ui.data.detail.title"), onSelect: () => open(r) },
    ...(r.status === "active"
      ? [
          { id: "edit", label: t("mcpTokens.editRepos"), onSelect: () => open(r, true) },
          { id: "revoke", label: t("mcpTokens.revoke"), destructive: true, separatorBefore: true, onSelect: () => void askRevoke(r) },
        ]
      : []),
  ];

  const current = openId ? (all.find((r) => r.id === openId) ?? null) : null;
  const at = current ? rows.findIndex((r) => r.id === current.id) : -1;

  return (
    <div className="space-y-3">
      <FilterBar
        search={{ value: box, onChange: onType, placeholder: t("mcpTokens.personSearch") }}
        filters={filters}
        onClearAll={clear}
      />
      <DataTable
        label={t("mcpTokens.listTitle")}
        columns={columns}
        rows={rows}
        rowId={(r) => r.id}
        rowLabel={(r) => r.user_email || r.user_id}
        onOpen={(r) => open(r)}
        openId={openId}
        rowMenu={rowMenu}
        cardMeta={(r) => `${wsName.get(r.workspace_id) ?? ""} · ${formatDay(r.expires_at, locale)}`}
        loading={list.isLoading}
        filtered={filtered}
        empty={
          <EmptyState
            variant="first-use"
            title={t("mcpTokens.empty")}
            description={t("mcpTokens.emptyHint")}
            action={<Button onClick={onIssue}>{t("mcpTokens.issueTitle")}</Button>}
          />
        }
        filteredEmpty={<EmptyState variant="compact" title={t("mcpTokens.noMatch")} onClearFilters={clear} />}
        error={list.isError && !list.data
          ? <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
          : undefined}
      />
      <TokenPanel
        row={current}
        workspaceName={current ? (wsName.get(current.workspace_id) ?? "") : ""}
        held={current ? heldBy(all, current.user_id, current.workspace_id) : new Set()}
        startEditing={editFirst}
        onClose={() => setOpenId(null)}
        onRevoke={(r) => void askRevoke(r)}
        onPrevious={at > 0 ? () => open(rows[at - 1]) : undefined}
        onNext={at >= 0 && at < rows.length - 1 ? () => open(rows[at + 1]) : undefined}
      />
      {dialog}
    </div>
  );
}
