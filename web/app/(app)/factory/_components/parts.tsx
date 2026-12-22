"use client";

/** Small pieces the three factory pages share: the task and run pills and the
 *  evidence list, with the agent's own claims kept apart from checks. */

import Link from "next/link";
import { BotIcon } from "lucide-react";

import { Callout } from "@/components/ui/callout";
import { OriginTag, StatusPill, type RunStatus } from "@/components/ui/status";
import { RunStatePill } from "@/components/ui/run-state";
import { formatDateTime } from "@/lib/format";
import {
  TASK_STATUSES, attentionStatus, runStatus, usd,
  type EvidenceOutcome, type FactoryArtifact, type FactoryEvidence, type FactoryReviewAdvice,
  type FactoryRun, type FactoryTask,
} from "@/lib/factory";
import { useT } from "@/lib/i18n";

/** A run on a local model (`model_source: "local_model"`, a model the
 *  customer runs behind the proxy) is not shown as equal to a frontier one
 *  (design §5.4 "Honest about quality"): it is said plainly, beside the run
 *  and on its task, wherever one of its runs used such a model. */
export function LocalModelNote({ runs }: { runs: Pick<FactoryRun, "model_source">[] }) {
  const t = useT();
  if (!runs.some((r) => r.model_source === "local_model")) return null;
  return (
    <Callout tone="info">
      <span className="font-medium">{t("factory.localModel.title")}</span>{" "}
      {t("factory.localModel.body")}
    </Callout>
  );
}

/** The tracker refused the bot's latest write to the issue (a status
 *  comment, a link back): the work goes on, and the owner fixes the token
 *  (design §15.3). A later write that went through clears it. */
export function WritebackNote({ artifacts }: { artifacts: Pick<FactoryArtifact, "kind" | "version" | "refused">[] }) {
  const t = useT();
  const writes = artifacts.filter((a) => a.kind === "tracker_writeback");
  const last = writes.reduce<(typeof writes)[number] | undefined>(
    (top, a) => (!top || a.version > top.version ? a : top), undefined);
  if (!last?.refused) return null;
  return <Callout tone="warning">{t("factory.task.writebackRefused")}</Callout>;
}

/** The task's status as its own word ("Plan awaiting approval"), coloured by
 *  what it needs from a person. A status this build has no word for is shown
 *  as the server spelled it. */
export function TaskStatusPill({ task }: { task: Pick<FactoryTask, "status" | "attention" | "status_reason"> }) {
  const t = useT();
  const known = (TASK_STATUSES as readonly string[]).includes(task.status);
  return (
    <StatusPill
      status={attentionStatus(task.attention)}
      label={known ? t(`factory.status.${task.status}`) : task.status}
      title={task.status_reason || undefined}
      icon
    />
  );
}

/** A run's status in the fixed words every page uses for run states. */
export function RunPill({ run }: { run: Pick<FactoryRun, "status" | "status_reason"> }) {
  return <RunStatePill state={runStatus(run.status)} title={run.status_reason || undefined} />;
}

export function stageLabelKey(stage: string): string {
  return `factory.stage.${stage}`;
}

const OUTCOME_STATUS: Record<EvidenceOutcome, RunStatus> = {
  passed: "success",
  failed: "failed",
  not_run: "skipped",
};

const OUTCOME_KEY: Record<EvidenceOutcome, string> = {
  passed: "factory.evidence.passed",
  failed: "factory.evidence.failed",
  not_run: "factory.evidence.notRun",
};

/** A result the harness or a review produced, as a pill. An outcome this build
 *  does not know is read as not run, never as passed. */
function outcomeOf(o: string): EvidenceOutcome {
  return o === "passed" || o === "failed" ? o : "not_run";
}

