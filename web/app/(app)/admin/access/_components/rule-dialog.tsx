"use client";

// Page-local: composes FormDialog for one access rule (new, or an existing one filled in).

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { accessApi, type AccessRule, type AccessVisibility, type Team } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, TextareaField } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { Select, type SelectOption } from "@/components/ui/select";
import { TagInput } from "@/components/ui/tag-input";
import {
  bodyOf, canSave, DENY_PRESETS, mergeGlobs, ruleFor, type RuleForm,
} from "./access-model";

/**
 * New rule and Edit are the same dialog with the same eight fields. A rule is
 * one per team and repository: editing opens it filled in with its repository
 * and team fixed, and choosing a pair that already has a rule in a new one says
 * that saving replaces it. The API call is the one the page always made
 * (`PUT /api/access/rules`, which upserts).
 */
export function RuleDialog({
  open, onOpenChange, initial, editing, repoOptions, reposState, onRetryRepos, teams, rules,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initial: RuleForm;
  editing: boolean;
  repoOptions: SelectOption[];
  reposState: "loading" | "error" | "ready";
  onRetryRepos: () => void;
  teams: Team[];
  rules: readonly AccessRule[];
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [form, setForm] = useState<RuleForm>(initial);
  const set = (patch: Partial<RuleForm>) => setForm((f) => ({ ...f, ...patch }));

  const save = useMutation({
    mutationFn: () => accessApi.upsertRule(token!, bodyOf(form)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["access", "rules"] });
      qc.invalidateQueries({ queryKey: ["access", "unruled"] });
      toast.success(t("admin.access.ruleSaved"));
      onOpenChange(false);
    },
    onError: (e) => toast.error(t("admin.access.error", { message: (e as Error).message })),
  });

  const existing = editing ? undefined : ruleFor(rules, form.repoSlug, form.teamId);
  const noRepos = reposState === "ready" && repoOptions.length === 0;

  const visibility: SelectOption[] = [
    { value: "code", label: t("admin.access.seesCode") },
    { value: "metadata", label: t("admin.access.seesStructure") },
    { value: "none", label: t("admin.access.seesNone") },
  ];

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={editing ? t("admin.access.editRule") : t("admin.access.newRule")}
      description={t("admin.access.ruleDialogDescription")}
      size="md"
      submitLabel={t("common.save")}
      submitting={save.isPending}
      submitDisabled={!canSave(form)}
      onSubmit={() => save.mutate()}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("admin.access.repoLabel")}>
          {reposState === "error" ? (
            <Callout tone="danger">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>{t("common.loadError")}</span>
                <Button type="button" size="sm" variant="outline" onClick={onRetryRepos}>
                  {t("common.retry")}
                </Button>
              </div>
            </Callout>
          ) : noRepos ? (
            <p className="py-2 text-sm text-[var(--color-muted-foreground)]">
              {t("admin.access.noRepos")}{" "}
              <Link href="/repositories" className="underline text-[var(--color-primary)]">
                {t("admin.access.noReposLink")}
              </Link>
            </p>
          ) : (
            (p) => (
              <Select
                id={p.id}
                className="w-full"
                value={form.repoSlug}
                onChange={(v) => set({ repoSlug: v })}
                disabled={reposState === "loading" || editing}
                options={repoOptions}
                placeholder={reposState === "loading" ? t("admin.access.loading") : t("admin.access.selectOption")}
              />
            )
          )}
        </Field>
        <Field
          label={t("admin.access.teamLabel")}
          hint={teams.length === 0 ? (
            <>
              {t("admin.access.noTeams")}{" "}
              <Link href="/admin/teams" className="underline text-[var(--color-primary)]">
                {t("admin.access.noTeamsLink")}
              </Link>
            </>
          ) : undefined}
        >
          {(p) => (
            <Select
              id={p.id}
              className="w-full"
              value={form.teamId}
              onChange={(v) => set({ teamId: v })}
              disabled={editing}
              options={teams.map((team) => ({ value: team.id, label: team.name }))}
              placeholder={t("admin.access.selectOption")}
            />
          )}
        </Field>
      </div>

      {existing && <Callout tone="warning">{t("admin.access.replacesRule")}</Callout>}

      <Field label={t("admin.access.seesLabel")} hint={t("admin.access.seesHint")}>
        {(p) => (
          <Select
            id={p.id}
            className="w-full"
            value={form.visibility}
            onChange={(v) => set({ visibility: v as AccessVisibility })}
            options={visibility}
          />
        )}
      </Field>

      <Field label={t("admin.access.hiddenLabel")} hint={t("admin.access.hiddenHint")}>
        <TagInput
          mono
          value={form.deny}
          onChange={(deny) => set({ deny })}
          placeholder="**/credentials/**"
        />
      </Field>
      <div className="-mt-2 flex flex-wrap items-center gap-1.5">
        <span className="text-xs text-[var(--color-muted-foreground)]">{t("admin.access.quickAdd")}</span>
        {DENY_PRESETS.map((preset) => (
          <Button
            key={preset.key}
            type="button"
            variant="outline"
            size="xs"
            onClick={() => set({ deny: mergeGlobs(form.deny, preset.globs) })}
          >
            + {t(preset.labelKey)}
          </Button>
        ))}
      </div>

      <Field label={t("admin.access.onlyLabel")} hint={t("admin.access.onlyHint")} optional>
        <TagInput
          mono
          value={form.allow}
          onChange={(allow) => set({ allow })}
          placeholder="src/api/**"
        />
      </Field>

      <Field label={t("admin.access.tagsLabel")} hint={t("admin.access.tagsHint")} optional>
        <TagInput value={form.tags} onChange={(tags) => set({ tags })} placeholder="creds, crypto, db" />
      </Field>

      <TextareaField
        label={t("admin.access.noteLabel")}
        optional
        rows={2}
        value={form.note}
        onChange={(e) => set({ note: e.target.value })}
        placeholder={t("admin.access.notePlaceholder")}
      />
    </FormDialog>
  );
}
