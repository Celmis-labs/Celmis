"use client";

/**
 * The Software Factory read API (`/api/factory`, src/api/routers/factory.py)
 * and the few rules the pages share.
 *
 * Reads are AGPL and always mounted; the one write (a task typed in by hand)
 * is enterprise and its client lives in `web/ee/factory/`. The shapes follow
 * the contract the backend and this UI were built against
 * (docs/handoff/factory-api-v1.md); a field the server does not send is
 * optional here rather than assumed.
 */

import { useQuery } from "@tanstack/react-query";

import { api, type RepoOut } from "@/lib/api";
import type { RunStatus } from "@/components/ui/status";
import { useToken } from "@/lib/use-token";

export type FactoryPerson = { id: string; name: string; email?: string };

export type FactoryStatusDoc = {
  /** A licence in force grants "factory" (paid or trial). */
  licensed: boolean;
  trial: boolean;
  /** End of the latest key that grants the factory; null when none is or was
   *  in the set (a licence for SSO only included). */
  expires_at: string | null;
  /** A key granting the factory is in the set but none is in force now. */
  ended: boolean;
  /** Why a trial in force is paused (the server's clock was set back more
   *  than a day, or its record of trials cannot be read); `licensed` is
   *  then false and nothing of the trial is used up. */
  suspended?: string | null;
  /** null = unlimited. */
  limits: { tasks?: number | null; repos?: number | null } | null;
  tasks_used: number;
  /** Distinct repositories the trial already counts, across the whole
   *  installation; null when there are no limits. */
  repos_used: number | null;
  /** Of those, the ones in this workspace the caller may read. */
  trial_repos: string[];
  installation_id: string | null;
  /** This installation has taken its one trial: the page offers to buy the
   *  module, never a second trial. */
  trial_used?: boolean;
  /** The workspace's factory was switched off by its owner or the superadmin
   *  (who and when): every run stopped, no new task starts here. */
  switched_off?: { by: FactoryPerson | null; at: string } | null;
  /** The caller may use the factory in this workspace. */
  has_access: boolean;
  can_grant: boolean;
  grantors: FactoryPerson[];
  /** The workspace policy's autonomy level, what a task without a level of
   *  its own runs at. */
  workspace_autonomy?: "L0" | "L1" | "L2" | null;
};

export type FactoryRun = {
  id: string;
  task_id: string;
  stage: string;
  attempt: number;
  status: string;
  status_reason: string;
  placement: "local" | "server" | string;
  engine: string;
  model_source: string;
  branch: string;
  pr_url: string;
  agent_session_id: string | null;
  budget_usd: number;
  spent_usd: number;
  tokens_in: number;
  tokens_out: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  heartbeat_at: string | null;
};

export type EvidenceOutcome = "passed" | "failed" | "not_run";
export type EvidenceSource = "harness" | "review" | "agent_claim";

export type FactoryEvidence = {
  id: string;
  kind: string;
  title: string;
  outcome: EvidenceOutcome;
  source: EvidenceSource;
  detail: Record<string, unknown>;
  created_at: string;
};

export type FactoryRunDetail = FactoryRun & { evidence: FactoryEvidence[] };

export type FactoryTask = {
  id: string;
  /** As stored: manual, jira_cloud, jira_dc, linear, github_issue, gitlab_issue.
   *  An unknown value is shown as it is. */
  source: string;
  external_key: string;
  external_url: string;
  title: string;
  status: string;
  status_reason: string;
  attention: string;
  size_class: string;
  repo_slugs: string[];
  accountable_user: { id: string; name: string } | null;
  /** The complex task this is a step of. */
  parent_id?: string | null;
  /** Ids of the steps of the same complex task that merge first. */
  depends_on?: string[];
  created_at: string;
  updated_at: string;
  latest_run: FactoryRun | null;
  /** The level the task runs at, wherever it comes from. */
  autonomy?: "L0" | "L1" | "L2";
  /** Where: the task's own setting, its complex task's, or the workspace's. */
  autonomy_source?: AutonomySource;
  /** The task's own setting; null: the workspace's (always null on a step). */
  autonomy_override?: "L1" | "L2" | null;
};

