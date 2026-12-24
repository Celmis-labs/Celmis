# Software Factory: complex tasks, to a verified deploy — the contract

Status: **contract pinned 23.12.2026**. In the code: the data model, the
artefacts store, the event hooks, the policy keys, the runner-protocol
fields, the stages through to a merged complex task (src/ee/factory/complex.py),
autonomy at the spec, steps and step-plan gates, the complex route, and the
way past the PR (src/ee/factory/deploy.py): auto-merge at L2, deploy tracking
and the revert PR, and the ETA (src/ee/factory/eta.py): p50 to p80 of the
workspace's own stage times (of complex tasks' steps once there are three
of a stage, since a step outweighs the usual task) over the runs a task
still needs, the median
wait at a gate times the gates left (each step not merged counts its plan,
its diff and its merge at L0, its merge at L1), and `no_history` while a
stage has fewer than three runs behind it on every placement together (with
fewer where the task runs, its runs everywhere count).

The page side of the contract is `web/lib/factory-complex.ts` (from the
redesign): `FactoryOverview`, `ComplexTaskSummary`, `ComplexTaskDetail`,
`ComplexArtefact`, `ArtefactOwner`. The server answers in exactly those
shapes.

## 1. What a complex task is

An ordinary factory task with `size_class = "complex"`. It goes:

| Task status | Progress stage (page) | What happens |
|---|---|---|
| `clarifying` | research | optional, as today |
| `specifying` | research | one read-only **spec** run: context from the workspace's own index (Celmis MCP: symbols, callers, cross-repo edges, dependency audit, docs), then research (options with trade-offs, first-principles breakdown), then ADR drafts |
| `awaiting_spec_approval` | deciding | the **decision gate**: a person accepts, edits or rejects the ADRs (L0, L1); at L2 it passes unless a hard stop holds |
| `planning` → `awaiting_plan_approval` | deciding | one **decomposition** run: the steps, their order (`depends_on`) and the repos of each; a person approves at L0 |
| `implementing` | building (N of M) | the steps run, each as a task of its own (`parent_id`), each through today's pipeline; a step starts once every step it depends on merged |
| (a step's `pr_open`) | review / merging | L2 merges a step's PR when CI is green, the Celmis review has no blocking finding and the budget holds; a changed protected path or CI file does not hold it, a symlink, a submodule or a PR head moved outside Celmis does |
| `merged` → `measuring` | deploying → verifying | Celmis waits for the repository's own CD (GitHub Deployments / environments, workflow runs on the merge commit) and reads its state, then the post-deploy check |
| `measured` | done | |
| `failed` (reason: rolled back) | rolled_back | the post-deploy check failed: a revert PR opened, a person was alerted |

The last step of a decomposition is always a **docs** step (README,
CHANGELOG, docs) whose `depends_on` is every other step.

What the steps share:

- **Files.** Steps without an order between them run side by side. A step
  whose plan names files (`allowed_paths`, as paths or globs) that a sibling
  not merged yet planned first goes back to `new`: the sibling joins its
  `depends_on`, its `status_reason` says which steps and files, and it starts
  again (a new base, a new plan) once those steps merged, so the two PRs
  never conflict. The older plan goes first; the step's number breaks a tie;
  a sibling that itself waits for this step is never waited for. A step's PR
  that conflicts with its base all the same (a file its plan did not name) is,
  at L1 and L2, closed, and the step starts again from the new base
  (`status_reason` says so, a `rebuild` artifact records the PR), at most
  twice; after that, and for any task that is not a step, the conflict waits
  for a person (`status_reason` starts "the PR no longer merges into its
  base", a `policy:<task>:conflict` blocker that goes once the PR merges
  cleanly again).
- **Money.** The complex task's limit (`run_budget_usd * task_cost_multiple`,
  the policy's now while the task runs, so a limit raised in Settings holds
  its next run; the one its last run was held to once it ended) holds it and
  its steps together: every run of a step
  since the complex task's start counts, a run on a person's own subscription
  none. A step's run that would pass the limit is not made: the step fails,
  one `budget:complex task:<task>` blocker holds while a step it stopped is
  failed, and the summary's `money.spent_usd` is the same sum.
- **Checks.** A step's checks are its plan's `## Verify` commands, then those
  of the steps already merged (their code is in its base), then the
  policy's; each command runs once.

