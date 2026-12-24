"use client";

/**
 * Software Factory complex tasks and the overview: the shapes the overview and
 * a complex task's page are drawn from, and the rules they share.
 *
 * A complex task is an ordinary factory task (`size_class = "complex"`) that
 * runs to a verified deploy: context and research, a decision (ADRs), steps
 * (child tasks in dependency order), review, merge, the repository's own
 * deploy, a check in production. How much of that waits for a person is the
 * workspace's autonomy level (L0, L1, L2); hard stops (protected paths, CI
 * files, secrets, the budget cap, a policy denial) wait at every level.
 *
 * The server side is being built (the factory brief of 23.12). Until
 * `GET /api/factory/overview` answers, the overview is read off the task list
 * (`overviewFromTasks`) and has no complex tasks. A build made with
 * `NEXT_PUBLIC_FACTORY_COMPLEX_MOCK=1` draws the sample in
 * `factory-complex-mock.ts`, so the pages can be looked at before the API
 * exists. Every field the server may not send yet is optional.
 */

import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "@/lib/api";
import { factoryApi, type AutonomySource, type FactoryRun, type FactoryTask } from "@/lib/factory";
import type { RunStatus } from "@/components/ui/status";
import { useToken } from "@/lib/use-token";

/** Where a complex task is on its way to production, in order, then the two
 *  ends that are not "done". */
export const PROGRESS_STAGES = [
  "research", "deciding", "building", "review", "merging", "deploying", "verifying", "done",
] as const;
export type ProgressStage = (typeof PROGRESS_STAGES)[number] | "rolled_back" | "cancelled";

export type AutonomyLevel = "L0" | "L1" | "L2";

/** What makes a task wait for a person whatever its autonomy level. */
export type HardStop = "protected_path" | "ci_file" | "secret" | "budget" | "policy";

/**
 * How long until it is verified in production: a range of agent and pipeline
 * time from the history of stage durations (p50 to p80), never a date, plus
 * the time it is likely to wait for people (none at L2). `basis:
 * "no_history"` means there is nothing to estimate from: no number is shown.
 */
export type FactoryEta = {
  basis: "history" | "no_history";
  low_hours?: number;
  high_hours?: number;
  /** Expected waiting for people, in hours, on top of the range. */
  people_hours?: number;
  /** Decisions still ahead that a person makes. */
  gates_left: number;
};

export type FactoryMoney = {
  spent_usd: number;
  /** null = no cap. */
  cap_usd: number | null;
  /** Runs on a person's own subscription, a CLI estimate: never in the cap. */
  subscription_usd?: number;
};

/** Why an open complex task goes no further on its own: its failed or
 *  cancelled steps (actions: "retry_step", POST /tasks/{id}/retry) and a
 *  money limit its next run would pass ("raise_cap": the policy's run budget
 *  times task_cost_multiple). */
export type ComplexStopped = {
  steps: {
    task_id: string;
    title: string;
    index: number | null;
    status: "failed" | "cancelled";
    reason: string;
    stop: HardStop | null;
  }[];
  over_cap: boolean;
  spent_usd: number;
  cap_usd: number;
  run_budget_usd: number;
  actions: ("retry_step" | "raise_cap")[];
};

/** One line of the overview's "Needs you", "Running" or "Blocked" lists. */
export type OverviewItem = {
  task_id: string;
  title: string;
  /** The complex task this is a step of. */
  parent_id?: string | null;
  parent_title?: string | null;
  /** needs_you: the gate ("plan", "diff", "decision"…), a task status, or
   *  "step_failed" (a failed step of an open complex task);
   *  running: the stage; blocked: the blocker's kind. */
  what: string;
  /** A hard stop that holds it, whatever the autonomy level. */
  hard_stop?: HardStop | null;
  placement?: FactoryRun["placement"];
  since: string;
  /** running: an implementation that goes on from work the runs before it
   *  handed back at their run budget is budget step N (2 or more), not a
   *  new attempt; null otherwise. */
  budget_step?: number | null;
  /** The caller holds review (or admin) on every repository of the task:
   *  the right its gates, a retry and a change request ask. */
  can_review?: boolean;
  autonomy?: AutonomyLevel;
  autonomy_source?: AutonomySource;
};

