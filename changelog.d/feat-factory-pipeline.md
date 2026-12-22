### Added

- **The Software Factory takes a task typed in by hand to a merged pull request, on a server
  runner.** The pipeline's worker starts with the API, does nothing while no licence in force
  grants `factory`, and is woken at once by a new task (`CELMIS_DISABLE_FACTORY_PIPELINE=1` keeps it
  off). It fetches each repository's branch into a bare clone of the factory's own under the data
  directory (`src/factory/clones.py`, all git through SafeGit, the token through the credential
  helper only), records that base, and makes the plan run with a `git bundle` of it, served from
  the run's fixed `bundle/<slug>` file. The plan a runner reports becomes the task's `plan` artifact
  and the task waits for a person: `POST /api/factory/tasks/{id}/plan/approve` with the plan's
  sha256 (and, optionally, the files it may change) makes the implementation run with the approved
  plan, its file boundary and the snapshot it was approved on; `plan/reject` with a reason makes
  another plan run that carries the reason. A server runner uploads its `git format-patch` series to
  `PUT /api/factory/runner/runs/{id}/patches/{slug}` (its token and the run's lease), and the series
  becomes bot commits pushed to `refs/celmis/<key>-a<N>`, where no CI runs. A series that touches a
  protected path waits for `patches/approve` of exactly the list shown. The diff, read from the git
  objects, waits for `diff/approve` (the diff gate is on by default; the workspace policy
  `push_before_diff_review: true` lifts it, and files outside the approved plan keep it). Then the
  branch `celmis/<key>-a<N>` is pushed at that commit, the PR is opened on GitHub or GitLab with a
  body Celmis writes, and the Celmis review of it is queued and recorded as advice from an LLM, not
  a check. Every few minutes (`CELMIS_FACTORY_PR_POLL_MINUTES`, 5) the worker reads each open PR,
  whatever the repository's review mode: merged makes the task `merged`, closed without a merge
  `cancelled`, and a reopened PR brings a task it cancelled back to `pr_open`. A run that ends in
  error or goes stale, and a series that does not apply, is a failed attempt: the task gets a new
  run until two attempts failed (`max_attempts`), and no run is made that could take the task past
  five run budgets ($5 a run by default); both are workspace policy. Every decision needs factory
  access and the review or admin permission on the task's repositories, names the sha256 of what was shown, and is
  audited; a runner's token is not a person, and the agent's own text approves nothing. New task
  states `awaiting_patch_approval` and `awaiting_diff_review`; a cancelled task follows its PR to
  `merged` or `pr_open`. Not yet: the verify stage (the plan's commands and hidden checks over the
  applied commit), local implementations, and tasks from tracker triggers.
- **A factory task is never left working forever, and its gates take the review permission and
  show what they approve.** Without SafeGit in the process a new task fails at once, saying so; a
  fetch that breaks, a run that cannot be made and a series that cannot be read fail the task with
  the reason, and a fetch left by a process that died fails it once the fetch's own timeouts have
  passed. Creating a task and every gate decision take the `review` or `admin` permission on each
  repository of the task (a reader gets 403). The diff lists every changed file and cuts each
  file's diff on its own (100,000 characters a file, 400,000 in all); an approval of a diff, or of
  protected paths, that does not show everything must name the files not shown
  (`files_not_shown`), or it is refused with 422. The protected-paths artifact carries the diff of
  those files from the series, so its sha256 covers it, and the diff gate then stays whatever the
  policy says. `push_before_diff_review: true` lifts the diff gate only for a change whose
  repositories pass the secrets check at that moment (GitHub: no repository or organisation
  secret; GitLab: no unprotected CI variable on the project or its groups), recorded as evidence.
  Celmis's own step (applying, pushing, opening the PR) has one owner at a time, renewed before
  each push and provider call and taken over only after an hour without it; opening the PR finds
  an open PR of the branch first, and a step taken up again three times fails the task. PRs are
  opened as drafts. The agent's summary in the PR body is a code block, so it mentions and links
  nobody. A run's bundles are written by git straight to their file and removed once the run is
  over, its series once applied. The plan's file boundary comes only from a heading `## Files`
  and never takes a glob over the whole repository unless a person names it; reads show it with
  the plan. A policy value a run's claim would refuse (over 50 verify commands, an engine and model
  source a server runner cannot use) is ignored. A task started again has its attempts and budget
  again, the failure names the run of the stage that failed, and the PR poll reads every open task.
