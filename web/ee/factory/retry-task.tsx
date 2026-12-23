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

/** `implement` while the approved plan still holds, else `start`: the server
 *  answers 409 to an implementation it cannot take, and `start` is tried
 *  then. For a line of the overview, which does not carry `retry_from`. */
type Retry = From | "implement-or-start";

export async function retryAs(token: string, taskId: string, from: Retry) {
  if (from !== "implement-or-start") return factoryWriteApi.retry(token, taskId, from);
  try {
    return await factoryWriteApi.retry(token, taskId, "implement");
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) return factoryWriteApi.retry(token, taskId, "start");
    throw err;
  }
}

function useRetry(taskId: string) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (from: Retry) => retryAs(token!, taskId, from),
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
          // The longest label of the row: on a phone it wraps inside the
          // error box instead of widening the page.
          className="h-auto min-h-11 max-w-full whitespace-normal py-2 text-left sm:h-auto sm:min-h-8 sm:py-1.5"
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

/** A line of the overview's "Blocked" run again: a failed task from the
 *  start; a cancelled step from implementation while its plan still holds,
 *  else from the start. The choice of step is on the task's page. */
export function RetryButton({ taskId, canReview, status, from = "start" }: {
  taskId: string;
  /** The line's `can_review`: absent is no. */
  canReview?: boolean;
  status: FactoryStatusDoc;
  from?: "start" | "implement-or-start";
}) {
  const t = useT();
  const retry = useRetry(taskId);
  if (!status.licensed || canReview !== true) return null;
  return (
    <Button size="sm" variant="outline" loading={retry.isPending} onClick={() => retry.mutate(from)}>
      <RotateCcwIcon aria-hidden className="size-4" />
      {t("factory.retryTask.start")}
    </Button>
  );
}
