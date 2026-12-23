### Added

- This build accepts factory trial keys signed by the trial issuer's production key (kid
  `trial-2027-1`); before it, every trial key was refused as one this version does not accept.

- **Every server run's agent runs in a container of its own, never in the runner.** The
  factory runner opens each run's engine container through engine-host, copies the tree into it,
  starts the engine there, copies back the tree the agent left (refusing whatever would leave
  it) and builds the patch series from that copy; the container, its network and its volume are
  removed however the run ends. A tree crosses through the runner's work volume, not its small
  `/tmp`, and compose gives the runner the memory that volume can take (7g against its 6g).
  A run handed out again after a restart replaces the container its first delivery made.
  The runner does not start when engine-host does not answer its health check or its shared
  secret cannot be read; compose gives the runner that secret read-only, through a group it
  shares with engine-host (`CELMIS_ENGINE_HOST_SHARED_GID`, default 10020), and starts it after
  engine-host is healthy. `.env.example` and the gateway guide's steps say how to build the
  engine image (`Dockerfile.engine`, `CELMIS_ENGINE_IMAGE`), which group owns the Docker socket
  (`CELMIS_DOCKER_GID`) and how to make the runner's token.
- **Claude Code is the server's default engine, and OpenCode is offered beside it.** On the
  server Claude Code runs through its ACP adapter on the workspace's API key, behind a key made
  for the run, never on a subscription. The engine image ships both, pinned by version and
  integrity hash (`opencode-ai` 1.19.6 beside `@agentclientprotocol/claude-agent-acp` 0.119.0),
  and the runner offers both by default (`CELMIS_FACTORY_RUNNER_ENGINES`).
- **A server run reaches the model named in its claim.** The forwarder's address, the run's
  own key and its model go into the engine's environment and nowhere else: for Claude Code as
  `ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY` and every model slot; for OpenCode as a provider of
  its own on the forwarder's OpenAI-compatible route. An engine that needs files in its home for
  this is not started on the server.
- **A server run takes the workspace's agent model on any provider, or on its own LiteLLM
  proxy.** Anthropic, OpenAI, Gemini, Mistral, Groq, Qwen (DashScope), Kimi (Moonshot) and the
  other providers LiteLLM speaks to, with Claude Code as well as OpenCode; a workspace's own
  proxy stands behind the run's key at its own address, checked again when the key is made. A
  self-hosted server is still not used for server runs, with the reason.
- **Qwen and Kimi keys can be saved for a workspace.** The LLM settings and onboarding list
  Qwen (Alibaba Cloud Model Studio, `dashscope`) and Kimi (Moonshot AI, `moonshot`), and the
  connection test checks such a key against the provider's model list.

- **The owner sets the factory policy without psql.** `GET`/`PUT /api/factory/policy` reads and changes the workspace's autonomy (L0, L1, L2), language, budgets, gates and checks, each value checked as the pipeline reads it; one bad key refuses the whole change, `null` restores a default, and every change is audited as `factory.policy_set`. Only the workspace's owner or the superadmin.

- **A complex task's steps share files, money and checks safely.** A step whose plan changes files a sibling not merged yet planned first waits for that sibling's merge and starts again from the new base, so side-by-side steps never open conflicting PRs. The complex task's money limit now holds it and its steps together and stops a step's run that would pass it. A step's checks include those of the steps already merged. What holds a task whatever the autonomy (protected paths, CI files, the secrets check, files outside the plan, the money limit) is named as `hard_stop` on the complex task, its steps and the overview; a secrets check that could not read the secrets says what to grant.
- `GET /api/factory/runner/whoami` adds `repo_names`, the runner's repositories as `owner/name`.

