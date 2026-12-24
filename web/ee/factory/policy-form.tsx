"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The workspace's factory policy (`/api/factory/policy`): how far a task goes
 * without a person (autonomy), the language its plan, commits and pull
 * request are written in, and what one run may spend. The rest of the policy
 * keeps its values; the engine is chosen above this.
 *
 * Drawn only for the people who give access (`can_grant`); the server decides
 * again (403 for anybody else) and refuses a value out of range (422) with a
 * sentence, shown as it is. New runs follow a change.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { OptionCard } from "@/components/ui/option-card";
import {
  factoryWriteApi, type FactoryPolicy, type FactoryPolicyChange, type FactoryPolicyDoc,
} from "@/ee/factory/factory-api";
import { usd, type FactoryStatusDoc } from "@/lib/factory";
import { AUTONOMY_KEY } from "@/lib/factory-complex";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { BUDGET_MAX, budgetOk, languageOk } from "@/ee/factory/policy-logic";

const KEY = ["factory-policy"];

/** What each level means in practice, under its name. */
export const LEVEL_HINT: Record<FactoryPolicy["autonomy"], string> = {
  L0: "factory.policy.hintL0",
  L1: "factory.policy.hintL1",
  L2: "factory.policy.hintL2",
};

export function PolicyForm({ status }: { status: FactoryStatusDoc }) {
  const token = useToken();
  const shown = !!status.can_grant && !!status.licensed;
  const doc = useQuery({
    queryKey: KEY,
    queryFn: () => factoryWriteApi.policy(token!),
    enabled: !!token && shown,
  });
  if (!shown || !doc.data) return null;
  // A saved policy starts the fields again from what the server keeps.
  return <PolicyFields key={doc.dataUpdatedAt} doc={doc.data} />;
}

function PolicyFields({ doc }: { doc: FactoryPolicyDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const saved = doc.policy;
  const [autonomy, setAutonomy] = useState(saved.autonomy);
  const [language, setLanguage] = useState(saved.language);
  const [budget, setBudget] = useState(String(saved.run_budget_usd));

  const save = useMutation({
    mutationFn: (change: FactoryPolicyChange) => factoryWriteApi.setPolicy(token!, change),
    onSuccess: (next) => {
      toast.success(t("factory.policy.saved"));
      qc.setQueryData(KEY, next);
      // The overview and the task pages show the autonomy level.
      void qc.invalidateQueries({ queryKey: ["factory-overview"] });
      void qc.invalidateQueries({ queryKey: ["factory-complex"] });
    },
    onError: (e: Error) => toast.error(e.message || t("factory.policy.failed")),
  });

  const languageValid = languageOk(language);
  const budgetValid = budgetOk(budget);
  const change: FactoryPolicyChange = {};
  if (autonomy !== saved.autonomy) change.autonomy = autonomy;
  if (language.trim() !== saved.language) change.language = language.trim();
  if (budgetValid && Number(budget) !== saved.run_budget_usd) change.run_budget_usd = Number(budget);
  const dirty = Object.keys(change).length > 0;
  const levels = doc.autonomy_levels.filter((l): l is FactoryPolicy["autonomy"] => l in LEVEL_HINT);

  return (
    <form
      className="space-y-5 border-t border-[var(--color-border)] pt-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty && languageValid && budgetValid && !save.isPending) save.mutate(change);
      }}
    >
      <fieldset className="space-y-2">
        <legend className="mb-2 text-sm font-medium">{t("factory.policy.autonomyLabel")}</legend>
        {levels.map((level) => (
          <OptionCard
            key={level}
            name="factory-autonomy"
            value={level}
            checked={autonomy === level}
            onCheckedChange={(on) => on && setAutonomy(level)}
            title={t(AUTONOMY_KEY[level])}
            description={t(LEVEL_HINT[level])}
          />
        ))}
        {autonomy === "L2" && (
          <Callout tone="warning" variant="soft">{t("factory.policy.l2Warning")}</Callout>
        )}
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.policy.hardStops")}</p>
      </fieldset>

      <div className="space-y-1.5">
        <Label htmlFor="factory-policy-language">{t("factory.policy.languageLabel")}</Label>
        <Input
          id="factory-policy-language"
          value={language}
          placeholder="uk"
          maxLength={12}
          autoComplete="off"
          spellCheck={false}
          className="max-w-40 font-mono"
          aria-invalid={!languageValid}
          aria-describedby="factory-policy-language-hint"
          onChange={(e) => setLanguage(e.target.value)}
        />
        <p
          id="factory-policy-language-hint"
          className={languageValid ? "text-xs text-[var(--color-muted-foreground)]" : "text-xs text-[var(--color-destructive)]"}
        >
          {t(languageValid ? "factory.policy.languageHint" : "factory.policy.languageInvalid")}
        </p>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="factory-policy-budget">{t("factory.policy.budgetLabel")}</Label>
        <Input
          id="factory-policy-budget"
          type="number"
          inputMode="decimal"
          min={0.01}
          max={BUDGET_MAX}
          step={0.01}
          value={budget}
          className="max-w-40 tabular-nums"
          aria-invalid={!budgetValid}
          aria-describedby="factory-policy-budget-hint"
          onChange={(e) => setBudget(e.target.value)}
        />
        <p
          id="factory-policy-budget-hint"
          className={budgetValid ? "text-xs text-[var(--color-muted-foreground)]" : "text-xs text-[var(--color-destructive)]"}
        >
          {budgetValid
            ? t("factory.policy.budgetHint", {
              multiple: saved.task_cost_multiple,
              limit: usd(Number(budget) * saved.task_cost_multiple),
            })
            : t("factory.policy.budgetInvalid")}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={!dirty || !languageValid || !budgetValid} loading={save.isPending}>
          {t("factory.policy.save")}
        </Button>
        {/* Said, so a disabled button does not read as a broken one. */}
        {!dirty && <span className="text-xs text-[var(--color-muted-foreground)]">{t("factory.policy.unchanged")}</span>}
      </div>
    </form>
  );
}
