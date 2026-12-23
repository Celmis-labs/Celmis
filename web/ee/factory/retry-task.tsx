"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * A failed or cancelled task run again (`POST /api/factory/tasks/{id}/retry`):
 * from the start, which plans it again, or, while the server says the
 * approved plan still holds (`retry_from === "implement"`), from
 * implementation. A cancelled task is offered it only once the server says
 * where it can start (`retry_from`): a cancelled step holds the steps after
 * it. The server answers 409 when the task is no longer failed or cancelled,
 * or its text changed since the plan was approved; the task is read again.
 *
 * Offered to who may decide the task's gates (`can_review`: review or admin
 * on every repository of the task), the right the server asks for a retry.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RotateCcwIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { ApiError } from "@/lib/api";
import type { FactoryStatusDoc, FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

type From = "start" | "implement";

function useRetry(taskId: string) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (from: From) => factoryWriteApi.retry(token!, taskId, from),
    onSuccess: () => toast.success(t("factory.retryTask.done")),
    onError: (err) => {
      const code = err instanceof ApiError ? err.status : 0;
      toast.error(
        code === 409 ? t("factory.retryTask.changed")
          : code === 403 ? t("factory.gates.noReview")
            : code === 404 || code === 405 ? t("factory.retryTask.unavailable")
              : err.message || t("factory.retryTask.failed"),
      );
    },
    // Whatever the answer, the task and the overview are read again.
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["factory-task", taskId] });
      void qc.invalidateQueries({ queryKey: ["factory-overview"] });
      void qc.invalidateQueries({ queryKey: ["factory-tasks"] });
    },
  });
}

/** May be run again: a failed task always (from the start at least), a
 *  cancelled one where the server says it can start. */
export function retryable(task: Pick<FactoryTaskDetail, "status" | "retry_from">): boolean {
  return task.status === "failed" || (task.status === "cancelled" && !!task.retry_from);
}

/** Beside a failed or cancelled task's reason on its page. */
export function RetryTask({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const retry = useRetry(task.id);
  if (!status.licensed || task.can_review !== true || !retryable(task)) return null;
  const pending = retry.isPending ? retry.variables : null;
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" loading={pending === "start"} disabled={retry.isPending} onClick={() => retry.mutate("start")}>
        <RotateCcwIcon aria-hidden className="size-4" />
        {t("factory.retryTask.start")}
      </Button>
      {task.retry_from === "implement" && (
        <Button
          size="sm"
          variant="outline"
          loading={pending === "implement"}
          disabled={retry.isPending}
          onClick={() => retry.mutate("implement")}
        >
          {t("factory.retryTask.implement")}
        </Button>
      )}
    </div>
  );
}

/** A failed task's line in the overview's "Blocked": run it again from the
 *  start. The choice of step is on the task's page. */
export function RetryButton({ taskId, canReview, status }: {
  taskId: string;
  /** The line's `can_review`: absent is no. */
  canReview?: boolean;
  status: FactoryStatusDoc;
}) {
  const t = useT();
  const retry = useRetry(taskId);
  if (!status.licensed || canReview !== true) return null;
  return (
    <Button size="sm" variant="outline" loading={retry.isPending} onClick={() => retry.mutate("start")}>
      <RotateCcwIcon aria-hidden className="size-4" />
      {t("factory.retryTask.start")}
    </Button>
  );
}
