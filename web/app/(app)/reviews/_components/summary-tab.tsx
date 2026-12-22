"use client";

/**
 * The first thing a run says: how it ended and why, the verdict, the review's
 * own summary, and anything that makes the result less than it looks — agents
 * that did not finish, a review that waited for its model, settings Celmis
 * changed on its own, comments that could not be cleaned up.
 */

import { useI18n } from "@/lib/i18n";
import type { ReviewRunOut } from "@/lib/api";
import { DeferredNotice } from "@/components/deferred-notice";
import { ParameterAdjustmentsPanel, adjustmentsCount } from "@/components/parameter-adjustments";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { SeverityCounts } from "@/components/ui/status";
import { hiddenHint, hiddenTotal, isSkipped, runState, severityCounts, verdictKey } from "./run-helpers";

export function SummaryTab({
  run, findingsCount, onSeeFindings,
}: {
  run: ReviewRunOut;
  findingsCount: number;
  onSeeFindings: () => void;
}) {
  const { t } = useI18n();
  const state = runState(run);
  const vk = verdictKey(run);
  const failedAgents = (run.agents_failed ?? []).join(", ");
  const cleanup = run.cleanup ?? null;
  const adjCount = adjustmentsCount(run);
  const hidden = hiddenTotal(run);
  const counts = severityCounts(run);
  const labels = {
    critical: t("reviews.sev.critical"), error: t("reviews.sev.error"),
    warning: t("reviews.sev.warning"), info: t("reviews.sev.info"),
  };
  const cleanupLine = cleanup && ((cleanup.deleted ?? 0) + (cleanup.failed ?? 0)
    + (cleanup.kept_threaded ?? 0) > 0 || cleanup.complete === false)
    ? [
      t("reviews.cleanupDeleted", { count: cleanup.deleted ?? 0 }),
      (cleanup.kept_threaded ?? 0) > 0
        ? t("reviews.cleanupKept", { count: cleanup.kept_threaded ?? 0 }) : null,
      (cleanup.failed ?? 0) > 0
        ? t("reviews.cleanupFailed", { count: cleanup.failed ?? 0 }) : null,
    ].filter(Boolean).join(" · ")
    : null;

  return (
    <div className="space-y-4">
      {/* The WHY, in the open. A skipped run's summary is its whole story
          ("draft", "all files filtered", "agents disabled"); "skipped" is an
          explanation, not a verdict. */}
      {run.status_reason && (
        <Callout tone={state === "failed" ? "danger" : state === "partial" ? "warning" : "info"}>
          {run.status_reason}
        </Callout>
      )}
      {/* Named, not just counted. "partial" alone forces the reader back to the
          PR comment to learn WHICH stage is missing — the roster is persisted
          exactly so this page can still say it was security. */}
      {(state === "partial" || state === "failed") && failedAgents && (
        <Callout tone="warning">{t("reviews.agentsFailed", { agents: failedAgents })}</Callout>
      )}
      {state === "deferred" && run.waiting && <DeferredNotice waiting={run.waiting} />}

      <section className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 className="text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
            {t("reviews.run.verdictLabel")}
          </h2>
          <span className="text-base font-semibold">{vk ? t(vk) : "—"}</span>
          {findingsCount > 0 && (
            <>
              <SeverityCounts counts={counts} labels={labels} />
              <Button type="button" variant="link" size="sm" onClick={onSeeFindings}>
                {t("reviews.run.seeFindings", { count: findingsCount })}
              </Button>
            </>
          )}
          {hidden > 0 && (
            <span
              className="cursor-help text-xs text-[var(--color-muted-foreground)] underline decoration-dotted"
              title={hiddenHint(run, t)}
            >
              {t("reviews.hiddenCount", { count: hidden })}
              <span className="sr-only">: {hiddenHint(run, t)}</span>
            </span>
          )}
        </div>
        {run.summary ? (
          <p className={`mt-3 whitespace-pre-wrap text-sm leading-relaxed wrap-anywhere ${isSkipped(run) ? "text-[var(--color-muted-foreground)]" : ""}`}>
            {run.summary}
          </p>
        ) : (
          <p className="mt-3 text-sm text-[var(--color-muted-foreground)]">{t("reviews.run.summaryEmpty")}</p>
        )}
      </section>

      {/* The self-healing the runtime does is RIGHT in the moment and
          invisible afterwards: a review that ran with its reasoning dropped
          looks exactly like one that ran as configured, only worse. The table
          is what makes it visible, and says which knob to turn. */}
      {adjCount > 0 && <ParameterAdjustmentsPanel run={run} />}

      {cleanupLine && (
        <div className="text-xs text-[var(--color-muted-foreground)]" title={t("reviews.cleanupHint")}>
          {cleanupLine}
          {/* `complete: false` means duplicates may still be on the PR — the
              providers report it so a half-done cleanup cannot pass for a
              finished one, and hiding it here would undo that. */}
          {cleanup?.complete === false && (
            <span className="block text-[var(--color-warning)]">{t("reviews.cleanupIncomplete")}</span>
          )}
        </div>
      )}
    </div>
  );
}
