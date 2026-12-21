"use client";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import type { TestConnectionResult } from "@/lib/api";

export type TestOutcome = { result?: TestConnectionResult; error?: string };

/** The test outcome stays on the page rather than flashing through a toast:
 *  the egress explanation and a width mismatch are things you act on in a
 *  terminal, and a toast is gone before that terminal is even focused. */
export function TestResultPanel({ outcome }: { outcome: TestOutcome | null }) {
  const t = useT();
  if (!outcome) return null;
  if (outcome.error) {
    return (
      <div role="alert" className="whitespace-pre-wrap rounded-md border border-[var(--color-destructive)]/40 bg-[var(--color-destructive-soft)] px-3 py-2 text-xs text-[var(--color-destructive)]">
        {outcome.error}
      </div>
    );
  }
  const r = outcome.result!;
  return (
    <div
      role={r.ok ? "status" : "alert"}
      className={cn(
        "space-y-1 rounded-md border px-3 py-2 text-xs",
        r.ok
          ? "border-[var(--color-success)]/40 bg-[var(--color-success-soft)] text-[var(--color-success)]"
          : "border-[var(--color-destructive)]/40 bg-[var(--color-destructive-soft)] text-[var(--color-destructive)]",
      )}
    >
      {typeof r.vector_width === "number" && (
        <div className="text-sm font-semibold">
          {t("settings.llm.vectorWidth", { width: r.vector_width })}
        </div>
      )}
      <div className="whitespace-pre-wrap">
        {r.detail}
        {r.models_available ? t("settings.llm.modelsCount", { count: r.models_available }) : ""}
      </div>
      {r.warning && (
        <div className="whitespace-pre-wrap rounded-sm border border-[var(--color-warning)]/40 bg-[var(--color-warning-soft)] px-2 py-1 text-[var(--color-warning)]">
          {r.warning}
        </div>
      )}
    </div>
  );
}