**Stopped.** An open complex task whose step failed or was cancelled, or
whose next run its money limit refuses (spent plus one run budget passes
it), goes no further on its own. Its summary's `stopped` says so: the
`steps` that stop it (each with its `reason`), `over_cap` with `spent_usd`,
`cap_usd` and `run_budget_usd`, and the `actions` a person has: `retry_step`
(`POST /api/factory/tasks/{step}/retry`) and `raise_cap` (the policy's
`run_budget_usd` or `task_cost_multiple`). No retry resets what the complex
task spent, so while it is over its cap a step's retry, from `implement` or
from `start`, answers 402 with the figures: raise the limit first. Meanwhile its `eta` is null and
`needs_you` counts each stopped step; on the overview a failed step of an
open complex task is under `needs_you` (`what: "step_failed"`), however
long ago it failed, not under `blocked`.

`hard_stop` (on the summary, on each step of the detail, on the overview's
items) names what holds a task for a person whatever the autonomy:
`protected_path` (approve the push), `ci_file`, `secret` (the secrets check
did not pass or could not read the secrets: its blocker says what to grant),
`policy` (files outside the plan), `budget` (a money limit refused a run).

Celmis never holds deploy credentials: it only reads the deploy.

## 2. Data

- `factory_tasks.parent_id`: the complex task a step belongs to (steps go
  with it). `factory_tasks.depends_on`: sibling step ids.
- `factory_artefacts` (`src/db/models.py` `FactoryArtefact`, migration
  `f3c8a1d5e207`), one row per `(task_id, kind, dedup_key)`:
  - `kind`: `adr` | `blocker` | `nuance` | `doc`;
  - `task_id`: the **root** (complex task, or a standalone task itself);
    `step_id`: the step it came from;
  - `title`, `summary`, `body` (markdown), `state`, `seen`;
  - owner of the next step: `owner_kind` (`person` | `agent` | `system`),
    `owner_user_id`, `owner_action`, `owner_link` — "Needs you" is a filter
    on `owner_user_id`;
  - `source_label`, `source_href`; `resolved_at`, `resolved_by`.
- Dedup keys: `run_failed:<task>`, `question:<artifact id>`,
  `policy:<run>:<rule>`, `dep_unmerged:<task>`, `budget:<scope>:<task>`,
  `deploy:<environment>`, a nuance's `artefacts.nuance_key(text)`, `adr:<n>`,
  `adr_change:<adr>:<task>`, `doc:<repo>:<path>`.

## 3. Hooks (for the artefact rules)

`src/ee/factory/artefacts.py`:

- `upsert(session, task, kind, dedup_key, *, title, summary, body, state,
  owner=Owner(kind, user_id, action, link), source=(label, href))` —
  idempotent; a resolved blocker reported again opens again.
- `resolve(session, task, kind, dedup_key, *, by)`.
- `reconcile(session, task)` — runs the checker registered with
  `@artefacts.checks("<prefix>")` for each open blocker; resolves the ones
  whose condition no longer holds.
- `@artefacts.on("<event>")` registers a rule `rule(session, task, **data)`.
  A rule that raises is logged and skipped.

Events the pipeline emits (`artefacts.EVENTS`):

| Event | Data | Emitted today |
|---|---|---|
| `run_ended` | `run` (status, status_reason, result incl. `notes`) | yes |
| `questions_asked` | `run`, `questions` | yes |
| `questions_answered` | `answers` | yes |
| `budget_exhausted` | `scope`, `spent`, `limit` | yes (task scope) |
| `plan_ready` | `plan` (artifact; `structured.decisions` = `[{"adr", "why"}]` when the plan says which ADRs it changes) | yes |
| `merged` | `pr` | yes |
| `finished` | `status` | yes (failed, cancelled) |
| `policy_denied` | `run`, `rule`, `detail` | with the stages |
| `waiting_on` | `waiting_on` (tasks) | with the steps |
| `review_findings` | `findings` | with autonomy |
| `deploy_seen` | `deploy` (`environment`, `state`, `url`, `sha`) | with deploy tracking |

Rules live in their own module (`src/ee/factory/artefact_rules.py`),
imported by the worker; nothing in the pipeline depends on them.

## 4. Policy

