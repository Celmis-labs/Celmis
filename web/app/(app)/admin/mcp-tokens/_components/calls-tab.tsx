"use client";

// Page-local: no shared component for this yet (the call log of the editor
// tokens, as a table with the two filters it always had).

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { mcpTokensApi, type McpCallRow } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { StatusPill } from "@/components/ui/status";
import { formatBytes, formatWhen } from "../../_instance/format";
import { useDebounced } from "../../_instance/use-debounced";
import { callPill, callStatusLabel } from "./token-logic";

export function CallsTab() {
  const { t, locale } = useI18n();
  const token = useToken();
  const [status, setStatus] = useState("");
  const [typed, setTyped] = useState("");
  const tool = useDebounced(typed.trim(), 250);
  const calls = useQuery({
    queryKey: ["mcp-calls", status, tool],
    queryFn: () => mcpTokensApi.calls(token!, { status: status || undefined, tool: tool || undefined }),
    enabled: !!token,
    placeholderData: (prev) => prev,
  });

  // Two identical calls in one second must not share a row id.
  const callIndex = useMemo(() => new Map((calls.data ?? []).map((c, i) => [c, i] as const)), [calls.data]);

  const filters: FilterDef[] = [
    {
      id: "status",
      label: t("mcpTokens.colStatus"),
      allLabel: t("mcpTokens.anyStatus"),
      value: status,
      options: ["ok", "denied", "error"].map((s) => ({ value: s, label: callStatusLabel(t, s) })),
      onChange: setStatus,
    },
  ];
  const columns: DataTableColumn<McpCallRow>[] = useMemo(() => [
    {
      id: "ts",
      header: t("mcpTokens.colTime"),
      priority: 2,
      className: "w-44",
      cell: (c) => <span className="text-[var(--color-muted-foreground)]">{formatWhen(c.ts, locale)}</span>,
    },
    { id: "user", header: t("mcpTokens.person"), priority: 4, mono: true, cell: (c) => c.user_id },
    { id: "tool", header: t("mcpTokens.colTool"), priority: 1, mono: true, cell: (c) => c.tool },
    {
      id: "repos",
      header: t("mcpTokens.repos"),
      priority: 5,
      cell: (c) => (
        <span className="flex min-w-0 max-w-[40ch] flex-wrap items-center gap-1">
          <span className="truncate" title={c.repos.join(", ")}>{c.repos.join(", ") || "—"}</span>
          {(c.shares ?? []).length > 0 && (
            <span className="inline-flex flex-wrap items-center gap-1 text-xs">
              <span className="rounded-sm bg-[var(--color-info-soft)] px-1.5 py-0.5">{t("mcpTokens.calls.shared")}</span>
              {(c.shares ?? []).join(", ")}
            </span>
          )}
        </span>
      ),
    },
    {
      id: "status",
      header: t("mcpTokens.colStatus"),
      priority: 3,
      className: "w-32",
      cell: (c) => <StatusPill status={callPill(c.status)} icon label={callStatusLabel(t, c.status)} />,
    },
    {
      id: "size",
      header: t("mcpTokens.colSize"),
      priority: 6,
      numeric: true,
      className: "w-28",
      cell: (c) => formatBytes(c.result_bytes, locale),
    },
    {
      id: "ms",
      header: t("mcpTokens.colDuration"),
      priority: 7,
      numeric: true,
      className: "w-28",
      cell: (c) => `${c.duration_ms} ms`,
    },
  ], [t, locale]);

  return (
    <div className="space-y-3">
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcpTokens.callsHint")}</p>
      <FilterBar
        search={{ value: typed, onChange: setTyped, placeholder: t("mcpTokens.toolFilter"), shortcut: false }}
        filters={filters}
        onClearAll={() => { setStatus(""); setTyped(""); }}
      />
      <DataTable
        label={t("mcpTokens.callsTitle")}
        columns={columns}
        rows={calls.data ?? []}
        rowId={(c) => `${c.ts}-${c.token_id ?? ""}-${c.user_id}-${c.tool}-${c.result_bytes}-${c.duration_ms}-${callIndex.get(c) ?? 0}`}
        rowLabel={(c) => c.tool}
        cardMeta={(c) => `${formatWhen(c.ts, locale)} · ${c.user_id}`}
        loading={calls.isLoading}
        filtered={Boolean(status || tool)}
        empty={<EmptyState variant="compact" title={t("mcpTokens.noCalls")} />}
        error={calls.isError && !calls.data
          ? <ErrorState error={calls.error} onRetry={() => calls.refetch()} retrying={calls.isFetching} />
          : undefined}
      />
    </div>
  );
}
