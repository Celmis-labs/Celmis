"use client";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import type { TestConnectionResult } from "@/lib/api";

export type TestOutcome = { result?: TestConnectionResult; error?: string };

/** The test outcome stays on the page rather than flashing through a toast:
 *  the egress explanation and a width mismatch are things you act on in a
 *  terminal, and a toast is gone before that terminal is even focused.
 *
 *  Said aloud as well. A failure is an alert, which is spoken when it
 *  appears. A success goes through a polite region that is on the page from
 *  the start, because a status region that arrives together with its text is
 *  not spoken by every screen reader. Keep the panel mounted (pass `null`)
 *  while there is no outcome, and put it in a flex column (`gap-*`), not
 *  `space-y-*`: the region is out of the flow, so a gap leaves it alone, while
 *  `space-y-*` would still add space before it. */
export function TestResultPanel({ outcome }: { outcome: TestOutcome | null }) {
  const t = useT();
  const r = outcome && !outcome.error ? outcome.result : undefined;
  const spoken = r?.ok
    ? [
      typeof r.vector_width === "number" ? t("settings.llm.vectorWidth", { width: r.vector_width }) : "",
      `${r.detail ?? ""}${r.models_available ? t("settings.llm.modelsCount", { count: r.models_available }) : ""}`,
      r.warning ?? "",
    ].filter(Boolean).join(" ")
    : "";
  const live = <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">{spoken}</div>;
  if (!outcome) return live;
  if (outcome.error) {
    return (
      <>
        {live}
        <div role="alert" className="whitespace-pre-wrap rounded-md border border-[var(--color-destructive)]/40 bg-[var(--color-destructive-soft)] px-3 py-2 text-xs text-[var(--color-destructive)]">
          {outcome.error}
        </div>
      </>
    );
  }
  const res = outcome.result!;
  return (
    <>
      {live}
      <div
        // The success is spoken by the region above; this copy is for reading.
        role={res.ok ? undefined : "alert"}
        className={cn(
          "space-y-1 rounded-md border px-3 py-2 text-xs",
          res.ok
            ? "border-[var(--color-success)]/40 bg-[var(--color-success-soft)] text-[var(--color-success)]"
            : "border-[var(--color-destructive)]/40 bg-[var(--color-destructive-soft)] text-[var(--color-destructive)]",
        )}
      >
        {typeof res.vector_width === "number" && (
          <div className="text-sm font-semibold">
            {t("settings.llm.vectorWidth", { width: res.vector_width })}
          </div>
        )}
        <div className="whitespace-pre-wrap">
          {res.detail}
          {res.models_available ? t("settings.llm.modelsCount", { count: res.models_available }) : ""}
        </div>
        {res.warning && (
          <div className="whitespace-pre-wrap rounded-sm border border-[var(--color-warning)]/40 bg-[var(--color-warning-soft)] px-2 py-1 text-[var(--color-warning)]">
            {res.warning}
          </div>
        )}
      </div>
    </>
  );
}