export type ComplexTaskSummary = {
  id: string;
  title: string;
  /** The person's own words. */
  goal: string;
  stage: ProgressStage | string;
  autonomy: AutonomyLevel;
  autonomy_source?: AutonomySource;
  autonomy_override?: "L1" | "L2" | null;
  accountable_user: { id: string; name: string } | null;
  repo_slugs: string[];
  steps_total: number;
  steps_done: number;
  eta: FactoryEta | null;
  money: FactoryMoney;
  blockers: number;
  /** Decisions of its own and of its steps waiting for a person, a stopped
   *  step (or a money limit that refuses the next run) among them. */
  needs_you: number;
  hard_stop?: HardStop | null;
  /** What stops the open task until a person acts; eta is null meanwhile. */
  stopped?: ComplexStopped | null;
  /** Where it was deployed, once it was. */
  deploy?: { environment: string; url?: string | null; at?: string | null } | null;
  last_activity_at: string;
};

export type FactoryOverview = {
  needs_you: OverviewItem[];
  running: OverviewItem[];
  blocked: OverviewItem[];
  /** This week's spend across the workspace's factory, against its cap. */
  week: FactoryMoney | null;
  /** null: this server has no complex tasks yet (read off the task list). */
  complex: ComplexTaskSummary[] | null;
  /** The workspace policy's level, for the strip. */
  autonomy?: AutonomyLevel | null;
  /** Tasks that are not a complex task's step. */
  standalone_tasks: number;
};

/** Who takes an artefact's next step, and what it is: "Needs you" is the
 *  artefacts whose owner is the caller (`user_id`). */
export type ArtefactOwner = {
  kind: "person" | "agent" | "system";
  user_id?: string | null;
  name?: string | null;
  /** The next step in words ("Approve the plan of the lockfile step"). */
  action?: string | null;
  /** Where it is taken. */
  link?: string | null;
};

/** What the pipeline keeps up to date about a complex task. */
export type ComplexArtefact = {
  id: string;
  kind: "adr" | "blocker" | "nuance" | "doc";
  title: string;
  /** A line under the title: an ADR's decision, a blocker's next step. */
  summary?: string;
  /** adr: proposed | accepted | rejected | superseded; doc: proposed |
   *  merged; blocker: open | resolved. */
  state?: string;
  owner?: ArtefactOwner | null;
  /** Markdown, for an ADR or a doc opened in full. */
  body?: string | null;
  /** Where it came from. With a `kind` this build knows, the page says it in
   *  the reader's language and `label` is only the name ("PR #8"). */
  source?: { kind?: SourceKind | null; label: string; href?: string | null } | null;
  updated_at: string;
};

export type SourceKind = "decision" | "dependency" | "review" | "task" | "run";

export const SOURCE_KEY: Record<SourceKind, string> = {
  decision: "factory.source.decision",
  dependency: "factory.source.dependency",
  review: "factory.source.review",
  task: "factory.source.task",
  run: "factory.source.run",
};

export type ComplexStep = Pick<
  FactoryTask, "id" | "title" | "status" | "attention" | "status_reason" | "repo_slugs" | "latest_run"
> & {
  /** Ids of steps that have to merge first. */
  depends_on: string[];
  /** The step's number in the plan's split (1-based); the id again as task_id. */
  index?: number;
  task_id?: string;
  /** What holds the step for a person whatever the autonomy level. */
  hard_stop?: HardStop | null;
};

export type ComplexTaskDetail = ComplexTaskSummary & {
  /** Runs going on now, newest first. */
  now: OverviewItem[];
  /** The next decision a person makes, if any. */
  next_gate: OverviewItem | null;
  /** In dependency order. */
  steps: ComplexStep[];
  artefacts: ComplexArtefact[];
  /** Markdown. */
  context_brief?: string | null;
  research_note?: string | null;
};

