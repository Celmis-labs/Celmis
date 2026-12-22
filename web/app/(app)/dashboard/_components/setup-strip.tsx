"use client";

// Page-local: no shared component for this yet.

/**
 * The setup summary on Overview: how far Setup has got, what comes next, one
 * quiet "Continue". Compact by default; `expanded` (an empty workspace) lists
 * the seven steps under it so the first screen says what is ahead.
 *
 * Its "Continue" is an outline button: the page's accent button, when there is
 * one, belongs to the empty state ("Start setup"), never to this strip.
 */

import Link from "next/link";
import { XIcon } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { ProgressLine } from "@/components/ui/progress";
import { StepDot } from "@/components/ui/stepper";
import { useT } from "@/lib/i18n";
import { SETUP_STEPS, type SetupStepId } from "@/app/(app)/onboarding/_components/setup-logic";

export function SetupStrip({
  steps, next, expanded = false, onDismiss,
}: {
  /** Done or not, in the order of SETUP_STEPS. */
  steps: readonly boolean[];
  next: SetupStepId | null;
  expanded?: boolean;
  /** Hides the strip; absent when it is the page's only content. */
  onDismiss?: () => void;
}) {
  const t = useT();
  const done = steps.filter(Boolean).length;
  return (
    <section
      aria-label={t("dashboard.setup.region")}
      data-testid="setup-strip"
      className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <ProgressLine
          className="min-w-0 flex-1 basis-64"
          sentence={t("dashboard.setup.title", { done, total: steps.length })}
          value={done}
          max={steps.length}
        />
        <div className="flex items-center gap-3">
          {next && (
            <p className="text-sm text-[var(--color-muted-foreground)]">
              {t("dashboard.setup.next")}{" "}
              <span className="font-medium text-[var(--color-foreground)]">
                {t(`onboarding.setup.step.${next}`)}
              </span>
            </p>
          )}
          <Link href="/onboarding" className={buttonVariants({ variant: "outline", size: "sm" })}>
            {t("dashboard.setup.continue")}
          </Link>
          {onDismiss && (
            <Button type="button" variant="ghost" size="icon-sm" onClick={onDismiss}
              aria-label={t("dashboard.setup.dismiss")}>
              <XIcon aria-hidden />
            </Button>
          )}
        </div>
      </div>
      {expanded && (
        <ol className="mt-4 grid gap-x-8 gap-y-2 border-t border-[var(--color-border)] pt-4 sm:grid-cols-2">
          {SETUP_STEPS.map((id, i) => (
            <li key={id} className="flex items-center gap-2.5 text-sm">
              <StepDot status={steps[i] ? "done" : id === "claude" ? "optional" : "upcoming"} index={i + 1} />
              <span className={steps[i] ? "text-[var(--color-foreground)]" : "text-[var(--color-muted-foreground)]"}>
                {t(`onboarding.setup.step.${id}`)}
                <span className="sr-only">{steps[i] ? `, ${t("onboarding.done")}` : ""}</span>
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
