// Page-local: no shared component for this yet.
"use client";

/**
 * The side panel of one finding: its text, the suggested change, its facts,
 * its history across the pull request's pushes, and the state actions.
 * (Showing the code at the line needs a file-content endpoint the API does
 * not have yet; the suggestion is what the reviewer proposed to put there.)
 */

import { ExternalLinkIcon } from "lucide-react";

import type { IssueStatus, ReviewIssue } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { IssueResolutionBadge } from "@/components/issue-resolution-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import { SeverityBadge, toSeverity } from "@/components/ui/status";
import { CodeBlock } from "@/components/ui/code-block";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { cn } from "@/lib/utils";
import { statusTargets } from "./issues-logic";

export function FindingHeaderStatus({ issue }: { issue: ReviewIssue }) {
  const t = useT();
  return <SeverityBadge severity={toSeverity(issue.severity)} label={t(`issues.severity.${issue.severity}`)} />;
}

const ACTION_KEY: Record<IssueStatus, string> = {
  open: "issues.findings.action.reopen",
  fixed: "issues.findings.action.fixed",
  dismissed: "issues.findings.action.dismiss",
  resolved: "issues.findings.action.resolved",
};

/** The state change the row menu, the bulk bar and the panel share. */
export function actionLabel(t: ReturnType<typeof useT>, target: IssueStatus): string {
  return t(ACTION_KEY[target]);
}

export function FindingFooter({
  issue, canEdit, busy, onStatus,
}: {
  issue: ReviewIssue;
  canEdit: boolean;
  busy: boolean;
  onStatus: (s: IssueStatus) => void;
}) {
  const t = useT();
  return (
    <>
      {issue.pr_url && (
        <a
          href={issue.pr_url}
          target="_blank"
          rel="noreferrer"
          className={cn(buttonVariants({ variant: "ghost", size: "sm" }), "mr-auto")}
        >
          {t("issues.findings.openPr", { n: issue.pr_number })}
          <ExternalLinkIcon aria-hidden />
        </a>
      )}
      {canEdit && statusTargets(issue.status).map((s) => (
        <Button
          key={s}
          type="button"
          size="sm"
          variant={s === "dismissed" || s === "open" ? "outline" : "secondary"}
          disabled={busy}
          onClick={() => onStatus(s)}
        >
          {actionLabel(t, s)}
        </Button>
      ))}
    </>
  );
}

export function FindingBody({ issue: i }: { issue: ReviewIssue }) {
  const t = useT();
  const where = i.line ? `${i.file_path}:${i.line}` : i.file_path;
  const fixedNote = i.status === "fixed" && i.resolution_source === "auto_next_commit" && i.fixed_in_sha
    ? t("issues.fixedInCommit", { sha: i.fixed_in_sha.slice(0, 7) })
    : null;

  const facts: KeyValueItem[] = [
    {
      key: t("issues.col.status"),
      value: (
        <span className="flex flex-wrap items-center gap-1.5">
          <Tag>{t(`issues.status.${i.status}`)}</Tag>
          {fixedNote && <span className="text-xs text-[var(--color-muted-foreground)]">{fixedNote}</span>}
          <IssueResolutionBadge issue={i} />
        </span>
      ),
    },
    { key: t("issues.col.category"), value: t(`issues.category.${i.category}`) },
    { key: t("issues.col.repo"), value: i.pr_repo || i.repo_slug },
    { key: t("issues.col.file"), value: where, mono: true, copy: where },
    {
      key: t("issues.col.pr"),
      value: i.pr_url ? (
        <a href={i.pr_url} target="_blank" rel="noreferrer"
          className="inline-flex items-center gap-1 text-[var(--color-primary)] underline-offset-4 hover:underline">
          #{i.pr_number}{i.pr_title ? ` ${i.pr_title}` : ""}
          <ExternalLinkIcon aria-hidden className="size-3" />
        </a>
      ) : `#${i.pr_number}${i.pr_title ? ` ${i.pr_title}` : ""}`,
    },
  ];
  if (i.pr_state && i.pr_state !== "open") {
    facts.push({ key: t("issues.findings.prState"), value: t(`prs.state.${i.pr_state}`) });
  }
  if (i.agent) facts.push({ key: t("issues.findings.foundBy"), value: i.agent });
  if (i.rule_id) facts.push({ key: t("issues.findings.rule"), value: i.rule_id, mono: true });

  // What the pipeline saw of this finding across the pushes of its pull request.
  const history: { key: string; when: string; text: string }[] = [
    {
      key: "first",
      when: i.first_seen_at,
      text: t("issues.findings.history.first", { sha: (i.first_seen_sha ?? "").slice(0, 7) || "—" }),
    },
  ];
  if (i.occurrences > 1 || (i.last_seen_sha && i.last_seen_sha !== i.first_seen_sha)) {
    history.push({
      key: "last",
      when: i.last_seen_at,
      text: t("issues.findings.history.last", {
        sha: (i.last_seen_sha ?? "").slice(0, 7) || "—", n: i.occurrences,
      }),
    });
  }
  if (i.closed_at) {
    history.push({
      key: "closed",
      when: i.closed_at,
      text: i.fixed_in_sha
        ? t("issues.findings.history.fixed", { sha: i.fixed_in_sha.slice(0, 7) })
        : t("issues.findings.history.closed", { status: t(`issues.status.${i.status}`) }),
    });
  }
  if (i.merged_at && i.status === "open") {
    history.push({
      key: "merged",
      when: i.merged_at,
      text: t("issues.openSince", { pr: i.pr_number }),
    });
  }

  return (
    <div className="space-y-5">
      {i.body && (
        <p className="whitespace-pre-wrap text-sm leading-relaxed">{i.body}</p>
      )}

      {i.suggestion && (
        <section aria-labelledby="finding-suggestion" className="space-y-1.5">
          <h3 id="finding-suggestion" className="text-xs font-medium text-[var(--color-muted-foreground)]">
            {t("issues.findings.suggestion")}
          </h3>
          <CodeBlock code={i.suggestion} label={t("issues.findings.suggestion")} />
        </section>
      )}

      <KeyValueList items={facts} />

      <section aria-labelledby="finding-history" className="space-y-2">
        <h3 id="finding-history" className="text-xs font-medium text-[var(--color-muted-foreground)]">
          {t("issues.findings.history.title")}
        </h3>
        <ol className="m-0 list-none space-y-1.5 p-0 text-sm">
          {history.map((h) => (
            <li key={h.key} className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span>{h.text}</span>
              <time dateTime={h.when} className="text-xs tabular-nums text-[var(--color-muted-foreground)]">
                {formatDateTime(h.when)}
              </time>
            </li>
          ))}
        </ol>
        {i.last_checked_at && (
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("issues.checkedAt", { when: formatDateTime(i.last_checked_at) })}
          </p>
        )}
      </section>
    </div>
  );
}
