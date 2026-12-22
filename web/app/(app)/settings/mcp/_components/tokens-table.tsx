// Page-local: no shared component for this yet.
"use client";

import { useState } from "react";
import { ChevronRightIcon } from "lucide-react";

import {
  formatDay, splitTokens, tokenName, tokenRepoCount, tokenState, type TokenState,
} from "@/components/editor-access-logic";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { type McpTokenRow } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** The pill's colour is never the only signal: each carries its word. */
const PILL: Record<TokenState, { status: RunStatus; labelKey: string }> = {
  active: { status: "success", labelKey: "sharing.status.active" },
  expired: { status: "stale", labelKey: "sharing.status.expired" },
  revoked: { status: "skipped", labelKey: "sharing.status.revoked" },
};

/** The person's own tokens: what each reaches and until when, never a value.
 *  Live ones first; ended ones (expired, revoked) folded under "Expired (n)". */
export function TokensTable({
  rows, loading, onRevoke, revoking,
}: {
  rows: readonly McpTokenRow[];
  loading: boolean;
  onRevoke: (id: string) => void;
  revoking: boolean;
}) {
  const t = useT();
  const { locale } = useI18n();
  const [showEnded, setShowEnded] = useState(false);
  const { confirm, dialog } = useConfirm();
  const { live, ended } = splitTokens(rows);

  const columns: DataTableColumn<McpTokenRow>[] = [
    {
      id: "token",
      header: t("mcp.editor.colToken"),
      priority: 1,
      cell: (row) => (
        <>
          <span className="font-medium">{tokenName(row)}</span>
          {/* A token that reads shared repositories is not shown as if it read only its own. */}
          {(row.shares ?? []).length > 0 && (
            <Badge variant="info" className="ml-2">
              {t("mcpTokens.shared.chip", { count: (row.shares ?? []).length })}
            </Badge>
          )}
        </>
      ),
    },
    {
      id: "state",
      header: t("mcp.editor.colState"),
      priority: 2,
      cell: (r) => {
        const pill = PILL[tokenState(r)];
        return <StatusPill status={pill.status} label={t(pill.labelKey)} />;
      },
    },
    {
      id: "repos",
      header: t("mcp.editor.colRepos"),
      numeric: true,
      priority: 3,
      mono: true,
      cell: (r) => String(tokenRepoCount(r)),
    },
    {
      id: "expires",
      header: t("mcp.editor.colExpires"),
      priority: 4,
      mono: true,
      cell: (r) => formatDay(r.expires_at, locale),
    },
  ];

  /** Repositories other workspaces share that the token lists: by name, who gives
   *  them and until when. */
  const detail = (r: McpTokenRow) => {
    const shares = r.shares ?? [];
    if (shares.length === 0) return null;
    return (
      <ul className="space-y-0.5">
        {shares.map((sh) => (
          <li key={sh.share_id} className="break-words">
            <code>{sh.slug}</code>{" · "}
            {t("mcpTokens.shared.from", { name: sh.owner_name })}{" · "}
            {t("mcpTokens.shared.until", { date: formatDay(sh.expires_at, locale) })}
          </li>
        ))}
      </ul>
    );
  };

  const menu = (r: McpTokenRow) =>
    tokenState(r) !== "active"
      ? []
      : [{
          id: "revoke",
          label: t("mcp.revoke"),
          destructive: true,
          disabled: revoking,
          onSelect: async () => {
            if (await confirm({
              title: t("mcp.editor.revokeTokenTitle"),
              description: t("mcp.editor.revokeTokenBody"),
              subject: tokenName(r),
              confirmLabel: t("mcp.revoke"),
              danger: true,
            })) onRevoke(r.id);
          },
        }];

  return (
    <div className="space-y-3">
      <DataTable
        label={t("mcp.editor.tokensTitle")}
        columns={columns}
        rows={live}
        rowId={(r) => r.id}
        rowLabel={tokenName}
        rowDetail={detail}
        rowMenu={menu}
        loading={loading}
        empty={<EmptyState variant="compact" title={t("mcp.noTokens")} />}
      />
      {ended.length > 0 && (
        <div className="space-y-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={showEnded}
            onClick={() => setShowEnded((v) => !v)}
          >
            <ChevronRightIcon aria-hidden className={cn("transition-transform", showEnded && "rotate-90")} />
            {t("mcp.editor.endedToggle", { count: ended.length })}
          </Button>
          {showEnded && (
            <DataTable
              label={t("mcp.editor.endedToggle", { count: ended.length })}
              columns={columns}
              rows={ended}
              rowId={(r) => r.id}
              rowLabel={tokenName}
              rowDetail={detail}
              // Not dimmed: the State column's pill already says expired or
              // revoked, and faded muted text fell below 4.5:1.
            />
          )}
        </div>
      )}
      {dialog}
    </div>
  );
}