export type AutonomySource = "task" | "parent" | "workspace";

export type FactoryArtifact = {
  id: string;
  kind: string;
  version: number;
  author: string;
  sha256: string;
  created_at: string;
  content: string;
  /** A tracker write-back the tracker refused (kind "tracker_writeback"). */
  refused?: boolean;
  /** A plan's file boundary, as Celmis read it from the plan (kind "plan"). */
  allowed_paths?: string[];
  /** Files whose diff the artifact does not show in full (kinds "diff" and
   *  "protected"): an approval names exactly these. */
  files_not_shown?: string[];
  /** Each repository's change of a diff (kind "diff"): base → head, the ref
   *  it is on, each file as `[status, path]`, the files outside the plan. */
  repos?: {
    slug: string; base_sha: string; head_sha: string; ref: string; local: boolean;
    files: [string, string][]; outside_plan: string[];
  }[];
  /** The questions a clarify run asked (kind "clarification"). */
  questions?: string[];
  /** A complex task's plan (kind "plan"): its steps rather than a file
   *  boundary, and the docs step Celmis adds last. Read with `planSteps`. */
  decompose?: boolean;
  steps?: PlanStep[];
  docs_step?: PlanStep | null;
  /** A change of the task's own level (kind "autonomy"): to null is back to
   *  the workspace's; from is the level it ran at before, and from where. */
  autonomy?: { to: "L1" | "L2" | null; from: "L0" | "L1" | "L2"; from_source: AutonomySource } | null;
};

/** One step of a complex task's plan: it becomes a task of its own. */
export type PlanStep = {
  n: number;
  title: string;
  repos: string[];
  /** Numbers of the steps that merge first. */
  depends_on: number[];
  /** Markdown. */
  body?: string;
};

/** A complex task's plan as its steps and docs step (empty when it has none);
 *  null for a plan that is a file boundary, not steps. */
export function planSteps(a: Pick<FactoryArtifact, "decompose" | "steps" | "docs_step"> | undefined):
  { steps: PlanStep[]; docs: PlanStep | null } | null {
  if (!a) return null;
  if (!a.decompose) return null;
  return { steps: a.steps ?? [], docs: a.docs_step ?? null };
}

export type FactoryApproval = {
  id: string;
  gate: string;
  decision: string;
  artifact_id: string | null;
  artifact_sha256: string | null;
  decided_by: { id: string; name: string } | null;
  decided_at: string;
  comments: unknown[];
};

/** The Celmis review of one PR a run opened, read back from its review run
 *  (an `evidence` row of kind "review", `detail.reviews[repo]`). Advice from
 *  an LLM: findings and a link, never a passed check. `id` is null while
 *  no review run can be read. */
export type FactoryReviewAdvice = {
  id: string | null;
  finished: boolean;
  status?: string;
  findings?: number;
  cost_usd?: number | null;
  url?: string;
};

export type FactoryTaskDetail = FactoryTask & {
  artifacts: FactoryArtifact[];
  approvals: FactoryApproval[];
  /** Oldest first, each with its evidence. */
  runs: (FactoryRun & { evidence?: FactoryEvidence[] })[];
  /** What the task spent since its latest start, against the limit the
   *  pipeline holds it to (null before its first run was made). */
  /** Spending since the latest start against its limit; `subscription_usd` is
   *  runs on a person's own subscription (CLI estimate), never in the limit. */
  budget?: { spent_usd: number; limit_usd: number | null; subscription_usd?: number };
  /** The caller holds review (or admin) on every repository of the task, so
   *  the server takes their decision at its gates. */
  can_review?: boolean;
  /** A failed task can be run again from here: "implement" while its plan
   *  is still approved for the text it has, else "start" (planned again);
   *  null when it has not failed. */
  retry_from?: "implement" | "start" | null;
  /** What holds the task, open (a held merge, a conflict, a plan Celmis did
   *  not pass on its own): each owner's action is the fix, in words. */
  blockers?: TaskBlocker[];
  /** The caller may set the task's own level: the workspace's owner, on a
   *  task that is not a step and has not merged. */
  can_set_autonomy?: boolean;
};

