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

import { ApiError, api } from "@/lib/api";
import {
  latestArtifact, type FactoryArtifact, type FactoryStatusDoc, type FactoryTask,
  type FactoryTaskDetail,
} from "@/lib/factory";

/** The server's limits on what may be typed (1..300, 0..20000). */
export const TITLE_MAX = 300;
export const DESCRIPTION_MAX = 20000;
/** The most repositories a task may name (the server's MAX_REPOS). */
export const REPOS_MAX = 20;

export type NewFactoryTask = {
  title: string;
  description: string;
  repo_slugs: string[];
  /** "complex": researched, decided (ADRs), split into steps and taken to a
   *  verified deploy. "small" (the default) is one change. */
  size_class?: "small" | "complex";
  /** The task's own autonomy level; absent or null: the workspace's. Only the
   *  workspace's owner may send one (403 otherwise). */
  autonomy?: "L1" | "L2" | null;
};

export type FactorySwitchOut = {
  on: boolean;
  switched_off: { by: string; at: string } | null;
  cancelled_run_ids: string[];
  stopping_run_ids: string[];
};

/** The workspace's factory policy (`/api/factory/policy`, owner or
 *  superadmin only): what the pipeline reads, its defaults, and the keys a
 *  PUT may change (all but the engine, which has its own route). */
export type FactoryPolicy = {
  autonomy: "L0" | "L1" | "L2";
  language: string;
  run_budget_usd: number;
  task_cost_multiple: number;
  max_attempts: number;
  deadline_seconds: number;
  clarify: "auto" | "off";
  push_before_diff_review: boolean;
  protected_paths: string[];
  verify_commands: string[];
  hidden_checks: string[];
  engine: string;
  model_source: string;
};
export type FactoryPolicyDoc = {
  policy: FactoryPolicy;
  defaults: FactoryPolicy;
  editable: (keyof FactoryPolicy)[];
  autonomy_levels: FactoryPolicy["autonomy"][];
};
/** A change: only the keys named; null puts a key back to its default. */
export type FactoryPolicyChange = { [K in keyof FactoryPolicy]?: FactoryPolicy[K] | null };

/** The engine and model source of the workspace's server runs
 *  (`/api/factory/engine`, owner or superadmin only). */
export type FactoryEngine = { engine: string; model_source: string };
/** Each choice carries the engine's own name (`title`), from the server. */
export type FactoryEngineDoc = FactoryEngine & { choices: (FactoryEngine & { title: string })[] };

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
  /** Who gave the grant; null when there is none (the owner and the
   *  superadmin have access by role, nobody else without a grant). */
  granted_by?: { id: string; name: string } | null;
  granted_at?: string | null;
};

/** One of the person's own live runners (src/ee/factory/device_flow.py). */
export type MyRunner = {
  id: string;
  name: string;
  placement: string;
  os: string;
  engines: string[];
  repo_slugs: string[];
  created_at: string | null;
  last_seen_at: string | null;
};

/** What a confirmed `runner login` registers once the terminal polls. */
export type DeviceConfirmed = { name: string; os: string; repo_slugs: string[] };

/** The access routes act on the workspace the request names, so a page that
 *  lists several workspaces names each one rather than the active one. */
const inWorkspace = (slug: string) => ({ "X-Workspace": slug });

