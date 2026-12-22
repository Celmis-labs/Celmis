"use client";

import { ListChecksIcon } from "lucide-react";

import { RunStatePill } from "@/components/ui/run-state";
import type { RunStatus } from "@/components/ui/status";
import { cn } from "@/lib/utils";

/**
 * The frame of one reply from the assistant.
 *
 * A plan (`plan`) is the product's "nothing runs until you have seen it": a
 * card with a list icon, a title, the state pill ("Waiting for you") and its
 * steps and buttons inside. Any other reply is the plain frame: a tinted card,
 * red-edged when it failed. `plain` drops the frame altogether, for a thread
 * that already puts the reply under an "Assistant" label.
 *
 * It draws; it never decides. What goes inside, and what the buttons do, is
 * the caller's — Reply in thread.tsx, which is also what the floating panel
 * renders.
 */
export function PlanCard({
  plan,
  bad,
  plain,
  title,
  state,
  headingRef,
  children,
}: {
  plan: boolean;
  bad: boolean;
  plain?: boolean;
  /** Plan only: what the plan does, in one line. */
  title?: React.ReactNode;
  state?: RunStatus | null;
  /** Plan only: the heading, focusable by script (`tabIndex=-1`), where focus
   *  goes once Cancel or Run plan is pressed and taken off the screen. */
  headingRef?: React.Ref<HTMLHeadingElement>;
  children: React.ReactNode;
}) {
  if (plan) {
    return (
      <section
        aria-label={typeof title === "string" ? title : undefined}
        className="min-w-0 space-y-3 rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-card)] p-3 shadow-[var(--shadow-sm)] sm:p-4"
      >
        <div className="flex flex-wrap items-center gap-2">
          <ListChecksIcon aria-hidden className="size-4 shrink-0 text-[var(--color-primary)]" />
          <h3 ref={headingRef} tabIndex={-1} className="min-w-0 flex-1 text-sm font-semibold leading-5 outline-none">{title}</h3>
          {state && <RunStatePill state={state} />}
        </div>
        {children}
      </section>
    );
  }
  if (plain && !bad) {
    return <div className="min-w-0 space-y-3">{children}</div>;
  }
  return (
    <div
      className={cn(
        "min-w-0 space-y-3 rounded-lg border px-3 py-3",
        bad
          ? "border-[var(--color-destructive)]/40 bg-[var(--color-destructive)]/5"
          : "border-[var(--color-border)] bg-[var(--color-muted)]/30",
      )}
    >
      {children}
    </div>
  );
}