export type TaskBlocker = {
  id: string;
  title: string;
  summary?: string | null;
  state?: string;
  owner?: { action?: string | null } | null;
};

export type FactoryTaskPage = { tasks: FactoryTask[]; next_cursor: string | null };

export const factoryApi = {
  status: (token: string) => api<FactoryStatusDoc>("/api/factory/status", { token }),
  tasks: (token: string, f: { status?: string; repo?: string; cursor?: string | null } = {}) => {
    const q = new URLSearchParams({ limit: "50" });
    if (f.status) q.set("status", f.status);
    if (f.repo) q.set("repo", f.repo);
    if (f.cursor) q.set("cursor", f.cursor);
    return api<FactoryTaskPage>(`/api/factory/tasks?${q}`, { token });
  },
  task: (token: string, id: string) =>
    api<FactoryTaskDetail>(`/api/factory/tasks/${encodeURIComponent(id)}`, { token }),
  run: (token: string, id: string) =>
    api<FactoryRunDetail>(`/api/factory/runs/${encodeURIComponent(id)}`, { token }),
};

/** Every task status the state machine has (src/factory/states.py), in the
 *  order a task moves through them. The list filter offers exactly these. */
export const TASK_STATUSES = [
  "new", "needs_triage", "awaiting_task_approval", "clarifying", "specifying",
  "awaiting_spec_approval", "planning", "awaiting_plan_approval", "implementing",
  "verifying", "awaiting_patch_approval", "awaiting_diff_review", "pr_open",
  "changes_requested", "merged", "measuring", "measured",
  "failed", "cancelled",
] as const;

/** The stages of the pipeline, in order (src/factory/protocol.py: Stage). */
export const STAGES = ["clarify", "spec", "plan", "implement", "verify"] as const;

/** Cache key of the status document: one fetch shared by the list, the task
 *  page and the sidebar. */
export const FACTORY_STATUS_KEY = ["factory-status"] as const;

/** `enabled: false` asks nothing, for a caller that needs the answer only
 *  sometimes (the navigation's grant). */
export function useFactoryStatus({ enabled = true }: { enabled?: boolean } = {}) {
  const token = useToken();
  return useQuery({
    queryKey: FACTORY_STATUS_KEY,
    queryFn: () => factoryApi.status(token!),
    enabled: !!token && enabled,
    retry: false,
  });
}

/** Where "buy the module" and "trial ended" send a person: the Software
 *  Factory on the Celmis site's pricing page (one constant for the build). */
/** A repository's name as a person knows it (`owner/name`), by its slug:
 *  the same `/api/repos` the new-task dialog lists, so one fetch serves both.
 *  The slug itself while the list loads, or for a repository not in it. */
export function useRepoNames(): (slug: string) => string {
  const token = useToken();
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
    staleTime: 60_000,
  });
  const names = new Map((repos.data ?? []).map((r) => [r.slug, r.full_name || r.slug]));
  return (slug) => names.get(slug) ?? slug;
}

/** Where the agent of a task worked: its newest run that is not the checks
 *  (VERIFY always runs on the server, whatever the task's placement). */
export function agentRun<R extends Pick<FactoryRun, "stage">>(runs: readonly R[]): R | undefined {
  return [...runs].reverse().find((r) => r.stage !== "verify");
}

export const FACTORY_PRICING_URL = "https://celmis.app/pricing/#factory";

/**
 * What the factory pages show, from the status document alone.
 *
 *   no_licence  no key grants the factory (and none ever did): the page
 *               explains it and how to get a key. A licence for SSO only
 *               lands here too: `expires_at` is null and `ended` false.
 *   buy_module  the same, on an installation that already used its trial:
 *               the page offers to buy the module instead of a trial
 *   no_access   a licence exists (in force or ended) but this person has not
 *               been given the factory in this workspace
 *   ended       a key granting the factory is in the set and none is in
 *               force: history stays readable, nothing new starts
 *   active      a licence in force and access
 */