export const factoryWriteApi = {
  createTask: (token: string, body: NewFactoryTask) =>
    api<FactoryTask>("/api/factory/tasks", { method: "POST", token, json: body }),
  /** The workspace's switch: off stops every run there; owner or superadmin only. */
  setSwitch: (token: string, on: boolean) =>
    api<FactorySwitchOut>("/api/factory/switch", { method: "PUT", token, json: { on } }),
  /** The engine of the workspace's server runs: owner or superadmin only. */
  engine: (token: string) => api<FactoryEngineDoc>("/api/factory/engine", { token }),
  setEngine: (token: string, body: FactoryEngine) =>
    api<FactoryEngine>("/api/factory/engine", { method: "PUT", token, json: body }),
  /** The factory policy: owner or superadmin only; 422 refuses the whole
   *  change when one key is unknown or out of range. */
  policy: (token: string) => api<FactoryPolicyDoc>("/api/factory/policy", { token }),
  setPolicy: (token: string, change: FactoryPolicyChange) =>
    api<FactoryPolicyDoc>("/api/factory/policy", { method: "PUT", token, json: change }),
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
  people: (token: string, workspace?: string) =>
    api<{ people: FactoryPerson[] }>("/api/factory/access",
      { token, headers: workspace ? inWorkspace(workspace) : undefined }),
  /** Owner (own workspace) or superadmin only; each change is audited. */
  grantAccess: (token: string, workspace: string, userId: string) =>
    api<void>(`/api/factory/access/${encodeURIComponent(userId)}`,
      { method: "PUT", token, headers: inWorkspace(workspace) }),
  revokeAccess: (token: string, workspace: string, userId: string) =>
    api<void>(`/api/factory/access/${encodeURIComponent(userId)}`,
      { method: "DELETE", token, headers: inWorkspace(workspace) }),
  /** A member takes a tracker task that waits for one (`awaiting_task_approval`,
   *  `needs_triage`), pinned to the text they were shown. */
  acceptTask: (token: string, taskId: string, sha256: string) =>
    api<unknown>(`/api/factory/tasks/${encodeURIComponent(taskId)}/accept`,
      { method: "POST", token, json: { sha256 } }),
  /** `runner login`: the signed-in person confirms the code the terminal shows. */
  confirmDevice: (token: string, userCode: string) =>
    api<DeviceConfirmed>("/api/factory/runner/device/confirm",
      { method: "POST", token, json: { user_code: userCode } }),
  myRunners: (token: string) =>
    api<{ runners: MyRunner[] }>("/api/factory/runner/runners", { token }),
  revokeRunner: (token: string, runnerId: string) =>
    api<void>(`/api/factory/runner/runners/${encodeURIComponent(runnerId)}/revoke`,
      { method: "POST", token }),
  /** A person's decision at a gate (src/ee/factory/gates.py), naming the
   *  sha256 of exactly the artifact shown. Answers the task as it now is.
   *  `send-back` (the diff gate only, with a reason) implements it again;
   *  `reject` cancels the task. */
  decide: (token: string, taskId: string, gate: Gate, verb: GateVerb, body: GateBody) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/${gate}/${verb}`,
      { method: "POST", token, json: body }),
  /** Answers to the clarify run's questions, one per question, in order. */
  answer: (token: string, taskId: string, sha256: string, answers: string[]) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/answers`,
      { method: "POST", token, json: { sha256, answers } }),
  /** Every comment on the plan in one batch: one new plan answers them all. */
  sendPlanComments: (token: string, taskId: string, sha256: string, comments: PlanComment[]) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/plan/reject`,
      { method: "POST", token, json: { sha256, comments } }),
  /** "Start on my machine" (`local`) or back to the server: where the task's
   *  next runs work (src/ee/factory/pipeline.py set_placement). */
  setPlacement: (token: string, taskId: string, placement: "local" | "server") =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/placement`,
      { method: "POST", token, json: { placement } }),
  /** Changes asked of an open pull request (`pr_open` → `changes_requested`),
   *  naming the sha256 of the newest `pr` artifact: the server reworks the same
   *  branch with a new commit on top and the same pull request is updated. */
  requestChanges: (token: string, taskId: string, body: RequestChangesBody) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/request-changes`,
      { method: "POST", token, json: body }),
  /** A failed or cancelled task run again (→ `new`): from the start, planned
   *  again, or from implementation while its approved plan still holds. */
  retry: (token: string, taskId: string, from: "start" | "implement") =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/retry`,
      { method: "POST", token, json: { from } }),
  /** A manual task's title and text; from the plan's gate on, the plan goes back. */
  editTask: (token: string, taskId: string, body: { title: string; description: string }) =>
    api<FactoryTask>(`/api/factory/tasks/${encodeURIComponent(taskId)}/edit`,
      { method: "POST", token, json: body }),
  /** The task's own autonomy level, or null for the workspace's again. From
   *  the next gate on; 409 on a step or a merged task. */
  setAutonomy: (token: string, taskId: string, autonomy: "L1" | "L2" | null) =>
    api<FactoryTaskDetail>(`/api/factory/tasks/${encodeURIComponent(taskId)}/autonomy`,
      { method: "POST", token, json: { autonomy } }),
};

/** What `request-changes` takes: the request in words, and optionally notes
 *  on files (at most 50). */
export type RequestChangesBody = {
  sha256: string;
  text: string;
  comments?: { path: string; line: number | null; text: string }[];
};