- **At L2 a PR that does not merge on its own says why, and a step whose PR conflicts starts
  again by itself.** A PR Celmis holds back from the merge gives its task a reason and a
  blocker; CI the git connection may not read is one, with the permission to grant, and on
  GitHub a token without "Checks" (every fine-grained token) has the commit's Actions runs read
  instead, with "Actions: Read-only". Moving the workspace to L2 warns of each repository whose
  CI cannot be read. A PR whose head someone pushed is merged only at that head, after a Celmis
  review of it and its CI, its files held to the hard stops. The factory's review is always of
  the whole PR, so a pushed merge that resolved a conflict is reviewed; a skipped review is
  asked for again (three times a head) and never counts as a pass. At L1 and L2 a step's PR that
  conflicts with its base is closed and the step starts again from the new base, at most
  twice; any other conflict waits for a person.
- **At L2 an ordinary task's plan passes on its own, when a check runs its tests.** The plan
  names its files, touches no protected path or CI file, and some check of its `## Verify` or
  of the policy runs the code's tests (a compile, a lint or an `echo` alone does not); a
  documentation-only plan needs none. Otherwise it waits for a person, with why. The merge at
  L2 holds on the same condition. The planner is told what the checks' sandbox installs
  (`uv sync --locked` per uv project, requirements.txt, `npm ci`). An open PR whose task says
  why it waits is `needs_you` in the task list, not `waiting`.

- **A runner lists the tasks that need its person.** `GET /api/factory/runner/tasks`, with the
  runner's token, gives the tasks of its repositories that need a person or that it ran: title,
  status, attention, reason, placement, money spent and the page's address, nothing else.
- **A task's page names what holds it and what to do.** `GET /api/factory/tasks/{id}` carries
  the task's open blockers (`blockers`), each with its owner's action.

- **A server attempt stopped at its budget is finished, not started again.** The runner hands
  back what the agent wrote, and the next attempt's claim carries it (`previous_work`, runner
  protocol 4, server runs only) to apply and finish.
- **A step is built to its spec, and an unfinished one says so.** A step's implementation gets
  its complex task's approved spec, as its plan did. An implementation that could not finish
  ends with an `Incomplete:` line, and its diff waits for a person whatever the autonomy.
- **The checks install every project's lock file up to two directories down.** `npm ci` runs
  for each package-lock.json and `uv sync --locked` for each uv project there; a check that
  could not run holds the diff with the programs it could not find.
- An implement run's agent on the server can now run commands: the runner's
  `run_command` tool (MCP over ACP) runs each in the run's own sandbox, a
  container with the checks uid and no model key, offline but for `npm
  install`/`ci` and `uv lock`/`sync`/`add` with registry package names, which
  reach the egress proxy's registries; the lock files an install changed come
  back into the agent's tree.
- At the diff gate a person can send the change back with a reason (`POST
  …/diff/send-back`): the implementation starts again on the approved plan
  from the sent-back series, told why. A cancelled task (or step) can be
  tried again like a failed one.
- An implementation's `Unverified:` summary line (what its change rests on and
  it could not check) holds its diff for a person at any autonomy, as
  `Incomplete:` does.
- A run on a person's own subscription is not refused for a run budget it
  never spends.
- The overview lists a cancelled step of a complex task still under way as
  blocked (`what: "cancelled_step"`): it holds the steps after it until it
  is tried again.
- A task found implementing after its implementation was applied fails and
  says why (and can be tried again) instead of waiting for a run nobody
  makes.
- The agent's `run_command` tool says it takes any command or shell line in
  the sandbox; only a plain install command, given as its own argv, reaches
  the registries.
- The overview lists a server run that has waited over two minutes while no
  server runner of the workspace has been heard from for five as blocked
  (`what: "no_server_runner"`); it runs once a runner is up.
- At L1 and L2 an open PR whose CI fails, or whose Celmis review finds
  critical or error findings, is reworked by the agent, told the failed jobs
  (with their platform) and the lines of their logs that say why and each
  finding's file, line and fix, at most the policy's `max_attempts` times;
  then it waits for a person, its reason saying what still fails.
- An `Unverified:` line that ends `(CI: <jobs>)` (what only the PR's CI can
  check, such as code for another OS) no longer holds the diff where the
  policy lifts the gate: the PR opens and its CI decides. A held PR's reason
  names every hold, not the first; an implementation is told the CI runs its
  change on every platform it names.
