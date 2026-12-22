"use client";

/**
 * "Preview an agent brief": paste a task, read the text an agent would be
 * given for it.
 *
 * The brief is not a preview of something else. It is what the `brief` tool
 * returns, built from exactly the packs this person may see, so a pack that
 * reads badly here reads badly to the agent, and this is where to find out.
 * It is a diagnostic about the pack, not a search, which is why it lives on
 * the pack page and not on the search page.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { SparklesIcon } from "lucide-react";

import { codebaseApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { CodeViewer } from "@/components/code-viewer";
import { PackTruncatedNotice } from "@/components/codebase/pack-search";
import { Button } from "@/components/ui/button";
import { CharCount } from "@/components/ui/char-count";
import { TextareaField } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";

/** `MAX_TASK` in the brief route: the longest task the API accepts. */
export const TASK_MAX = 8000;

export function BriefButton() {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button type="button" variant="outline" className="w-full" data-tour="codebase-brief" onClick={() => setOpen(true)}>
        <SparklesIcon />{t("codebase.brief.open")}
      </Button>
      {open && <BriefDialog open={open} onOpenChange={setOpen} />}
    </>
  );
}

function BriefDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useT();
  const token = useToken();
  const [task, setTask] = useState("");
  const brief = useMutation({ mutationFn: () => codebaseApi.brief(token!, task.trim()) });

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      size="md"
      title={t("codebase.brief.title")}
      description={t("codebase.brief.desc")}
      submitLabel={t("codebase.brief.build")}
      cancelLabel={t("ui.forms.dialog.close")}
      submitting={brief.isPending}
      submitDisabled={!task.trim() || !token}
      onSubmit={() => brief.mutate()}
      error={brief.isError ? (brief.error as Error).message : undefined}
    >
      <TextareaField
        label={t("codebase.brief.taskLabel")}
        rows={5}
        maxLength={TASK_MAX}
        value={task}
        onChange={(e) => setTask(e.target.value)}
        placeholder={t("codebase.brief.placeholder")}
        hint={<CharCount count={task.length} max={TASK_MAX} />}
      />
      {brief.data && (
        <div className="space-y-3">
          {brief.data.truncated && <PackTruncatedNotice />}
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("codebase.brief.resultNote")}</p>
          <CodeViewer code={brief.data.text} label={t("codebase.brief.copy")} wrap language="md" maxHeightClass="max-h-72" />
          {brief.data.items.length > 0 && (
            <div className="space-y-1">
              <div className="text-xs font-medium">{t("codebase.brief.sources")}</div>
              <ul className="space-y-0.5 text-xs">
                {brief.data.items.map((item) => (
                  <li key={item.item_id} className="break-all">
                    <code>{item.pack_slug}/{item.path}</code>{" "}
                    <span className="text-[var(--color-muted-foreground)]">· {t(`codebase.kind.${item.kind}`)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </FormDialog>
  );
}