export type FactoryMode = "no_licence" | "buy_module" | "no_access" | "ended" | "active";

export function factoryMode(s: FactoryStatusDoc): FactoryMode {
  if (!s.licensed && !s.ended && !s.suspended) return s.trial_used ? "buy_module" : "no_licence";
  if (!s.has_access) return "no_access";
  if (!s.licensed) return "ended";
  return "active";
}

/** A trial that has used all the tasks it allows: history is readable, a new
 *  task is refused (402 `trial_limit`), so the button is not offered. */
export function trialExhausted(s: FactoryStatusDoc): boolean {
  const cap = s.limits?.tasks;
  return s.licensed && s.trial && typeof cap === "number" && s.tasks_used >= cap;
}

/** May a new task be started from here? Not while the workspace's factory
 *  is switched off (409 `factory_stopped`). */
export function canCreateTask(s: FactoryStatusDoc): boolean {
  return factoryMode(s) === "active" && !trialExhausted(s) && !s.switched_off;
}

/**
 * Where a task is, on the shared status scale, from the server's `attention`.
 *
 * The contract names `needs_you | queued | running | waiting | done | failed`
 * (waiting_on_me, working, ready_for_review in src/factory/states.py; the API
 * splits working into `queued`, nothing holds its run yet, and `running`, a
 * runner does). The state machine's own words are accepted too and draw the
 * same thing. An unknown word is read as waiting for a person, not as done: a
 * task must not look finished by accident.
 */
export function attentionStatus(attention: string): RunStatus {
  switch (attention) {
    // `waiting` is the contract's word for a task whose pull request is open
    // (the state machine's ready_for_review): it needs a person's review, so
    // it is drawn like the others that need one.
    case "needs_you":
    case "waiting_on_me":
    case "ready_for_review":
    case "waiting":
      return "waiting";
    case "queued":
      return "queued";
    case "running":
    case "working":
      return "running";
    case "done":
      return "success";
    case "failed":
      return "failed";
    default:
      return "waiting";
  }
}

/** A run's own status word (src/factory/states.py: RunStatus) on the shared scale. */
export function runStatus(word: string): RunStatus {
  switch (word) {
    case "pending":
      return "queued";
    case "active":
      return "running";
    case "awaiting_input":
      return "waiting";
    case "complete":
      return "success";
    case "stale":
      return "stale";
    case "cancelled":
      return "skipped";
    default:
      return "failed";
  }
}

