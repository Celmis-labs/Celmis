"use client";

// Page-local: no shared component for this yet (the run inbox of the Factory
// is meant to replace it, through the same rows).

/**
 * "Waiting for you": what needs this person, one row each, the action inside
 * the row. The whole row is the link. With nothing waiting it is one line.
 */

import Link from "next/link";
import { ArrowRightIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { ErrorState } from "@/components/ui/error-state";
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

export function WaitingList({
  rows, loading, error, onRetry, retrying = false,
}: {
  rows: WaitingRow[]; loading: boolean;
  /** A source of these rows failed to load: never say "nothing is waiting". */
  error?: unknown; onRetry?: () => void; retrying?: boolean;
}) {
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
      ) : rows.length === 0 && error ? (
        <ErrorState error={error} onRetry={onRetry} retrying={retrying} className="py-6" />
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
      {!loading && rows.length > 0 && error != null && (
        <Callout
          tone="danger"
          variant="soft"
          action={onRetry && (
            <Button type="button" size="sm" variant="outline" loading={retrying} onClick={onRetry}>
              {t("common.retry")}
            </Button>
          )}
        >
          {t("dashboard.waiting.partial")}
        </Callout>
      )}
    </section>
  );
}
