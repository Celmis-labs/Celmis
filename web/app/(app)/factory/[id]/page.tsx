"use client";

/**
 * /factory/[id] — one task: its brief and plan, what the checks found, and the
 * run history on the right (design §7.2).
 *
 * Plan shows the newest plan artifact and the brief it answers; Changes the
 * protected paths or the diff. Their decisions are in _components/gates.tsx.
 * Log says it is not there yet rather than drawing an empty frame. Evidence
 * is a section per run, newest first, with the agent's own claims kept apart
 * from checks and the Celmis review shown as advice (see EvidenceList).
 */

import { use, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon, ExternalLinkIcon, OctagonAlertIcon, ScrollTextIcon } from "lucide-react";

import { ComplexView } from "@/app/(app)/factory/_components/complex-view";
import { AutonomyChip } from "@/app/(app)/factory/_components/overview";
import { ChangesTab, PlanGate, SpecGate } from "@/app/(app)/factory/_components/gates";
import { FactoryGate, LicenceBanner, NotFound } from "@/app/(app)/factory/_components/states";
import {
  EvidenceList, LocalModelNote, Row, RunPill, TaskStatusPill, WritebackNote, stageLabelKey,
} from "@/app/(app)/factory/_components/parts";
import { Markdown } from "@/components/markdown";
import { PageHeader, PageShell } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AcceptTask } from "@/ee/factory/accept-task";
import { ClarifyAnswers } from "@/ee/factory/clarify-answers";
import { EditTask } from "@/ee/factory/edit-task";
import { canCommentOnPlan, PlanComments } from "@/ee/factory/plan-comments";
import { RequestChanges } from "@/ee/factory/request-changes";
import { RetryButton, RetryTask } from "@/ee/factory/retry-task";
import { StartOnMyMachine } from "@/ee/factory/start-on-my-machine";
import { TaskAutonomySwitch } from "@/ee/factory/task-autonomy";
import { ApiError } from "@/lib/api";
import {
  agentRun, authorKind, autonomyChanges, factoryApi, holdOf, latestArtifact, planSteps, reposOf, safeHref, usd, useRepoNames, waitsForAnswers,
  type AutonomySource, type MergedRepo, type RevertPull,
  type FactoryStatusDoc, type FactoryTaskDetail,
} from "@/lib/factory";
import { isMockComplexId, useComplexTask, whatKey } from "@/lib/factory-complex";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export default function FactoryTaskPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <FactoryGate>
      {(status) => isMockComplexId(id)
        ? <ComplexLoader id={id} />
        : <TaskView id={id} status={status} />}
    </FactoryGate>
  );
}

/** A complex task's own page, with `log` (the task's own gates and runs) as
 *  its Log tab; `plain`, the page any task has, while the complex view cannot
 *  be read. */
function ComplexLoader({ id, plain, log, ownGate, ownWait, retryStep, autonomy }: {
  id: string;
  autonomy?: React.ReactNode;
  retryStep?: (stepId: string) => React.ReactNode;
  plain?: React.ReactNode;
  log?: React.ReactNode;
  ownGate?: React.ReactNode;
  ownWait?: string | null;
}) {
  const t = useT();
  const complex = useComplexTask(id);
  if (complex.isPending) {
    return (
      <Frame title={t("factory.loading")}>
        <SkeletonRows rows={4} />
      </Frame>
    );
  }
  if (!complex.data) {
    return plain ?? <NotFound title={t("factory.task.missingTitle")} body={t("factory.task.missingBody")} />;
  }
  return (
    <ComplexView
      task={complex.data} log={log} ownGate={ownGate} ownWait={ownWait} retryStep={retryStep} autonomy={autonomy}
    />
  );
}

/** What a task waits for a person to do, in words, or null while it does not
 *  ("Answer the questions" only once the agent has asked them). */
function ownWaitText(t: ReturnType<typeof useT>, task: FactoryTaskDetail): string | null {
  if (task.status === "clarifying" && !waitsForAnswers(task)) return null;
  const key = whatKey("needs_you", task.status);
  return key ? t(key) : null;
}

/** A complex task's own decision while it waits for a person: the agent's
 *  questions, its spec, or the steps its plan splits it into, each with its
 *  form. `plain`: on the page any task has, which already carries the
 *  questions and the plan gate, only the spec. */
