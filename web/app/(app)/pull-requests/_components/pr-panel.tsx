// Page-local: no shared component for this yet.
"use client";

/**
 * The side panel of one pull request: its facts, Pause / Resume, and what the
 * row used to expand into (requirements, every review with its stages, the
 * comment commands). The row's id is in the URL (`?open=`), so the panel can
 * be linked and survives a reload.
 */

import { ExternalLinkIcon } from "lucide-react";

import type { ReviewedPullRequest } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { PullRequestRequirements } from "@/components/pr-requirements";
import { PullRequestCommands, PullRequestReviews } from "@/components/review-timeline";
import { Button, buttonVariants } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { StatusPill, toRunStatus } from "@/components/ui/status";
import { cn } from "@/lib/utils";
import { branchLabel, canPause, lastReviewKind } from "./pr-logic";
import { usePauseChange } from "./use-pause";

/** What the header of the panel shows after the title: the last result. */
export function PrResultPill({ pr }: { pr: ReviewedPullRequest }) {
  const t = useT();
  const kind = lastReviewKind(pr.last_review_status);
  if (kind === "awaiting") return <Tag>{t("prs.card.awaiting")}</Tag>;
  if (kind === "none") return null;
  return (
    <StatusPill
      status={toRunStatus(pr.last_review_status)}
      label={t(`prs.review.${pr.last_review_status}`)}
      icon
    />
  );
}

export function PrPanelFooter({ pr }: { pr: ReviewedPullRequest }) {
  const t = useT();
  if (!pr.url) return null;
  return (
    <a
      href={pr.url}
      target="_blank"
      rel="noreferrer"
      className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
    >
      {t("prs.menu.host")}
      <ExternalLinkIcon aria-hidden />
    </a>
  );
}

export function PrPanelBody({ pr }: { pr: ReviewedPullRequest }) {
  const t = useT();
  const token = useToken();
  const change = usePauseChange();
  const awaiting = lastReviewKind(pr.last_review_status) === "awaiting";
  const paused = !!pr.review_paused;
  const reason = pr.paused_reason && ["auto_pause", "manual", "command"].includes(pr.paused_reason)
    ? t(`prs.pause.reason.${pr.paused_reason}`) : null;

  const items: KeyValueItem[] = [
    { key: t("prs.col.repo"), value: pr.repo },
    { key: t("prs.col.branch"), value: branchLabel(pr.base_ref, pr.head_ref), mono: true },
    { key: t("prs.col.author"), value: pr.author ?? "—" },
    { key: t("prs.col.state"), value: t(`prs.state.${pr.state}`) },
    { key: t("prs.col.opened"), value: formatDateTime(pr.opened_at) },
    { key: t("prs.col.reviews"), value: String(pr.reviews_count) },
  ];
  if (pr.last_reviewed_sha && !awaiting) {
    items.push({
      key: t("prs.panel.reviewedSha"), value: pr.last_reviewed_sha.slice(0, 7), mono: true, copy: pr.last_reviewed_sha,
    });
  }

  return (
    <div className="space-y-5">
      <KeyValueList items={items} />

      {pr.last_review_reason && pr.last_review_status !== "complete" && (
        <p className="text-sm text-[var(--color-muted-foreground)]">{pr.last_review_reason}</p>
      )}

      {canPause(pr) && (
        <div className="flex flex-wrap items-center gap-2">
          {paused && <Tag title={reason ?? undefined}>{t("prs.pause.badge")}</Tag>}
          {paused && reason && (
            <span className="text-xs text-[var(--color-muted-foreground)]">{reason}</span>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!token || change.isPending}
            onClick={() => change.mutate(pr)}
          >
            {paused ? t("prs.menu.resume") : t("prs.menu.pause")}
          </Button>
        </div>
      )}

      {!awaiting && (
        <div className="space-y-3">
          <PullRequestRequirements prId={pr.id} />
          <PullRequestReviews prId={pr.id} />
          <PullRequestCommands prId={pr.id} />
        </div>
      )}
    </div>
  );
}
