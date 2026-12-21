"use client";

/**
 * The workspace budget, while it moves to Settings › Workspace › Budget.
 *
 * The report shows it read-only: a chip in the header with spent of cap as
 * a Meter (or "No budget set"). The chip opens a side panel that holds the
 * form (monthly cap, alert threshold, hard stop) with its own SaveBar, so
 * the page itself has no Save button. When the Budget page exists the panel
 * goes and the chip links there instead.
 *
 * The budget is read by the page (which gates the read on the role) and
 * passed in. The draft outlives the panel (`useBudgetDraft` lives in the
 * page): closing the panel keeps what was typed, the chip then says there
 * are unsaved changes, and leaving the page asks first.
 */

import { useState } from "react";
import { ChevronRightIcon, CircleAlertIcon, OctagonAlertIcon, WalletIcon } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { spendApi, type Budget } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { NumberField, SwitchRow } from "@/components/ui/field";
import { Meter } from "@/components/ui/progress";
import { meterLevel } from "@/components/ui/progress-logic";
import { SaveBar, useLeaveGuard } from "@/components/ui/save-bar";
import { countChanges } from "@/components/ui/save-bar-logic";
import { SidePanel } from "@/components/ui/side-panel";
import { Skeleton } from "@/components/ui/skeleton";

import {
  budgetChip, draftBody, draftFrom, validateDraft, type BudgetDraft,
} from "./usage-logic";
import { useUsageFormat } from "./use-usage-view";

export type BudgetDraftState = {
  /** What the form shows: the draft, or the saved budget when there is none. */
  current: BudgetDraft;
  /** Fields that differ from the saved budget. */
  dirty: number;
  edit: (patch: Partial<BudgetDraft>) => void;
  reset: () => void;
};

export function useBudgetDraft(budget: Budget | undefined): BudgetDraftState {
  const saved = draftFrom(budget);
  const [draft, setDraft] = useState<BudgetDraft | null>(null);
  const current = draft ?? saved;
  return {
    current,
    dirty: countChanges(saved, current),
    edit: (patch) => setDraft({ ...current, ...patch }),
    reset: () => setDraft(null),
  };
}

/** Asks before the page is left while a draft sits in the closed panel.
 *  While the panel is open its SaveBar asks instead, so only one of the two
 *  guards is ever armed. */
export function BudgetLeaveGuard({ active }: { active: boolean }) {
  const t = useT();
  const guard = useLeaveGuard(active);
  return (
    <ConfirmDialog
      open={guard.pending !== null}
      options={{
        title: t("ui.forms.saveBar.leaveTitle"),
        description: t("ui.forms.saveBar.leaveBody"),
        confirmLabel: t("ui.forms.saveBar.leave"),
        danger: true,
      }}
      onConfirm={guard.leave}
      onCancel={guard.stay}
    />
  );
}

const LEVEL_TEXT = {
  ok: "text-[var(--color-muted-foreground)]",
  warning: "text-[var(--color-warning)]",
  danger: "text-[var(--color-destructive)]",
} as const;

/**
 * Spent of cap in money ("$61.20 of $50.00", "Over the limit by $11.20").
 * The words are drawn here because Meter formats plain numbers; Meter draws
 * the bar, and its own text rows are hidden so nothing is said twice.
 */
function BudgetMeter({ label, spent, cap, threshold, compact = false, className }: {
  label: string;
  spent: number;
  cap: number;
  threshold: number;
  compact?: boolean;
  className?: string;
}) {
  const t = useT();
  const f = useUsageFormat();
  const level = meterLevel(spent, cap, threshold);
  const status = level === "danger"
    ? (spent > cap ? t("ui.forms.meter.over", { n: f.money(spent - cap) }) : t("ui.forms.meter.reached"))
    : level === "warning" ? t("ui.forms.meter.near") : null;
  const Icon = level === "danger" ? OctagonAlertIcon : CircleAlertIcon;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className={cn("flex flex-wrap items-baseline justify-between gap-x-3", compact ? "text-xs" : "text-sm")}>
        <span className="font-medium text-[var(--color-foreground)]">{label}</span>
        <span className={cn("tabular-nums", LEVEL_TEXT[level])}>
          {t("ui.forms.meter.of", { value: f.money(spent), limit: f.money(cap) })}
        </span>
      </div>
      <Meter
        label={label}
        value={spent}
        limit={cap}
        unit="USD"
        threshold={threshold}
        className="space-y-0 [&>div:first-child]:hidden [&>p]:hidden"
      />
      {status && (
        <p className={cn("flex items-center gap-1.5 text-xs font-medium", LEVEL_TEXT[level])}>
          <Icon aria-hidden className="size-3.5 shrink-0" />
          {status}
        </p>
      )}
    </div>
  );
}

/** Read-only in the header; pressing it opens the panel. Marked while the
 *  closed panel holds unsaved changes. */
export function BudgetChip({ budget, loading, unsaved, onOpen }: {
  budget: Budget | undefined;
  loading: boolean;
  unsaved: boolean;
  onOpen: () => void;
}) {
  const t = useT();
  if (loading) return <Skeleton className="h-9 w-44" />;
  const chip = budgetChip(budget);
  const marker = unsaved && (
    <>
      <span className="sr-only">{t("ui.forms.saveBar.label")}</span>
      <Badge aria-hidden variant="warning" className="max-lg:hidden">{t("ui.forms.saveBar.label")}</Badge>
      <span
        aria-hidden
        title={t("ui.forms.saveBar.label")}
        className="size-2 shrink-0 rounded-full bg-[var(--color-warning)] lg:hidden"
      />
    </>
  );
  if (chip.kind === "none") {
    return (
      <Button variant="outline" onClick={onOpen} aria-haspopup="dialog">
        <WalletIcon aria-hidden />
        {t("admin.usage.noBudget")}
        {marker}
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
      <BudgetMeter
        compact
        className="w-40 lg:w-48"
        label={t("admin.usage.budgetChip")}
        spent={chip.spent}
        cap={chip.cap}
        threshold={chip.threshold}
      />
      {marker}
      <ChevronRightIcon aria-hidden className="text-[var(--color-muted-foreground)]" />
    </Button>
  );
}

/** The form in a side panel; the budget and the draft come from the page. */
export function BudgetPanel({ open, onClose, budget, draft }: {
  open: boolean;
  onClose: () => void;
  budget: Budget | undefined;
  draft: BudgetDraftState;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { current, dirty, edit, reset } = draft;
  const errors = validateDraft(current);
  const [showErrors, setShowErrors] = useState(false);

  const save = useMutation({
    mutationFn: () => spendApi.saveBudget(token!, draftBody(current)),
    onSuccess: (next) => {
      qc.setQueryData(["spend", "budget"], next);
      reset();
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
    reset();
    setShowErrors(false);
    save.reset();
  };
  const chip = budgetChip(budget);

  return (
    <SidePanel open={open} onClose={onClose} title={t("admin.usage.budgetTitle")}>
      <div className="flex min-h-full flex-col gap-5">
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.usage.budgetDesc")}</p>

        {chip.kind === "meter" && (
          <BudgetMeter
            label={t("admin.usage.monthToDate")}
            spent={chip.spent}
            cap={chip.cap}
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