function OwnGate({ task, status, plain = false }: {
  task: FactoryTaskDetail;
  status: FactoryStatusDoc;
  plain?: boolean;
}) {
  const t = useT();
  if (!plain && waitsForAnswers(task)) return status.licensed ? <ClarifyAnswers task={task} status={status} /> : null;
  if (task.status === "awaiting_spec_approval") {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t("factory.gates.spec.title")}</CardTitle>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.gates.spec.intro")}</p>
        </CardHeader>
        <CardContent><SpecGate task={task} /></CardContent>
      </Card>
    );
  }
  const steps = !plain && task.status === "awaiting_plan_approval"
    ? planSteps(latestArtifact(task.artifacts, "plan"))
    : null;
  if (!steps) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("factory.gates.steps.cardTitle")}</CardTitle>
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.gates.steps.intro")}</p>
      </CardHeader>
      <CardContent><PlanGate task={task} /></CardContent>
    </Card>
  );
}

function Frame({ children, title, badge, description, parentId }: {
  children: React.ReactNode;
  title: React.ReactNode;
  badge?: React.ReactNode;
  description?: React.ReactNode;
  /** A step's complex task: the way back leads there, not to the list. */
  parentId?: string | null;
}) {
  const t = useT();
  return (
    <PageShell width="wide">
      <Link
        href={parentId ? `/factory/${encodeURIComponent(parentId)}` : "/factory"}
        className="inline-flex items-center gap-1 text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
      >
        <ArrowLeftIcon aria-hidden className="size-4" />
        {parentId ? t("factory.complex.backToParent") : t("factory.back")}
      </Link>
      <PageHeader
        title={title}
        badge={badge}
        description={description}
      />
      {children}
    </PageShell>
  );
}

