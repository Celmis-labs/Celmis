"use client";

/**
 * Beside a run: the pull request it reviewed, how it ended, how long it took,
 * and the stages it went through. A stage that failed is named — a failed
 * agent is a failed stage with its own name.
 */

import { ExternalLinkIcon } from "lucide-react";

import type { ReviewRunOut } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { formatDuration, relativeTime, runDurationMs } from "@/lib/review-stages";
import { StageTimeline } from "@/components/review-timeline";
import { safeHttpUrl } from "@/lib/api";
import { DetailRail, KeyValueList, RailSection } from "./key-value";
import { hiddenHint, hiddenTotal, verdictKey, type RunPr } from "./run-helpers";

export function RunRail({
  run, pr, host, branch, className,
}: {
  run: ReviewRunOut;
  pr: RunPr;
  host: string | null;
  /** The pull request's source branch, when the findings payload gave it. */
  branch: string | null;
  className?: string;
}) {
  const { t, locale } = useI18n();
  const vk = verdictKey(run);
  const hidden = hiddenTotal(run);
  const url = safeHttpUrl(host);
  const hasStages = (run.stages?.length ?? 0) > 0;
  return (
    <DetailRail label={t("reviews.run.railLabel")} className={className}>
      <RailSection>
        <KeyValueList
          items={[
            {
              label: t("reviews.run.railPr"),
              value: pr.number ? (
                url ? (
                  <a href={url} target="_blank" rel="noreferrer"
                    className="inline-flex items-center gap-1 font-mono text-[var(--color-primary)] underline-offset-2 hover:underline">
                    #{pr.number}
                    <ExternalLinkIcon aria-hidden className="size-3" />
                    <span className="sr-only">{t("reviews.runs.openOnHost")}</span>
                  </a>
                ) : <span className="font-mono">#{pr.number}</span>
              ) : "—",
            },
            { label: t("reviews.run.railRepo"), value: pr.repo ?? "—" },
            {
              label: t("reviews.run.railBranch"),
              value: branch ? <span className="font-mono">{branch}</span> : "—",
              hidden: !branch,
            },
            { label: t("reviews.run.railVerdict"), value: vk ? t(vk) : "—" },
            { label: t("reviews.run.railPosted"), value: run.posted ? t("reviews.run.yes") : t("reviews.run.no") },
            { label: t("reviews.run.railDuration"), value: formatDuration(runDurationMs(run), locale) },
            {
              label: t("reviews.run.railStarted"),
              value: <span title={formatDateTime(run.started_at, locale)}>{relativeTime(run.started_at, locale)}</span>,
            },
            {
              label: t("reviews.run.railCrossRepo"),
              value: run.cross_repo_callers,
              hidden: !(run.cross_repo_callers > 0),
            },
            {
              label: t("reviews.run.railHidden"),
              value: (
                <span className="cursor-help underline decoration-dotted" title={hiddenHint(run, t)}>
                  {hidden}
                  <span className="sr-only">: {hiddenHint(run, t)}</span>
                </span>
              ),
              hidden: hidden === 0,
            },
          ]}
        />
      </RailSection>
      {hasStages && (
        <RailSection title={t("reviews.run.railStages")}>
          <StageTimeline stages={run.stages!} />
        </RailSection>
      )}
    </DetailRail>
  );
}
