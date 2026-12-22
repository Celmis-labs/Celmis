"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * Comments on the plan that waits for approval, sent as one batch
 * (`POST /api/factory/tasks/{id}/plan/reject` with `comments`): a person
 * clicks a line, writes what to change there, does the same for other lines,
 * and sends them all at once. The agent then writes one new plan, whose
 * prompt has this plan and every comment (`planCommentBatch`).
 *
 * Drawn in the Plan tab in place of the rendered plan while the person
 * comments, so the plan is on the page once. The lines are the plan's text,
 * drawn as plain text: the agent wrote it. Approving the plan is the gate's
 * own button, under the plan.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { endedWith, factoryWriteApi, planCommentBatch, planLines } from "@/ee/factory/factory-api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function PlanComments({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const plan = latestArtifact(task.artifacts, "plan");
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [open, setOpen] = useState<number | null>(null);
  const batch = plan ? planCommentBatch(plan.content, drafts) : [];
  const send = useMutation({
    mutationFn: () => factoryWriteApi.sendPlanComments(token!, task.id, plan!.sha256, batch),
    onSuccess: (after) => {
      const ended = endedWith(after);
      if (ended !== null) toast.error(ended || t("factory.loop.failed"));
      else toast.success(t("factory.planComments.sent"));
      setDrafts({});
      setOpen(null);
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => toast.error(err.message || t("factory.loop.failed")),
  });

  if (!canCommentOnPlan(task, status) || !plan) return null;
  const lines = planLines(plan.content);
  return (
      <div className="space-y-3 text-sm">
        <p>{t("factory.planComments.intro")}</p>
        <ol className="rounded-md border font-mono text-xs">
          {lines.map((text, i) => {
            const line = i + 1;
            const label = t("factory.planComments.lineLabel", { line });
            return (
              <li key={line} className="border-b last:border-b-0">
                <button
                  type="button"
                  aria-label={label}
                  aria-expanded={open === line}
                  onClick={() => setOpen(open === line ? null : line)}
                  className={`flex w-full gap-3 px-2 py-1 text-left hover:bg-[var(--color-muted)] ${
                    drafts[line]?.trim() ? "bg-[var(--color-muted)]" : ""}`}
                >
                  <span className="w-8 shrink-0 text-right text-[var(--color-muted-foreground)]">
                    {line}
                  </span>
                  <span className="whitespace-pre-wrap break-words">{text || " "}</span>
                </button>
                {open === line && (
                  <div className="px-2 pb-2">
                    <Textarea
                      aria-label={label}
                      autoFocus
                      maxLength={4000}
                      value={drafts[line] ?? ""}
                      onChange={(e) => setDrafts({ ...drafts, [line]: e.target.value })}
                      className="font-sans"
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        <Button
          size="sm"
          variant="outline"
          disabled={batch.length === 0 || send.isPending}
          onClick={() => send.mutate()}
        >
          {t("factory.planComments.send", { count: batch.length })}
        </Button>
      </div>
  );
}

/** Whether this person may comment on the task's plan now. */
export function canCommentOnPlan(task: FactoryTaskDetail, status: FactoryStatusDoc): boolean {
  return status.licensed && status.has_access && task.status === "awaiting_plan_approval";
}
