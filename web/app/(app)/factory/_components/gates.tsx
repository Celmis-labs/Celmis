"use client";

/**
 * A person's decisions at the factory's gates (design §7.2, §7.3): the plan,
 * the protected paths, the diff. Each decision names the sha256 of exactly
 * the artifact shown; the server refuses another (409) or an approval that
 * does not name every file whose diff is not shown (422), and the page then
 * says to read the task again and reads it.
 *
 * The buttons are offered only to a person the server would take them from:
 * a licence in force and the review (or admin) permission on every
 * repository of the task (`can_review`). Everyone else reads the same
 * artifact without them. The agent never decides here: these routes take a
 * signed-in person only.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileDiffIcon } from "lucide-react";
import { toast } from "sonner";

import { DiffViewer } from "@/components/diff-viewer";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { EmptyState } from "@/components/ui/empty-state";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  factoryWriteApi, gateRefusal, openGate, planApproval, seenApproval, splitDocument,
  type Gate, type GateBody, type GateVerb,
} from "@/ee/factory/factory-api";
import {
  latestArtifact, planSteps, revisionSection, useFactoryStatus, useRepoNames,
  type FactoryArtifact, type FactoryTaskDetail, type PlanStep,
} from "@/lib/factory";
import { Markdown } from "@/components/markdown";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** The server's limit on a rejection's reason. */
const REASON_MAX = 2000;

/** Does this page offer the gate's buttons? */
function useMayDecide(task: FactoryTaskDetail): boolean {
  const licensed = useFactoryStatus().data?.licensed === true;
  return licensed && task.can_review === true;
}

/** A decision that takes a reason: sent back (the diff gate only: the
 *  agent implements again with it) or rejected (the task is cancelled). */
type Worded = "send-back" | "reject";

const DONE_KEY: Record<GateVerb, string> = {
  approve: "factory.gates.approved",
  reject: "factory.gates.rejected",
  "send-back": "factory.gates.sentBack",
};