- A model that refuses a temperature saying which one it takes ("Only
  temperature=1 is supported") is sent no other value after that one
  refusal, so a review's agents no longer pay a refused call per value.
- The server runner takes one run per token it is given: a checks slot
  (`CELMIS_RUNNER_CHECKS_TOKEN_FILE`) takes verify runs only, so checks never
  wait behind an implementation, and more token files in
  `CELMIS_RUNNER_TOKEN_FILE` (comma-separated) are more general slots. A claim
  may name the `stages` it takes. Compose's `CELMIS_ENGINE_MAX_RUNS` is `3`.
- A server run stops before its budget, not a step after it: once the cost it
  has spent plus a step as dear as its last would pass the run budget, the
  runner stops the engine and says both figures.
- An implementation stopped at its run budget that handed back new work is a
  budget step, not a failed attempt: the next run goes on from it, only the
  task's cost limit bounds the steps, and the overview's running item says
  which step it is (`budget_step`). A task that used its `max_attempts` names
  what each of its last three failures failed on (the failed checks, why the
  series did not apply, or why the run ended).
- A complex task stopped by a failed or cancelled step, or by a money limit
  that refuses its next run, says so: its summary's `stopped` names the steps
  and why, whether it is over its cap, and the actions (`retry_step`,
  `raise_cap`); its time to production is null meanwhile, and the overview
  lists a failed step of an open complex task under "Needs you"
  (`step_failed`), not "Blocked".
- The agent's sandbox commands, the install step and the checks share one
  environment, `CI=true` and `CELMIS_RUN=1`, so a repository can skip a test
  that needs its own CI's tools in a Celmis run; the agent is told so.
- A server agent's `run_command` no longer stops working after eight
  commands: only commands still running count toward the eight. A command
  killed at its time limit frees its place even when the kill does not take,
  and one the kill does not stop takes the sandbox with it, so the next
  command runs in a new sandbox instead of waiting.
- A protected path's change a person approved before the push is not asked
  about again at the diff gate (an evidence row records the approval), while
  a different change to them is held again.
- At autonomy L2 no person is asked about protected paths or files that run
  in CI: not in the plan, before the push, at the diff or at the merge. An
  evidence row lists them as pushed unasked. Symlinks and submodules are
  still asked about, and a PR head moved outside Celmis still holds.
- An agent's `Manual check:` lines (checks only a person can make by hand)
  hold nothing: an evidence row keeps them and the PR carries them. The last
  `Unverified:` or `Incomplete:` line that says something is the agent's
  word, and `none` says nothing, so the reason and the diff record agree.
- An empty file an agent made outside the plan's files is left out of its
  series (the summary names it) instead of holding the diff; the agent is
  told to keep such files under `$TMPDIR`.
- Trying a step again while its complex task's money limit refuses the next
  run answers 402 with what was spent, from either start, instead of a retry
  that fails at once (or a 409 that sent the page to start from the plan).
- A CI log or a tool's output with NUL or other control bytes no longer
  stops a PR's rework: they are kept as U+FFFD in what Celmis writes. A
  rework that fails the same way three polls in a row says so on the task
  ("Celmis could not hand the PR back to the agent: …") instead of leaving
  the PR open in silence.
- A server run's spending is what the gateway charged its key, not the
  engine's own estimate. Claude Code priced Sonnet 5.6's cache reads at
  twice their price, so runs showed up to 25% more than was paid, and tasks
  reached their limit early.

### Changed

- **The Software Factory is off unless the operator sets `CELMIS_FACTORY_ENABLED=true`.** Off
  (the default), nothing under `/api/factory` is served, its reads included, and neither the
  lease sweeper nor the pipeline's worker starts, whatever the licence grants; the
  `software_factory` capability reads unavailable, so its pages are hidden, and the edition is
  still complete. An install that showed the factory's pages before needs the variable set (and,
  for server runs, a licence that grants `factory` and `COMPOSE_PROFILES=…,gateway,factory`).
  The rows already in the database stay. Compose passes the variable to the api, with
  `CELMIS_FACTORY_PR_POLL_MINUTES` and `CELMIS_DISABLE_FACTORY_PIPELINE`, and
  `analyzer factory add-server-runner` warns while it is off. A run still held when the factory
  was turned off is ended once when the api starts, with its run token and model key, since no
  runner can finish it. Opening the factory's pages by address says that it is not turned on
  on this server.
