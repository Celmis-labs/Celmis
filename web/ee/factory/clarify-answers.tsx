"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The clarify run's questions, waiting for a person (`clarifying` with the run
 * over): one answer per question, sent together
 * (`POST /api/factory/tasks/{id}/answers`). The answers become part of the
 * task's text; the plan run that follows reads them.
 *
 * The questions are the agent's text, so they are shown as plain text. An
 * empty answer is "no answer"; the server wants at least one.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { endedWith, factoryWriteApi } from "@/ee/factory/factory-api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** A clarify question line, as the server reads it (src/ee/factory/clarify.py). */
const QUESTION = /^\s*(?:[-*+]\s+|\d{1,3}[.)]\s+)?\**Q\**\s*[:.)]/i;

/** The clarification without its question lines: what the agent found. */
export function clarifyNotes(content: string): string {
  return content.split("\n").filter((line) => !QUESTION.test(line)).join("\n").trim();
}

export function ClarifyAnswers({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const clarification = latestArtifact(task.artifacts, "clarification");
  const questions = clarification?.questions ?? [];
  const [answers, setAnswers] = useState<string[]>([]);
  const send = useMutation({
    mutationFn: () => factoryWriteApi.answer(
      token!, task.id, clarification!.sha256, questions.map((_, i) => answers[i] ?? "")),
    onSuccess: (after) => {
      const ended = endedWith(after);
      if (ended !== null) toast.error(ended || t("factory.loop.failed"));
      else toast.success(t("factory.clarify.sent"));
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => toast.error(err.message || t("factory.loop.failed")),
  });

  const latest = task.runs.length > 0 ? task.runs[task.runs.length - 1] : undefined;
  const waiting = task.status === "clarifying" && latest?.stage === "clarify"
    && latest.status === "complete";
  if (!waiting || !status.has_access || !clarification || questions.length === 0) return null;
  const ready = answers.some((a) => a?.trim());
  const notes = clarifyNotes(clarification.content);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("factory.clarify.title")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p>{t("factory.clarify.intro")}</p>
        {notes && (
          <details className="rounded-md border px-3 py-2">
            <summary className="cursor-pointer text-[var(--color-muted-foreground)]">
              {t("factory.clarify.notes")}
            </summary>
            {/* The agent wrote it: plain text, never rendered. */}
            <p className="mt-2 whitespace-pre-wrap break-words">{notes}</p>
          </details>
        )}
        <ol className="space-y-3">
          {questions.map((q, i) => (
            <li key={i} className="space-y-1">
              <p className="whitespace-pre-wrap break-words font-medium">{q}</p>
              <Textarea
                aria-label={t("factory.clarify.answerLabel")}
                value={answers[i] ?? ""}
                maxLength={4000}
                onChange={(e) => {
                  const next = [...answers];
                  next[i] = e.target.value;
                  setAnswers(next);
                }}
              />
            </li>
          ))}
        </ol>
        <Button size="sm" disabled={!ready || send.isPending} onClick={() => send.mutate()}>
          {t("factory.clarify.send")}
        </Button>
      </CardContent>
    </Card>
  );
}
