/**
 * A sample overview and complex tasks, drawn only by a build made with
 * `NEXT_PUBLIC_FACTORY_COMPLEX_MOCK=1` (and by the tests), so the pages can be
 * looked at before `/api/factory/overview` exists. Nothing here is real; every
 * id starts with `mock-`.
 */

import type { ComplexTaskDetail, ComplexTaskSummary, FactoryOverview } from "@/lib/factory-complex";
import type { FactoryRun } from "@/lib/factory";

const H = 3_600_000;
const NOW = Date.parse("2026-12-23T09:00:00Z");
const ago = (hours: number) => new Date(NOW - hours * H).toISOString();

export const MOCK_PREFIX = "mock-";

const run = (stage: string, placement: "local" | "server"): FactoryRun => ({
  id: `mock-run-${stage}`, task_id: "", stage, attempt: 1, status: "active", status_reason: "",
  placement, engine: "", model_source: "", branch: "", pr_url: "", agent_session_id: null,
  budget_usd: 0, spent_usd: 0, tokens_in: 0, tokens_out: 0, created_at: ago(1),
  started_at: ago(1), finished_at: null, heartbeat_at: ago(0.05),
});

const DESKTOP: ComplexTaskSummary = {
  id: "mock-desktop-local-runs",
  title: "celmis-desktop: local runs with prepared environments",
  goal: "A developer runs factory tasks on their own machine, in a worktree that already has its dependencies installed.",
  stage: "building",
  autonomy: "L1",
  accountable_user: { id: "mock-u1", name: "Kostiantyn" },
  repo_slugs: ["celmis-labs-celmis-desktop", "celmis-labs-celmis"],
  steps_total: 6,
  steps_done: 2,
  eta: { basis: "history", low_hours: 3, high_hours: 6, people_hours: 2, gates_left: 1 },
  money: { spent_usd: 7.4, cap_usd: 40, subscription_usd: 3.1 },
  blockers: 1,
  needs_you: 1,
  last_activity_at: ago(0.3),
};

const SCIM: ComplexTaskSummary = {
  id: "mock-scim",
  title: "SCIM provisioning for single sign-on",
  goal: "Accounts are created and deactivated from the identity provider.",
  stage: "deciding",
  autonomy: "L1",
  accountable_user: { id: "mock-u2", name: "Olena" },
  repo_slugs: ["celmis-labs-celmis"],
  steps_total: 0,
  steps_done: 0,
  eta: { basis: "no_history", gates_left: 1 },
  money: { spent_usd: 1.2, cap_usd: 20 },
  blockers: 0,
  needs_you: 1,
  last_activity_at: ago(5),
};

const BADGE: ComplexTaskSummary = {
  id: "mock-status-badge",
  title: "Public status badge for a repository's review state",
  goal: "A README shows whether the default branch passed its last Celmis review.",
  stage: "verifying",
  autonomy: "L2",
  accountable_user: { id: "mock-u1", name: "Kostiantyn" },
  repo_slugs: ["celmis-labs-celmis"],
  steps_total: 3,
  steps_done: 3,
  eta: { basis: "history", low_hours: 0.3, high_hours: 0.6, people_hours: 0, gates_left: 0 },
  money: { spent_usd: 4.8, cap_usd: 15 },
  blockers: 0,
  needs_you: 0,
  deploy: { environment: "production", url: null, at: ago(0.5) },
  last_activity_at: ago(0.1),
};

const SECRETS: ComplexTaskSummary = {
  id: "mock-secret-rotation",
  title: "Rotate webhook secrets without downtime",
  goal: "An admin rotates a repository's webhook secret; deliveries signed with the old one still verify for an hour.",
  stage: "review",
  autonomy: "L2",
  accountable_user: null,
  repo_slugs: ["celmis-labs-celmis"],
  steps_total: 4,
  steps_done: 4,
  eta: { basis: "history", low_hours: 1, high_hours: 2, people_hours: 4, gates_left: 1 },
  money: { spent_usd: 9.9, cap_usd: 25 },
  blockers: 0,
  needs_you: 1,
  hard_stop: "secret",
  last_activity_at: ago(1.5),
};

export const MOCK_OVERVIEW: FactoryOverview = {
  needs_you: [
    { task_id: "mock-t3", title: "Prepare a worktree from the repository's lockfiles", parent_id: DESKTOP.id, parent_title: DESKTOP.title, what: "plan", since: ago(0.4) },
    { task_id: SCIM.id, title: "SCIM 2.0 server or the identity provider's push API", parent_id: SCIM.id, parent_title: SCIM.title, what: "decision", since: ago(5) },
    { task_id: SECRETS.id, title: "Merge: the change touches how secrets are stored", parent_id: SECRETS.id, parent_title: SECRETS.title, what: "pr", hard_stop: "secret", since: ago(1.5) },
  ],
  running: [
    { task_id: "mock-t4", title: "Runner reports the environment it prepared", parent_id: DESKTOP.id, parent_title: DESKTOP.title, what: "implement", placement: "local", budget_step: 2, since: ago(0.2) },
    { task_id: BADGE.id, title: "Check the badge in production", parent_id: BADGE.id, parent_title: BADGE.title, what: "measure", placement: "server", since: ago(0.1) },
  ],
  blocked: [
    { task_id: "mock-t5", title: "Cache prepared environments between runs", parent_id: DESKTOP.id, parent_title: DESKTOP.title, what: "dependency", since: ago(3) },
  ],
  week: { spent_usd: 23.3, cap_usd: 100, subscription_usd: 6.4 },
  complex: [DESKTOP, SECRETS, SCIM, BADGE],
  autonomy: "L1",
  standalone_tasks: 4,
};

