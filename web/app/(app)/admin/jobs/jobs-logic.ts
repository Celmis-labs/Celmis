/**
 * Jobs: the pure half of the page. Which states a view shows, what a job is
 * called in words, which repository it is about, and what can be done to it.
 * No React, no requests, so all of it is tested in `jobs-logic.test.ts`.
 */

import type { SyncJob } from "@/lib/api";
import type { RunStatus } from "@/components/ui/status";

export type JobState = SyncJob["status"];

/** The seven states the queue knows, in the order the State filter lists them. */
export const JOB_STATES: readonly JobState[] = [
  "pending", "deferred", "running", "completed", "failed", "cancelled", "dead",
];

export function isJobState(v: string | null | undefined): v is JobState {
  return (JOB_STATES as readonly string[]).includes(v ?? "");
}

// ─── views ──────────────────────────────────────────────────────────────

export type JobView = "active" | "failed" | "dead" | "done" | "all";
export const JOB_VIEWS: readonly JobView[] = ["active", "failed", "dead", "done", "all"];
export const DEFAULT_VIEW: JobView = "all";

/** The states each segment shows. "Active" folds the three that have not
 *  finished; cancelled has no segment of its own and is reached through
 *  "All" and the State filter. `null` is every state. */
export const VIEW_STATES: Record<JobView, readonly JobState[] | null> = {
  active: ["pending", "deferred", "running"],
  failed: ["failed"],
  dead: ["dead"],
  done: ["completed"],
  all: null,
};

export function parseView(v: string | null | undefined): JobView {
  return (JOB_VIEWS as readonly string[]).includes(v ?? "") ? (v as JobView) : DEFAULT_VIEW;
}

export function viewHasState(view: JobView, state: JobState): boolean {
  const states = VIEW_STATES[view];
  return states === null || states.includes(state);
}

/** The segment a state belongs to: picking a state in the filter moves the
 *  control there, so the two never disagree. */
export function viewOfState(state: JobState): JobView {
  for (const v of JOB_VIEWS) {
    const states = VIEW_STATES[v];
    if (states && states.includes(state)) return v;
  }
  return "all";
}

/** The view and state actually applied, after a URL that names a state
 *  outside its view (typed by hand, an old link) is reconciled. */
export function resolveSelection(
  rawView: string | null | undefined,
  rawState: string | null | undefined,
): { view: JobView; state: JobState | null } {
  const view = parseView(rawView);
  const state = isJobState(rawState) ? rawState : null;
  if (state && !viewHasState(view, state)) return { view: viewOfState(state), state };
  return { view, state };
}

/** One request per state the list needs: the API filters by one state, and
 *  asking for everything and narrowing here would let 200 finished jobs push
 *  a running one off the end. `undefined` is "every state". */
export function statusesToFetch(view: JobView, state: JobState | null): (JobState | undefined)[] {
  if (state) return [state];
  const states = VIEW_STATES[view];
  return states ? [...states] : [undefined];
}

export type JobStats = Partial<Record<string, number>>;

export function stateCount(stats: JobStats | undefined, state: JobState): number {
  const n = stats?.[state];
  return typeof n === "number" && Number.isFinite(n) ? n : 0;
}

export function viewCount(stats: JobStats | undefined, view: JobView): number {
  const states = VIEW_STATES[view] ?? JOB_STATES;
  return states.reduce((sum, s) => sum + stateCount(stats, s), 0);
}

// ─── state pill ─────────────────────────────────────────────────────────

/** How a state is drawn. A deferred job is Queued (its note says it waits
 *  for a model slot); a dead one is Failed in tone, with its own word. */
export const STATE_PILL: Record<JobState, { status: RunStatus; labelKey: string }> = {
  pending: { status: "queued", labelKey: "runState.queued" },
  deferred: { status: "queued", labelKey: "runState.queued" },
  running: { status: "running", labelKey: "runState.running" },
  completed: { status: "success", labelKey: "runState.passed" },
  failed: { status: "failed", labelKey: "runState.failed" },
  cancelled: { status: "skipped", labelKey: "admin.jobs.statusCancelled" },
  dead: { status: "failed", labelKey: "admin.jobs.stateDead" },
};

/** The word for each state in the State filter: unlike the pill, the two
 *  queued states must be told apart there. */
export const STATE_FILTER_LABEL_KEY: Record<JobState, string> = {
  pending: "runState.queued",
  deferred: "runState.deferred",
  running: "runState.running",
  completed: "runState.passed",
  failed: "runState.failed",
  cancelled: "admin.jobs.statusCancelled",
  dead: "admin.jobs.stateDead",
};

// ─── actions ────────────────────────────────────────────────────────────

/** Unchanged from the page this replaces: a deferred job can be stopped (the
 *  wait is cancelled) and retried (checked again now). */
export function canStop(state: JobState): boolean {
  return state === "running" || state === "deferred";
}

export function canRetry(state: JobState): boolean {
  return state === "dead" || state === "failed" || state === "cancelled" || state === "deferred";
}

