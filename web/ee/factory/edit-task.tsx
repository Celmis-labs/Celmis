"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * Edit a manual task's title and text (`POST /api/factory/tasks/{id}/edit`).
 * The server writes a new version of the brief and audits it. Before a plan
 * waits, the next run reads the new text; once a plan waits for approval or
 * was approved, saving sends the plan back: a running implementation stops,
 * nothing it wrote is pushed, and a new plan for the new text waits for
 * approval. A tracker task is edited in its tracker, so it has no button here.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { DESCRIPTION_MAX, TITLE_MAX, endedWith, factoryWriteApi } from "@/ee/factory/factory-api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** Where the server takes an edit (pipeline.EDITABLE); the last two send the plan back. */
const EDITABLE = ["new", "clarifying", "planning", "awaiting_plan_approval", "implementing"];
const SENDS_BACK = ["awaiting_plan_approval", "implementing"];

export function EditTask({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const save = useMutation({
    mutationFn: () => factoryWriteApi.editTask(token!, task.id, { title, description }),
    onSuccess: (after) => {
      const ended = endedWith(after);
      if (ended !== null) toast.error(ended || t("factory.loop.failed"));
      else toast.success(t("factory.edit.saved"));
      setOpen(false);
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => toast.error(err.message || t("factory.loop.failed")),
  });

  if (task.source !== "manual" || !EDITABLE.includes(task.status) || !status.has_access) {
    return null;
  }
  if (!open) {
    return (
      <div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            setTitle(task.title);
            setDescription(latestArtifact(task.artifacts, "brief")?.content ?? "");
            setOpen(true);
          }}
        >
          {t("common.edit")}
        </Button>
      </div>
    );
  }
  return (
    <Card>
      <CardContent className="space-y-3 pt-5 text-sm sm:pt-6">
        <div className="space-y-1">
          <Label htmlFor="factory-edit-title">{t("factory.new.titleLabel")}</Label>
          <Input
            id="factory-edit-title"
            value={title}
            maxLength={TITLE_MAX}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="factory-edit-description">{t("factory.new.descriptionLabel")}</Label>
          <Textarea
            id="factory-edit-description"
            rows={8}
            value={description}
            maxLength={DESCRIPTION_MAX}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        {SENDS_BACK.includes(task.status) && (
          <Callout tone="warning">{t("factory.edit.sendsBack")}</Callout>
        )}
        <div className="flex gap-2">
          <Button size="sm" disabled={!title.trim() || save.isPending} onClick={() => save.mutate()}>
            {t("common.save")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
            {t("factory.new.cancel")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