- **A server runner stops when the instance serves no runner API.** A 404 on its claim (the
  factory switched off, or not licensed) ends the process with exit status 3, which compose does
  not restart in a loop.
- **A server run whose engine no server runner offers is cancelled with the reason.** A runner
  started with `CELMIS_FACTORY_RUNNER_ENGINES` that lacks the workspace policy's engine no longer
  leaves the task pending: at the first claim of a live server runner, such a run is cancelled,
  the task says why, and the reason names the variable. A runner busy on a long run still
  offers the engines its last claim named while its heartbeats come in.
- **Server runs need LiteLLM to sign in to Postgres as a role of its own, read from the URL the
  proxy itself is given.** Compose hands the api the litellm service's own `DATABASE_URL` as
  `LITELLM_DATABASE_URL`; while it names the main role, `postgres`, or a password that is the
  main one, server runs are cancelled with that reason. The role itself is made where
  `litellm-init` makes it.
- **Each run's engine and the model forwarder share a network made for that run alone.** The
  forwarder stands only on LiteLLM's internal network in compose, engine-host joins it to each
  run's network, and engine-host starts after the forwarder.
- **The factory's gates are decided through the API in this release.** A task waiting on a
  plan, a patch series or a diff shows that it waits on a person, but its page has no approve
  or reject buttons yet: `POST /api/factory/tasks/{id}/plan|patches|diff/approve` (or
  `/reject`), with the review permission on every repository of the task.

- **Factory git runs from one option table per process role.** The API's (the pipeline's own
  clones and the commits it builds from a series) and the server runner's (unpacking a bundle,
  checking out its base, taking what the agent wrote and printing it as a `git format-patch`
  series) are separate lists, chosen when SafeGit is installed (`install_factory_git(role="api")`
  in the API, `role="runner"` in `analyzer factory runner`). The runner's list has no `fetch`,
  `ls-remote`, `push` or `bundle create`, and the runner refuses to start on a git installed for
  another role.
- **A server run's patch series has one upload route.** `PUT
  /api/factory/runner/runs/{id}/patches/{slug}` answers 200 with the series' `sha256` and size,
  and takes a series only for an implement run. A result that names a series that was not
  uploaded, or not as named, ends the run, and the pipeline counts that attempt as failed and
  makes the next one.
- **A plan run's prompt asks for the `## Files` section** the pipeline reads the approved
  change's file boundary from, so a plan written on the server names the files it may touch.
