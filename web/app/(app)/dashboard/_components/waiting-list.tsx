"use client";

// Page-local: no shared component for this yet (the run inbox of the Factory
// is meant to replace it, through the same rows).

/**
 * "Waiting for you": what needs this person, one row each, the action inside
 * the row. The whole row is the link. With nothing waiting it is one line.
 */

import Link from "next/link";
import { ArrowRightIcon } from "lucide-react";

import { StatusPill, type RunStatus } from "@/components/ui/status";
import { useT } from "@/lib/i18n";

export type WaitingRow = {
  id: string;
  href: string;
  title: React.ReactNode;
  sub?: React.ReactNode;
  pill: { status: RunStatus; label: string };
  action: string;
};

export function WaitingList({ rows, loading }: { rows: WaitingRow[]; loading: boolean }) {
  const t = useT();
  return (
    <section aria-labelledby="home-waiting" className="space-y-2">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="home-waiting" className="font-mono text-2xs font-medium uppercase tracking-wider text-[var(--color-muted-foreground)]">
          {t("dashboard.waiting.title")}
        </h2>
        {rows.length > 0 && (
          <span className="font-mono text-xs tabular-nums text-[var(--color-muted-foreground)]">{rows.length}</span>
        )}
      </div>
      {loading ? (
        <div aria-busy="true" className="h-14 animate-pulse rounded-xl border border-[var(--color-border)] bg-[var(--color-muted)]/50 motion-reduce:animate-none" />
      ) : rows.length === 0 ? (
        <p className="rounded-xl border border-dashed border-[var(--color-border)] px-4 py-3 text-sm text-[var(--color-muted-foreground)]">
          {t("dashboard.waiting.none")}
        </p>
      ) : (
        <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
          {rows.map((r) => (
            <li key={r.id}>
              <Link
                href={r.href}
                className="group flex min-h-14 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 transition-colors hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]"
              >
                <span className="min-w-0 flex-1 basis-56">
                  <span className="block truncate text-sm font-medium">{r.title}</span>
                  {r.sub && <span className="block truncate text-xs text-[var(--color-muted-foreground)]">{r.sub}</span>}
                </span>
                <StatusPill status={r.pill.status} label={t(r.pill.label)} icon />
                <span className="inline-flex items-center gap-1 text-sm font-medium text-[var(--color-primary)] group-hover:underline">
                  {r.action}
                  <ArrowRightIcon aria-hidden className="size-3.5" />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
