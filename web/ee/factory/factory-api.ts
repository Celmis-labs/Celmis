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

export type FactorySwitchOut = {
  on: boolean;
  switched_off: { by: string; at: string } | null;
  cancelled_run_ids: string[];
  stopping_run_ids: string[];
};

/** A tracker connection as the server shows it: never a secret, only
 *  whether one is stored (src/ee/factory/tracker_connections.py). */
export type TrackerConnection = {
  source: string;
  site: string;
  base_url: string;
  bot_account_id: string;
  bot_name: string;
  email: string;
  trigger_label: string;
  repo_slugs: string[];
  poll_minutes: number;
  has_token: boolean;
  has_webhook_secret: boolean;
  webhook_path: string;
};

export type TrackersDoc = {
  sources: string[];
  own_secrets: string[];
  connections: TrackerConnection[];
};

/** What a save sends. `token` and `webhook_secret` empty: keep the stored ones. */
export type TrackerIn = {
  base_url: string;
  site: string;
  bot_account_id: string;
  bot_name: string;
  email: string;
  trigger_label: string;
  repo_slugs: string[];
  poll_minutes: number;
  token: string;
  webhook_secret: string;
};

export type TrackerLink = {
  source: string;
  site: string;
  account_id: string;
  user: { id: string; name: string } | null;
  linked_by: { id: string; name: string } | null;
  linked_at: string | null;
};

export type LinkIn = { source: string; site: string; account_id: string; user_id?: string };

export type FactoryPerson = {
  id: string;
  name: string;
  email: string;
  role: string;
  has_access: boolean;
};

export const factoryWriteApi = {
  createTask: (token: string, body: NewFactoryTask) =>
    api<FactoryTask>("/api/factory/tasks", { method: "POST", token, json: body }),
  /** The workspace's switch: off stops every run there; owner or superadmin only. */
  setSwitch: (token: string, on: boolean) =>
    api<FactorySwitchOut>("/api/factory/switch", { method: "PUT", token, json: { on } }),
  /** Tracker connections and links: owner or superadmin only. */
  trackers: (token: string) => api<TrackersDoc>("/api/factory/trackers", { token }),
  saveTracker: (token: string, source: string, body: TrackerIn) =>
    api<TrackerConnection>(`/api/factory/trackers/${encodeURIComponent(source)}`,
      { method: "PUT", token, json: body }),
  removeTracker: (token: string, source: string) =>
    api<{ removed: string }>(`/api/factory/trackers/${encodeURIComponent(source)}`,
      { method: "DELETE", token }),
  links: (token: string) =>
    api<{ links: TrackerLink[] }>("/api/factory/tracker-links", { token }),
  link: (token: string, body: LinkIn) =>
    api<unknown>("/api/factory/tracker-links", { method: "PUT", token, json: body }),
  unlink: (token: string, body: LinkIn) =>
    api<unknown>("/api/factory/tracker-links", { method: "DELETE", token, json: body }),
  people: (token: string) => api<{ people: FactoryPerson[] }>("/api/factory/access", { token }),
  /** A member takes a tracker task that waits for one (`awaiting_task_approval`,
   *  `needs_triage`), pinned to the text they were shown. */
  acceptTask: (token: string, taskId: string, sha256: string) =>
    api<unknown>(`/api/factory/tasks/${encodeURIComponent(taskId)}/accept`,
      { method: "POST", token, json: { sha256 } }),
  /** Answers to the clarify run's questions, one per question, in order. */
  answer: (token: string, taskId: string, sha256: string, answers: string[]) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/answers`,
      { method: "POST", token, json: { sha256, answers } }),
  /** Every comment on the plan in one batch: one new plan answers them all. */
  sendPlanComments: (token: string, taskId: string, sha256: string, comments: PlanComment[]) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/plan/reject`,
      { method: "POST", token, json: { sha256, comments } }),
  /** A manual task's title and text; from the plan's gate on, the plan goes back. */
  editTask: (token: string, taskId: string, body: { title: string; description: string }) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/edit`,
      { method: "POST", token, json: body }),
};

/** A comment on one line of the plan, as the server takes it. */
export type PlanComment = { quote: string; line: number; text: string };

/** The server's ceiling on comments in one batch (MAX_PLAN_COMMENTS). */
export const PLAN_COMMENTS_MAX = 50;

/**
 * The batch to send: one comment per plan line with something written on it,
 * in line order, quoting that line. `drafts` maps a line number (from 1) to
 * what the person wrote there.
 */
export function planCommentBatch(plan: string, drafts: Record<number, string>): PlanComment[] {
  const lines = plan.split("\n");
  return Object.entries(drafts)
    .map(([n, text]) => ({ line: Number(n), text: text.trim() }))
    .filter((c) => c.text && Number.isInteger(c.line) && c.line >= 1 && c.line <= lines.length)
    .sort((a, b) => a.line - b.line)
    .slice(0, PLAN_COMMENTS_MAX)
    .map((c) => ({ quote: lines[c.line - 1].slice(0, 4000), line: c.line, text: c.text }));
}


/**
 * Would a task naming `picked` stay within a trial's repository limit?
 *
 * The server's own test (src/ee/factory/router.py: create_task): the distinct
 * repositories every task of the installation names, together with this
 * task's, may number at most `limits.repos`. `repos_used` is the first set's
 * size and `trial_repos` the part of it this caller can see, so a picked
 * repository outside `trial_repos` adds one. While `repos_used` is already
 * above the limit nothing fits, a counted repository included. With no limit
 * every pick fits.
 */
export function withinTrialRepos(s: FactoryStatusDoc, picked: readonly string[]): boolean {
  const cap = s.limits?.repos;
  if (typeof cap !== "number") return true;
  const counted = new Set(s.trial_repos ?? []);
  const added = new Set(picked.filter((p) => !counted.has(p))).size;
  return (s.repos_used ?? 0) + added <= cap;
}

/** The installation already counts more repositories than the trial covers:
 *  the server refuses every new task until a full licence lifts the limit. */
export function trialReposOver(s: FactoryStatusDoc): boolean {
  const cap = s.limits?.repos;
  return typeof cap === "number" && (s.repos_used ?? 0) > cap;
}

/**
 * May this repository be picked for a new task, given what is picked?
 *
 * A picked one can always be unpicked. Otherwise the pick must stay within
 * the server's maximum and, on a trial, within the repository limit
 * (`withinTrialRepos`). The server decides again (402 `trial_limit`).
 */
export function repoPickable(s: FactoryStatusDoc, picked: readonly string[], slug: string): boolean {
  if (picked.includes(slug)) return true;
  if (picked.length >= REPOS_MAX) return false;
  return withinTrialRepos(s, [...picked, slug]);
}