function Decide({ task, gate, artifact, approval, rejectNote }: {
  task: FactoryTaskDetail;
  gate: Gate;
  artifact: FactoryArtifact;
  /** null keeps Approve disabled. */
  approval: GateBody | null;
  rejectNote: string;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const may = useMayDecide(task);
  const [worded, setWorded] = useState<Worded | null>(null);
  const [reason, setReason] = useState("");
  const readAgain = () => qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
  const decide = useMutation({
    mutationFn: ({ verb, body }: { verb: GateVerb; body: GateBody }) =>
      factoryWriteApi.decide(token!, task.id, gate, verb, body),
    onSuccess: (_task, { verb }) => {
      toast.success(t(DONE_KEY[verb]));
      setWorded(null);
      setReason("");
      void readAgain();
      void qc.invalidateQueries({ queryKey: ["factory-tasks"] });
      void qc.invalidateQueries({ queryKey: ["factory-overview"] });
    },
    onError: (err) => {
      const refused = gateRefusal(err);
      if (refused !== null) {
        toast.error(t("factory.gates.stale"), { description: refused });
        void readAgain();
      } else {
        toast.error(err.message || t("factory.gates.failed"));
      }
    },
  });

  if (!may) return <Callout tone="info">{t("factory.gates.noReview")}</Callout>;
  // Only a diff can be sent back; there, Reject says that it cancels the task.
  const sendsBack = gate === "diff";
  const sending = worded === "send-back";
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={!approval}
          loading={decide.isPending && decide.variables?.verb === "approve"}
          onClick={() => approval && !decide.isPending && decide.mutate({ verb: "approve", body: approval })}
        >
          {t("factory.gates.approve")}
        </Button>
        {sendsBack && worded === null && (
          <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => setWorded("send-back")}>
            {t("factory.gates.sendBack")}
          </Button>
        )}
        {worded === null && (
          <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => setWorded("reject")}>
            {t(sendsBack ? "factory.gates.rejectCancel" : "factory.gates.reject")}
          </Button>
        )}
      </div>
      {worded !== null && (
        <div className="space-y-2">
          <Label htmlFor={`${worded}-${gate}`}>
            {t(sending ? "factory.gates.sendBackLabel" : "factory.gates.reasonLabel")}
          </Label>
          <Textarea
            id={`${worded}-${gate}`}
            value={reason}
            maxLength={REASON_MAX}
            onChange={(e) => setReason(e.target.value)}
          />
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {sending ? t("factory.gates.sendBackNote") : rejectNote}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant={sending ? "default" : "destructive"}
              disabled={!reason.trim()}
              loading={decide.isPending && decide.variables?.verb === worded}
              onClick={() => !decide.isPending && decide.mutate({
                verb: worded, body: { sha256: artifact.sha256, reason: reason.trim() },
              })}
            >
              {t(sending ? "factory.gates.sendBackConfirm" : "factory.gates.rejectConfirm")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setWorded(null)}>
              {t("factory.gates.cancel")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Under the plan, while it waits for approval: the files the implementation
 *  may change (the plan's own list, editable) and the decision. A complex
 *  task's plan is its steps instead: approving it makes each step a task. */
export function PlanGate({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const open = openGate(task);
  const plan = open?.gate === "plan" ? open.artifact : undefined;
  const [paths, setPaths] = useState<{ sha: string; text: string } | null>(null);
  if (!plan) return null;
  const split = planSteps(plan);
  if (split) {
    return (
      <div className="space-y-3 border-t border-[var(--color-border)] pt-3">
        <StepsList steps={split.steps} docs={split.docs} />
        <StickyDecision>
          <Decide
            task={task}
            gate="plan"
            artifact={plan}
            // The server refuses a plan of no steps (422): nothing to approve.
            approval={split.steps.length > 0 ? { sha256: plan.sha256 } : null}
            rejectNote={t("factory.gates.steps.rejectNote")}
          />
        </StickyDecision>
      </div>
    );
  }
  // A new plan version starts from its own list again.
  const text = paths?.sha === plan.sha256 ? paths.text : (plan.allowed_paths ?? []).join("\n");
  return (
    <div className="space-y-3 border-t border-[var(--color-border)] pt-3">
      <div className="space-y-1.5">
        <Label htmlFor="plan-paths">{t("factory.gates.plan.paths")}</Label>
        <Textarea
          id="plan-paths"
          className="font-mono text-xs"
          value={text}
          onChange={(e) => setPaths({ sha: plan.sha256, text: e.target.value })}
        />
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.gates.plan.pathsHint")}</p>
      </div>
      <Decide
        task={task}
        gate="plan"
        artifact={plan}
        approval={planApproval(plan, text)}
        rejectNote={t("factory.gates.plan.rejectNote")}
      />
    </div>
  );
}

/** A complex task's steps as the plan proposes them, in order, each with the
 *  steps it waits for and the repositories it touches; the docs step last. */
export function StepsList({ steps, docs }: { steps: PlanStep[]; docs: PlanStep | null }) {
  const t = useT();
  const repoName = useRepoNames();
  const all = docs ? [...steps, docs] : steps;
  if (all.length === 0) {
    return <Callout tone="warning">{t("factory.gates.steps.none")}</Callout>;
  }
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">{t("factory.gates.steps.title", { count: steps.length })}</p>
      <ol className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)]">
        {all.map((s) => (
          <li key={s.n} className="space-y-1 p-3">
            <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
              <span className="font-mono text-xs tabular-nums text-[var(--color-muted-foreground)]">#{s.n}</span>
              <span className="font-medium">{s.title}</span>
              {s === docs && (
                <span className="text-xs text-[var(--color-muted-foreground)]">{t("factory.gates.steps.docs")}</span>
              )}
            </p>
            <p className="flex flex-wrap gap-x-3 text-xs text-[var(--color-muted-foreground)]">
              {s.repos.length > 0 && <span>{s.repos.map(repoName).join(", ")}</span>}
              {s.depends_on.length > 0 && (
                <span>{t("factory.complex.after", { steps: s.depends_on.map((n) => `#${n}`).join(", ") })}</span>
              )}
            </p>
            {s.body && (
              <details className="text-sm">
                <summary className="cursor-pointer text-xs text-[var(--color-primary)]">
                  {t("factory.gates.steps.details")}
                </summary>
                <Markdown text={s.body} images="alt" baseLevel={4} className="mt-2 max-w-prose" />
              </details>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

/** A complex task's decision while it waits for a person: the spec (context,
 *  research and the ADRs) and Approve or Reject. Approving it lets the agent
 *  split the task into steps. */
export function SpecGate({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const open = openGate(task);
  const spec = open?.gate === "spec" ? open.artifact : latestArtifact(task.artifacts, "spec");
  if (!spec) return null;
  const { changes, rest } = revisionSection(spec.content);
  return (
    <div className="space-y-4">
      {/* A spec written again after review leads with what changed: a
          person who read the last one rereads only that. */}
      {changes && (
        <div className="rounded-lg border border-[var(--color-attention)]/40 bg-[var(--color-attention-soft)] p-4">
          <Markdown text={changes} images="alt" baseLevel={3} className="max-w-prose" />
        </div>
      )}
      <Markdown text={rest} images="alt" baseLevel={3} className="max-w-prose" />
      {open?.gate === "spec" && (
        <StickyDecision>
          <Decide
            task={task}
            gate="spec"
            artifact={spec}
            approval={{ sha256: spec.sha256 }}
            rejectNote={t("factory.gates.spec.rejectNote")}
          />
        </StickyDecision>
      )}
    </div>
  );
}

/** A decision under a long document (a spec, a plan's steps): it stays at
 *  the bottom of the window while the document is in view, so Approve is
 *  never thousands of pixels away. It bleeds to the card's edges, and its
 *  right side stays clear of the agent's round button floating over it. */
function StickyDecision({ children }: { children: React.ReactNode }) {
  return (
    <div className="sticky bottom-0 z-10 -mx-5 border-t border-[var(--color-border)] bg-[var(--color-card)] py-3 pl-5 sm:-mx-6 sm:pl-6 clear-agent-launcher">
      {children}
    </div>
  );
}

/** The Changes tab: the protected paths while they wait for a person, else
 *  the newest diff, with its decision while it waits for review. */
export function ChangesTab({ task }: { task: FactoryTaskDetail }) {
  const t = useT();
  const open = openGate(task);
  const held = open?.gate === "patches" ? open.artifact : undefined;
  const artifact = held ?? latestArtifact(task.artifacts, "diff");
  if (!artifact) {
    return (
      <Card>
        <CardContent>
          <EmptyState
            icon={FileDiffIcon}
            title={t("factory.gates.noDiff.title")}
            description={t("factory.gates.noDiff.body")}
          />
        </CardContent>
      </Card>
    );
  }
  const waiting = open?.artifact.id === artifact.id ? open.gate : null;
  return <Document key={artifact.sha256} task={task} artifact={artifact} gate={waiting} />;
}

/** Each repository of a diff: its name, base → head (short), the ref, how
 *  many files, and what a reviewer should know first. */
function DiffHead({ repos }: { repos: NonNullable<FactoryArtifact["repos"]> }) {
  const t = useT();
  const repoName = useRepoNames();
  return (
    <ul className="space-y-2">
      {repos.map((r) => (
        <li key={r.slug} className="space-y-1 rounded-md border border-[var(--color-border)] p-3">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-medium break-words" title={r.slug}>{repoName(r.slug)}</span>
            <code className="font-mono text-xs">
              {r.base_sha.slice(0, 7)} → {r.head_sha.slice(0, 7)}
            </code>
            <code className="break-all font-mono text-xs text-[var(--color-muted-foreground)]">{r.ref}</code>
            <span className="text-xs text-[var(--color-muted-foreground)]">
              {t("factory.gates.diff.files", { count: r.files.length })}
            </span>
          </div>
          {r.local && (
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.gates.diff.local")}</p>
          )}
          {r.outside_plan.length > 0 && (
            <p className="text-xs text-[var(--color-warning)]">
              {t("factory.gates.diff.outside", { files: r.outside_plan.join(", ") })}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

function Document({ task, artifact, gate }: {
  task: FactoryTaskDetail;
  artifact: FactoryArtifact;
  gate: Gate | null;
}) {
  const t = useT();
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const { notes, diff } = splitDocument(artifact.content);
  const unseen = artifact.files_not_shown ?? [];
  const protectedPaths = artifact.kind === "protected";
  const tick = (file: string, on: boolean) => {
    const next = new Set(ticked);
    if (on) next.add(file);
    else next.delete(file);
    setTicked(next);
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t(protectedPaths ? "factory.gates.protected.title" : "factory.gates.diff.title")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        {gate && (
          <Callout tone="warning">
            {t(protectedPaths ? "factory.gates.protected.body" : "factory.gates.diff.body")}
            {/* The protected gate's reason is the sentence above; the diff gate's
                says why this diff waits (files outside the plan, say). */}
            {!protectedPaths && task.status_reason && (
              <span className="mt-1 block text-xs">{task.status_reason}</span>
            )}
          </Callout>
        )}
        {artifact.repos && artifact.repos.length > 0 && <DiffHead repos={artifact.repos} />}
        {/* Written by Celmis from the agent's series: plain text, never rendered.
            With the head above it is the record an approval covers, folded. */}
        {notes && (artifact.repos?.length ? (
          <details className="text-xs">
            <summary className="cursor-pointer text-[var(--color-muted-foreground)]">
              {t("factory.gates.diff.record")}
            </summary>
            <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md bg-[var(--color-muted)] p-3 font-mono text-xs">
              {notes}
            </pre>
          </details>
        ) : (
          <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md bg-[var(--color-muted)] p-3 font-mono text-xs">
            {notes}
          </pre>
        ))}
        {diff.trim() && <DiffViewer diff={diff} />}
        {gate && unseen.length > 0 && (
          <fieldset className="space-y-2">
            <legend className="mb-1 text-sm font-medium">{t("factory.gates.notShown")}</legend>
            {unseen.map((file) => (
              <label key={file} className="flex items-center gap-2 break-all font-mono text-xs">
                <Checkbox checked={ticked.has(file)} onChange={(e) => tick(file, e.target.checked)} />
                {file}
              </label>
            ))}
          </fieldset>
        )}
        {gate && (
          <Decide
            task={task}
            gate={gate}
            artifact={artifact}
            approval={seenApproval(artifact, ticked)}
            rejectNote={t("factory.gates.cancelNote")}
          />
        )}
      </CardContent>
    </Card>
  );
}