- **Runs on a developer's own subscription spend none of a task's cost limit.** The task's page shows their CLI's estimate on its own line.
- **A task offers only the placement it is not in.** On someone's machine it shows a "Your machine" badge and "Run on the server"; on the server, "Start on my machine".
- **A pull request says the checks ran on the Celmis server**, on its commit, offline.
- **A server run's plan and summary are the agent's last words.** What it wrote before a tool call ("I'll start by reading …") stays in the run's events and is no longer glued onto the plan, the evidence, the commit or the PR.
- **No command runs in a server run, Claude Code's read-only ones included.** The shell tools (`Bash`, `BashOutput`, `KillShell`) are not offered on the server; Claude Code ran commands it judged read-only without asking. The checks still run apart, by the system.
- **A task's brief is shown as the text the agent got**, not drawn as markdown (`Bash(pytest:*)` kept its stars).
- **A test that only gained lines is named apart** in the evidence and the PR, and does not fail the row; a test with lines taken or changed still does.
- **A plan waiting for approval no longer says "a person answered the agent's questions".**
- **A pull request with no checks says why**: the plan named no `## Verify` commands and the policy has none, for a server and a local run alike.
- **A task can be moved between the server and a machine only while no run of it is under way.**
- **A task's page reads at laptop widths.** The details panel sits beside the tabs only from xl up; narrower, it comes under them, so the diff has the full width.
- **The Runner field says where the agent worked**: "Your machine · claude-code, on your subscription", or the server with its engine and account; the checks' own server run no longer stands for it. Each stage in Stages says where it ran.
- **Repositories are named as people know them** (`owner/name`) on a task's page and in the task list.
- **A diff opens with a head per repository**: its name, base → head, the ref, the file count, and whether it was pushed from a developer's machine or touches files outside the plan. Celmis's record of the diff, which an approval covers, is folded under it.
- **Approve and Reject show they are working** while the decision is sent, and cannot be pressed twice.
- **"Approved by" reads without gendered brackets** in Ukrainian, Czech, Polish and Slovak, and the section tabs no longer sit between a task's title and its own tabs.
- **`GET /api/factory/overview`** answers the factory's landing view: what waits for a person, what runs now (with where), what failed this week, and the week's spend with a subscription's estimate apart (web/lib/factory-complex.ts `FactoryOverview`; `complex` is null until complex tasks land).
- **Complex tasks have steps, an order and kept artefacts.** `factory_tasks` gains `parent_id` and `depends_on`; the new `factory_artefacts` table keeps a complex task's ADRs, nuances, blockers and docs, one row per (task, kind, dedup key), with an owner and a resolved state (migration f3c8a1d5e207). The pipeline and clarify emit artefact events (`src/ee/factory/artefacts.py`); the policy gains `autonomy` (L0/L1/L2) and `language`; a runner claim carries `base_ref`, `rework` and `language`, and a run's result may carry `notes`. The contract is in docs/factory-complex-tasks.md.
- **A run whose runner stopped answering no longer uses up the task's attempts**: it is made again, and the task fails only after three such runs. **A check whose program is not installed where Celmis runs the checks** (`uv: not found`) is reported as not run, not failed: no new attempt is made, and the diff waits for a person, told which checks did not run, whatever the policy's diff gate. A task whose second attempt succeeded after a stale first one is no longer failed.
- **A person asks for changes on an open PR** (`POST /api/factory/tasks/{id}/request-changes {sha256, text, comments?}`): an implementation run reworks it, its base the PR's head and its branch the PR's own; the new commit goes on top, the diff shows only it, and once approved the branch moves forward without a force push and the same PR updates. The claim says `rework` and carries the person's words.
- **A failed task can be tried again** (`POST /api/factory/tasks/{id}/retry {from}`): from its start, or from its implementation on the plan a person approved while the task's text is unchanged, its attempts and budget counted afresh. The task's page reads `retry_from` to offer the right one.
- **A claim names each repository's base branch** (`base_ref`) and the workspace's language (policy `language`), and the prompt asks the agent to write in it.
- **The checks run for uv projects**: the sandbox image (the checks' image) carries uv 0.14.0, pinned by digest, and the install step runs `uv sync --locked` for each uv.lock beside a pyproject.toml at the root or one level down; uv's cache stays in the tree's copy and it never downloads a Python. **Rebuild the sandbox image.**
- **A runner that restarted reports the run it lost** (result `outcome: "lost"`, with the run's lease): the run ends stale at once instead of when the lease runs out, is made again, and is not one of the task's attempts.
- **A runner's own heartbeat may name the runs it holds** (`POST /api/factory/runner/heartbeat {holding: [run ids]}`; the first after it starts is empty): a run it held that is not named, taken more than a minute ago, ends stale at once and is made again.
- **Complex tasks run.** A task made with `size_class: "complex"` is specified first: a read-only spec run whose claim carries Celmis's own index of the repositories (their architecture summaries, where the names the task mentions are defined) answers with context, research and ADRs, each ADR an artefact. A person approves the spec (`POST …/spec/approve`) or sends it back with comments (`…/spec/reject`); the approved spec goes with a decomposition run whose steps, once approved, become tasks of their own with their order, plus a docs step after every other. A step starts once every step it depends on merged, is not clarified, and plans with the spec; when every step merged, the complex task is merged. At autonomy L1 the steps pass without a person, at L2 the spec too, and at L1/L2 a step's plan that names its files. `GET /api/factory/tasks/{id}/complex` answers the task's page and the overview lists complex tasks with the policy's autonomy; an item that is a step names its complex task.

- The runner protocol is version 2. A companion that still speaks 1 keeps working: its claims leave out the fields version 2 added, and a run that needs one (a complex task's spec or steps, a rework) waits with the reason "your companion needs an update to take this run" instead of failing every claim.
- A rework's claim says whether its base passed a person's diff review (`reviewed`), and the runner client can send the runs it holds with its heartbeat.
- A plan artifact carries its steps (`decompose`, `steps`, `docs_step`) and a spec its ADRs (`adrs`); every item of the factory overview says whether the caller may review it (`can_review`).

- A failed check is run again on the base of the change before the agent is told. One that fails there too waits for a person at the diff gate, with no new attempt and no money spent; one the change broke goes back to the agent, told which checks were red already. The runs on the base are not attempts.
- The engine and checks containers mount `/tmp` executable: tests that write a program into a temporary directory and run it pass there, as they do on a developer's machine.

- An existing test whose only taken lines are its top-level imports (one `from x import a, b` rewritten as a longer block) counts as extended, not changed.

- At autonomy L2 an open PR merges on its own when CI is green, the Celmis review found no critical or error finding, no protected path or CI file changed and the money limit holds; otherwise the PR waits for a person and a blocker says why.
- A merged task follows the deploy of its merge commit as the repository's CD reports it (GitHub Deployments, GitLab deployments): measuring, then measured, or failed; at L2 a failed deploy opens a draft revert PR. A complex task follows its steps' deploys.
- At L1 and L2 a diff whose checks pass needs no person; a change to a file that runs in CI keeps the diff gate at every level.
- Open blockers whose cause went away without an event are resolved on each PR poll.

- The agent is always told the language to write its questions, spec, plan and commits in (the workspace's, else the task's own), whatever a CLAUDE.md says; a complex task's waiting questions count in its `needs_you`.

- A spec's `Blocker:` lines become blockers settled at the spec gate and its `Nuance:` lines nuances; an ADR of a spec sent back that the approved one dropped is superseded; a sent-back spec or plan begins with `## Changes after review`.
- A complex task's context brings the notes of Celmis's vault closest to the task, and its summary carries the task's money limit (`money.cap_usd`).
- `GET /api/factory/runner/whoami`: the runner behind a token and the protocol range, changing nothing, for `celmis runner doctor` and the desktop app.

- The runner protocol is version 3: a spec, a plan and a run's summary travel whole up to 100 000 characters, so a step is never built from a cut spec; an older companion is not handed a run whose spec or plan is longer.
- A step's order is shown on the steps, not as blockers ("Waits for … to merge" only for a task outside the complex task); each step in the complex page carries its `task_id` and `index`.

- A complex task's ETA is a range from the workspace's own history: p50 to p80 of each stage's run time over the runs the task and its steps still need, plus the usual wait for people at the gates left (none at L2); no number until every stage has three runs behind it, counted where the task runs or, with fewer there, everywhere, and from complex tasks' steps alone once there are three of a stage, since a step outweighs the workspace's usual task. Each gate ahead counts on its own: a step not merged waits for its plan, its diff and its merge at L0, for its merge at L1.

### Tests
- A PR held at L2 by CI that cannot be read, a moved head, a conflict of a step or of a plain
  task, the Actions-runs fallback and a raised money limit are tested
  (`tests/ee/test_a_pr_at_l2_merges_its_current_head_or_says_why_not.py`,
  `tests/ee/test_the_factory_pipeline_s_parts.py`).

- **A factory task reaches a merged PR through the real runner and engine-host.** The API over
  ASGI, the pipeline's ticks, `serve(once)` of the runner, engine-host in the process on a fake
  Docker and a fake ACP agent behind Claude Code's server set-up go from a plan written in the
  plan format, through both gates and bot commits on the Celmis ref, to a draft PR that merges;
  each run's key reaches only the agent's exec environment, never the container's
  configuration, an event, a result, a transcript or a log line. With the switch off the same
  runner is refused at its claim and nothing is minted.