const MOCK = process.env.NEXT_PUBLIC_FACTORY_COMPLEX_MOCK === "1";

export const factoryComplexApi = {
  overview: (token: string) => api<FactoryOverview>("/api/factory/overview", { token }),
  complex: (token: string, id: string) =>
    api<ComplexTaskDetail>(`/api/factory/tasks/${encodeURIComponent(id)}/complex`, { token }),
};

/** A task needs a person when the server says so. */
const NEEDS_YOU = new Set(["needs_you", "waiting_on_me", "ready_for_review", "waiting"]);

/**
 * The overview from a page of tasks, for a server that does not answer
 * `/api/factory/overview` yet: who waits for whom and what runs, from each
 * task's `attention` and latest run. Spend and complex tasks are not on a
 * task page, so they are left out rather than guessed.
 */
export function overviewFromTasks(tasks: readonly FactoryTask[]): FactoryOverview {
  const item = (t: FactoryTask, what: string): OverviewItem => ({
    task_id: t.id,
    title: t.title,
    what,
    placement: t.latest_run?.placement,
    since: t.updated_at,
  });
  const needs: OverviewItem[] = [];
  const running: OverviewItem[] = [];
  const blocked: OverviewItem[] = [];
  for (const t of tasks) {
    if (t.status === "failed") blocked.push(item(t, "failed_run"));
    else if (NEEDS_YOU.has(t.attention)) needs.push(item(t, t.status));
    else if (t.latest_run?.status === "active") running.push(item(t, t.latest_run.stage));
  }
  return {
    needs_you: needs, running, blocked, week: null, complex: null,
    standalone_tasks: tasks.length,
  };
}

type Units = { min: string; h: string; d: string };

/** Hours as a number and a unit: minutes under an hour, whole hours under two
 *  days, days after that. */
function hoursParts(h: number, unit: Units): [number, string] {
  if (h < 1) return [Math.max(1, Math.round(h * 60)), unit.min];
  if (h < 48) return [Math.round(h), unit.h];
  return [Math.round(h / 24), unit.d];
}

export function hoursText(h: number, unit: Units): string {
  const [n, u] = hoursParts(h, unit);
  return `${n} ${u}`;
}

/** "3–6 h", the unit said once; "40 min–2 h" when the ends differ in unit. */
export function hoursRange(low: number, high: number, unit: Units): string {
  const [a, ua] = hoursParts(low, unit);
  const [b, ub] = hoursParts(high, unit);
  if (ua === ub) return a === b ? `${a} ${ua}` : `${a}–${b} ${ua}`;
  return `${a} ${ua}–${b} ${ub}`;
}

/** A stage that ended, on the shared status scale; null while it is on its
 *  way, which is drawn as a plain stage, not as a state that wants a person
 *  (that is the "decisions for you" count). */
export function endStatus(stage: string): RunStatus | null {
  if (stage === "done") return "success";
  if (stage === "rolled_back") return "failed";
  if (stage === "cancelled") return "skipped";
  return null;
}

/** Where the stepper stands: the index of the stage in PROGRESS_STAGES. A
 *  rolled-back task stands at "verifying", where it was stopped; a stage
 *  this build does not know stands at the start. */
export function stageIndex(stage: string): number {
  if (stage === "rolled_back") return PROGRESS_STAGES.indexOf("verifying");
  const i = (PROGRESS_STAGES as readonly string[]).indexOf(stage);
  return i < 0 ? 0 : i;
}

// The message keys are literal so the factory language test reads them.

export const STAGE_KEY: Record<string, string> = {
  research: "factory.progress.research",
  deciding: "factory.progress.deciding",
  building: "factory.progress.building",
  review: "factory.progress.review",
  merging: "factory.progress.merging",
  deploying: "factory.progress.deploying",
  verifying: "factory.progress.verifying",
  done: "factory.progress.done",
  rolled_back: "factory.progress.rolled_back",
  cancelled: "factory.progress.cancelled",
};

