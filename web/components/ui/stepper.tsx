"use client";

import * as React from "react";
import { CheckIcon, LockIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { canReopen, stepStatuses, type StepStatus } from "@/components/ui/stepper-logic";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type StepItem = {
  id: string;
  title: string;
  /** One line of what was chosen, shown once the step is done. */
  summary?: string;
  /** Not required; marked "Optional" until it is reached. */
  optional?: boolean;
  /** The step cannot be entered yet; this says why. */
  lockedReason?: string;
  /** Shown, in the vertical form, while the step is current. */
  body?: React.ReactNode;
};

const DOT: Record<StepStatus, string> = {
  // A finished step is the same green as a passed stage in a run's timeline.
  done: "border-transparent bg-[var(--color-status-success)] text-[var(--color-card)]",
  current: "border-transparent bg-[var(--color-primary)] text-[var(--color-primary-foreground)]",
  upcoming: "border-[var(--color-input)] text-[var(--color-muted-foreground)]",
  optional: "border-dashed border-[var(--color-input)] text-[var(--color-muted-foreground)]",
  locked: "border-[var(--color-border-strong)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)]",
};

/** The numbered (or ticked, or locked) circle of a step. Exported so a
 *  timeline can wear the same dot. */
export function StepDot({
  status, index, className,
}: {
  status: StepStatus;
  /** 1-based number shown for every state but done and locked. */
  index: number;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "inline-grid size-6 shrink-0 place-items-center rounded-full border text-xs font-semibold tabular-nums",
        DOT[status],
        className,
      )}
    >
      {status === "done" ? <CheckIcon aria-hidden className="size-3.5" strokeWidth={3} />
        : status === "locked" ? <LockIcon aria-hidden className="size-3" />
          : index}
    </span>
  );
}

/**
 * Ordered steps, one of them current.
 *
 * `vertical` (a setup page): each step is a row with its dot; a done step
 * shows its one-line summary and a "Change" link (`onChange`), the current
 * step shows its `body`, a locked one says why. `horizontal` (inside a
 * dialog): the dots with their labels in a row, the body is the dialog's and
 * Back / Next are the dialog footer's.
 *
 * The state is never colour alone: done is a tick, locked a padlock with its
 * reason, optional says "Optional", and a screen reader hears each state.
 */
export function Stepper({
  steps, current, orientation = "vertical", onChange, label, className,
}: {
  steps: StepItem[];
  /** Id of the current step. */
  current: string;
  orientation?: "vertical" | "horizontal";
  /** Called with a done step's id when its "Change" is pressed. */
  onChange?: (id: string) => void;
  label?: string;
  className?: string;
}) {
  const t = useT();
  const statuses = stepStatuses(steps, current);
  const said = (s: StepStatus) => t(`ui.forms.stepper.state.${s}`);

  if (orientation === "horizontal") {
    return (
      <ol aria-label={label} className={cn("flex items-start", className)}>
        {steps.map((s, i) => {
          const st = statuses[i];
          return (
            <li
              key={s.id}
              aria-current={st === "current" ? "step" : undefined}
              className="relative flex min-w-0 flex-1 flex-col items-center gap-1.5 px-1 text-center"
            >
              {i > 0 && (
                <span aria-hidden className="absolute right-1/2 top-3 -z-0 h-px w-full bg-[var(--color-border)]" />
              )}
              <span className="relative z-10 rounded-full bg-[var(--color-popover)]">
                <StepDot status={st} index={i + 1} />
              </span>
              <span
                className={cn(
                  "break-words text-xs leading-4",
                  st === "current" ? "font-semibold text-[var(--color-foreground)]"
                    : st === "done" ? "font-medium text-[var(--color-foreground)]"
                      : "text-[var(--color-muted-foreground)]",
                )}
              >
                {s.title}
                <span className="sr-only">{`, ${said(st)}`}</span>
              </span>
            </li>
          );
        })}
      </ol>
    );
  }

  return (
    <ol aria-label={label} className={cn("m-0 list-none p-0", className)}>
      {steps.map((s, i) => {
        const st = statuses[i];
        const last = i === steps.length - 1;
        return (
          <li
            key={s.id}
            aria-current={st === "current" ? "step" : undefined}
            className={cn("relative pl-9", !last && "pb-6")}
          >
            <span className="absolute left-0 top-0"><StepDot status={st} index={i + 1} /></span>
            {!last && (
              <span aria-hidden className="absolute bottom-0 left-3 top-7 w-px bg-[var(--color-border)]" />
            )}
            <div className="flex min-h-6 flex-wrap items-center gap-x-2 gap-y-0.5">
              <span
                className={cn(
                  "text-sm leading-6",
                  st === "current" ? "font-semibold text-[var(--color-primary)]"
                    : st === "done" ? "font-medium text-[var(--color-foreground)]"
                      : "text-[var(--color-muted-foreground)]",
                )}
              >
                {s.title}
                <span className="sr-only">{`, ${said(st)}`}</span>
              </span>
              {st === "optional" && (
                <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs text-[var(--color-muted-foreground)]">
                  {t("ui.forms.stepper.optional")}
                </span>
              )}
            </div>
            {st === "done" && (s.summary || onChange) && (
              <div className="flex flex-wrap items-baseline gap-x-3">
                {s.summary && <p className="min-w-0 break-words text-xs text-[var(--color-muted-foreground)]">{s.summary}</p>}
                {onChange && canReopen(st) && (
                  <Button
                    type="button"
                    variant="link"
                    size="xs"
                    // A link-look button is as tall as its text; 24px is the
                    // smallest target allowed (WCAG 2.5.8).
                    className="min-h-6 text-xs"
                    aria-label={t("ui.forms.stepper.changeNamed", { title: s.title })}
                    onClick={() => onChange(s.id)}
                  >
                    {t("ui.forms.stepper.change")}
                  </Button>
                )}
              </div>
            )}
            {st === "locked" && s.lockedReason && (
              <p className="flex items-start gap-1.5 text-xs text-[var(--color-muted-foreground)]">
                {s.lockedReason}
              </p>
            )}
            {st === "current" && s.body && <div className="mt-3">{s.body}</div>}
          </li>
        );
      })}
    </ol>
  );
}