// ─── kind ───────────────────────────────────────────────────────────────

/** Message keys of the job kinds the server has (src/sync/queue.py). */
export const KIND_NAME_KEY: Record<string, string> = {
  review: "admin.jobs.kind.review",
  index_repo: "admin.jobs.kind.indexRepo",
  index_repo_full: "admin.jobs.kind.indexRepoFull",
  upload_version: "admin.jobs.kind.uploadVersion",
  upload_follow: "admin.jobs.kind.uploadFollow",
  ownership_rebuild: "admin.jobs.kind.ownershipRebuild",
  cross_repo_materialize: "admin.jobs.kind.crossRepoMaterialize",
  reindex_qdrant: "admin.jobs.kind.reindexQdrant",
  regenerate_notes: "admin.jobs.kind.regenerateNotes",
  generate_vault: "admin.jobs.kind.generateVault",
  generate_processes: "admin.jobs.kind.generateProcesses",
  deps_audit: "admin.jobs.kind.depsAudit",
  automation_plan: "admin.jobs.kind.automationPlan",
  pr_command: "admin.jobs.kind.prCommand",
  productivity_sync: "admin.jobs.kind.productivitySync",
  productivity_pr: "admin.jobs.kind.productivityPr",
};

export const KNOWN_KINDS: readonly string[] = Object.keys(KIND_NAME_KEY);

