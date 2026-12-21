"use client";
// Page-local until the shared KeyValueList and DetailRail (F2) land; replace then.

import { cn } from "@/lib/utils";

export type KeyValueItem = { label: string; value: React.ReactNode; hidden?: boolean };

/** Facts about one thing as a label column and a value column. */
export function KeyValueList({ items, className }: { items: KeyValueItem[]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2.5 text-dense", className)}>
      {items.filter((i) => !i.hidden).map((i) => (
        <div key={i.label} className="contents">
          <dt className="text-[var(--color-muted-foreground)]">{i.label}</dt>
          <dd className="min-w-0 break-words text-right sm:text-left">{i.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The column beside an object: its facts first, then whatever the object
 *  carries (stages, links). Sections are separated, each with its heading. */
export function DetailRail({
  children, className, label,
}: { children: React.ReactNode; className?: string; label: string }) {
  return (
    <aside
      aria-label={label}
      className={cn(
        "min-w-0 divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]",
        className,
      )}
    >
      {children}
    </aside>
  );
}

export function RailSection({
  title, children,
}: { title?: string; children: React.ReactNode }) {
  return (
    <section className="p-4">
      {title && (
        <h2 className="mb-3 text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
          {title}
        </h2>
      )}
      {children}
    </section>
  );
}
