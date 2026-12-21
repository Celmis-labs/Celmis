"use client";

/**
 * The workspace budget, while it moves to Settings › Workspace › Budget.
 *
 * The report shows it read-only: a chip in the header with spent of cap as
 * a Meter (or "No budget set"). The chip opens a side panel that holds the
 * form (monthly cap, alert threshold, hard stop) with its own SaveBar, so
 * the page itself has no Save button. When the Budget page exists the panel
 * goes and the chip links there instead.
 */

import { useState } from "react";
import { ChevronRightIcon, WalletIcon } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { spendApi, type Budget } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { NumberField, SwitchRow } from "@/components/ui/field";
import { Meter } from "@/components/ui/progress";
import { SaveBar } from "@/components/ui/save-bar";
import { countChanges } from "@/components/ui/save-bar-logic";
import { SidePanel } from "@/components/ui/side-panel";
import { Skeleton } from "@/components/ui/skeleton";

import {
  budgetChip, draftBody, draftFrom, validateDraft, type BudgetDraft,
} from "./usage-logic";

/** Read-only in the header; pressing it opens the panel. */
export function BudgetChip({ budget, loading, onOpen }: {
  budget: Budget | undefined;
  loading: boolean;
  onOpen: () => void;
}) {
  const t = useT();
  if (loading) return <Skeleton className="h-9 w-44" />;
  const chip = budgetChip(budget);
  if (chip.kind === "none") {
    return (
      <Button variant="outline" onClick={onOpen} aria-haspopup="dialog">
        <WalletIcon aria-hidden />
        {t("admin.usage.noBudget")}
        <ChevronRightIcon aria-hidden className="text-[var(--color-muted-foreground)]" />
      </Button>
    );
  }
  return (
    <Button
      variant="outline"
      onClick={onOpen}
      aria-haspopup="dialog"
      className="h-auto min-h-11 py-1.5 text-left sm:h-auto sm:min-h-9"
    >
      <Meter
        className="w-52"
        label={t("admin.usage.budgetChip")}
        value={chip.spent}
        limit={chip.cap}
        unit="USD"
        threshold={chip.threshold}
      />
      <ChevronRightIcon aria-hidden className="text-[var(--color-muted-foreground)]" />
    </Button>
  );
}

/** The form in a side panel. The draft lives here, so closing the panel and
 *  opening it again keeps what was typed until it is saved or discarded. */
export function BudgetPanel({ open, onClose, budget }: {
  open: boolean;
  onClose: () => void;
  budget: Budget | undefined;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const saved = draftFrom(budget);
  const [draft, setDraft] = useState<BudgetDraft | null>(null);
  const current = draft ?? saved;
  const errors = validateDraft(current);
  const [showErrors, setShowErrors] = useState(false);
  const dirty = countChanges(saved, current);

  const save = useMutation({
    mutationFn: () => spendApi.saveBudget(token!, draftBody(current)),
    onSuccess: (next) => {
      qc.setQueryData(["spend", "budget"], next);
      setDraft(null);
      setShowErrors(false);
      toast.success(t("admin.usage.budgetSaved"));
      void qc.invalidateQueries({ queryKey: ["spend"] });
    },
  });

  const onSave = () => {
    if (errors.cap || errors.alertPct) {
      setShowErrors(true);
      return;
    }
    save.mutate();
  };
  const onDiscard = () => {
    setDraft(null);
    setShowErrors(false);
    save.reset();
  };
  const edit = (patch: Partial<BudgetDraft>) => setDraft({ ...current, ...patch });
  const chip = budgetChip(budget);

  return (
    <SidePanel open={open} onClose={onClose} title={t("admin.usage.budgetTitle")}>
      <div className="flex min-h-full flex-col gap-5">
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.usage.budgetDesc")}</p>

        {chip.kind === "meter" && (
          <Meter
            label={t("admin.usage.monthToDate")}
            value={chip.spent}
            limit={chip.cap}
            unit="USD"
            threshold={chip.threshold}
          />
        )}
        {budget?.over_cap && (
          <Callout variant="soft" tone={budget.hard_stop ? "danger" : "warning"}>
            {budget.hard_stop ? t("admin.usage.overCapBlocked") : t("admin.usage.overCapWarn")}
          </Callout>
        )}

        <div className="space-y-4">
          <NumberField
            label={t("admin.usage.capLabel")}
            hint={t("admin.usage.capHint")}
            unit="USD"
            min={0}
            step="1"
            value={current.cap}
            onChange={(e) => edit({ cap: e.target.value })}
            error={showErrors && errors.cap ? t("admin.usage.capInvalid") : undefined}
          />
          <NumberField
            label={t("admin.usage.alertLabel")}
            unit="%"
            min={1}
            max={100}
            value={current.alertPct}
            onChange={(e) => edit({ alertPct: e.target.value })}
            error={showErrors && errors.alertPct ? t("admin.usage.alertInvalid") : undefined}
          />
          <SwitchRow
            label={t("admin.usage.hardStopLabel")}
            hint={t("admin.usage.hardStopHint")}
            checked={current.hardStop}
            onCheckedChange={(v) => edit({ hardStop: v })}
          />
        </div>

        <div className="mt-auto">
          <SaveBar
            dirty={dirty}
            onSave={onSave}
            onDiscard={onDiscard}
            saving={save.isPending}
            error={save.error ? (save.error as Error).message : undefined}
            className="bottom-0"
          />
        </div>
      </div>
    </SidePanel>
  );
}
