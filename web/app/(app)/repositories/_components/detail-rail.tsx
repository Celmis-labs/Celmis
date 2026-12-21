// Page-local until the shared DetailRail and KeyValueList (F2) land; replace then.

import { cn } from "@/lib/utils";

export type KeyValue = {
  key: string;
  /** A string, or any node (a pill, a link). */
  value: React.ReactNode;
  /** Identifiers and shas are set in the mono face. */
  mono?: boolean;
};

/** Rows of a muted key and its value, the keys aligned on one column. */
export function KeyValueList({ items, className }: { items: KeyValue[]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-2.5 text-sm", className)}>
      {items.map((it) => (
        <div key={it.key} className="contents">
          <dt className="text-xs leading-5 text-[var(--color-muted-foreground)]">{it.key}</dt>
          <dd className={cn("min-w-0 break-words leading-5", it.mono && "font-mono text-xs")}>
            {it.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The right column of an object page: `detail-rail` (320px) wide with a
 * left edge from 1024px up; below that it becomes a collapsed "Details"
 * block under the header, so the body keeps the width.
 */
export function DetailRail({
  title, children,
}: { title: string; children: React.ReactNode }) {
  return (
    <>
      <details className="group rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] lg:hidden">
        <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between px-4 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] [&::-webkit-details-marker]:hidden">
          {title}
          <span aria-hidden className="text-[var(--color-muted-foreground)] transition-transform group-open:rotate-180">⌄</span>
        </summary>
        <div className="space-y-4 border-t border-[var(--color-border)] p-4">{children}</div>
      </details>
      <aside
        aria-label={title}
        className="hidden space-y-5 border-l border-[var(--color-border)] pl-6 lg:block"
      >
        <h2 className="text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
          {title}
        </h2>
        {children}
      </aside>
    </>
  );
}
