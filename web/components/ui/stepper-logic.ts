export type StepStatus = "done" | "current" | "upcoming" | "optional" | "locked";

export type StepSpec = {
  id: string;
  /** Not required; shown as such until reached. */
  optional?: boolean;
  /** Cannot be entered yet, and why. */
  lockedReason?: string;
};

/** The status of every step given the one that is current. A locked step
 *  stays locked whatever its position (it cannot be reached by Next either);
 *  steps before the current one are done; an optional step that has not been
 *  reached says so. An unknown `current` means nothing has started. */
export function stepStatuses(steps: readonly StepSpec[], current: string): StepStatus[] {
  const at = steps.findIndex((s) => s.id === current);
  return steps.map((s, i) => {
    if (s.lockedReason && i !== at) return "locked";
    if (i === at) return "current";
    if (at >= 0 && i < at) return "done";
    return s.optional ? "optional" : "upcoming";
  });
}

/** A step can be jumped to from its "Change" link only once it is done. */
export function canReopen(status: StepStatus): boolean {
  return status === "done";
}

/** Next and previous step for the dialog footer: locked steps are skipped
 *  on the way forward, nothing is skipped on the way back. */
export function neighbours(steps: readonly StepSpec[], current: string): { prev: string | null; next: string | null } {
  const at = steps.findIndex((s) => s.id === current);
  if (at < 0) return { prev: null, next: null };
  const next = steps.slice(at + 1).find((s) => !s.lockedReason);
  return { prev: at > 0 ? steps[at - 1].id : null, next: next ? next.id : null };
}