export const AUTONOMY_KEY: Record<AutonomyLevel, string> = {
  L0: "factory.autonomy.L0",
  L1: "factory.autonomy.L1",
  L2: "factory.autonomy.L2",
};

export const HARD_STOP_KEY: Record<HardStop, string> = {
  protected_path: "factory.hardStop.protected_path",
  ci_file: "factory.hardStop.ci_file",
  secret: "factory.hardStop.secret",
  budget: "factory.hardStop.budget",
  policy: "factory.hardStop.policy",
};

const GATE_KEY: Record<string, string> = {
  task: "factory.gate.task",
  clarify: "factory.gate.clarify",
  spec: "factory.gate.spec",
  plan: "factory.gate.plan",
  patch: "factory.gate.patch",
  diff: "factory.gate.diff",
  pr: "factory.gate.pr",
  decision: "factory.gate.decision",
  step_failed: "factory.gate.step_failed",
};

/** A task status that waits for a person, as the gate it waits at. */
const STATUS_GATE: Record<string, string> = {
  awaiting_task_approval: "task",
  needs_triage: "task",
  clarifying: "clarify",
  awaiting_spec_approval: "spec",
  awaiting_plan_approval: "plan",
  awaiting_patch_approval: "patch",
  awaiting_diff_review: "diff",
  pr_open: "pr",
  changes_requested: "pr",
};

const BLOCKER_KEY: Record<string, string> = {
  failed_run: "factory.blocker.failed_run",
  cancelled_step: "factory.blocker.cancelled_step",
  no_server_runner: "factory.blocker.no_server_runner",
  question: "factory.blocker.question",
  policy: "factory.blocker.policy",
  dependency: "factory.blocker.dependency",
  budget: "factory.blocker.budget",
};

const RUNNING_KEY: Record<string, string> = {
  context: "factory.progress.research",
  research: "factory.progress.research",
  deploy: "factory.progress.deploying",
  measure: "factory.progress.verifying",
  clarify: "factory.stage.clarify",
  spec: "factory.stage.spec",
  plan: "factory.stage.plan",
  implement: "factory.stage.implement",
  verify: "factory.stage.verify",
};

/** The message key for an overview line's `what`, or null for a word this
 *  build has none for (the line then says only its title). */
export function whatKey(list: "needs_you" | "running" | "blocked", what: string): string | null {
  if (list === "running") return RUNNING_KEY[what] ?? null;
  if (list === "blocked") return BLOCKER_KEY[what] ?? null;
  return GATE_KEY[STATUS_GATE[what] ?? what] ?? null;
}

/** The overview: the API's when it answers, else read off the first page of
 *  tasks. A 404 is a server without the overview, not an error. */
export function useFactoryOverview() {
  const token = useToken();
  return useQuery({
    queryKey: ["factory-overview"],
    enabled: !!token,
    retry: false,
    queryFn: async (): Promise<FactoryOverview> => {
      if (MOCK) return (await import("@/lib/factory-complex-mock")).MOCK_OVERVIEW;
      try {
        return await factoryComplexApi.overview(token!);
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 404) throw e;
        return overviewFromTasks((await factoryApi.tasks(token!)).tasks);
      }
    },
  });
}

/** A complex task's own view, or null for a task that is not one (or a
 *  server that has none): the task page then draws the plain task. */
export function useComplexTask(id: string, { enabled = true }: { enabled?: boolean } = {}) {
  const token = useToken();
  return useQuery({
    queryKey: ["factory-complex", id],
    enabled: !!token && !!id && enabled,
    retry: false,
    queryFn: async (): Promise<ComplexTaskDetail | null> => {
      if (MOCK) return (await import("@/lib/factory-complex-mock")).mockComplex(id) ?? null;
      try {
        return await factoryComplexApi.complex(token!, id);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
}

/** A sample complex task of the mock build: its page is drawn from the
 *  sample alone, since no task of that id exists. */
export function isMockComplexId(id: string): boolean {
  return MOCK && id.startsWith("mock-");
}
