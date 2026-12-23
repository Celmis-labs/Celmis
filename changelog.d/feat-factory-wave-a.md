### Added

- **A factory task is clarified before it is planned.** With the workspace policy
  `clarify: auto` (the default) a started task first gets one read-only clarify run. When the
  agent asks nothing, the task goes straight on to its plan. When it asks, the task waits
  without holding a runner until a person answers on the task's page
  (`POST /api/factory/tasks/{id}/answers`), and the plan run reads the answers as part of the
  task. The agent's own text is never taken as an answer. `clarify: off` skips the stage.
- **Comments on a plan go back in one batch.** On the task's page a person clicks plan lines,
  writes a comment on each and sends them all at once. Each comment is
  `{quote, line, text}` on `POST /api/factory/tasks/{id}/plan/reject`. One new plan run follows,
  and its prompt holds the previous plan and every comment. A reason given on its own counts as
  one comment on the whole plan, and it no longer joins the task's text as an "answer".
- **A manual task can be edited.** The Edit button on the task's page
  (`POST /api/factory/tasks/{id}/edit`) writes a new version of the brief, and the edit is
  audited (`factory.task_edited`). While a plan waits for approval, or after it was approved
  and before Celmis applies the change, saving sends the plan back. A live implementation run
  is cancelled, and nothing it wrote is pushed. A new plan for the new text then waits for
  approval, so the old approval builds nothing. An implementation that finished before the
  edit but was not applied yet is never applied; a new one is made from the new plan. A plan
  or clarify run that was made from the old text is not used, and another run is made.
- **An issue edited in its tracker after the plan was approved sends the plan back.** A
  description edit or a new comment from a linked member changes the task's text, and the task
  goes back to plan approval the same way as a manual edit (`factory.task_text_changed`). A
  comment by someone who is not linked is not part of the task's text, so it changes nothing.
- **Checks run by the system on the applied commit.** Once an implementation's series is bot
  commits on `refs/celmis/<key>-a<N>`, Celmis runs the plan's `## Verify` commands, the
  workspace policy's `verify_commands` and its new `hidden_checks` on that commit. The plan
  format asks for the `## Verify` section, and the task read shows its commands with the plan
  (`verify_commands`), so approving the plan approves them. A VERIFY run carries a bundle of the
  applied commit, not anything from the runner's tree. The server runner works it in a checks
  container behind engine-host, which runs the sandbox image as uid 30001 (not the engine's
  30000) and gets no model key. Each command is an evidence row with its outcome, exit code and
  the end of its output. A hidden check's output is shown only to people. When every check
  passes, the diff gate (or the PR) follows as before, and the PR body lists the checks that
  passed. Hidden checks are only counted there. A red check, or checks that could not run, is
  a failed attempt. The task goes back to implementing within `max_attempts`, and the next
  prompt says what failed. For a hidden check it says only "a hidden check failed".
- **The sandbox network: install through an allowlist, then offline.** A new `egress-proxy`
  compose service (profile `factory`, `deploy/egress-proxy/`) is Squid with the D9 allowlist:
  pypi.org, files.pythonhosted.org, registry.npmjs.org, registry.yarnpkg.com, proxy.golang.org,
  static.crates.io, rubygems.org and repo.maven.apache.org. It denies private addresses, other
  ports and every other domain, and keeps no cache. Its access log is the container's log. It
  stands on `factory_egress_net` alone. When the checked tree has a `requirements.txt` or a
  `package-lock.json`, engine-host joins the proxy to that checks run's own network for the
  install step (`PUT /v1/runs/{run}/egress`), and the install commands get `HTTP(S)_PROXY`. It
  then takes the proxy out again, and the checks run offline. The network cannot be opened a
  second time. An implementation run still has only the forwarder in its network and is
  refused the proxy. engine-host has new settings for the checks image, the checks uid and the
  proxy's container (listed in `src/engine_host/config.py`).

