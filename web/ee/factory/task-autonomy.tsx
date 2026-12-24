"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * A task's own autonomy level, L1 or L2, in place of the workspace's.
 *
 * Set when the task is made (`autonomy` on `POST /api/factory/tasks`) or later
 * on its page (`POST /api/factory/tasks/{id}/autonomy`, null for the
 * workspace's again). Only the workspace's owner may (`can_grant`; on a task,
 * `can_set_autonomy`, which is also false on a step, whose level is its
 * complex task's, and on a merged task). A change counts from the next gate:
 * a run under way and a gate already waiting keep the level they began with,
 * but an open pull request is merged on the next tick once CI is green at L2,
 * which the confirmation says.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { useConfirm } from "@/components/ui/confirm-dialog";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { LEVEL_HINT } from "@/ee/factory/policy-form";
import { ApiError } from "@/lib/api";
import type { FactoryStatusDoc, FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** "workspace": no level of the task's own. */
export type AutonomyChoice = "workspace" | "L1" | "L2";

type Level = "L0" | "L1" | "L2";

export const choiceOf = (override: "L1" | "L2" | null | undefined): AutonomyChoice =>
  override ?? "workspace";

export const overrideOf = (choice: AutonomyChoice): "L1" | "L2" | null =>
  choice === "workspace" ? null : choice;

/** What a new task's body carries: a level only from the workspace's owner
 *  and only when it is not the workspace's (anyone else's is a 403). */
export function autonomyField(canGrant: boolean, choice: AutonomyChoice): { autonomy?: "L1" | "L2" } {
  const own = overrideOf(choice);
  return canGrant && own ? { autonomy: own } : {};
}

/** The level a choice runs the task at, when the workspace's is known. */
export function effectiveLevel(choice: AutonomyChoice, workspace: Level | null | undefined): Level | null {
  return choice === "workspace" ? workspace ?? null : choice;
}

/** The three choices and, under them, what the chosen level means. */
export function AutonomyFields({ value, onChange, workspaceLevel }: {
  value: AutonomyChoice;
  onChange: (v: AutonomyChoice) => void;
  workspaceLevel: Level | null | undefined;
}) {
  const t = useT();
  const level = effectiveLevel(value, workspaceLevel);
  return (
    <div className="space-y-1.5">
      <SegmentedControl<AutonomyChoice>
        size="sm"
        label={t("factory.taskAutonomy.label")}
        value={value}
        onValueChange={onChange}
        className="max-w-full"
        segments={[
          {
            value: "workspace",
            label: workspaceLevel
              ? t("factory.taskAutonomy.workspace", { level: workspaceLevel })
              : t("factory.taskAutonomy.workspaceUnknown"),
          },
          { value: "L1", label: "L1" },
          { value: "L2", label: "L2" },
        ]}
      />
      {level && <p className="text-xs text-[var(--color-muted-foreground)]">{t(LEVEL_HINT[level])}</p>}
    </div>
  );
}

/** The workspace's level, for "As the workspace (Lx)": the status document's,
 *  else the task's own when it runs at the workspace's. */
export function workspaceLevelOf(
  status: FactoryStatusDoc,
  task?: Pick<FactoryTaskDetail, "autonomy" | "autonomy_source">,
): Level | null {
  if (status.workspace_autonomy) return status.workspace_autonomy;
  return task?.autonomy_source === "workspace" && task.autonomy ? task.autonomy : null;
}

/** The sentence for a refused change: who may, and what cannot be changed. */
function refusal(t: ReturnType<typeof useT>, err: Error): string {
  const code = err instanceof ApiError ? err.status : 0;
  if (code === 403) return t("factory.taskAutonomy.notOwner");
  if (code === 409) return t("factory.taskAutonomy.locked");
  return t("factory.taskAutonomy.failed");
}

/** The task page's switch, for the workspace's owner; nothing for anyone else. */
export function TaskAutonomySwitch({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const saved = choiceOf(task.autonomy_override);
  const [asked, setAsked] = useState<AutonomyChoice | null>(null);

  const save = useMutation({
    mutationFn: (choice: AutonomyChoice) => factoryWriteApi.setAutonomy(token!, task.id, overrideOf(choice)),
    onSuccess: (fresh) => {
      qc.setQueryData(["factory-task", task.id], fresh);
      // The complex view, the overview and the list show the level too.
      qc.invalidateQueries({ queryKey: ["factory-complex", task.id] });
      qc.invalidateQueries({ queryKey: ["factory-overview"] });
      qc.invalidateQueries({ queryKey: ["factory-tasks"] });
      toast.success(t("factory.taskAutonomy.saved"));
    },
    onError: (err: Error) => {
      toast.error(refusal(t, err), { description: err.message || undefined });
      qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onSettled: () => setAsked(null),
  });

  if (!task.can_set_autonomy) return null;
  const workspace = workspaceLevelOf(status, task);

  const choose = async (choice: AutonomyChoice) => {
    if (save.isPending || choice === saved) return;
    // Asked only on the way to L2: the warning is about what L2 does.
    if (effectiveLevel(choice, workspace) === "L2" && task.autonomy !== "L2") {
      setAsked(choice);
      const ok = await confirm({
        title: t("factory.taskAutonomy.confirmL2"),
        description: t("factory.policy.l2Warning"),
        consequences: [
          t("factory.taskAutonomy.when"),
          ...(task.status === "pr_open" ? [t("factory.taskAutonomy.prOpen")] : []),
        ],
        confirmLabel: t("factory.taskAutonomy.confirmL2Button"),
      });
      if (!ok) {
        setAsked(null);
        return;
      }
    }
    setAsked(choice);
    save.mutate(choice);
  };

  return (
    <section
      aria-label={t("factory.taskAutonomy.label")}
      className="space-y-2 rounded-xl border border-[var(--color-border)] p-4"
    >
      <h2 className="text-sm font-medium">{t("factory.taskAutonomy.label")}</h2>
      <AutonomyFields value={asked ?? saved} onChange={(v) => void choose(v)} workspaceLevel={workspace} />
      <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.taskAutonomy.when")}</p>
      {dialog}
    </section>
  );
}
