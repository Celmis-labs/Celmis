"use client";

import type { LucideIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * A few nodes and the lines between them: the product's picture of code as a
 * graph, drawn small and quiet. Token colours only (`currentColor` is the
 * border tone, nodes take the primary at low strength), no animation, and it
 * never sits behind text. Decorative: `aria-hidden`.
 */
export function GraphMotif({ className }: { className?: string }) {
  const edges: Array<[number, number, number, number]> = [
    [20, 54, 52, 22], [52, 22, 98, 40], [52, 22, 74, 8], [98, 40, 124, 68],
    [20, 54, 58, 74], [58, 74, 98, 40], [58, 74, 90, 96],
  ];
  const nodes: Array<[number, number, number, boolean]> = [
    [20, 54, 4, false], [52, 22, 6, true], [98, 40, 5, false], [74, 8, 3.5, false],
    [124, 68, 4, false], [58, 74, 5, false], [90, 96, 3.5, false],
  ];
  return (
    <svg
      aria-hidden
      focusable="false"
      viewBox="0 0 144 104"
      className={cn("h-24 w-36 text-[var(--color-border-strong)]", className)}
    >
      {edges.map(([x1, y1, x2, y2], i) => (
        <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" />
      ))}
      {nodes.map(([cx, cy, r, lit], i) => (
        <circle
          key={i}
          cx={cx}
          cy={cy}
          r={r}
          fill={lit ? "var(--color-primary)" : "var(--color-card)"}
          fillOpacity={lit ? 0.9 : 1}
          stroke={lit ? "var(--color-primary)" : "currentColor"}
          strokeWidth="1.25"
        />
      ))}
    </svg>
  );
}

/**
 * "Nothing here yet", said usefully: what this place will hold, and the one
 * thing to do about it.
 *
 *   variant "default"    the original: an icon on a soft tile. Unchanged.
 *   variant "first-use"  nothing has ever been here: the graph motif, a
 *                        heading, one sentence, at most one action. A centred
 *                        block, 420px at most.
 *   variant "compact"    a filter or a search matched nothing: one line, no
 *                        motif, and, when `onClearFilters` is given, a
 *                        "Clear filters" button.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  children,
  className,
  variant = "default",
  onClearFilters,
}: {
  icon?: LucideIcon;
  title: string;
  description?: React.ReactNode;
  action?: React.ReactNode;
  /** Extra guidance under the description (a setup hint, a link). */
  children?: React.ReactNode;
  className?: string;
  variant?: "default" | "first-use" | "compact";
  /** `compact` only: shows "Clear filters" and calls this when it is pressed. */
  onClearFilters?: () => void;
}) {
  const t = useT();

  if (variant === "compact") {
    return (
      <div
        data-state="empty-compact"
        className={cn(
          "flex flex-wrap items-center justify-center gap-x-3 gap-y-1 px-4 py-6 text-center text-sm text-[var(--color-muted-foreground)]",
          className,
        )}
      >
        {/* What a filter or a search found is news to a screen reader user,
            who cannot see the table empty. */}
        <span role="status">{title}</span>
        {onClearFilters && (
          <Button type="button" variant="ghost" size="xs" onClick={onClearFilters}>
            {t("ui.frame.empty.clearFilters")}
          </Button>
        )}
      </div>
    );
  }

  if (variant === "first-use") {
    return (
      <div
        data-state="empty-first-use"
        className={cn("mx-auto flex w-full max-w-[420px] flex-col items-center gap-3 px-4 py-12 text-center", className)}
      >
        <GraphMotif />
        <div className="space-y-1.5">
          <div role="heading" aria-level={2} className="text-base font-semibold tracking-tight text-[var(--color-foreground)]">
            {title}
          </div>
          {description && (
            <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">{description}</p>
          )}
        </div>
        {children}
        {action && <div className="mt-1 flex flex-wrap justify-center gap-2">{action}</div>}
      </div>
    );
  }

  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 px-4 py-12 text-center", className)}>
      {Icon && (
        <span className="grid size-11 place-items-center rounded-xl border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)] shadow-[var(--shadow-xs)]">
          <Icon aria-hidden className="size-5" />
        </span>
      )}
      <div className="space-y-1">
        <div className="text-sm font-semibold text-[var(--color-foreground)]">{title}</div>
        {description && (
          <p className="mx-auto max-w-md text-sm leading-relaxed text-[var(--color-muted-foreground)]">
            {description}
          </p>
        )}
      </div>
      {children}
      {action && <div className="mt-1 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}