- **A factory PR comes with its evidence.** When an implementation becomes bot commits, it
  gets evidence rows read from the commits, not from the agent. One row lists the files that
  run in CI that it changed (`.github/workflows/*`, `.gitlab-ci.yml` and the like). Another
  flags the existing tests it deleted or changed; a new test is not flagged. The agent's summary
  is a row of its own, labelled as the agent's claim. The draft PR's body carries the same lines
  beside the checks that passed.
- **The Celmis review of a factory PR shows on its task as advice.** The task read
  (`GET /api/factory/tasks/{id}`) and the run read read the review run back: whether it
  finished, its findings count, its cost and a link to `/reviews/<id>`. The Evidence tab shows
  "Findings of the Celmis review (advice)" with an "Advice" pill, never a passed or failed one.
- **The task page keeps each run's evidence.** Each run in the task read comes with its
  evidence, and the Evidence tab has a section per run, newest first. The implementation's
  rows stay in sight once its checks have run.
- **A run's spend is what LiteLLM counted.** At a server run's result, Celmis reads its model
  key's spend from LiteLLM (`/key/list` by the key's alias) before the key is deleted, and
  stores the larger of that and the engine's own figure. So an engine that reports no cost
  still counts against the task's limit.
- **A run that hits its budget says so.** A run that ends in error with its budget spent, or
  on LiteLLM's `budget_exceeded` refusal, ends with "the run reached its budget of X USD". The
  task page's Budget row is the task's spending since its latest start against the limit the
  pipeline holds it to (`budget` in the task read).

### Fixed

- No checks run starts in a workspace whose factory is switched off, or while the licence
  ends. The task ends cancelled with the reason, and its applied commits stay on
  `refs/celmis/`.
- A check whose output holds a NUL byte no longer stops its run's report from being stored:
  NUL bytes are left out of the output.

### Tests

- `tests/ee/test_the_plan_loop.py` covers each step of that loop over the real routes, with a
  server runner played by the test. It also checks that a member's comment on a Jira issue
  after the approval sends the plan back and that an unlinked person's comment changes nothing.
  The batch composer has its own vitest. Another test checks that an implementation which
  finished but was not applied before an edit is not applied or pushed after the new plan's
  approval.
- `tests/ee/test_the_checks_run_by_the_system.py` covers the Verify section at approval. It
  shows that checks run on the applied commit and not on a tampered runner tree, that the PR
  body lists the passed checks, that red checks make a second attempt and then fail the task,
  and that a hidden check's output never reaches the next prompt. The real-runner test now also
  takes a task's checks through the runner and engine-host (fake Docker).
  `tests/factory/test_the_checks_run_offline_after_the_install_step.py` covers the runner's
  side: the proxy stays in for the install step only, a timeout fails a command, and a stop
  leaves the remaining commands not run. `tests/engine_host/test_the_sandbox_network.py` holds
  the network specs and the proxy's allowlist. It also has a stand test
  (`CELMIS_STAND=1 -m integration`): from the install network, the registries answer and the
  api, Postgres, Qdrant, LiteLLM and example.com do not.
  `test_no_checks_run_starts_once_the_factory_is_switched_off` and
  `test_an_output_with_nul_bytes_comes_back_without_them` cover the two fixes.
- `tests/ee/test_the_evidence_review_and_budget.py` covers the new behaviour. It checks the CI
  file row and the flag on deleted or changed tests, and the evidence lines in the PR body. It
  checks that a finished review is read back as advice and that a review run from another
  workspace is never read. It checks that each run keeps its own evidence on the task read.
  It checks that a run whose engine reports no cost gets LiteLLM's spend (read before the key
  is deleted), that a budget refusal or a spent budget ends the run with the budget reason, and
  that another error keeps its own words. The LiteLLM fake answers `/key/list` with spend.
  `tests/web/test_the_factory_task_shows_each_run_s_evidence.py` pins the per-run Evidence tab,
  the advice pill and the task budget. `test_a_task_comes_with_its_versions_decisions_and_runs`
  now expects the plan's `verify_commands`.