`autonomy`: `L0` (default; every gate) | `L1` (a person decides a complex
task's ADRs and merges; a diff whose checks pass needs nobody) | `L2`
(autonomous to a verified deploy). Hard stops at every level: protected
paths, CI/workflow files, secrets, the budget cap, a policy denial.

The workspace's owner (or the superadmin) reads the policy with
`GET /api/factory/policy` (the values the pipeline uses, the defaults, the
keys it changes, the autonomy levels) and changes some of it with
`PUT /api/factory/policy`, e.g. `{"autonomy": "L1", "language": "uk",
"run_budget_usd": 2}`; `null` puts a key back at its default. Each value is
checked as the pipeline reads it (`policy.valid`): one unknown key or value
out of range refuses the whole change with 422. The engine and its model
source have their own route (`PUT /api/factory/engine`). The next step the
pipeline takes uses the new policy, and the change is in the audit log as
`factory.policy_set` with what changed.

A plan passes without a person for a step of a complex task at L1 and L2,
and for any task at L2, when it names its files under `## Files`. At L2,
where the merge follows on its own, it also has to touch no protected path
and no file that runs in CI, and some check has to run the code's tests: a
command of its `## Verify`, of the steps already merged or of the policy's
`verify_commands` or `hidden_checks` that is not only a compile, a lint, a
format or a look around (`py_compile`, `ruff`, `tsc --noEmit`, `npm run
lint`, `echo` …). A plan that touches only documentation needs none.
Otherwise the plan waits for a person, and the task's `status_reason` starts
"Celmis did not approve the plan on its own: " and says why. The planner is
told what the checks' sandbox installs (`uv sync --locked` for each uv
project and `npm ci` for each package-lock.json, at the root or up to two
directories down, the root's requirements.txt), so it can name
`uv run … pytest` or `npm --prefix … test`. A check that could not run there
holds the diff with the programs it could not find (`tsc`, `node` …).

An implementation that could not finish ends its summary with a line
`Incomplete: <what is missing, and why>` (it is asked to); its diff then
waits for a person whatever the autonomy, its reason starting "the agent
says the work is not finished: " (`hard_stop` `policy`). One whose change
rests on something it could not check ends it with `Unverified: <what, and
how a person checks it>`, and its diff waits the same way, the reason
starting "the agent says part of the change is unverified: ". When the PR's
CI checks it (a job on a platform the run did not have), the line ends
`(CI: <those jobs or platforms>)`: where the policy lifts the diff gate the
diff then goes on (an `unverified` evidence row keeps the line), the PR
opens, and its CI decides: L2 merges only on green, and a red CI is reworked
(below). A server
implementation stopped at its run budget hands back what it wrote, and the
next attempt's claim carries it (`previous_work`, runner protocol 4) to
finish rather than start again. Such a stop is a budget step, not a failed
attempt: it spends none of `max_attempts`, and the task's cost limit bounds
the steps (one that wrote nothing new is a failure). Each step is handed the
work of every step before it; one that adds nothing to it, or work too long
to hand on (400 KB), stops the task with what to do. A step's implementation gets its complex
task's approved spec, as its plan did.

At L1 and L2 the diff gate is lifted where the repository's secrets check
passes; files outside the plan, protected paths and files that run in CI
keep it, and the artefact rules keep the stop as a blocker
(`policy_denied`).

At L2 an open PR merges on the PR poll when the commit's CI is green on the
git host, the Celmis review finished with no critical and no error finding,
no protected path or CI file changed, a check that runs the code's tests
ran on it (unless it changes only documentation) and the money limit holds. CI running or
a review not finished is waited for; anything else leaves the PR for a
person: the task's `status_reason` starts "Celmis did not merge the PR: " and
says every reason that holds, `; ` between them, its `hard_stop` is `policy` (or the stop the reason names), and a
`policy:<task>:auto_merge` blocker holds while that reason stands. An open PR
whose task gives a reason is `needs_you` in the task list and on the
overview, not `waiting`. CI the git
connection may not read is such a stop, and its blocker says what to grant:
on GitHub, check runs are read with "Checks: Read-only" (a GitHub App's) or,
failing that, the commit's Actions runs with "Actions: Read-only" (what a
fine-grained token has), the latest run of each workflow, together with the
commit's statuses ("Commit statuses: Read-only"); a combined status of
`pending` with no status in it is no CI. `PUT /api/factory/policy` that moves
the workspace to L2 answers `warnings`, one per repository whose CI the
connection may not read.

At L1 and L2 an open PR whose CI failed on its head, or whose Celmis review
of that head found critical or error findings, is reworked without a person
(a CI still running is waited for, so one rework answers both): the poll
asks the agent for changes on the PR as a person's request for changes would
(`changes_requested` by `celmis`, a `pr_rework` artifact with the heads, the
failed jobs and the count of findings). It names each failed job (a matrix
job names its platform, `test (windows-latest)`) with the lines of its log
that say why (`not ok`, errors, tracebacks; GitHub's job logs are followed
only to its own storage; a log not read says the steps that failed), and
each blocking finding with its file and line, title and fix (a vulnerable
dependency: raise it, with an override for a transitive one, and update the
lock file with an install command). The task's reason starts "Celmis asked
the agent to fix the PR: " and says why, audited `factory.pr_rework`. The
rework goes through the implementation's checks and gates as any other,
updates the same PR and gets a new review. A head is reworked once; after
the policy's `max_attempts` reworks the PR waits for a person: at L1 its
reason starts "Celmis's reworks did not fix the PR: " and says what still
fails (a `policy:<task>:pr_rework` blocker holds while it stands); at L2 the
merge's hold says it. At L0 a person decides. Every implementation is told
that the CI runs its change on each platform the CI configuration names.

Every poll reads each PR's head first. A head that moved since the PR was
recorded (someone pushed to the branch) is recorded in a new `pr` artifact
with `moved_from`, the files the host says the PR changes now (held to the
same protected paths and CI files) and a Celmis review of that head; the
merge waits for that review and that head's CI. The factory's review is
always of the whole PR (an incremental one skips a push of merge commits
only, and a merge that resolved a conflict changes code); a review that comes
back skipped is asked for again, at most three times a head, and is never
taken as a pass: after that the PR waits for a person, said why. The draft is marked ready
and merged at the head it was checked at (squash on GitHub).

At every level, a merged task follows the deploy of its merge commit as the
repository's own CD reports it (GitHub Deployments, GitLab deployments):
`merged` → `measuring` when one appears, `measured` once every one
succeeded, `failed` when one fails. At L2 a failed deploy opens a draft
revert PR for a person to merge. A repository whose CD reports nothing within
24 hours of the merge leaves the task `merged`. A complex task is `measuring`
while one of its steps is, `measured` once all are, `failed` when a step's
deploy failed.

`language`: the language of plans, commits and PRs (`"en"`, `"uk"`, …);
`""` = the task's own.

## 5. Runner protocol (the companion vendors it)

- `RepoCheckout.base_ref`: the branch the instance takes as the base
  (`main`; on a rework, the PR's branch).
- `Claim.rework`: the base is the agent's own earlier commit on `branch`; a
  companion does not run a prepare step on it without saying so.
- `Claim.language`: the language of the plan, the commits and the PR.
- Result `notes: list[str]` (≤ 20, one short line each): gotchas the agent
  ran into, kept as nuances.

- `Claim.changes_requested`: with `rework`, the person's request on the
  open PR (their text, then "On path:line:" and each comment on a file). A
  rework's `branch` is the PR's branch, `repos[].base_sha` its head and
  `base_ref` its branch: one new commit on top, pushed without force.
- `Claim.context` (Celmis's index of the repositories, written by the API),
  `Claim.spec` (the approved specification) and `Claim.decompose` (a complex
  task's PLAN splits it into steps): the prompt's `<celmis_index>` and
  `<spec>` blocks, `SPEC_FORMAT` for SPEC and `STEPS_FORMAT` for a
  decomposition.
- Result `outcome: "lost"`: a runner that restarted reports a run it no
  longer has; the run ends stale at once and is made again.
- The runner's own heartbeat `{holding: [run ids]}` (empty on its first after
  a start): a run it held that is not named ends stale.

All are optional with defaults: an older companion's result still parses; a
companion must accept claims that carry them.

## 6. Routes

- `GET /api/factory/overview` → `FactoryOverview` (served; `complex` is null
  until complex tasks run).
- `GET /api/factory/tasks/{id}/complex` (served) → `ComplexTaskDetail`; 404
  for a task that is not complex.
- `POST /api/factory/tasks/{id}/spec/approve {sha256}` and
  `…/spec/reject {sha256, reason?, comments?}` (served): the decision gate;
  the steps are approved at the plan gate (`…/plan/approve {sha256}`).
- `POST /api/factory/tasks {…, size_class: "small" | "complex"}`.
- `POST /api/factory/tasks/{id}/request-changes {sha256, text, comments?}`
  (served) → on `pr_open`: a rework run on the same branch, a new commit on
  top, no force push; the same PR updates. `comments`: `[{path, line?,
  text}]`, at most 50; `sha256` names the latest `pr` artifact.
- `POST /api/factory/tasks/{id}/retry {from: "start" | "implement"}`
  (served) → a failed task again, its attempts counted afresh; the task's
  `retry_from` says which the page offers. Both take the review permission
  on every repository of the task, as the gates do.