function detailText(e: FactoryEvidence): string | null {
  const d = e.detail ?? {};
  for (const key of ["summary", "message", "output"]) {
    const v = d[key];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return null;
}

/** The Celmis review of each PR, read back: its findings and a link, as
 *  advice. Nothing here is drawn as passed. */
function ReviewAdvice({ e }: { e: FactoryEvidence }) {
  const t = useT();
  const reviews = Object.entries(
    (e.detail?.reviews ?? {}) as Record<string, FactoryReviewAdvice>,
  );
  if (reviews.length === 0) return null;
  return (
    <ul className="mt-1.5 space-y-1 text-xs">
      {reviews.map(([repo, r]) => (
        <li key={repo} className="flex flex-wrap items-center gap-x-2">
          {reviews.length > 1 && <span className="font-mono">{repo}</span>}
          {r.finished && r.url ? (
            <>
              <span>{t("factory.evidence.reviewFindings", { count: r.findings ?? 0 })}</span>
              {typeof r.cost_usd === "number" && (
                <span className="text-[var(--color-muted-foreground)]">
                  {t("factory.evidence.reviewCost", { cost: usd(r.cost_usd) })}
                </span>
              )}
              <Link href={r.url} className="underline underline-offset-2">
                {t("factory.evidence.reviewOpen")}
              </Link>
            </>
          ) : (
            <span className="text-[var(--color-muted-foreground)]">
              {t("factory.evidence.reviewPending")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * Evidence of one run (design §4.3).
 *
 * What a check or a review found is one list; what the agent SAYS it did is
 * another, below it, in its own frame. A claim is never drawn as a result:
 * no pill, no green, however it is worded, because nothing ran to back it.
 */
export function EvidenceList({ evidence }: { evidence: readonly FactoryEvidence[] }) {
  const t = useT();
  const claims = evidence.filter((e) => e.source === "agent_claim");
  const results = evidence.filter((e) => e.source !== "agent_claim");

  if (evidence.length === 0) {
    return (
      <p className="py-6 text-center text-sm text-[var(--color-muted-foreground)]">
        {t("factory.evidence.none")}
      </p>
    );
  }
  return (
    <div className="space-y-6">
      <section aria-labelledby="factory-evidence-results" className="space-y-2">
        <h3 id="factory-evidence-results" className="text-sm font-semibold">
          {t("factory.evidence.resultsTitle")}
        </h3>
        {results.length === 0 ? (
          <p className="text-sm text-[var(--color-muted-foreground)]">
            {t("factory.evidence.noResults")}
          </p>
        ) : (
          <ul className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)]">
            {results.map((e) => {
              const o = outcomeOf(e.outcome);
              const text = detailText(e);
              // A review is advice from an LLM: never a pass or a failure.
              const advice = e.source === "review";
              return (
                <li key={e.id} className="flex flex-wrap items-start gap-3 px-3 py-2.5">
                  {advice ? (
                    <StatusPill status="skipped" label={t("factory.evidence.advice")} />
                  ) : (
                    <StatusPill status={OUTCOME_STATUS[o]} label={t(OUTCOME_KEY[o])} icon />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium">{e.title}</div>
                    <div className="text-xs text-[var(--color-muted-foreground)]">
                      {t(`factory.evidence.source.${e.source}`)}
                      {" · "}
                      {e.kind}
                      {" · "}
                      {formatDateTime(e.created_at)}
                    </div>
                    {advice && <ReviewAdvice e={e} />}
                    {text && (
                      <pre className="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap rounded-md bg-[var(--color-muted)] p-2 text-xs">
                        {text}
                      </pre>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {claims.length > 0 && (
        <section
          aria-labelledby="factory-evidence-claims"
          className="space-y-2 rounded-lg border border-dashed border-[var(--color-border-strong)] p-3"
        >
          <h3 id="factory-evidence-claims" className="flex items-center gap-2 text-sm font-semibold">
            <BotIcon aria-hidden className="size-4 text-[var(--color-muted-foreground)]" />
            {t("factory.evidence.claimsTitle")}
          </h3>
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("factory.evidence.claimsNote")}
          </p>
          <ul className="space-y-1.5">
            {claims.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-2 text-sm">
                <OriginTag origin="agent" label={t("factory.evidence.source.agent_claim")} />
                <span className="min-w-0 flex-1">{e.title}</span>
                <span className="text-xs italic text-[var(--color-muted-foreground)]">
                  {t(`factory.evidence.claim.${outcomeOf(e.outcome)}`)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** One labelled line of a details panel. */
export function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2">
      <dt className="text-[var(--color-muted-foreground)]">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}