/** The longest request and note the server takes. */
export const REQUEST_TEXT_MAX = 4000;

// ─── the gates ───────────────────────────────────────────────────────

/** The gates' paths: a complex task's decision ("spec"), the plan, the
 *  protected paths ("patches"), the diff. */
export type Gate = "spec" | "plan" | "patches" | "diff";

export type GateVerb = "approve" | "reject" | "send-back";

export type GateBody = {
  sha256: string;
  allowed_paths?: string[];
  files_not_shown?: string[];
  reason?: string;
};

const WAITS: Record<string, [Gate, string]> = {
  awaiting_spec_approval: ["spec", "spec"],
  awaiting_plan_approval: ["plan", "plan"],
  awaiting_patch_approval: ["patches", "protected"],
  awaiting_diff_review: ["diff", "diff"],
};

/** The gate the task waits at and the artifact a decision names, or null. */
export function openGate(task: Pick<FactoryTaskDetail, "status" | "artifacts">):
  { gate: Gate; artifact: FactoryArtifact } | null {
  const wait = WAITS[task.status];
  const artifact = wait ? latestArtifact(task.artifacts, wait[1]) : undefined;
  return wait && artifact ? { gate: wait[0], artifact } : null;
}

/** One path per line, trimmed, blanks and repeats dropped. */
export function pathsOf(text: string): string[] {
  return [...new Set(text.split("\n").map((l) => l.trim()).filter(Boolean))];
}

/** Approving a plan: its sha256, and `allowed_paths` only when the person
 *  changed the plan's own list. null while the list is empty: the server
 *  reads an empty list as none named and would approve the plan's own. */
export function planApproval(plan: FactoryArtifact, pathsText: string): GateBody | null {
  const paths = pathsOf(pathsText);
  if (paths.length === 0) return null;
  const own = plan.allowed_paths ?? [];
  const same = paths.length === own.length && paths.every((p, i) => p === own[i]);
  return same ? { sha256: plan.sha256 } : { sha256: plan.sha256, allowed_paths: paths };
}

/** Approving protected paths or a diff: its sha256, and the files whose diff
 *  is not shown, each ticked by the person as approved unseen. null while one
 *  is not ticked: the server takes the approval only naming all of them. */
export function seenApproval(artifact: FactoryArtifact, ticked: ReadonlySet<string>): GateBody | null {
  const unseen = artifact.files_not_shown ?? [];
  if (unseen.some((f) => !ticked.has(f))) return null;
  return unseen.length > 0 ? { sha256: artifact.sha256, files_not_shown: unseen } : { sha256: artifact.sha256 };
}

/** A decision the server refused because the page is behind the task (409:
 *  another artifact or status now; 422: what was sent does not fit what is
 *  shown): the server's sentence, so the page says "read the task again".
 *  null for any other failure. */
export function gateRefusal(err: unknown): string | null {
  return err instanceof ApiError && (err.status === 409 || err.status === 422) ? err.message : null;
}

/** A diff or protected-paths document split in two: the notes Celmis wrote
 *  (the file list, the paths and their symlink targets) and the unified diff
 *  sections, which the diff viewer draws. A diff section starts at
 *  `diff --git` and ends at the first line no unified diff has. */
export function splitDocument(content: string): { notes: string; diff: string } {
  const notes: string[] = [];
  const diff: string[] = [];
  let inDiff = false;
  for (const line of content.split("\n")) {
    if (line.startsWith("diff --git ")) inDiff = true;
    else if (inDiff && !DIFF_LINE.test(line)) inDiff = false;
    (inDiff ? diff : notes).push(line);
  }
  return { notes: notes.join("\n").trim(), diff: diff.join("\n") };
}

const DIFF_LINE = /^(?:$|[ +\-\\@]|index |old mode |new mode |deleted file |new file |similarity |dissimilarity |rename |copy |Binary files )/;



/** The reason, when the task an action answered with has ended (a run that
 *  could not be made fails it at once); null while it goes on. A toast reads
 *  this, not the action's hope. */
export function endedWith(task: Pick<FactoryTask, "status" | "status_reason">): string | null {
  return task.status === "failed" || task.status === "cancelled" ? task.status_reason : null;
}

/** The plan's lines as a person comments on them: the newlines at its end
 *  make no empty last lines. */
export function planLines(plan: string): string[] {
  return plan.replace(/\n+$/, "").split("\n");
}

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
  const lines = planLines(plan);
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
