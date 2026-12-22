"use client";

import * as React from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";

export type StatTone = "neutral" | "success" | "warning" | "danger" | "info";

/** Colours the status word and its icon, never the numeral: the number has
 *  the same ink on every tile, and the meaning is in the word and the shape. */
const TONE: Record<StatTone, string> = {
  neutral: "text-[var(--color-muted-foreground)]",
  success: "text-[var(--color-success)]",
  warning: "text-[var(--color-warning)]",
  danger: "text-[var(--color-destructive)]",
  info: "text-[var(--color-info)]",
};

/**
 * One number that summarises a list and, when pressed, filters it.
 *
 *   label    what is counted, in the small caps style of a table head
 *   value    in display size with tabular mono digits; `—` while loading
 *   note     a caption under it ("estimate")
 *   status   an icon and a word ("3 need you" with a hand), tinted by `tone`
 *   stale    the figure is older than the page: says so in words
 *
 * With `onPress` the tile is a button: `aria-pressed`, the selected look
 * while pressed. Without it, a plain block.
 */
export function StatTile({
  label,
  value,
  note,
  status,
  tone = "neutral",
  loading = false,
  stale = false,
  pressed,
  onPress,
  className,
}: {
  label: string;
  value: React.ReactNode;
  note?: React.ReactNode;
  status?: { icon: LucideIcon; word: string };
  tone?: StatTone;
  loading?: boolean;
  stale?: boolean;
  /** Only with `onPress`. */
  pressed?: boolean;
  onPress?: () => void;
  className?: string;
}) {
  const t = useT();
  const StatusIcon = status?.icon;
  const body = (
    <>
      <span className="flex items-center justify-between gap-2">
        <span className="text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">{label}</span>
        {stale && !loading && (
          <span className="text-2xs text-[var(--color-muted-foreground)]">{t("ui.data.stat.stale")}</span>
        )}
      </span>
      <span className="mt-1 block font-mono text-2xl font-semibold leading-8 tabular-nums text-[var(--color-foreground)]">
        {loading ? (
          <>
            <span aria-hidden>—</span>
            <span className="sr-only">{t("ui.data.stat.loading")}</span>
          </>
        ) : (
          value
        )}
      </span>
      {(status || note) && (
        <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
          {status && StatusIcon && !loading && (
            <span className={cn("inline-flex items-center gap-1 font-medium", TONE[tone])}>
              <StatusIcon aria-hidden className="size-3.5 shrink-0" />
              {status.word}
            </span>
          )}
          {note && <span className="text-[var(--color-muted-foreground)]">{note}</span>}
        </span>
      )}
    </>
  );

  const base =
    "block min-w-0 rounded-xl border p-4 text-left shadow-[var(--shadow-xs)]";

  if (onPress) {
    return (
      <button
        type="button"
        aria-pressed={pressed ?? false}
        onClick={onPress}
        className={cn(
          base,
          "w-full transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
          pressed
            ? "border-[var(--color-border-strong)] bg-[var(--color-selected)]"
            : "border-[var(--color-border)] bg-[var(--color-card)] hover:bg-[var(--color-accent)]",
          className,
        )}
      >
        {body}
      </button>
    );
  }
  return <div className={cn(base, "border-[var(--color-border)] bg-[var(--color-card)]", className)}>{body}</div>;
}

/** Up to four tiles in a row (two on a phone); a fifth is not drawn, because
 *  a row of five is a table with the borders drawn in. */
export function StatTileGrid({ children, className }: { children: React.ReactNode; className?: string }) {
  const tiles = React.Children.toArray(children).slice(0, 4);
  const cols = ["", "lg:grid-cols-1", "lg:grid-cols-2", "lg:grid-cols-3", "lg:grid-cols-4"][tiles.length] ?? "lg:grid-cols-4";
  return <div className={cn("grid grid-cols-2 gap-4", cols, className)}>{tiles}</div>;
}