/** A kind the page has no name for, made readable: `foo_bar` → "Foo bar". */
export function humanizeKind(kind: string): string {
  const words = kind.replace(/[_\-.]+/g, " ").trim();
  if (!words) return kind;
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Every kind the Kind filter offers: the known ones, any other the list has
 *  shown, and the current value even when neither has it. Sorted by name. */
export function kindOptions(
  seen: Iterable<string>,
  current: string,
  nameOf: (kind: string) => string,
): { value: string; label: string }[] {
  const all = new Set<string>(KNOWN_KINDS);
  for (const k of seen) if (k) all.add(k);
  if (current) all.add(current);
  return [...all]
    .map((k) => ({ value: k, label: nameOf(k) }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

// ─── repository ─────────────────────────────────────────────────────────

export type RepoRef =
  | { type: "one"; name: string }
  | { type: "many"; count: number }
  | { type: "group"; name: string }
  | { type: "none" };

function str(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

/** `https://github.com/acme/site.git` → `acme/site`; GitLab subgroups kept. */
export function repoFromUrl(url: string): string | null {
  const ssh = /^[^@\s]+@[^:\s]+:(.+?)(?:\.git)?\/?$/.exec(url);
  if (ssh) return ssh[1].includes("/") ? ssh[1] : null;
  try {
    const u = new URL(url);
    const path = u.pathname.replace(/^\/+|\/+$/g, "").replace(/\.git$/, "");
    return path.includes("/") ? path : null;
  } catch {
    return null;
  }
}

/** The local slug with its provider prefix taken off (`github_acme-site` →
 *  `acme-site`). The slash between owner and name is lost in a slug and
 *  cannot be put back without asking the server. */
export function readableSlug(slug: string): string {
  return slug.replace(/^(github|gitlab)_/, "");
}

/** Which repository a job is about, from what its payload carries. */
export function jobRepository(payload: Record<string, unknown> | null | undefined): RepoRef {
  const p = payload ?? {};
  const repo = str(p.repo);
  if (repo) return { type: "one", name: repo };
  const url = str(p.repo_url);
  const fromUrl = url ? repoFromUrl(url) : null;
  if (fromUrl) return { type: "one", name: fromUrl };
  if (Array.isArray(p.repo_slugs)) {
    const slugs = p.repo_slugs.map(str).filter((s): s is string => s !== null);
    if (slugs.length === 1) return { type: "one", name: readableSlug(slugs[0]) };
    if (slugs.length > 1) return { type: "many", count: slugs.length };
  }
  const slug = str(p.repo_slug);
  if (slug) return { type: "one", name: readableSlug(slug) };
  const group = str(p.group_name);
  if (group) return { type: "group", name: group };
  return { type: "none" };
}

/** The value the Repository filter matches on, or null when the job has none
 *  a person could pick (several repositories, none). */
export function repoFilterValue(ref: RepoRef): string | null {
  return ref.type === "one" || ref.type === "group" ? ref.name : null;
}

// ─── error ──────────────────────────────────────────────────────────────

/** The line shown under a failed row: the last non-empty line of the error
 *  (a traceback ends with the exception), cut to `max` characters. */
export function errorLine(error: string | null | undefined, max = 200): string | null {
  if (!error) return null;
  const lines = error.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length === 0) return null;
  const line = lines[lines.length - 1];
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

// ─── list ───────────────────────────────────────────────────────────────

/** Several lists (one per state) as one: each job once, latest first. */
export function mergeJobs<J extends Pick<SyncJob, "id" | "next_run_at">>(lists: readonly (readonly J[] | undefined)[]): J[] {
  if (lists.length === 1) return [...(lists[0] ?? [])];
  const byId = new Map<string, J>();
  for (const list of lists) for (const j of list ?? []) byId.set(j.id, j);
  return [...byId.values()].sort((a, b) => (b.next_run_at ?? "").localeCompare(a.next_run_at ?? ""));
}

export function matchesSearch(fields: readonly (string | null | undefined)[], query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return fields.some((f) => typeof f === "string" && f.toLowerCase().includes(q));
}

export const PAGE_SIZE = 50;

export function parsePage(v: string | null | undefined): number {
  const n = Number.parseInt(v ?? "", 10);
  return Number.isFinite(n) && n > 0 ? n : 1;
}

/** One page of rows; a page past the end shows the last one. */
export function paginate<T>(rows: readonly T[], page: number, size = PAGE_SIZE) {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / size));
  const current = Math.min(Math.max(1, page), pages);
  const start = (current - 1) * size;
  const slice = rows.slice(start, start + size);
  return {
    rows: slice,
    page: current,
    from: total === 0 ? 0 : start + 1,
    to: start + slice.length,
    total,
    hasPrevious: current > 1,
    hasNext: current < pages,
  };
}

// ─── polling ────────────────────────────────────────────────────────────

/** The requests worth making, given the counts: a state with no jobs needs
 *  no list (the stats poll says when one appears, at most five seconds
 *  later). Until the counts are known, everything is asked for. The API
 *  filters by one state at a time, so "Active" is otherwise three lists. */
export function statusesToPoll(
  statuses: readonly (JobState | undefined)[],
  stats: JobStats | undefined,
): (JobState | undefined)[] {
  if (!stats) return [...statuses];
  return statuses.filter((s) => (s === undefined ? viewCount(stats, "all") > 0 : stateCount(stats, s) > 0));
}

// ─── what a member may see ──────────────────────────────────────────────

/** A workspace member (not an owner or admin, not a global admin) gets rows
 *  with the payload and the error emptied by the API (`_member_view` in
 *  src/api/routers/jobs.py). The dedupe key is not emptied, but it is built
 *  from the same repository slug, so the page hides it too. While the role
 *  is still loading the answer is "hidden": the safe side. */
export function isRedacted(canManageRole: boolean | undefined, isGlobalAdmin: boolean): boolean {
  return !isGlobalAdmin && canManageRole !== true;
}

/** The fields search reads. Hidden fields are left out, so a member cannot
 *  find a row by the repository the API keeps from them. */
export function searchFields(
  job: Pick<SyncJob, "kind" | "last_error" | "dedup_key" | "id" | "enqueued_by">,
  name: string,
  repoLabel: string,
  redacted: boolean,
): (string | null | undefined)[] {
  return redacted
    ? [name, job.kind, job.id, job.enqueued_by]
    : [name, job.kind, repoLabel, job.last_error, job.dedup_key, job.id, job.enqueued_by];
}

// ─── empty list ─────────────────────────────────────────────────────────

/** True when the person narrowed the list beyond choosing a view: only then
 *  is an empty list "no matches" with a way to clear. */
export function hasNarrowing(f: { state: string | null; kind: string; repo: string; query: string }): boolean {
  return Boolean(f.state || f.kind || f.repo || f.query.trim());
}

export const VIEW_EMPTY_KEY: Record<JobView, string> = {
  active: "admin.jobs.viewEmpty.active",
  failed: "admin.jobs.viewEmpty.failed",
  dead: "admin.jobs.viewEmpty.dead",
  done: "admin.jobs.viewEmpty.done",
  all: "admin.jobs.emptyTitle",
};

// ─── dates ──────────────────────────────────────────────────────────────

/** A date and time in the interface's language (not the browser's), short
 *  style. "—" for none; the raw text for something that is not a date. */
export function formatWhen(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return d.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
  } catch {
    return d.toLocaleString();
  }
}

// ─── focus after an action ──────────────────────────────────────────────

export type PanelAction = "stop" | "retry" | "remove";

/** The panel actions a job offers, in the order the footer draws them. */
export function panelActions(state: JobState): PanelAction[] {
  const out: PanelAction[] = ["remove"];
  if (canStop(state)) out.push("stop");
  if (canRetry(state)) out.push("retry");
  return out;
}

/** Where focus goes once the pressed button may be gone: the same action if
 *  the job still offers it, else the next one it offers, else Remove (always
 *  there for someone who may act). */
export function focusTargetAfter(pressed: PanelAction, available: readonly PanelAction[]): PanelAction {
  if (available.includes(pressed)) return pressed;
  const other = available.find((a) => a !== "remove");
  return other ?? "remove";
}

/** The row to focus when one is removed: the next one, else the one before,
 *  else none (focus goes to the list itself). */
export function neighborAfterRemoval(ids: readonly string[], removed: string): string | null {
  const i = ids.indexOf(removed);
  if (i < 0) return null;
  return ids[i + 1] ?? ids[i - 1] ?? null;
}