function TaskView({ id, status }: { id: string; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const task = useQuery({
    queryKey: ["factory-task", id],
    queryFn: () => factoryApi.task(token!, id),
    enabled: !!token,
  });
  // An answer or a decision here moves the task on: the complex view and the
  // overview read the same task, so they are read again with it.
  const qc = useQueryClient();
  const moved = task.data ? `${task.data.status}:${task.data.updated_at}` : null;
  const seen = useRef<string | null>(null);
  useEffect(() => {
    const first = seen.current === null;
    seen.current = moved;
    if (!moved || first) return;
    void qc.invalidateQueries({ queryKey: ["factory-complex", id] });
    void qc.invalidateQueries({ queryKey: ["factory-overview"] });
  }, [moved, id, qc]);

  if (task.isPending) {
    return (
      <Frame title={t("factory.loading")}>
        <SkeletonRows rows={4} />
      </Frame>
    );
  }
  if (task.isError) {
    // A task of another workspace is a 404, never a 403: the same sentence,
    // and the same page as a run that is not there.
    const missing = task.error instanceof ApiError && task.error.status === 404;
    if (missing) {
      return <NotFound title={t("factory.task.missingTitle")} body={t("factory.task.missingBody")} />;
    }
    return (
      <Frame title={t("factory.loadFailed")}>
        <Callout tone="danger">{task.error.message || t("factory.loadFailed")}</Callout>
        <Button variant="outline" size="sm" onClick={() => task.refetch()}>
          {t("factory.retry")}
        </Button>
      </Frame>
    );
  }

  const d = task.data;
  if (d.size_class === "complex") {
    const ownWait = ownWaitText(t, d);
    return (
      <ComplexLoader
        id={id}
        plain={<PlainTask task={d} status={status} />}
        log={<div className="space-y-4"><TaskBody task={d} status={status} /></div>}
        ownGate={<OwnGate task={d} status={status} />}
        ownWait={ownWait}
        autonomy={status.licensed ? <TaskAutonomySwitch task={d} status={status} /> : undefined}
        // A stopped step runs again where the server says it can (its
        // retry_from); offered to who decides the task's gates (a step's
        // repositories are among the task's).
        retryStep={(stepId) => (
          <RetryButton taskId={stepId} canReview={d.can_review} status={status} from="where-it-can" />
        )}
      />
    );
  }
  return <PlainTask task={d} status={status} />;
}

function PlainTask({ task: d, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  return (
    <Frame
      title={d.title}
      badge={
        <span className="inline-flex flex-wrap items-center gap-2">
          <TaskStatusPill task={d} />
          {d.autonomy && <AutonomyChip level={d.autonomy} source={d.autonomy_source} />}
        </span>
      }
      description={d.external_key || undefined}
      parentId={d.parent_id}
    >
      {status.licensed && <TaskAutonomySwitch task={d} status={status} />}
      {d.size_class === "complex" && <OwnGate task={d} status={status} plain />}
      <TaskBody task={d} status={status} />
    </Frame>
  );
}

/** Everything of a task under its header: also the Log tab of a complex task,
 *  so its own gates and runs stay where they are on any task. */
function TaskBody({ task: d, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  return (
    <>
      <LicenceBanner status={status} />
      <LocalModelNote runs={d.runs} />
      <WritebackNote artifacts={d.artifacts} />
      <EndReason task={d} action={<RetryTask task={d} status={status} />} />
      <DeployNote task={d} />
      <HoldNote task={d} />
      {status.licensed && <AcceptTask task={d} status={status} />}
      {status.licensed && <EditTask task={d} status={status} />}
      {status.licensed && <StartOnMyMachine task={d} status={status} />}
      {status.licensed && <ClarifyAnswers task={d} status={status} />}
      <RequestChanges task={d} status={status} />
      {/* Side by side only where the diff keeps room to be read (its file list
          takes 15rem of the main column); narrower, the details come under it.
          The column may shrink below its content: a long code line of a plan
          scrolls in its own box instead of widening the page on a phone. */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <TaskTabs task={d} status={status} />
        <SidePanel task={d} />
      </div>
    </>
  );
}

const DEPLOY_KEY: Record<string, string> = {
  merged: "factory.deploy.waiting",
  measuring: "factory.deploy.following",
  measured: "factory.deploy.done",
  failed: "factory.deploy.failed",
};

/** After the merge: what was merged where, whether its deploy is followed,
 *  done or failed, and the revert pull request Celmis opened for a person to
 *  merge when it failed. */
function DeployNote({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const repoName = useRepoNames();
  const merged = reposOf<MergedRepo>(latestArtifact(task.artifacts, "merge"));
  const reverts = reposOf<RevertPull>(latestArtifact(task.artifacts, "revert"));
  const key = DEPLOY_KEY[task.status];
  if (!merged || !key) return null;
  const tone = task.status === "measured" ? "success" : task.status === "failed" ? "warning" : "info";
  const link = (url: string, text: string) => {
    const href = safeHref(url);
    return href
      ? <a href={href} target="_blank" rel="noreferrer" className="text-[var(--color-primary)] underline-offset-4 hover:underline">{text}</a>
      : <span>{text}</span>;
  };
  return (
    <Callout tone={tone} variant="soft">
      <div className="space-y-2 text-sm">
        <p className="font-medium">{t(key)}</p>
        <ul className="space-y-1">
          {Object.entries(merged).map(([slug, m]) => (
            <li key={slug} className="[overflow-wrap:anywhere]">
              {t("factory.deploy.mergeLine", {
                repo: repoName(slug), base: m.base_branch || "—", sha: String(m.merge_sha).slice(0, 7),
              })}{" · "}
              {link(m.url, `#${m.number}`)}
            </li>
          ))}
        </ul>
        {reverts && (
          <ul className="space-y-1">
            {Object.entries(reverts).map(([slug, r]) => (
              <li key={slug} className="[overflow-wrap:anywhere]">
                {t("factory.deploy.revertLine", { repo: repoName(slug) })}{" · "}
                {link(r.url, `#${r.number}`)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Callout>
  );
}

/** Why a task waits while something holds it (a merge Celmis held, a
 *  conflict, a plan it did not pass on its own), with what to do about it:
 *  drawn like a hard stop. */
function HoldNote({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const hold = holdOf(task);
  if (!hold) return null;
  return (
    <div
      role="status"
      className="flex gap-3 rounded-xl border border-[var(--color-attention)]/40 bg-[var(--color-attention-soft)] p-4"
    >
      <OctagonAlertIcon aria-hidden className="mt-0.5 size-5 shrink-0 text-[var(--color-attention)]" />
      <div className="min-w-0 space-y-1 text-sm [overflow-wrap:anywhere]">
        <p className="font-medium">{t("factory.hold.title")}</p>
        <p>{hold.reason}</p>
        {hold.fixes.map((fix) => (
          <p key={fix}>
            <span className="font-medium">{t("factory.hold.fix")}</span> {fix}
          </p>
        ))}
      </div>
    </div>
  );
}

/** A task waiting at these opens on the Changes tab, where they are decided. */
const CHANGES_GATES = ["awaiting_patch_approval", "awaiting_diff_review"];

/** Why a task failed or was cancelled, in words, under its title, with the
 *  way to run it again (which shows itself only where it may). */
function EndReason({ task, action }: { task: FactoryTaskDetail; action?: React.ReactNode }) {
  const t = useT();
  const failed = task.status === "failed";
  if (!failed && (task.status !== "cancelled" || !task.status_reason)) return null;
  return (
    <Callout tone={failed ? "danger" : "warning"} variant="soft">
      <div className="space-y-3">
        <p>{task.status_reason || t("factory.retryTask.noReason")}</p>
        {action}
      </div>
    </Callout>
  );
}

function TaskTabs({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  return (
    <Tabs defaultValue={CHANGES_GATES.includes(task.status) ? "changes" : "plan"} className="min-w-0">
      <TabsList className="self-start">
        <TabsTrigger value="plan">{t("factory.tab.plan")}</TabsTrigger>
        <TabsTrigger value="changes">{t("factory.tab.changes")}</TabsTrigger>
        <TabsTrigger value="evidence">{t("factory.tab.evidence")}</TabsTrigger>
        <TabsTrigger value="log">{t("factory.tab.log")}</TabsTrigger>
      </TabsList>
      <TabsContent value="plan">
        <PlanTab task={task} status={status} />
      </TabsContent>
      <TabsContent value="changes">
        <ChangesTab task={task} />
      </TabsContent>
      <TabsContent value="evidence">
        <EvidenceTab task={task} />
      </TabsContent>
      <TabsContent value="log">
        <RunsLog runs={task.runs} />
      </TabsContent>
    </Tabs>
  );
}

/** The task's runs, newest first, each with a way to its own page: what the
 *  agent did, when, where and at what cost. Until the pipeline starts one,
 *  an empty state that says so. */
function RunsLog({ runs }: { runs: FactoryTaskDetail["runs"] }) {
  const t = useT();
  if (runs.length === 0) {
    return (
      <Card>
        <CardContent>
          <EmptyState icon={ScrollTextIcon} title={t("factory.log.title")} description={t("factory.log.body")} />
        </CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardContent className="pt-4 sm:pt-5">
        <ol className="divide-y divide-[var(--color-border)]">
          {[...runs].reverse().map((r) => {
            const when = r.started_at ?? r.created_at;
            return (
              <li key={r.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="flex flex-wrap items-center gap-2 font-medium">
                    {t("factory.side.runLine", { stage: t(stageLabelKey(r.stage)), attempt: r.attempt })}
                    <RunPill run={r} />
                  </p>
                  <p className="text-xs text-[var(--color-muted-foreground)]">
                    {[
                      t(r.placement === "server" ? "factory.placement.server" : "factory.placement.local"),
                      when ? formatDateTime(when) : null,
                      r.spent_usd > 0 ? usd(r.spent_usd) : null,
                    ].filter(Boolean).join(" · ")}
                  </p>
                  {r.status_reason && (
                    <p className="line-clamp-2 break-words text-xs text-[var(--color-muted-foreground)]">{r.status_reason}</p>
                  )}
                </div>
                <Link
                  href={`/factory/runs/${r.id}`}
                  className="shrink-0 text-sm font-medium underline underline-offset-2"
                >
                  {t("factory.log.openRun")}
                </Link>
              </li>
            );
          })}
        </ol>
      </CardContent>
    </Card>
  );
}

function PlanTab({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const [commenting, setCommenting] = useState(false);
  const comments = canCommentOnPlan(task, status);
  const plan = latestArtifact(task.artifacts, "plan");
  const brief = latestArtifact(task.artifacts, "brief");
  const approved = plan
    ? task.approvals.find((a) => a.artifact_id === plan.id && a.decision === "approved")
    : undefined;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-baseline gap-x-3">
            {plan
              ? t("factory.plan.version", { version: plan.version })
              : t("factory.plan.title")}
            {plan && (
              <span className="text-xs font-normal text-[var(--color-muted-foreground)]">
                {t(`factory.plan.by.${authorKind(plan.author)}`)}
                {" · "}
                {formatDateTime(plan.created_at)}
              </span>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {plan ? (
            <>
              {approved?.decided_by && (
                <Callout tone="success">
                  {t("factory.plan.approvedBy", {
                    name: approved.decided_by.name,
                    date: formatDateTime(approved.decided_at),
                  })}
                </Callout>
              )}
              {comments && (
                <Button
                  size="sm"
                  variant={commenting ? "secondary" : "outline"}
                  aria-pressed={commenting}
                  onClick={() => setCommenting(!commenting)}
                >
                  {t("factory.planComments.title")}
                </Button>
              )}
              {comments && commenting ? (
                <PlanComments task={task} status={status} />
              ) : (
                /* A plan is written by an agent from text others wrote: images
                   are shown as their alt text, never fetched. */
                <Markdown text={plan.content} images="alt" className="text-sm [overflow-wrap:anywhere]" />
              )}
              <PlanGate task={task} />
            </>
          ) : (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.plan.none")}</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("factory.brief.title")}</CardTitle>
        </CardHeader>
        <CardContent>
          {brief ? (
            // The words the agent was given, character for character: a brief
            // drawn as markdown would show `Bash(pytest:*)` as italics.
            <p className="whitespace-pre-wrap break-words font-mono text-xs">{brief.content}</p>
          ) : (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.brief.none")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** One section per run that left evidence, newest first: the implementation's
 *  rows stay in sight once its checks run. */
function EvidenceTab({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const runs = [...task.runs].reverse().filter((r) => (r.evidence ?? []).length > 0);

  if (runs.length === 0) {
    return (
      <Card>
        <CardContent>
          <EmptyState
            title={t(task.runs.length > 0 ? "factory.evidence.none" : "factory.evidence.noRunTitle")}
            description={task.runs.length > 0 ? undefined : t("factory.evidence.noRunBody")}
          />
        </CardContent>
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      {runs.map((r) => (
        <Card key={r.id}>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-baseline gap-x-3">
              {t("factory.evidence.of", { stage: t(stageLabelKey(r.stage)), attempt: r.attempt })}
              <Link
                href={`/factory/runs/${r.id}`}
                className="text-xs font-normal underline underline-offset-2"
              >
                {t("factory.run.open")}
              </Link>
            </CardTitle>
          </CardHeader>
          <CardContent>
            <EvidenceList evidence={r.evidence ?? []} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

/** Where the agent worked and on what: the machine, the engine, the account. */
function RunnerLine({ run }: { run: FactoryTaskDetail["runs"][number] }) {
  const t = useT();
  if (run.placement !== "server") return <>{t("factory.side.runnerLocal", { engine: run.engine })}</>;
  const on = run.model_source === "local_model" ? "factory.engine.onLocal" : "factory.engine.onKey";
  return <>{`${t("factory.placement.server")} · ${t(on, { engine: run.engine })}`}</>;
}

const SOURCE_WORD: Record<AutonomySource, string> = {
  task: "factory.autonomy.sourceTask",
  parent: "factory.autonomy.sourceParent",
  workspace: "factory.autonomy.sourceWorkspace",
};

function SidePanel({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const runs = task.runs;
  const worked = agentRun(runs);
  const repoName = useRepoNames();
  const branch = [...runs].reverse().find((r) => r.branch)?.branch;
  const pr = [...runs].reverse().find((r) => safeHref(r.pr_url))?.pr_url;
  // The task's spending since its latest start, against the limit it is held to.
  const spent = task.budget?.spent_usd ?? runs.reduce((sum, r) => sum + (r.spent_usd || 0), 0);
  const limit = task.budget?.limit_usd ?? 0;
  // Runs on a person's own subscription: their CLI's estimate, outside the limit.
  const onSubscription = task.budget?.subscription_usd ?? 0;
  const tracker = safeHref(task.external_url);
  // Runs and changes of the task's own level, in the order they happened.
  const changes = autonomyChanges(task);
  const timeline = [
    ...runs.map((run) => ({ kind: "run" as const, at: run.created_at, run })),
    ...changes.map((change) => ({ kind: "autonomy" as const, at: change.at, change })),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));

  return (
    <aside aria-label={t("factory.side.title")} className="min-w-0">
      <Card>
        <CardContent className="space-y-4 pt-5 text-sm sm:pt-6">
          <dl className="space-y-3">
            <Row label={t("factory.side.tracker")}>
              {task.source === "manual" && !task.external_key ? (
                t("factory.side.manual")
              ) : tracker ? (
                <a
                  href={tracker}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 underline underline-offset-2"
                >
                  {task.external_key || tracker}
                  <ExternalLinkIcon aria-hidden className="size-3" />
                </a>
              ) : (
                task.external_key || "—"
              )}
            </Row>
            <Row label={t("factory.side.accountable")}>{task.accountable_user?.name ?? "—"}</Row>
            <Row label={t("factory.side.repos")}>
              {task.repo_slugs.length > 0 ? (
                <ul className="space-y-0.5">
                  {task.repo_slugs.map((r) => (
                    <li key={r} className="break-words" title={r}>{repoName(r)}</li>
                  ))}
                </ul>
              ) : (
                "—"
              )}
            </Row>
            <Row label={t("factory.side.runner")}>
              {worked ? <RunnerLine run={worked} /> : "—"}
            </Row>
            <Row label={t("factory.side.branch")}>
              {branch ? <code className="break-all font-mono text-xs">{branch}</code> : "—"}
            </Row>
            <Row label={t("factory.side.pr")}>
              {pr ? (
                <a
                  href={safeHref(pr) ?? undefined}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 underline underline-offset-2"
                >
                  {t("factory.side.prOpen")}
                  <ExternalLinkIcon aria-hidden className="size-3" />
                </a>
              ) : (
                "—"
              )}
            </Row>
            <Row label={t("factory.side.budget")}>
              {runs.length === 0
                ? "—"
                : limit > 0
                  ? t("factory.side.budgetOf", { spent: usd(spent), limit: usd(limit) })
                  : t("factory.side.budgetNoLimit", { spent: usd(spent) })}
              {onSubscription > 0 && (
                <div className="text-xs text-[var(--color-muted-foreground)]">
                  {t("factory.side.budgetSubscription", { spent: usd(onSubscription) })}
                </div>
              )}
            </Row>
          </dl>

          <div className="border-t border-[var(--color-border)] pt-3">
            <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-[var(--color-muted-foreground)]">
              {t("factory.side.timeline")}
            </h3>
            {runs.length === 0 && changes.length === 0 ? (
              <p className="text-[var(--color-muted-foreground)]">{t("factory.side.noRuns")}</p>
            ) : (
              <ol className="space-y-2">
                {timeline.map((e) => e.kind === "run" ? (
                  <li key={e.run.id} className="flex flex-wrap items-center justify-between gap-2">
                    <Link
                      href={`/factory/runs/${e.run.id}`}
                      className="font-medium underline-offset-2 hover:underline"
                    >
                      {t("factory.side.runLine", {
                        stage: t(stageLabelKey(e.run.stage)),
                        attempt: e.run.attempt,
                      })}
                    </Link>
                    <span className="mr-auto text-xs text-[var(--color-muted-foreground)]">
                      {t(e.run.placement === "server" ? "factory.placement.server" : "factory.placement.local")}
                    </span>
                    <RunPill run={e.run} />
                  </li>
                ) : (
                  <li key={e.change.id} className="space-y-0.5">
                    <p className="font-medium">
                      {t("factory.side.autonomyChange", {
                        from: `${e.change.from} · ${t(SOURCE_WORD[e.change.fromSource])}`,
                        to: e.change.to ?? t("factory.autonomy.sourceWorkspace"),
                      })}
                    </p>
                    <p className="text-xs text-[var(--color-muted-foreground)]">
                      {[e.change.by ?? t("factory.side.aPerson"), formatDateTime(e.change.at)].join(" · ")}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </CardContent>
      </Card>
    </aside>
  );
}
