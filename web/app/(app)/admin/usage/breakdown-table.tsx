"use client";

/**
 * One breakdown as a DataTable: calls, tokens in and out, cached, cost and
 * the share of the window, because a column of numbers with no denominator
 * makes the reader do the arithmetic the page could have done.
 *
 * In a breakdown whose dimension is also a filter, a row is the way in:
 * clicking it (or Enter on it) pins that value as a filter for the whole
 * page, and clicking it again takes it off. On a phone each row is two
 * lines: the name and the cost, then calls and tokens.
 */

import type { SpendGroupRow, SpendSummary } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";

import type { RowMeta } from "./usage-labels";
import { NULL_KEY, shareBasis, shareOf, type FilterKey } from "./usage-logic";
import { useUsageFormat } from "./use-usage-view";

export function BreakdownTable({
  label, rows, summary, loading, filterKey, active, onPick, labelFor, nullHintKey, error,
}: {
  label: string;
  rows: SpendGroupRow[];
  summary: SpendSummary | undefined;
  loading: boolean;
  filterKey?: FilterKey;
  /** The value of `filterKey` the page is filtered by. */
  active?: string;
  onPick?: (key: FilterKey, value: string) => void;
  labelFor?: (key: string) => RowMeta;
  nullHintKey?: string;
  error?: React.ReactNode;
}) {
  const t = useT();
  const f = useUsageFormat();
  // A label the server resolved wins over the raw key: a uuid in a column
  // headed "Who asked" answers nobody's question.
  const meta = (r: SpendGroupRow): RowMeta => labelFor?.(r.key) ?? { label: r.label || r.key };
  const pct = (r: SpendGroupRow) => (summary ? shareOf(r, summary) : 0);
  const basis = summary ? shareBasis(summary) : "cost";
  const clickable = Boolean(filterKey && onPick);
  const cost = f.usdColumn(rows.map((r) => r.cost_usd));

  const columns: DataTableColumn<SpendGroupRow>[] = [
    {
      id: "name",
      header: t("admin.usage.colName"),
      priority: 1,
      className: "max-w-md",
      cell: (r) => {
        const m = meta(r);
        return (
          <div className="min-w-0">
            <div className="flex min-w-0 items-center gap-1.5">
              <span className="truncate font-medium">{m.label}</span>
              {active === r.key && <Badge variant="brand">{t("admin.usage.filterActive")}</Badge>}
              {/* The phone layout's first line is the name and the cost. */}
              <span className="ml-auto shrink-0 font-medium tabular-nums md:hidden">{cost(r.cost_usd)}</span>
            </div>
            {m.hint && <div className="mt-0.5 truncate text-xs text-[var(--color-muted-foreground)]">{m.hint}</div>}
          </div>
        );
      },
    },
    { id: "calls", header: t("admin.usage.colCalls"), numeric: true, cards: "hide", cell: (r) => f.int(r.calls) },
    { id: "in", header: t("admin.usage.colTokensIn"), numeric: true, cards: "hide", cell: (r) => f.int(r.tokens_in) },
    { id: "out", header: t("admin.usage.colTokensOut"), numeric: true, cards: "hide", cell: (r) => f.int(r.tokens_out) },
    {
      id: "cached", header: t("admin.usage.colCached"), numeric: true, cards: "hide",
      cell: (r) => (
        <span className="text-[var(--color-muted-foreground)]">
          {r.cached_tokens_in > 0 ? f.int(r.cached_tokens_in) : "—"}
        </span>
      ),
    },
    {
      id: "cost", header: t("admin.usage.colCost"), numeric: true, cards: "hide",
      cell: (r) => <span className="font-medium">{cost(r.cost_usd)}</span>,
    },
    {
      id: "share",
      header: (
        <span title={t(basis === "cost" ? "admin.usage.shareOfCost"
          : basis === "tokens" ? "admin.usage.shareOfTokens" : "admin.usage.shareOfCalls")}>
          {t("admin.usage.colShare")}
        </span>
      ),
      label: t("admin.usage.colShare"),
      numeric: true,
      cards: "hide",
      className: "w-36",
      cell: (r) => {
        const p = pct(r);
        return (
          <span className="inline-flex items-center justify-end gap-2">
            <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-[var(--color-muted)]">
              <span
                className="block h-full rounded-full bg-[var(--color-primary)]"
                style={{ width: `${Math.min(Math.max(p, 1), 100)}%` }}
              />
            </span>
            <span className="w-12 font-medium">{f.share(p)}</span>
          </span>
        );
      },
    },
  ];

  const hasNullRow = rows.some((r) => r.key === NULL_KEY);

  return (
    <div className="space-y-2">
      <DataTable
        label={label}
        columns={columns}
        rows={rows}
        rowId={(r) => r.key}
        rowLabel={(r) => meta(r).label}
        onOpen={clickable ? (r) => {
          // A "—" row is a NULL in the ledger, not a value to filter by.
          if (r.key !== NULL_KEY) onPick!(filterKey!, r.key);
        } : undefined}
        openId={active ?? null}
        cardMeta={(r) => (
          <span className="tabular-nums">
            {t("admin.usage.cardLine", {
              calls: f.int(r.calls), tin: f.int(r.tokens_in), tout: f.int(r.tokens_out),
            })}
          </span>
        )}
        loading={loading}
        error={error}
        empty={<EmptyState variant="compact" title={t("admin.usage.breakdownEmpty")} />}
      />
      {hasNullRow && (
        // The explanation matches the column: under "By user" the empty row
        // means nobody was recorded, a different fact from "no repository".
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t(nullHintKey ?? "admin.usage.nullRowHint")}
        </p>
      )}
    </div>
  );
}
