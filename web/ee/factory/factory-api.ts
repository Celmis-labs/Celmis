// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * `POST /api/factory/tasks` (src/ee/factory/): a task typed in by hand, with no
 * tracker behind it. The route exists only while a licence grants `factory`,
 * so its client sits on the licensed side of the boundary; the reads are in
 * `lib/factory.ts`.
 *
 * Refused with 402 `{code: "trial_limit"}` when a trial has used its tasks or
 * would reach beyond its repositories — the message is the server's sentence.
 */

import { api } from "@/lib/api";
import type { FactoryStatusDoc, FactoryTask } from "@/lib/factory";

/** The server's limits on what may be typed (1..300, 0..20000). */
export const TITLE_MAX = 300;
export const DESCRIPTION_MAX = 20000;
/** The most repositories a task may name (the server's MAX_REPOS). */
export const REPOS_MAX = 20;

export type NewFactoryTask = {
  title: string;
  description: string;
  repo_slugs: string[];
};

export const factoryWriteApi = {
  createTask: (token: string, body: NewFactoryTask) =>
    api<FactoryTask>("/api/factory/tasks", { method: "POST", token, json: body }),
};


/**
 * May this repository be picked for a new task, given what is picked?
 *
 * A trial's repository limit is counted across the whole installation:
 * `repos_used` are taken already, and a repository the trial counts
 * (`trial_repos`) can always be used again. Anything else is new and needs a
 * free place, `limits.repos - repos_used` of them. With no limit only the
 * server's maximum applies. The server decides again (402 `trial_limit`).
 */
export function repoPickable(s: FactoryStatusDoc, picked: readonly string[], slug: string): boolean {
  if (picked.includes(slug)) return true;
  if (picked.length >= REPOS_MAX) return false;
  const cap = s.limits?.repos;
  if (typeof cap !== "number") return true;
  const counted = new Set(s.trial_repos ?? []);
  if (counted.has(slug)) return true;
  const free = Math.max(0, cap - (s.repos_used ?? 0));
  return picked.filter((p) => !counted.has(p)).length < free;
}
