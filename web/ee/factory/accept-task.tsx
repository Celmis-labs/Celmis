"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * A tracker task that waits for a member (`needs_triage`,
 * `awaiting_task_approval`): the text no agent has read yet, and the button
 * that takes the task (`POST /api/factory/tasks/{id}/accept`).
 *
 * The held-back text was written by people who are not linked members of the
 * workspace, so it is shown as plain text, never rendered. Taking the task
 * names the text by its sha256: if the tracker changed it meanwhile, the
 * server answers 409 and the page is read again.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { ApiError } from "@/lib/api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

const WAITING = ["needs_triage", "awaiting_task_approval"];

type Held = { kind: string; id: string; author: string; text: string };

function heldOf(content: string | undefined): Held[] {
  if (!content) return [];
  try {
    const parsed: unknown = JSON.parse(content);
    return Array.isArray(parsed) ? (parsed as Held[]) : [];
  } catch {
    return [];
  }
}

export function AcceptTask({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const artifact = latestArtifact(task.artifacts, "held_back");
  const held = heldOf(artifact?.content);
  const take = useMutation({
    mutationFn: () => factoryWriteApi.acceptTask(token!, task.id, artifact!.sha256),
    onSuccess: () => {
      toast.success(t("factory.accept.done"));
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => {
      const changed = err instanceof ApiError && err.status === 409
        && (err.body as { code?: string } | null)?.code === "held_back_changed";
      toast.error(changed ? t("factory.accept.changed") : err.message || t("factory.accept.failed"));
      if (changed) void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
  });

  if (!WAITING.includes(task.status)) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("factory.accept.title")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p>
          {task.status === "needs_triage" ? t("factory.accept.needsTriage") : t("factory.accept.untrusted")}
        </p>
        {held.length === 0 ? (
          <p className="text-[var(--color-muted-foreground)]">{t("factory.accept.nothingHeld")}</p>
        ) : (
          <ul className="space-y-2">
            {held.map((h) => (
              <li key={`${h.kind}:${h.id}`} className="rounded-md border p-3">
                <div className="mb-1 text-xs text-[var(--color-muted-foreground)]">
                  {h.kind === "description" ? t("factory.accept.description") : t("factory.accept.comment")}
                  {" · "}
                  {t("factory.accept.by", { author: h.author || "?" })}
                </div>
                <pre className="whitespace-pre-wrap break-words font-sans">{h.text}</pre>
              </li>
            ))}
          </ul>
        )}
        {status.has_access && artifact ? (
          <Button size="sm" disabled={take.isPending} onClick={() => take.mutate()}>
            {t("factory.accept.button")}
          </Button>
        ) : (
          <Callout tone="info">{t("factory.accept.noAccess")}</Callout>
        )}
      </CardContent>
    </Card>
  );
}
