"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * An open pull request the reviewer wants changed: "Request changes" asks
 * for a rework in words (`POST /api/factory/tasks/{id}/request-changes`).
 * The agent works on the same branch and the same pull request gets a new
 * commit on top; nothing is force-pushed.
 *
 * Offered only where the server would take it: a licence in force, the task
 * at `pr_open`, the review permission on every repository of the task
 * (`can_review`), and a `pr` artifact to name. The request names that
 * artifact's sha256, so a pull request that changed meanwhile is a 409 and
 * the page is read again.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MessageSquareDiffIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { CharCount } from "@/components/ui/char-count";
import { FormDialog } from "@/components/ui/form-dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { REQUEST_TEXT_MAX, factoryWriteApi } from "@/ee/factory/factory-api";
import { ApiError } from "@/lib/api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function RequestChanges({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const pr = latestArtifact(task.artifacts, "pr");

  const send = useMutation({
    mutationFn: () => factoryWriteApi.requestChanges(token!, task.id, { sha256: pr!.sha256, text: text.trim() }),
    onSuccess: () => {
      toast.success(t("factory.requestChanges.done"));
      setOpen(false);
      setText("");
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => {
      const code = err instanceof ApiError ? err.status : 0;
      if (code === 409) {
        void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
        setError(t("factory.requestChanges.changed"));
      } else if (code === 403) {
        setError(t("factory.gates.noReview"));
      } else if (code === 404 || code === 405) {
        setError(t("factory.requestChanges.unavailable"));
      } else {
        setError(err.message || t("factory.requestChanges.failed"));
      }
    },
  });

  if (!status.licensed || task.status !== "pr_open" || task.can_review !== true || !pr) return null;
  const length = text.trim().length;
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4">
        <p className="min-w-0 flex-1 basis-64 text-sm text-[var(--color-muted-foreground)]">
          {t("factory.requestChanges.hint")}
        </p>
        <Button variant="outline" onClick={() => { setError(null); setOpen(true); }}>
          <MessageSquareDiffIcon aria-hidden className="size-4" />
          {t("factory.requestChanges.button")}
        </Button>
      </div>
      <FormDialog
        open={open}
        onOpenChange={setOpen}
        size="md"
        title={t("factory.requestChanges.title")}
        description={t("factory.requestChanges.description")}
        submitLabel={t("factory.requestChanges.submit")}
        onSubmit={() => send.mutate()}
        submitting={send.isPending}
        submitDisabled={length === 0 || length > REQUEST_TEXT_MAX}
        error={error}
      >
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between gap-2">
            <Label htmlFor="factory-request-changes">{t("factory.requestChanges.label")}</Label>
            <CharCount count={length} max={REQUEST_TEXT_MAX} />
          </div>
          <Textarea
            id="factory-request-changes"
            value={text}
            rows={6}
            maxLength={REQUEST_TEXT_MAX}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("factory.requestChanges.placeholder")}
            autoFocus
          />
        </div>
      </FormDialog>
    </>
  );
}