const DESKTOP_DETAIL: ComplexTaskDetail = {
  ...DESKTOP,
  now: [MOCK_OVERVIEW.running[0]],
  next_gate: MOCK_OVERVIEW.needs_you[0],
  steps: [
    { id: "mock-t1", title: "Detect the toolchains a repository needs", status: "merged", attention: "done", status_reason: "", repo_slugs: ["celmis-labs-celmis-desktop"], latest_run: null, depends_on: [] },
    { id: "mock-t2", title: "Install dependencies into a fresh worktree", status: "merged", attention: "done", status_reason: "", repo_slugs: ["celmis-labs-celmis-desktop"], latest_run: null, depends_on: ["mock-t1"] },
    { id: "mock-t3", title: "Prepare a worktree from the repository's lockfiles", status: "awaiting_plan_approval", attention: "needs_you", status_reason: "", repo_slugs: ["celmis-labs-celmis-desktop"], latest_run: null, depends_on: ["mock-t2"], hard_stop: "ci_file" },
    { id: "mock-t4", title: "Runner reports the environment it prepared", status: "implementing", attention: "running", status_reason: "", repo_slugs: ["celmis-labs-celmis"], latest_run: run("implement", "local"), depends_on: ["mock-t2"] },
    { id: "mock-t5", title: "Cache prepared environments between runs", status: "new", attention: "queued", status_reason: "starts again from the new base once these steps merge: #4 (both change src/factory/runner/worktree.py)", repo_slugs: ["celmis-labs-celmis-desktop"], latest_run: null, depends_on: ["mock-t3", "mock-t4"] },
    { id: "mock-t6", title: "Docs: local runs in the operator runbook", status: "new", attention: "queued", status_reason: "", repo_slugs: ["celmis-labs-celmis"], latest_run: null, depends_on: ["mock-t4", "mock-t5"] },
  ],
  artefacts: [
    {
      id: "mock-adr1", kind: "adr", state: "accepted",
      title: "Prepare environments on the developer's machine, not in the runner image",
      summary: "The runner calls the repository's own setup; no image per repository.",
      body: "## Context\n\nLocal runs start in a fresh worktree (`src/factory/runner/worktree.py`), which has none of the repository's dependencies.\n\n## Options\n\n1. A prepared image per repository.\n2. The repository's own setup, run in the sandbox.\n\n## Decision\n\nOption 2. The setup command is read from the repository (`Makefile`, `package.json`, `pyproject.toml`).\n\n## Consequences\n\n- The first run of a repository is slower.\n- No image to keep per repository.",
      source: { kind: "decision", label: "" }, updated_at: ago(30),
    },
    { id: "mock-b1", kind: "blocker", state: "open", title: "Cache prepared environments waits for the lockfile step", owner: { kind: "person", user_id: "mock-u1", name: "Kostiantyn", action: "Approve the plan of the lockfile step", link: "/factory/mock-t3" }, source: { kind: "dependency", label: "" }, updated_at: ago(3) },
    { id: "mock-n1", kind: "nuance", title: "A fresh worktree has no .venv", summary: "Tests that import the package fail before setup runs.", source: { kind: "review", label: "PR #8", href: "https://github.com/Celmis-labs/celmis-desktop/pull/8" }, updated_at: ago(40) },
    { id: "mock-n2", kind: "nuance", title: "Build code runs outside the sandbox", summary: "Lockfile scripts are the repository's code: run them in the sandbox.", source: { kind: "review", label: "PR #10", href: "https://github.com/Celmis-labs/celmis-desktop/pull/10" }, updated_at: ago(38) },
    { id: "mock-d1", kind: "doc", state: "proposed", title: "Operator runbook: local runs", source: { kind: "task", label: "#6" }, updated_at: ago(2) },
  ],
  context_brief: "## Relevant code\n\n- `src/factory/runner/placement.py`: `place_run()` picks the server or a developer's machine.\n- `src/factory/runner/worktree.py`: `prepare_worktree()` makes the worktree a run works in.\n- celmis-desktop starts local runs on the developer's subscription.\n\n## Patterns\n\n- Every command from a repository runs in the sandbox.\n\n## Constraints\n\n- No credentials leave the developer's machine.",
  research_note: "## The problem, from first principles\n\nA run needs the repository's dependencies before its tests mean anything. Installing them is the repository's own code, so it is untrusted.\n\n## Options\n\n| Option | Start | Upkeep | Trust |\n|---|---|---|---|\n| Image per repository | fast | an image each | built by us |\n| Repository's setup in the sandbox | slower first run | none | sandboxed |\n\nChosen: the repository's own setup (see the ADR).",
};

export function mockComplex(id: string): ComplexTaskDetail | undefined {
  if (id === DESKTOP.id) return DESKTOP_DETAIL;
  const summary = MOCK_OVERVIEW.complex?.find((c) => c.id === id);
  if (!summary) return undefined;
  return {
    ...summary,
    now: MOCK_OVERVIEW.running.filter((r) => r.parent_id === id),
    next_gate: MOCK_OVERVIEW.needs_you.find((n) => n.parent_id === id) ?? null,
    steps: [],
    artefacts: [],
    context_brief: null,
    research_note: null,
  };
}
