"use client";

import * as React from "react";

import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * ChartTable: the numbers of a chart as a table, under the chart, closed
 * until asked for. Every chart of an Insights page ends in one, so anyone who
 * would rather not read bars and lines has the same figures in rows.
 *
 *   head     the column names: what each row is, then each figure. Real
 *            <th scope="col"> cells in a <thead>, so a screen reader names
 *            the column of every cell
 *   rows     one array per row; the first cell names the row (a date, a
 *            severity), the others are figures, right-aligned and tabular
 *
 * The toggle says what it will do: "Show as table" while closed, "Hide
 * table" while open.
 */
export function ChartTable({ head, rows, className }: {
  head: readonly string[];
  rows: ReadonlyArray<ReadonlyArray<React.ReactNode>>;
  className?: string;
}) {
  const t = useT();
  const [open, setOpen] = React.useState(false);
  return (
    <details
      data-chart-table
      className={cn("mt-2 text-xs", className)}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="w-fit cursor-pointer rounded text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
        {t(open ? "analytics.tableHide" : "analytics.tableView")}
      </summary>
      <Table className="mt-2 text-xs">
        <THead>
          <TR>
            {head.map((h, i) => (
              <TH key={`${i}:${h}`} scope="col" className={cn("h-7", i > 0 && "text-right")}>{h}</TH>
            ))}
          </TR>
        </THead>
        <TBody>
          {/* Index keys: a first column of formatted dates or times can repeat. */}
          {rows.map((r, ri) => (
            <TR key={ri}>
              {r.map((c, i) => (
                <TD key={i} className={cn("py-0.5", i > 0 && "text-right tabular-nums")}>{c}</TD>
              ))}
            </TR>
          ))}
        </TBody>
      </Table>
    </details>
  );
}
