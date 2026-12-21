"use client";

/**
 * One finding, in full: its severity and who raised it, the title, where it
 * is, what the reviewer said, the replacement it proposes, and the three
 * things a person does with it — apply the fix, mark it useful, mark it not.
 * Marking feeds the reviewers (it is how noise is found); applying commits
 * the replacement to the pull request's branch.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckIcon, ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";

import {
  applyFixApi, feedbackApi, type ApplyFixIn, type FindingOut, type FindingsPayload,
} from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { SeverityBadge, toSeverity } from "@/components/ui/status";
import { findingKey } from "./run-helpers";

export type FeedbackState = "accepted" | "dismissed" | null;

export function useSeverityWord() {
  const t = useT();
  return (severity: string | null | undefined) => t(`reviews.sev.${toSeverity(severity)}`);
}

export function FindingCard({
  f, runId, pr, feedback, onViewInChanges, children, className,
}: {
  f: FindingOut;
  runId: string;
  pr: FindingsPayload["pr"];
  feedback: FeedbackState;
  /** Opens the Changes tab at this finding's line. */
  onViewInChanges?: () => void;
  /** The diff excerpt, when the page has it. */
  children?: React.ReactNode;
  className?: string;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const sevWord = useSeverityWord();
  const [busy, setBusy] = useState(false);
  const fkey = findingKey(f);

  // Feedback closes the review loop — without it nobody learns which agent
  // produces noise. Keyed by a stable hash so it survives re-runs.
  const setVerdict = useMutation({
    mutationFn: (state: "accepted" | "dismissed") =>
      feedbackApi.set(token!, runId, {
        finding_key: fkey, state,
        reason: state === "dismissed" ? "false_positive" : "",
        agent: f.agent, severity: f.severity, repo_slug: pr.repo ?? null,
        // Lets the server carry a dismissal onto the PR's tracked issue.
        file_path: f.file_path, title: f.title, rule_id: f.rule_id ?? null,
      }),
    onSuccess: (_d, state) => {
      qc.invalidateQueries({ queryKey: ["feedback", runId] });
      toast.success(state === "dismissed" ? t("reviews.fbDismissed") : t("reviews.fbAccepted"));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const canApply = Boolean(
    f.suggestion && pr.provider === "github" && pr.repo && pr.number
    && pr.head_sha && pr.head_ref,
  );

  const apply = async () => {
    if (!canApply) return;
    setBusy(true);
    try {
      const payload: ApplyFixIn = {
        provider: pr.provider as "github",
        repo: pr.repo!,
        pr_number: pr.number!,
        head_ref: pr.head_ref!,
        head_sha: pr.head_sha!,
        file_path: f.file_path,
        line_start: f.line,
        line_end: f.line,
        replacement: f.suggestion || "",
        finding_id: f.id,
        commit_message: `Celmis: ${f.title.slice(0, 100)}`,
      };
      const r = await applyFixApi.apply(token!, runId, payload);
      // "still_fires" means the patch landed and the finding did NOT go away.
      // Reporting that as a plain success is what this whole change exists to
      // stop — the product used to say "committed" and nothing else.
      if (r.check_state === "still_fires") {
        toast.warning(t("reviews.run.stillFires", { branch: r.branch ?? "" }),
          { description: r.commit_url ?? undefined });
      } else {
        toast.success(t("reviews.committedTo", { branch: r.branch ?? "" }), {
          description: r.check_state === "applied_unchecked"
            ? t("reviews.run.appliedUnchecked", { url: r.commit_url ?? "" })
            : r.commit_url ?? undefined,
        });
      }
    } catch (e) {
      toast.error(t("reviews.applyFailed", { message: (e as Error).message }));
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className={cn("space-y-3 text-sm", className)} aria-label={f.title}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-muted-foreground)]">
        <SeverityBadge severity={toSeverity(f.severity)} label={sevWord(f.severity)} />
        <span>{f.agent}</span>
        {f.rule_id && <code className="font-mono">{f.rule_id}</code>}
      </div>
      <h3 className="text-base font-semibold leading-snug wrap-anywhere">{f.title}</h3>
      <p className="font-mono text-xs text-[var(--color-muted-foreground)] wrap-anywhere">
        {f.file_path}:{f.line}
        {onViewInChanges && (
          <>
            {" · "}
            <button
              type="button"
              onClick={onViewInChanges}
              className="rounded font-sans text-[var(--color-primary)] underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
            >
              {t("reviews.run.viewInChanges")}
            </button>
          </>
        )}
      </p>
      {f.body && f.body !== f.title && (
        <p className="whitespace-pre-wrap leading-relaxed wrap-anywhere">{f.body}</p>
      )}
      {f.suggestion && (
        <div>
          <div className="mb-1 text-xs font-medium text-[var(--color-muted-foreground)]">
            {t("reviews.suggestionToggle")}
          </div>
          <pre className="max-h-64 overflow-auto rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] p-3 font-mono text-xs leading-5">
            {f.suggestion}
          </pre>
        </div>
      )}
      {children}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        {f.suggestion && (
          <Button
            type="button"
            onClick={apply}
            disabled={!canApply}
            loading={busy}
            title={canApply ? t("reviews.applyTitleCanApply") : t("reviews.applyTitleNonGithub")}
          >
            {t("reviews.run.applyFix")}
          </Button>
        )}
        <Button
          type="button"
          variant="outline"
          onClick={() => setVerdict.mutate("accepted")}
          disabled={setVerdict.isPending}
          title={t("reviews.fbAcceptTitle")}
          aria-pressed={feedback === "accepted"}
          className={feedback === "accepted"
            ? "border-[var(--color-success)]/50 bg-[var(--color-success-soft)] text-[var(--color-success)] hover:bg-[var(--color-success-soft)]"
            : ""}
        >
          {feedback === "accepted" ? <CheckIcon aria-hidden /> : <ThumbsUpIcon aria-hidden />}
          {t("reviews.fbAccept")}
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => setVerdict.mutate("dismissed")}
          disabled={setVerdict.isPending}
          title={t("reviews.fbDismissTitle")}
          aria-pressed={feedback === "dismissed"}
          className={feedback === "dismissed"
            ? "border-[var(--color-destructive)]/50 bg-[var(--color-destructive-soft)] text-[var(--color-destructive)] hover:bg-[var(--color-destructive-soft)]"
            : ""}
        >
          {feedback === "dismissed" ? <CheckIcon aria-hidden /> : <ThumbsDownIcon aria-hidden />}
          {t("reviews.run.notUseful")}
        </Button>
      </div>
    </article>
  );
}
