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
