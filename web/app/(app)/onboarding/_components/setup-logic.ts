/**
 * The seven setup steps as plain data, and the few decisions made about them.
 * Pure, so the page, the Overview's setup strip and the tests agree.
 */

export const SETUP_STEPS = ["workspace", "llm", "git", "repo", "docs", "claude", "proof"] as const;
export type SetupStepId = (typeof SETUP_STEPS)[number];

/** The page that owns each value. A done step's "Change" goes there: the
 *  setting has one home, and Setup only writes to it for the first time. */
export const CHANGE_HREF: Record<SetupStepId, string> = {
  workspace: "/admin/workspaces",
  llm: "/settings/llm",
  git: "/connections",
  repo: "/repositories",
  docs: "/repositories",
  claude: "/claude",
  proof: "/dependencies",
};

/** The first step not done, in order; null when all are. */
export function firstOpenStep(done: readonly boolean[]): SetupStepId | null {
  const at = done.findIndex((d) => !d);
  return at < 0 ? null : SETUP_STEPS[at] ?? null;
}

export function countDone(done: readonly boolean[]): number {
  return done.filter(Boolean).length;
}

/** The step that just became done, when the count went up since last time:
 *  the id of the first step that is done now and was not before. Null at the
 *  first look (nothing to announce) and when nothing changed. */
export function newlyDone(
  before: readonly boolean[] | null,
  after: readonly boolean[],
): SetupStepId | null {
  if (!before) return null;
  const at = after.findIndex((d, i) => d && !before[i]);
  return at < 0 ? null : SETUP_STEPS[at] ?? null;
}

/** "Hide a workspace-level step from a person who cannot do it": the two
 *  steps that write a workspace key need an owner or admin. */
export const ADMIN_STEPS: readonly SetupStepId[] = ["llm", "git"];

/** Last characters shown for a saved secret are never needed on this page:
 *  a done model-provider step names the providers, not keys. */
export function providerSummary(
  keys: readonly { provider: string; connected: boolean }[],
  label: (provider: string) => string,
): string {
  return keys.filter((k) => k.connected).map((k) => label(k.provider)).join(", ");
}

/** How long a background job started from Setup is believed to be running
 *  before the page says it may have failed (the server tells the page nothing
 *  about a job's own state, so the page keeps a start mark and a limit). */
export const JOB_LIMIT_MS = { index: 20 * 60_000, docs: 30 * 60_000 } as const;

export type JobMark = { startedAt: number; baseline: string };
export type JobPhase = "idle" | "running" | "stalled";

export const encodeJob = (m: JobMark): string => `${m.startedAt}|${m.baseline}`;
export function decodeJob(raw: string | null): JobMark | null {
  if (!raw) return null;
  const at = raw.indexOf("|");
  const startedAt = Number(at < 0 ? raw : raw.slice(0, at));
  return Number.isFinite(startedAt) && startedAt > 0
    ? { startedAt, baseline: at < 0 ? "" : raw.slice(at + 1) }
    : null;
}

/** idle: nothing started (or it failed with a new error, or it finished);
 *  running: started and inside its limit; stalled: past the limit. */
export function jobPhase(
  mark: JobMark | null, now: number, limitMs: number, error: string | null | undefined,
): JobPhase {
  if (!mark) return "idle";
  if (error && error !== mark.baseline) return "idle";
  return now - mark.startedAt > limitMs ? "stalled" : "running";
}
