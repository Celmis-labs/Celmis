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

import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RotateCcwIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { ApiError } from "@/lib/api";
import { factoryApi, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { cn } from "@/lib/utils";

type From = "start" | "implement";

/** `where-it-can`: where the server says the task can start again (its
 *  `retry_from`, read first), for a line that does not carry it (the
 *  overview, a stopped complex task's banner). One POST: a refusal is shown,
 *  never answered by a start that plans (and pays) again. */
type Retry = From | "where-it-can";

export async function retryAs(token: string, taskId: string, from: Retry) {
  if (from !== "where-it-can") return factoryWriteApi.retry(token, taskId, from);
  const task = await factoryApi.task(token, taskId);
  return factoryWriteApi.retry(token, taskId, task.retry_from ?? "start");
}

/** The complex task's money limit refuses the run (402): not an error of
 *  the click, a limit the owner raises in the factory's settings. */
const overLimit = (err: Error) => (err instanceof ApiError ? err.status : 0) === 402;

/** What a refused retry says: our sentence, and the server's own words. */
function refusal(t: ReturnType<typeof useT>, err: Error): { title: string; detail?: string } {
  const code = err instanceof ApiError ? err.status : 0;
  const title = code === 402 ? t("factory.retryTask.overLimit")
    : code === 409 ? t("factory.retryTask.changed")
    : code === 403 ? t("factory.gates.noReview")
      : code === 404 || code === 405 ? t("factory.retryTask.unavailable")
        : t("factory.retryTask.failed");
  const detail = err.message && err.message !== title ? err.message : undefined;
  return { title, detail };
}

/** A refusal under the button as well as in a toast: a toast goes by, and
 *  a click that did nothing must say so where it was made. */
function Refused({ error }: { error: Error | null }) {
  const t = useT();
  if (!error) return null;
  const { title, detail } = refusal(t, error);
  const limit = overLimit(error);
  return (
    <p
      role="alert"
      className={cn("basis-full text-xs [overflow-wrap:anywhere]",
        limit ? "text-[var(--color-foreground)]" : "text-[var(--color-destructive)]")}
    >
      {title}
      {detail && <span className="block text-[var(--color-muted-foreground)]">{detail}</span>}
      {limit && (
        <Link href="/factory?settings=1" className="mt-0.5 inline-block font-medium underline underline-offset-4">
          {t("factory.stopped.openSettings")}
        </Link>
      )}
    </p>
  );
}

function useRetry(taskId: string) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (from: Retry) => retryAs(token!, taskId, from),
    onSuccess: () => toast.success(t("factory.retryTask.done")),
    onError: (err) => {
      // The limit is said under the button, with the way to raise it.
      if (overLimit(err)) return;
      const { title, detail } = refusal(t, err);
      toast.error(title, detail ? { description: detail } : undefined);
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
      <Refused error={retry.error} />
    </div>
  );
}

/** A line of the overview's "Blocked" run again: a failed task from the
 *  start; a stopped step where the server says it can start. The choice of
 *  step is on the task's page. */
export function RetryButton({ taskId, canReview, status, from = "start" }: {
  taskId: string;
  /** The line's `can_review`: absent is no. */
  canReview?: boolean;
  status: FactoryStatusDoc;
  from?: "start" | "where-it-can";
}) {
  const t = useT();
  const retry = useRetry(taskId);
  if (!status.licensed || canReview !== true) return null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" loading={retry.isPending} onClick={() => retry.mutate(from)}>
        <RotateCcwIcon aria-hidden className="size-4" />
        {t("factory.retryTask.start")}
      </Button>
      <Refused error={retry.error} />
    </div>
  );
}
