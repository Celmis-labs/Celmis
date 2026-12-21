"use client";

/**
 * "Apply a fix manually": commit a line replacement to a pull request's branch
 * by naming the file, the lines and the new text. It was a card of eleven raw
 * fields at the foot of the Runs page; it belongs to a run, so it opens from
 * the run's menu with everything the run already knows filled in — and, when a
 * finding is open, the finding's file, line and suggestion.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";

import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { InlineHelp } from "@/components/ui/inline-help";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

// Apply-fix currently supports GitHub only — the "(n/a)" providers were
// noise in the select, so they are gone until the backend supports them.
const PROVIDER_OPTIONS = [{ value: "github", label: "github" }];

export type FixInitial = {
  repo?: string | null;
  pr_number?: number | null;
  head_ref?: string | null;
  head_sha?: string | null;
  file_path?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  replacement?: string | null;
  finding_id?: string | null;
};

export function ManualFixDialog({
  open, onOpenChange, runId, initial,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  runId: string;
  initial: FixInitial;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("reviews.afAdvancedTitle")}</DialogTitle>
          <DialogDescription>{t("reviews.afHelpIntro")}</DialogDescription>
        </DialogHeader>
        <ManualFixForm runId={runId} initial={initial} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ManualFixForm({
  runId, initial, onDone,
}: { runId: string; initial: FixInitial; onDone: () => void }) {
  const token = useToken();
  const t = useT();
  const s = (v: string | number | null | undefined) => (v == null ? "" : String(v));
  const [payload, setPayload] = useState({
    provider: "github" as "github" | "gitlab" | "bitbucket",
    repo: s(initial.repo),
    pr_number: s(initial.pr_number),
    head_ref: s(initial.head_ref),
    head_sha: s(initial.head_sha),
    file_path: s(initial.file_path),
    line_start: s(initial.line_start),
    line_end: s(initial.line_end ?? initial.line_start),
    replacement: s(initial.replacement),
    finding_id: s(initial.finding_id),
    commit_message: "",
  });
  const set = (patch: Partial<typeof payload>) => setPayload({ ...payload, ...patch });

  const submit = useMutation({
    mutationFn: () => {
      const body = {
        provider: payload.provider,
        repo: payload.repo.trim(),
        pr_number: Number(payload.pr_number),
        head_ref: payload.head_ref.trim(),
        head_sha: payload.head_sha.trim(),
        file_path: payload.file_path.trim(),
        line_start: Number(payload.line_start),
        line_end: Number(payload.line_end),
        replacement: payload.replacement,
        finding_id: payload.finding_id || undefined,
        commit_message: payload.commit_message || undefined,
      };
      return api<{ ok: boolean; commit_url: string | null; branch: string | null;
                  detail: string; check_state?: string; check_reason?: string }>(
        `/api/reviews/${encodeURIComponent(runId)}/apply-fix`,
        { method: "POST", token, json: body },
      );
    },
    onSuccess: (r) => {
      toast.success(t("reviews.committedTo", { branch: r.branch ?? "" }), { description: r.commit_url ?? undefined });
      onDone();
    },
    onError: (e: Error) => toast.error(t("reviews.applyFailed", { message: e.message })),
  });

  const fieldRow = "grid grid-cols-1 gap-3 sm:grid-cols-2";
  return (
    <form
      className="space-y-4 text-sm"
      onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}
    >
      <Callout tone="info">{t("reviews.afWhen")}</Callout>
      <p className="text-xs text-[var(--color-muted-foreground)]">
        {t("reviews.applyFixDescBefore")}
        <code>celmis-fix/&lt;pr&gt;-…</code>
        {t("reviews.applyFixDescAfter")}
      </p>
      <fieldset className="space-y-3 rounded-lg border border-[var(--color-border)] p-3">
        <legend className="px-1 text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
          {t("reviews.af.groupTarget")}
        </legend>
        <div className={fieldRow}>
          <div>
            <Label htmlFor="af-provider">{t("reviews.provider")}</Label>
            <Select id="af-provider" className="w-full" value={payload.provider}
              onChange={(v) => set({ provider: v as "github" | "gitlab" | "bitbucket" })}
              options={PROVIDER_OPTIONS} />
          </div>
          <div>
            <Label htmlFor="af-repo">{t("reviews.repoLabel")}</Label>
            <Input id="af-repo" value={payload.repo} onChange={(e) => set({ repo: e.target.value })} />
          </div>
          <div>
            <Label htmlFor="af-pr">{t("reviews.prNumberLabel")}</Label>
            <Input id="af-pr" inputMode="numeric" value={payload.pr_number}
              onChange={(e) => set({ pr_number: e.target.value })} />
          </div>
          <div>
            <Label htmlFor="af-ref">{t("reviews.af.headRef")}</Label>
            <Input id="af-ref" value={payload.head_ref} onChange={(e) => set({ head_ref: e.target.value })} />
          </div>
        </div>
        <div>
          <Label htmlFor="af-sha">{t("reviews.af.headSha")}</Label>
          <Input id="af-sha" className="font-mono" value={payload.head_sha}
            onChange={(e) => set({ head_sha: e.target.value })} />
        </div>
        <div>
          <Label htmlFor="af-file">{t("reviews.af.filePath")}</Label>
          <Input id="af-file" className="font-mono" value={payload.file_path}
            onChange={(e) => set({ file_path: e.target.value })} />
        </div>
      </fieldset>
      <fieldset className="space-y-3 rounded-lg border border-[var(--color-border)] p-3">
        <legend className="px-1 text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
          {t("reviews.af.groupChange")}
        </legend>
        <div className={fieldRow}>
          <div>
            <Label htmlFor="af-from">{t("reviews.af.lineStart")}</Label>
            <Input id="af-from" inputMode="numeric" value={payload.line_start}
              onChange={(e) => set({ line_start: e.target.value })} />
          </div>
          <div>
            <Label htmlFor="af-to">{t("reviews.af.lineEnd")}</Label>
            <Input id="af-to" inputMode="numeric" value={payload.line_end}
              onChange={(e) => set({ line_end: e.target.value })} />
          </div>
        </div>
        <div>
          <Label htmlFor="af-new">{t("reviews.replacementLabel")}</Label>
          <Textarea id="af-new" className="font-mono" rows={5} value={payload.replacement}
            onChange={(e) => set({ replacement: e.target.value })} />
        </div>
      </fieldset>
      <InlineHelp question={t("reviews.afHelpTitle")}>
        <p>{t("reviews.afHelpHow")}</p>
        <dl className="mt-2 space-y-1.5">
          {([
            ["run_id", "afHelpRunId"], ["provider / repo / pr_number", "afHelpRepo"],
            ["head_ref / head_sha", "afHelpHead"], ["file_path", "afHelpFile"],
            ["line_start / line_end", "afHelpLines"], ["replacement", "afHelpReplacement"],
          ] as const).map(([field, key]) => (
            <div key={field}>
              <dt><code className="text-2xs">{field}</code></dt>
              <dd>{t(`reviews.${key}`)}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2">{t("reviews.afHelpTip")}</p>
      </InlineHelp>
      <DialogFooter className="gap-2">
        <Button type="button" variant="outline" onClick={onDone}>{t("common.cancel")}</Button>
        <Button
          type="submit"
          disabled={!payload.repo || !payload.file_path || !payload.head_sha}
          loading={submit.isPending}
        >
          {submit.isPending ? t("reviews.applying") : t("reviews.applyFixButton")}
        </Button>
      </DialogFooter>
    </form>
  );
}