/** The newest version of an artifact kind, or undefined. */
/** The heading a spec written again after review starts its changes with. */
const REVISION_HEADING = /^(#{1,3})\s+(changes after review|what changed)\b.*$/im;

/** A spec's "Changes after review" section, apart from the rest of it: from
 *  its heading to the next heading of the same level or higher. */
export function revisionSection(md: string): { changes: string | null; rest: string } {
  const m = REVISION_HEADING.exec(md);
  if (!m) return { changes: null, rest: md };
  const start = m.index;
  const level = m[1].length;
  const after = md.slice(start + m[0].length);
  const next = new RegExp(`^#{1,${level}}\\s`, "m").exec(after);
  const end = next ? start + m[0].length + next.index : md.length;
  return {
    changes: md.slice(start, end).trim(),
    rest: (md.slice(0, start) + md.slice(end)).trim(),
  };
}

/** A merge (kind "merge") or revert (kind "revert") artifact, per repository:
 *  its content is the JSON Celmis wrote. Null when it is not one. */
export type MergedRepo = { merge_sha: string; number: number; base_branch: string; url: string };
export type RevertPull = { number: number; url: string };
export function reposOf<T>(a: FactoryArtifact | undefined): Record<string, T> | null {
  if (!a) return null;
  try {
    const v: unknown = JSON.parse(a.content);
    return v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length > 0
      ? v as Record<string, T>
      : null;
  } catch {
    return null;
  }
}

/** The agent asked questions and waits for a person's answers: the latest
 *  run is a finished clarify run and its clarification has questions. */
export function waitsForAnswers(task: Pick<FactoryTaskDetail, "status" | "runs" | "artifacts">): boolean {
  const latest = task.runs.length > 0 ? task.runs[task.runs.length - 1] : undefined;
  return task.status === "clarifying" && latest?.stage === "clarify" && latest.status === "complete"
    && (latestArtifact(task.artifacts, "clarification")?.questions?.length ?? 0) > 0;
}

/** Statuses whose own card already says the reason: a failed or cancelled
 *  task's end, and the diff gates' callout. */
const REASON_SHOWN = new Set(["failed", "cancelled", "awaiting_patch_approval", "awaiting_diff_review"]);

/** A task the server says is under way or finished: a reason it keeps from
 *  before ("a person tried the task again") no longer holds it. */
const NOT_HELD = new Set(["queued", "running", "working", "done"]);

/** Why a task waits, while the server says something holds it
 *  (`status_reason`), with the fixes of its open blockers; null otherwise. */
export function holdOf(task: Pick<FactoryTaskDetail, "status" | "status_reason" | "blockers">
  & Partial<Pick<FactoryTaskDetail, "attention">>):
  { reason: string; fixes: string[] } | null {
  const reason = (task.status_reason ?? "").trim();
  if (!reason || REASON_SHOWN.has(task.status) || NOT_HELD.has(task.attention ?? "")) return null;
  const fixes = (task.blockers ?? [])
    .filter((b) => b.state !== "resolved")
    .map((b) => (b.owner?.action ?? "").trim())
    .filter((a, i, all) => a !== "" && all.indexOf(a) === i);
  return { reason, fixes };
}

export function latestArtifact(
  artifacts: readonly FactoryArtifact[],
  kind: string,
): FactoryArtifact | undefined {
  return artifacts
    .filter((a) => a.kind === kind)
    .reduce<FactoryArtifact | undefined>((best, a) => (!best || a.version > best.version ? a : best), undefined);
}

/** One change of a task's own autonomy level, for its timeline. */
export type AutonomyChange = {
  id: string;
  at: string;
  to: "L1" | "L2" | null;
  from: "L0" | "L1" | "L2";
  fromSource: AutonomySource;
  /** The person's name when the task names them (accountable, or a
   *  decision of theirs); null otherwise. */
  by: string | null;
};

/** The task's level changes, oldest first, from its "autonomy" artifacts. */
export function autonomyChanges(
  task: Pick<FactoryTaskDetail, "artifacts" | "approvals" | "accountable_user">,
): AutonomyChange[] {
  const names = new Map<string, string>();
  if (task.accountable_user) names.set(task.accountable_user.id, task.accountable_user.name);
  for (const a of task.approvals ?? []) if (a.decided_by) names.set(a.decided_by.id, a.decided_by.name);
  return task.artifacts
    .filter((a) => a.kind === "autonomy" && a.autonomy)
    .map((a) => ({
      id: a.id,
      at: a.created_at,
      to: a.autonomy!.to,
      from: a.autonomy!.from,
      fromSource: a.autonomy!.from_source,
      by: a.author.startsWith("user:") ? names.get(a.author.slice(5)) ?? null : null,
    }))
    .sort((x, y) => Date.parse(x.at) - Date.parse(y.at));
}

/** "agent:<run>" or "user:<id>" → which of the two wrote it. */
export function authorKind(author: string): "agent" | "user" | "other" {
  if (author.startsWith("agent:")) return "agent";
  if (author.startsWith("user:")) return "user";
  return "other";
}

/** Dollars, two decimals; a budget of 0 means none was set. */
export function usd(n: number): string {
  return `$${n.toFixed(2)}`;
}

/** Only http(s) links are followed: a tracker address comes from outside. */
export function safeHref(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null;
}
