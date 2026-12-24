# Changelog

This file begins on **19 August 2026**, at the state the repository was in
that day. It does not reconstruct what came before, and that is a fact about
the repository rather than a shortcut: this tree starts at a single root
commit. Development happened privately before it and is not published.
[`PROVENANCE.md`](PROVENANCE.md) states the licence position and the origin of
the code.

A changelog written backwards from a squashed tree would be fiction. So the
first entry below is the first change made *after* the rebuild, and everything
older is described in one line as the starting state.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning is [semantic](https://semver.org/spec/v2.0.0.html). The version
number lives in exactly one file — `src/__init__.py` — and everything else
derives it from there.

---

## [Unreleased]

## [3.4.3] — 2026-12-24

### Added

- **A task can be held to L1 or L2 instead of the workspace's level.** Set it when the task is
  created, or later with `POST /api/factory/tasks/{id}/autonomy`; `null` goes back to the
  workspace's. Only the workspace owner sets it, a complex task's steps follow their task, and
  the hard stops hold at every level. Every read of a task says its level and where it comes
  from, and each change is in the task's history and the audit log.
- **A factory task can run at L1 or L2 instead of the workspace's level.** The
  workspace's owner picks "As the workspace", L1 or L2 when making a task, and
  can change it on the task's page. A change counts from the next gate. A
  switch to L2 asks first, with the L2 warning, and says so when the task's
  pull request is open, since L2 merges it once CI is green. The chip on a
  task names its level and where the level comes from: the task, its complex
  task or the workspace. The steps of a complex task take its level and have
  no switch.
- **A task's timeline shows each change of its autonomy level.** It sits
  among the runs, in the order things happened, and says what the level was,
  where it came from, what it became (or back to the workspace's), who
  changed it and when.

## [3.4.2] — 2026-12-24

### Changed

- **Every paid licence now comes with the Celmis Commercial Licence.** A company that pays
  may use Celmis under `COMMERCIAL-LICENSE.md` instead of the AGPL and keep its changes
  private. Without a paid licence nothing changes: the AGPL and `LICENSE_EE` apply.
- **The README, `LICENSING.md` and `LICENSE_EE` name the Software Factory** among the
  licensed features, and the README describes it and its free trial. Contributions are now
  accepted under the AGPL with permission to offer them under the commercial licence too.

### Fixed

- **A task tried again from its implementation goes on from the work it ran out of budget on.**
  It used to start again from nothing, so raising the run budget and trying again lost every
  budget step before. Now the first attempt is handed that work, up to 400 KB, and a failed task
  keeps it until it is tried again.
- **A finished complex task is shown against its steps' limit even when runs share a timestamp.**
  Of runs made in the same instant, the parent's could be taken as the last, so the page showed
  the limit the task decomposed under.

## [3.4.1] — 2026-12-24

### Fixed

- **Each budget step of a server implementation is handed all the work before it.** A step that
  went on from earlier work hands back that work and its own. Past 100 KB it used to be dropped,
  so every other step started again from nothing and the task never finished. Up to 400 KB is
  now handed on. A step that adds nothing to the work so far, or whose work is too long to hand
  on, stops the task with what to do (split it, or raise the run budget), instead of spending
  run after run.
- **A finished complex task shows no time to production.** Its summary's `eta` is null once it
  is done, instead of an estimate of about a minute.
- **A finished complex task is shown against the limit its steps ran under.** Its `cap_usd` was
  the limit recorded when it decomposed, so a tree whose limit was raised later read as spent far
  past it ("$15.81 of $6.00").
- **The work so far outlives a lost run.** A budget step that was lost, or handed back nothing,
  used to end the chain: the next step started again from nothing. It now hands on what it was
  handed. A step that started from nothing while earlier work is known is weighed against that
  work, and the one that changes more lines goes on.

- **A finished complex task no longer reads as over its limit or minutes from
  production.** Its page and the overview show what the whole task spent,
  without the "of $…" of a limit it is no longer held to, and "Done" (or a
  dash, once rolled back or cancelled) where the time to production was.
- **The Log tab of a task lists its runs.** Each run shows its stage, attempt,
  state, where it ran, when it started, what it spent and why it ended, with a
  link to the run's own page. Before, the tab said "The log arrives with the
  pipeline" even on a merged task.
- **Factory settings say which hard stops wait for a person at L2.** At L0 and
  L1 these are protected paths, CI files, secrets, the budget and a policy
  denial. At L2 they are only secrets, the budget, a policy denial, symlinks,
  submodules and a PR head moved outside Celmis.

## [3.4.0] — 2026-12-24

### Software Factory and webhooks — read before updating

- **Software Factory is off unless `CELMIS_FACTORY_ENABLED=true`.** Server runs also need a
  server runner (`analyzer factory add-server-runner`) and LiteLLM's own Postgres password
  (`LITELLM_DB_PASSWORD`, see **Before updating** under Security): while it is empty, every
  server run is refused. [docs/FACTORY.md](docs/FACTORY.md) is the operator's guide.
- **Review webhooks also subscribe to issue events** (GitHub `issues`, GitLab issue events),
  for the factory's tracker triggers. After the update every installed review webhook shows
  as outdated until an admin repairs it from the repository's webhook settings. Reviews keep
  working meanwhile.

### Changed for reviews on the Claude Code engine — read before updating

- **Reviews and documentation builds no longer run on a Claude subscription token.** A review runs
  as the review config's owner, mostly from a webhook, so on an installation whose Claude account
  was a personal subscription token it spent that person's subscription on every pull request
  without them doing anything; a documentation build is a background job in the same position.
  Both now skip a subscription token, whoever starts them.
  - With an Anthropic API key (the workspace slot on `/claude`, a personal key there, or the
    workspace's Anthropic key on LLM Setup) a review still runs on Claude Code, **billed per token**
    to the key's owner.
  - Without one, a review **runs on the standard pipeline** with the workspace's configured
    provider, and the run's stages say why ("Claude Code engine skipped: …"); a documentation
    build uses the API engine. A Claude Code review with no Claude credential at all fails as it
    always did.
  - **Before updating:** to keep reviewing with Claude Code, add an Anthropic API key in one of the
    places above. To accept the standard pipeline, do nothing.
  - Agent sessions and dependency reports, which a person starts, are unchanged.
  - A run on an API key held in a connection slot is now booked as billed per token; it was filed
    as a free subscription run.

### Security

A security review of the code, the deployment scripts and the release pipeline. Nothing below
needs action unless it is listed under **Before updating**.

**Before updating**

- **A self-hosted model server on your network** (Ollama, vLLM, LM Studio: provider
  `openai_compatible`, or a workspace base URL that resolves to a private address) is now used only
  if its host is listed in `LOCAL_LLM_ALLOWED_HOSTS` (a JSON list), or, on a single-tenant install,
  with `EGRESS_ALLOW_PRIVATE_NETWORK=1`. The "Test connection" button already asked for the second.
  Cloud metadata, link-local addresses and the stack's own services are never accepted.
- **Multi-tenant installs that pay for every workspace's model calls with the provider keys in
  `.env`** must now set `LLM_HOUSE_ACCOUNT_FOR_EVERY_WORKSPACE=true`. Without it those keys serve
  only the default workspace, and other workspaces bring their own. Single-tenant installs are
  unchanged.
- **The sandbox can no longer reach the private network or cloud metadata.** If a project's tests
  need a host on your LAN, set `CELMIS_SANDBOX_REACHES_PRIVATE_NETWORK=1` in `.env`. Metadata
  stays closed regardless.
- **The LiteLLM gateway gets its own Postgres role.** On the next start `litellm-init` creates a
  role `litellm` that has no privileges outside its own database, and hands the existing gateway
  database to it in one transaction. Run `./scripts/init-env.sh` to give the role its own password
  (`LITELLM_DB_PASSWORD`). Until you do, it uses `POSTGRES_PASSWORD`.
- **Releases are built only from a `v*` tag**, and the workflow waits on a GitHub environment
  named `release`. Add required reviewers and a `v*` tag rule to it in the repository settings. A
  manual run must pick the tag under "Use workflow from".
- **Backups no longer include `jwt.key`, and leave out `.master.key` when `CREDENTIAL_MASTER_KEY` is
  set.** Keep that variable somewhere other than the backups, or a restore will not open the
  stored credentials. On an install where the key exists only as a file, the file is still backed
  up and the script warns.

**Repositories and the code they contain**

- A repository's own git configuration no longer makes the API run any program, including during
  an agent session's commit and push, which now pushes only where the session said. A repository
  is cloned only from its provider, never from a path on the server.
- Attachments and dependency audits no longer follow links that a repository commits. A dependency
  audit reads only that clone's own files, never runs the
  repository's build code, and gets none of the API's secrets. A verification run no longer sends
  the sandbox files that git ignores.
- Code running in the sandbox can no longer reach cloud metadata or addresses on the private
  network. The deploy script installs the rule and the boot unit reinstates it.

**Workspaces and who may see what**

- A team grant can only name a repository of the team's own workspace, and every repository
  permission is checked against that workspace first. A review's policy, its MCP credentials and
  the review shown in the MCP tools all belong to one repository of one workspace.
- Continuing a chat follows the same rule as reading it. Regenerating notes reads and writes only
  that repository's vault, and only a workspace member may ask for it.
- A cross-repository drift check names where a removed value is still used, but no longer quotes
  another repository's source into the review.
- A text search matches and scores each line as the caller sees it, with masked values masked. It
  can no longer be used to confirm a guess at a secret.

**Accounts, tokens and keys**

- An OAuth client that a workspace owner registers must use the redirect allowlist, and is trusted
  only in that workspace. A token's label can no longer make a person's token pass for a project
  token.
- When an existing account is linked to Google or single sign-on, its password, sessions and MCP
  tokens from before the link stop working.
- The operator's provider keys in `.env` are never shown, even partly, to workspace members, and
  reach only the workspaces listed under **Before updating**.
- The agent session's MCP token is revoked when the session ends, instead of staying valid for
  hours.

**Reviews and bots**

- On a public repository, a stranger can no longer make the bot publish Jira tasks. Text a review
  model wrote is posted as the bot only after the same rules as a chat answer. Apply-fix never
  creates a branch in the base repository at a fork's commit.

**The server and its operation**

- A self-hosted LLM base URL can no longer point the API at cloud metadata, the stack's own
  services or an unlisted private host (see **Before updating**).
- A Web Push subscription must point to a browser push service, and a delivery follows no
  redirect.
- A regular expression sent by a caller or chosen by the model now runs in a separate process with
  a time limit, so it can no longer stall the API.
- The operator log view (`/api/ops/logs`) masks tokens and webhook keys in every message and
  traceback it keeps.
- `scripts/init-env.sh` makes `.env` readable by its owner only on every run, not only on runs
  that filled in a value.
- `scripts/backup.sh` makes the backup directory and its files readable by their owner only.
  `scripts/restore.sh` checks a data archive before changing anything, and unpacks only the data
  directory, to the place the backup took it from.
- The LiteLLM gateway no longer connects as the Postgres superuser (see **Before updating**).
- The release workflow builds only the tag, never a branch of the same name. With
  `CELMIS_VERIFY_IMAGES=1` in `.env`, `scripts/deploy-on-server.sh` starts only images whose digest
  carries the release workflow's signed attestation from a `v*` tag. This needs `gh` on the server,
  logged in, so it is off unless you set it.


**Follow-up after the review was checked on a running server**

- Dependency audits for npm projects run again; they had stopped after the audit environment was
  tightened. A requirements file is audited as a list of packages and never reaches outside its
  repository.
- A sign-in made before an account is linked to Google or single sign-on, or before a password
  reset, ends at that moment instead of up to an hour later; so do pack publish tokens from before it.
- Push notification addresses, text search, grep and ranking, log redaction of Slack, Discord and
  Teams webhook URLs, GitLab bot comments and sandbox DNS are tightened further.
- Operators: the sandbox's DNS now goes only to its resolver. If the sandbox uses a resolver on a
  private address, list it in `CELMIS_SANDBOX_DNS_RESOLVERS` (unquoted) before running
  `scripts/deploy-on-server.sh`.

### Added
- **Pages now have shared building blocks for the moments when there is nothing to show.** A failed
  load says in plain words what happened (sign in again, too many requests with a countdown and
  automatic retry, cannot reach the server), with the technical message behind "Show details". A
  page you may not open says what it is and which role opens it, and a missing object says it does
  not exist or cannot be seen. An empty list can show a quiet first-use form or a one-line filtered
  form. Callout gains info, warning, danger and success tones, and PageHeader gains an opt-in new
  form with a back link, identifier, status, tabs and overflow menu. This package changes no
  existing page yet. Every existing component keeps its look unless a page opts in. The gallery is
  at /ui-kit/frame.
- **The data-display building blocks for the page redesign now exist, but no page uses them yet.**
  DataTable (sorting, selection with a bulk bar, row menus, groups, pagination, loading/empty/error
  states, keyboard control and a two-line phone layout), FilterBar with SearchField and URL-kept
  filters, SidePanel, StatTile, KeyValueList, DetailRail, Tag and counts on SegmentedControl can be
  seen in both themes on the hidden /ui-kit/data page. Existing pages look and behave as before.
- **The shared form and flow components are ready for the page packages.** Dialog gains 480px and
  640px sizes, a one-time-secret mode and a form variant; ConfirmDialog can name the object, list
  consequences and ask for a typed confirmation. New Field, secret field, InheritNote, FormSection,
  SaveBar, Stepper, CodeBlock with copy, ProgressLine, Meter, FileDrop, TagInput, ProviderRow and
  TokenScopes are shown on /ui-kit/forms in English and Ukrainian. No existing page changes yet.
- **Browser screenshot tests for the web app (`web/e2e/`), as a tool to run locally.** Playwright
  opens every authenticated page of the route map and the two public ones against a running
  instance, in dark and light at 1440x900 and ten pages also at 390x844, and compares a full-page
  picture of each with a baseline taken earlier (`pnpm run e2e:capture`, `pnpm run e2e:compare`).
  On the same visit each page is checked for console errors and failed same-origin requests, and
  scanned with axe-core; the accessibility scan records and never fails. The run only reads: every
  request that is not a GET is refused in the browser, API calls are paced under the rate limit,
  and a page the instance answered with 429 is opened again and never photographed in that state.
  Baselines are pictures of a real instance and stay outside the repository. Not part of CI: CI
  has no running backend. `web/e2e/README.md` says how to run it and what CI would need.

- **An operator runbook for the Software Factory.** docs/FACTORY.md covers
  the switches (the `CELMIS_FACTORY_ENABLED` flag, off by default; the licence;
  per-person grants), the environment variables, the `factory` compose
  profile, the engine host and the model forwarder, the order in which to
  turn them on, how to turn them off, and the reasons a run is cancelled.

- **A run that goes on at its budget says so.** In the overview's "Running",
  an implementation that continues from what earlier runs handed back at
  their run budget reads "continues (budget step N)", so it is not taken
  for a new attempt.

- **A cancelled step shows in the overview.** Under "Blocked", a cancelled
  step of a complex task that is not finished reads "Step cancelled: the
  steps after it wait", with a button that runs it again: from
  implementation while its approved plan still holds, else from the start.

- **A stopped complex task says why it waits.** When a step failed or was
  cancelled, or the task's money limit refuses the next run, the complex
  task's page shows a banner at the top. It names each such step with its
  reason and a "Try again" button. When the limit is the cause, it shows
  the spend against the limit and a link that opens Factory settings, where
  the workspace owner raises it. Its time to production reads "Stopped:
  waits for you" instead of an estimate, its badge reads "Stopped at
  <stage>", and the stage it stands at is drawn as waiting, not moving. In
  the overview, a failed step is under "Needs you" as "A step failed: try
  it again".

- **A task says why it waits.** While something holds a task (a pull request
  Celmis did not merge at L2, a pull request that no longer merges into its
  base, a plan Celmis did not approve on its own), its page shows the reason
  above the tabs, with what to do about it when the server names a fix. In
  the task list, a task that needs you shows the reason under its title, not
  only on hover of its status.

- **The overview says when no server runner is up.** A server run that has
  waited more than two minutes while no server runner of the workspace was
  heard from shows under "Blocked" as "Waiting for a server runner: none is
  running". A person who decides the task's gates also sees the command that
  starts one. The task goes on by itself once a runner is up.

- **The Software Factory opens on an overview.** A strip says how many
  decisions wait for you, what runs (on the server and on developers'
  machines), what is blocked, and what the week cost against its cap, with
  runs on a person's own subscription counted apart. Under it, the lists
  themselves, each line a link to its task. Complex tasks come next, each on
  one card: where it is on the way to production (research, deciding,
  building with steps merged of all, review, merging, deploying, checking in
  production, done or rolled back), its autonomy level, a hard stop that
  holds it, time left as a range with the expected wait for people, money
  spent against its cap, blockers and last activity. Other tasks keep the
  filtered table in a tab beside them. A server without complex tasks shows
  the strip and the table. The engine for server runs is chosen under
  Settings, not above the work.
- **A complex task has a page of its own.** The stages by name, then what
  needs you next, what runs now and the steps in the order they merge. The
  research and the decisions (ADRs) are a tab away, and the task's own gates
  and runs are under Log. A rail keeps decisions, blockers (with who takes
  the next step), nuances and docs, a few lines each. When the task itself
  waits for you (the agent's questions, its spec, its steps), the form comes
  first on the overview, "Now" says what it waits for, and the blocker's link
  leads to it. The goal reads as the markdown it was written in, folded when
  long.
  Approve and Reject stay at the bottom of the window while a long spec or
  list of steps is read; a spec written again after review leads with its
  "Changes after review", marked; and a list in the rail whose lines share
  one next step says it once.
- **A merged task says what happens to its deploy.** Under its title: what
  was merged into which branch (with the pull request), and whether Celmis
  waits for the deploy, follows it, saw it done or saw it fail, with the
  revert pull request Celmis opened for a person to merge. Superseded and
  rejected ADRs sit after the ones in force, struck through, and the
  Decisions tab counts only those in force; a step keeps its number from the
  plan.
- **A step of a complex task shows what holds it.** A hard stop (a
  protected path, a CI file, a secret, the budget, a policy) is marked on its
  line, and a step that waits to start again, failed or was cancelled says
  why: one whose files overlap a sibling's starts again from the new base once
  that one merges, and the sibling joins what it waits for.
- **A complex task starts from the New task form and is decided in two
  places.** A box on the form makes the task complex: it runs through a
  spec and steps to a verified deploy. The spec (context, research,
  decisions) waits for your approval first on its page; then the steps the
  plan splits it into, each with what it waits for and its repositories,
  the docs step last. Approving them makes each step a task, and a step's
  page leads back to its complex task. A plan of no steps cannot be
  approved.
- **Request changes on an open pull request.** A reviewer of the task's
  repositories says in words what to change; the agent reworks the same
  branch and the same pull request gets a new commit on top, with no force
  push. A pull request that changed meanwhile is read again rather than
  asked about blind.
- **A failed task can be run again.** Beside its error on the task page:
  Try again, which plans it again, and, while the approved plan still holds
  for its text, From implementation. A failed run in the overview's Blocked
  list offers Try again on its line.

- **The factory's policy is set under Settings.** The workspace's owner
  chooses how far a task goes without a person: L0 (a person approves every
  gate and merges), L1 (a diff whose checks pass needs nobody; a person
  decides a complex task's ADRs and merges) or L2 (merges on green CI and a
  clean Celmis review, follows the deploy and opens a revert pull request
  when it fails), with a warning on L2 and a note that hard stops wait at
  every level. The same form sets the language of plans, commits and pull
  requests and the budget of one run, with the task's limit it gives.

- **A diff can be sent back.** At the diff review a person can send the
  change back with what to change: the agent implements the task again on
  the approved plan, given that text and the change it made, and nothing is
  cancelled. Reject stays, labelled for what it does: it cancels the task.
- **A cancelled task can be tried again.** Its page offers "Try again", from
  the start or from implementation while the approved plan still holds, as
  for a failed task. A cancelled step no longer holds the steps after it for
  good.

- **The first Software Factory routes: list tasks, show a task or a run, create a task by hand.**
  `GET /api/factory/status` says whether a licence in force grants `factory` (paid or trial), when
  it ends, the trial's limits and how many tasks it has used, this installation's id, and whether
  the caller may use the factory in the workspace and may give access to it (and, when not, whom
  to ask). `GET /api/factory/tasks` (by status or repository, newest change first, paged),
  `GET /api/factory/tasks/{id}` (artifacts, approvals, runs) and `GET /api/factory/runs/{id}`
  (with its evidence, shown by who checked) are free and stay readable when a licence lapses.
  Every route but the status answers 403 to a person without factory access, and a task or run of
  another workspace is 404. No response carries a lease hash, a runner token hash or a tracker
  snapshot. A task is shown only to a person who can read every repository it names. With the `factory` licence, `POST /api/factory/tasks` creates a task typed in by hand
  (its text is stored as the task's first `brief` artifact), and `GET`, `PUT` and `DELETE`
  `/api/factory/access` let the workspace owner or the superadmin see, give and take away a
  person's access, each change written to the audit log; an admin or a global admin who is not the
  superadmin cannot. A trial licence is held to its limits: a task or a repository beyond them is
  refused with 402 and `trial_limit`, and the tasks used are counted in the trial ledger under a lock, so two requests cannot both pass a limit. A paid key for another module does not lift the factory trial's limits; one that grants `factory` does, until it lapses. The status also says when a factory licence has ended and which repositories the trial counts. A task or run id that is not a UUID, or a user id with characters no user id has (a NUL byte, say), is answered 404 like an unknown one and never reaches the database, and a list cursor with such an id is 422. Giving access to somebody who has it already (a grant, the owner, the superadmin) writes and audits nothing, and taking access from somebody who is not a member is 404, as giving it is. A new task that nothing works on yet reads as `queued`, not `running`, and so does a task whose run no runner has claimed. A member without access is told to ask the workspace's owners; the superadmin is named only when the workspace has no other owner. The
  contract is `docs/handoff/factory-api-v1.md`.

- **On the server, a factory run's coding agent runs in a short-lived container of its own.**
  A new service, `engine-host` (compose profile `factory`, off by default), is the only one with
  the Docker socket. For each server run it creates a container from one configured engine image
  (`Dockerfile.engine`: the ACP adapter for Claude Code, `@agentclientprotocol/claude-agent-acp`
  0.119.0, installed from a lockfile), with the run's worktree as its only volume (a tmpfs of a
  configured size, so an agent that fills it fills nothing else), uid 30000 (not the
  runner's, not the sandbox's), every capability dropped, no new privileges, a read-only root and
  fixed memory, CPU and process limits, on an internal network of its own whose only other member
  is the forwarder and whose bridge has no address on the host. The runner never gets the socket:
  it asks engine-host with a shared secret and the run's lease, copies the worktree in as a tar
  (its git directory stays behind), and gets the tree back as a tar, read no further than a tree
  within the limit can take, that is unpacked into a new directory, refusing anything that would
  leave it, symlinks included, also those that leave only through each other; a FIFO is skipped
  and a hard link becomes a copy. The agent's `fs/*` requests and the commands it is allowed are
  carried out in that container, never in the runner. Containers, networks and volumes go when
  the run ends, at its deadline, and, for any a previous engine-host left, when it starts; a
  removal Docker fails is tried again until it succeeds, and nothing a run left is reused by the
  next attempt of the same run.
  The adapter loads no setting source from the repository and offers no web tool; the image's
  managed settings deny them too. The local launcher, for a runner on a developer's machine (no
  client for that is part of this release), is unchanged.

- **A Software Factory run on the server reaches its model only through the model forwarder, with
  a LiteLLM key made for that run, on the workspace's own provider key.** The claim of a server run
  on an API key carries `model_base_url`, `model_key` and `model`; the key allows the run's one
  deployment, spends at most its budget, expires at its deadline, is named `celmis-run-<run id>`
  in the workspace's team, and is deleted however the run ends (result, cancel, lease sweeper,
  revoked runner, ended access; replaced when a lost claim answer is delivered again). The
  deployment behind it holds the workspace's own stored key for its agent model, never the
  operator's environment key: a workspace without one, an instance without the gateway or
  `CELMIS_FACTORY_FORWARDER_URL`, and a run without a budget are cancelled with the reason. The new `factory-forwarder` service (compose profile
  `factory`, on one internal network it shares with LiteLLM alone, and joined by engine-host to
  each run's own network as `factory-forwarder`) passes
  `POST /v1/messages`, `/v1/messages/count_tokens` and `/v1/chat/completions` through unchanged,
  streaming included, accepts only run keys, strips the body fields and refuses the headers that
  would re-route, re-bill or re-log a request, refuses provider-side web tools, caps the body, logs
  no key, header or body, and answers 404 to everything else. Local runs and installations without the factory are
  unchanged. `docs/LITELLM_GATEWAY.md` §9.
- **The model forwarder lets no request reach out for the agent, and no one engine take it
  over; run keys are refused where they could not be kept safe.** A tool must be a client tool
  (an OpenAI function, an Anthropic custom tool, `bash_*`, `text_editor_*`, `computer_*`,
  `memory_*`, the tool search tools); media in `messages`, `system` and tool results must be
  inline (`base64`/`text` sources, `data:` URIs, no `file_id`); `search_parameters`, `plugins`,
  `container`, `models`, `route` and `specific_deployment` are refused, and a top-level field
  outside the route's own format is dropped. A body with a duplicate key or NaN is refused, and
  what goes on is always the forwarder's own serialisation of what it checked. At most 8 requests
  at once per run key (the key carries the same `max_parallel_requests`, and `rpm_limit` 240), 64
  in all, and 40 MiB of bodies being checked at once. LiteLLM fetches no image URL
  (`MAX_IMAGE_URL_DOWNLOAD_SIZE_MB=0`). Server runs are cancelled with the reason when LiteLLM does
  not sign in to Postgres as a role of its own (the api now gets `LITELLM_DATABASE_URL`, the very
  URL compose gives LiteLLM; it must name neither `POSTGRES_USER` nor `postgres`, with a password
  that is not `POSTGRES_PASSWORD`), when `CELMIS_FACTORY_FORWARDER_URL` is not a bare `http(s)://host[:port]`, or when the
  engine is one the forwarder does not serve (Codex, Gemini CLI, Antigravity). A LiteLLM answer
  about itself (401, 403, 408, 409, 429) leaves the run pending instead of cancelling it; minting
  a key takes at most 10 s however slow the proxy is; the claim is checked against the contract
  before it is committed; keys are deleted whenever the gateway is configured, and the lease
  sweeper deletes, every ten minutes, the run keys and deployments LiteLLM still holds for runs
  that ended or are gone; `revoke_workspace_key` takes the workspace's run deployments too.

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

- **A Software Factory task can run on your own machine.** "Start on my machine" on the task page (`POST /api/factory/tasks/{id}/placement`, `{"placement": "local"}`) makes the task's next clarify, plan and implementation runs local. Only your own runner (`celmis runner login`) takes them, on your own subscription. The claim carries the repository's remote without credentials, the branch to push, user settings only and the run's own MCP token. It carries no model key and no git token. "Run on the server" moves the task back. A pending run that no runner has taken yet is made again in the new place.
- **The server checks the branch a local run pushed before using it.** The API's own git fetches the branch. It must sit at exactly the reported commit: one commit whose only parent is the base. Anything else is a failed attempt. Then the diff, the checks run by the system on that commit (on the server, never on the laptop) and the diff gate follow, as for a server run. The draft pull request opens from the pushed branch, which is read again first and never pushed by Celmis. The pushed branch is already on the remote, so protected paths in it wait at the diff gate whatever the policy says.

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

- **Software Factory: the runner side of the API (enterprise, licence `factory`).** Under
  `/api/factory/runner/`: a signed-in person with factory access registers a local runner on the
  repositories of the active workspace they may read (`register`; the runner token is shown once
  and only its hash kept), a runner `claim`s at most one run, waiting up to 25 s, and reports on it
  (`runs/{id}/heartbeat`, `events`, `result`); its owner, the workspace's owner or the superadmin
  revokes it (`runners/{id}/revoke`, which cancels the run it holds). The runner token by itself
  opens only the claim and the runner's own heartbeat; every report on a run needs that run's
  lease from the runner it was handed to, and a finished run (complete, error, cancelled, stale)
  takes no more. A claim hands out only a run of the runner's workspace, placement and
  repositories, on an engine it has ready and a model source the terms allow (never a
  subscription on the server); a local runner takes only its owner's tasks; and the run is taken
  by one conditional UPDATE, so two runners cannot both get it. The claim carries an MCP token
  made for the run: `read:code` and `read:graph` on the run's repositories only, for at most the
  run's deadline, revoked when the run ends. Events are stored in `agent_session_events`, a
  resent batch is harmless and a gap is answered with where to resend from; a question from the
  agent puts the run into `awaiting_input`, a `resolved` event takes it back to `active`, and a
  waiting run may still end with its result. A result is checked against its claim and its usage
  stored. The claim pages through the pending runs oldest first with the rules that do not
  depend on the runner in the query, so runs one runner may not take never hide one it may; a
  run no runner may ever take (nobody accountable, the accountable person without factory access,
  not a member or unable to read one of its repositories, an engine and model source the terms
  refuse) is cancelled with the reason, and only on such a definite "no": a rule that cannot be
  read just now, or an engine this build does not know, leaves the run pending, and every run
  the factory cancels on its own is audited as `factory.run_cancelled`. The people a run works for are asked again on every
  report and on a redelivery: when the accountable person or a local runner's owner loses access
  or their account, the run is cancelled and its MCP token revoked. A runner holds at most one
  active or awaiting-input run (a partial unique index), a claim whose runner disconnected stops
  waiting, and a claim whose answer was lost (no report since) is handed to the same runner again
  under a new lease when the retry carries the claim's `nonce`; another process with the same
  runner token gets nothing. Taking a person's factory access away (`DELETE /api/factory/access/{id}`)
  now cancels every unfinished run of the tasks they are accountable for as well as the runs on
  their runners, and revokes those runs' MCP tokens. Server runners are never registered over HTTP: `analyzer factory add-server-runner`
  creates one for one workspace. Migration `e5c1a9d47b23` adds two partial unique indexes (at most one
  pending, active or awaiting-input run per task; at most one active or awaiting-input run per
  runner) and `factory_runs.repo_slugs`, `claim_spec` and `result`. Every status change goes through `src/factory/transitions.py` (`transition`, one
  conditional UPDATE), and a lease sweeper started with the API marks a held run stale after 120 s
  without a heartbeat (`CELMIS_FACTORY_LEASE_SECONDS`; `CELMIS_DISABLE_FACTORY_SWEEPER=1` turns it
  off). A 422 no longer echoes a field named `lease`.

- **A `factory-runner` process works server runs with no database (enterprise).** `analyzer
  factory runner` claims SERVER runs over the runner protocol and works them holding no database
  URL, no credential key and no git token: it refuses to start with any of them, or another of
  the instance's secrets, in its environment. Its token comes from a file only its user may
  read; `analyzer factory add-server-runner --token-file PATH` writes one (0600, never over an
  existing file). One task claims at a time, and the claim nonce stays in a 0600 file of the
  runner's own state directory until a 200 or a 204, so a claim whose answer was lost, or that a
  restart cut short, is handed the same run again. Each repository's `git bundle` is fetched from
  the runner API's one route for it, unpacked through SafeGit into a git directory outside the
  tree the engine works in, and checked for the base commit. The runner numbers the run's events
  itself and one uploader sends them in order, resending from what the API holds, in batches
  under the API's 1 MiB body limit (a batch refused as too large is halved, a single refused event
  is replaced by an error event at its seq); a heartbeat that says the run is over stops it, and a
  refused runner stops the engine and cleans up before the process stops; the deadline and the
  budget stop the engine. Bundle downloads and series and transcript uploads are retried after a
  lost or transient answer, and a series that still does not land ends the run as an error the
  API is told about. Nobody answers an agent on the server: every permission request outside
  reading and writing inside the tree is refused at once, and a person's message is never taken
  as an answer. The runner's request class lets a series of up to 20 MiB through the API's
  middleware. The process refuses any variable named like a secret, a URL with a password in it,
  and a readable project `.env`; it holds an flock on its state directory; told to stop, it
  reports within 15 seconds. A plan run answers
  with the plan; an implement run with one `git format-patch` series per repository the agent
  changed, which `src/factory/patches.py` reads and turns into bot commits; a verify claim is
  refused with the reason (the verify commands run in the sandbox on the applied commit). The
  runner API serves a server run's bundles and keeps its patch series and transcript only for
  the runner holding the run's lease (`Celmis-Run-Lease`), with `no-store` and size limits; a
  series goes up only for an implement run. A
  `factory-runner` compose service (profile `factory`) runs it under its own uid on internal
  networks that reach only the api and engine-host (no internet, no host). It needs the product SafeGit
  (`src.repos.safe_git.install_factory_git`), which `analyzer factory runner` installs; a build
  without it refuses to start and says so.

- **Switch the Software Factory off for one workspace.** The workspace's owner, or the
  superadmin, can switch the factory off from the Factory page. Every run in the workspace stops
  at once, with what the agent had written so far kept, and no new task or run starts there until
  it is switched on again; the page says who switched it off and when. Both changes are in the
  audit log. The operator's instance-wide switch is unchanged.

- **A run on a local model carries a quality note.** When an engine ran on a model you host
  yourself, reached through the proxy, the run's page and its task's page say plainly that such
  models are noticeably weaker on multi-step tasks over several files and suit small tasks best.

- **Tracker issues start factory tasks.** An issue in GitHub, GitLab, Jira Cloud, Jira Data
  Center or Linear becomes a factory task when the bot is assigned to it, the trigger label is
  added, or the bot is mentioned, by a person whose tracker account is linked to a member of the
  workspace who has factory access. People are matched by an explicit link, never by e-mail. The
  issue is read again before anything is decided, so a trigger that was already undone starts
  nothing; each webhook delivery is decided once, also after a restart; and an issue has one
  task, which a new trigger starts again only after it has finished. Only the linked members'
  text goes to the agent; an issue whose description came from somebody else waits for a member.
  GitHub and GitLab issue events arrive through the webhook the review already installs, which
  now also subscribes to issue events (an installed hook shows as outdated until it is
  repaired); Jira and Linear deliver to the factory's own webhook address, signed with the
  connection's secret.

- **Connect trackers and link people from the Factory page.** The workspace's owner, or the
  superadmin, opens "Trackers" to connect Jira Cloud, Jira Data Center, Linear, GitHub issues or
  GitLab issues: the bot's account, the trigger label, the repositories Jira and Linear tasks are
  built in, how often to read the tracker, and the bot's token and webhook secret. The token and
  the secret are stored encrypted with the workspace's other credentials, are never shown again,
  and are kept when the field is left empty; another site needs the token again. In the same
  place they link each person's tracker account to a member of the workspace. Every change is in
  the audit log.

- **Trackers without a webhook are read on a schedule.** A Linear, Jira Cloud or Jira Data Center
  connection with a polling interval is read that often for the issues handed to the bot, so a
  tracker Celmis cannot receive webhooks from still starts tasks. A tracker does not say who
  handed an issue over when it is only read, so such a task waits on the Factory page until a
  member with factory access takes it. Reading an issue again never makes a second task and
  never starts a finished one again; a webhook and the schedule seeing the same issue make one
  task.

- **The bot writes the task's progress back to the issue.** Once a member has taken a tracker
  task, the bot links the issue to the task in Celmis and comments when the plan is ready for
  review, when a pull request is opened (and links it), and when the task is merged, failed or
  cancelled, each once. It writes with the connection's token, which stays in Celmis. If the
  tracker refuses the token, the task's page says so, the workspace is notified once and the
  refusal is in the audit log; the work goes on, and nothing more is written to that task until
  the connection is saved with a new token.

- **A task follows its issue, or stops with it.** A task is tied to the issue's permanent id,
  so an issue moved to another Jira project or Linear team keeps its task, which shows the new
  key. An issue that is deleted, transferred or moved where the connection cannot read it, or
  closed before its pull request was opened, stops its task: work nobody had started is
  cancelled, an agent that is working hands back what it did first, and the task says what
  happened in the tracker. After the pull request is open, closing the issue changes nothing.
  Trackers that are read on a schedule are checked for this too.

- **Take a tracker task that waits for a member.** A task whose tracker did not say who handed
  it over, or whose description is by somebody who is not a linked member, shows on its page
  the text no agent has read yet, as plain text, with a "Take the task" button. A member with
  factory access and review rights on its repositories takes it: that text is approved exactly
  as shown, added to the task's brief, the member answers for the task, and the plan comes
  next. If the text changed in the tracker in the meantime, the page asks them to read it
  again. Taking a task is in the audit log.

- **Software Factory: the task list and the task and run pages (`/factory`, `/factory/[id]`,
  `/factory/runs/[runId]`).** Wherever the server has the factory, the new
  navigation's Factory gains a Tasks tab after Sessions (Factory still opens on Sessions), and the classic Agent section a
  "Software Factory" tab beside Sessions; the classic sidebar keeps its eleven sections. The
  navigation's Factory grant (`useFactoryAccess`, for the grant-only tabs still to come) is now
  the status document's `has_access`, asked only once such a tab exists, in the new navigation,
  on a server that reports the factory available. The list filters by
  status and repository; a task page has Plan (the newest plan and the brief, read-only), Evidence
  (the newest run's checks, with what the agent only claims kept apart and never shown as passed),
  and honest "arrives with the pipeline" states for Changes and Log, beside a panel with tracker,
  accountable person, repositories, runner, branch, pull request, budget and the run timeline. What
  is drawn follows `GET /api/factory/status` alone: no licence explains the factory and shows the
  installation id for a trial key, no access names who can grant it, a lapsed licence or a used-up
  trial keeps the history readable under a banner. "New task" (enterprise, `web/ee/factory/`) is
  offered only with a licence, access and tasks left. All strings are in the sixteen languages, and a message can carry ICU plural forms
  (`{n, plural, one {…} other {…}}`), chosen by each language's CLDR rules.
  While a trial is in force the list shows a strip with tasks used, repositories used and the end
  date, and the form counts tasks as well as repositories. The form picks repositories by the
  server's own rule (every repository the installation's tasks name plus the new ones, at most the
  limit), so while the installation is over the limit it offers none and says why. A new task reads
  "queued" until a runner holds its run. A missing task and a missing run share one page with a way
  back to the list. Below 768 px the list stacks repositories, accountable person and update time
  under the title. Closing "New task" returns focus to the button that opened it.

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

- **Software Factory: the gates are decided on the task page.** The Plan tab, while the plan waits
  for approval, shows the files the implementation may change (the plan's own list, editable) with
  Approve (offered while the list names at least one file) and Reject (with a reason; the agent
  writes another plan). The Changes tab shows the
  protected paths a series holds back (the paths, why, and where a symlink points) with their diff
  while nothing is pushed, and otherwise the newest diff in the diff viewer with its file list;
  each waiting one has Approve and Reject (with a reason; the task is cancelled). Files whose diff
  is not shown in full are ticked one by one before Approve is offered. Every decision names the
  sha256 of the artifact shown; when the server answers 409 or 422 the page says to read the task
  again and reads it. The buttons appear only with a licence in force and the review or admin
  permission on every repository of the task: `GET /api/factory/tasks/{id}` now says
  `can_review`.
- **Software Factory access is given from the members lists.** On /admin/workspaces each member
  of a workspace has a Software Factory switch, drawn for the workspace's owner and the
  superadmin (never an admin), and on Instance › Users each of a person's workspaces has one for
  the superadmin. Both ask first; giving and taking away are audited as before
  (`factory.access_granted`, `factory.access_revoked`). A person with access by role shows a
  switch that cannot be moved. Without a licence or with the factory off nothing is drawn.
- **After the trial, the Factory page offers to buy the module.** The status document says
  `trial_used` once the installation took its trial; with no factory key in force the page shows
  "Buy the module" (the Celmis pricing page, `#factory`) instead of a second trial offer, and the
  banner of a factory licence that ended carries the same link.
- **`runner login` registers a device through the browser.** The companion starts a device flow
  with no session (`POST /api/factory/runner/device/start`) and gets a device code, a user code
  and the path of the confirm page, `/factory/device?code=…` (16 languages). There a signed-in
  person with Software Factory access confirms the code in their active workspace, and the
  repositories are cut to those they may read. The companion's next poll
  (`POST /api/factory/runner/device/token`) registers the local runner and answers its token,
  once. Both codes are kept only as hashes and expire after ten minutes. The contract for the
  desktop repository is in `docs/factory-device-flow.md`; one new table, `factory_device_codes`.
- **My runners.** `/factory/runners` (linked from the Factory page) lists the person's own live
  runners in the workspace (`GET /api/factory/runner/runners`), each with Revoke.
- **The workspace's owner picks the engine of its server runs.** The Factory page shows the
  owner and the superadmin a choice (`GET`/`PUT /api/factory/engine`, audited as
  `factory.engine_set`): Claude Code or OpenCode on the workspace's API key, or OpenCode on a
  local model, with the quality note for local models beside that choice. The next run takes it.
- **A server run reaches any OpenAI-compatible server.** An agent profile with a base URL is the
  run's LiteLLM deployment `openai/<model>` at that address (a model name with a slash of its
  own included), on the workspace's stored key or none. A public https server is taken as it is;
  one on a private address or over plain http only when the operator lists its host in
  `CELMIS_FACTORY_MODEL_HOSTS` (new, compose passes it to the api), and never a link-local one.
  This is how OpenCode runs on a local model (Ollama, vLLM, LM Studio) on the server; such a run
  gets a per-run key like every server run.
- **DeepSeek and xAI keys** can be saved and checked on the LLM settings page and stand behind
  every surface, a factory run included (`deepseek/…`, `xai/…`).

- **A command palette on Cmd+K / Ctrl+K.** One field on every signed-in page that finds a page, a
  repository or a pull request and goes there. Pages come from the navigation's own lists
  (`SECTION_TABS`) with the same role and feature filtering as the sidebar and the tab rows, so it
  offers nobody a page they could not open; repositories and pull requests come from the existing
  `/api/repos` and `/api/pull-requests` reads, and nothing is fetched until it is first opened.
  Arrow keys move, Enter opens, Escape closes, focus returns to where it was. Other code opens it
  with `openCommandPalette()` from `@/components/command-palette`. On Apple systems Ctrl+K inside
  a text field is left alone (it deletes to the end of the line there); Cmd+K works everywhere.
  A repository or pull-request result opens its list page: neither has a page of its own yet.
- **`RunStatePill`, and two more run states.** `StatusPill` knows `waiting` (a person has to act,
  in the attention colour) and `stale` beside the states it had, and can lead with an icon per
  state instead of the dot (`icon`). `RunStatePill` (`components/ui/run-state.tsx`) is the pill
  with the icon and a fixed, translated word, so every page says "Waiting for you" the same way.
  No colour or token changed, and the existing pills look as they did.
- **Software Factory groundwork: its schema and contracts, nothing mounted yet.** Ten new tables
  (`factory_tasks`, `factory_artifacts`, `factory_approvals`, `factory_runners`, `factory_runs`,
  `factory_evidence`, `factory_policies`, `factory_measurements`, `factory_access`,
  `tracker_deliveries`; migration `7bc2258e35b5`) and the contracts the rest of the feature is
  built against: the task and run state machines (`src/factory/states.py`), the runner protocol
  with leases and bounded, strict messages (`src/factory/protocol.py`), the agent engines and
  where each may use which model source (`src/factory/engines.py`: a vendor subscription only on
  the developer's own machine and only where the vendor allows third-party use; never on the
  server), the tracker adapter with trust per fragment of issue text
  (`src/factory/trackers.py`), and who may use the factory (`src/factory/access.py`: a grant to a
  person, given and taken only by the workspace's owner or the superadmin, which here means the
  master account and not any global admin). A grant ends with the membership: removing the person,
  deleting their account or deleting the workspace revokes it and the person's runners and cancels
  their runs in the same transaction, so inviting them back restores nothing. The contracts refuse
  the wrong mix on their own: a server claim gets a bundle and never a git remote, loads no
  settings files and never runs on a subscription (the database refuses that row as well); a
  local remote carries no credentials; a local run pushes only the branch the API assigned; a
  lease is an unguessable token kept as a hash; events arrive without gaps; and an approved
  tracker comment is pinned by its content, so an edit after the approval is held back again. No
  route reads or writes any of it until the licence grants `factory`.
- `scripts/web_contrast.py` measures the WCAG contrast of the text, control-edge and focus-ring
  pairs of both themes from `web/app/globals.css` and fails under 4.5:1 for text and 3:1 for
  edges and rings, or when a hex in a comment is not what its OKLCH value converts to. It runs in
  CI through `tests/web/test_the_theme_keeps_its_contrast.py`, which also holds the fonts to
  local files and the PWA colours to the dark canvas.
- **An installation holds several licence keys at once.** Paid modules can be bought one by one
  and a trial can sit beside a paid licence. `PUT /api/license` now adds a key to the set (a key
  with the same id replaces itself), `DELETE /api/license/{id}` removes one, and
  `DELETE /api/license` still removes every key entered in the UI. `CELMIS_LICENSE_KEY` and
  `CELMIS_LICENSE_FILE` take several keys separated by commas or whitespace, and still outrank
  the UI. Each key is verified on its own: one that does not verify or has expired is listed with
  its id and reason and takes away only its own features. The features in force are the union of
  the valid keys; a key is named by its `jti` (the mint script now adds one), or by a hash of the
  token for an older key, never by the token. The licence card on `/admin/health` lists every key
  with its own state and a remove button.
- **Trial keys.** A key whose header `kid` starts with `trial-` and that claims `trial: true` is
  verified against a separate set of trial public keys (`TRIAL_PUBLIC_KEYS` in
  `src/ee/license.py`, empty in the repository, so every trial is refused until the owner adds
  one), never against the main licensing key, and a key with only one of the two marks is refused.
  What the trial signing key may sign is fixed in the verifier, so a leaked issuer key is worth
  little: `features` exactly `["factory"]`, at most 14 days from `iat` to `exp`, and `limits`
  naming `tasks` and `repos` with no more than 2 and 1. A trial is bound to this installation's
  id (claim `installation_id`), shown on `/admin/health`; an installation takes one trial,
  recorded in the new `license_trials` table (one row per installation, held by a unique index
  even when two API processes accept a trial at once), and removing the key does not reset that.
  The trial is recorded only once the key is saved, so a failed save does not use it up. A clock
  set back more than a day behind the latest time the trial check has seen turns trials off. A
  trial never grants seats, whatever it claims. Its `limits` are kept and shown; nothing enforces
  them yet (the Software Factory pipeline will).
  "One trial per installation" is as strong as the database it is recorded in: a copy of the
  database carries the same installation id and record, so the same trial key works on the copy.
  `scripts/ee_mint_license.py --trial` mints a trial key in exactly the accepted format.
- **`factory` and `factory_outcomes` are licence features this build knows.** They are granted
  and shown; nothing is mounted for them yet.
- **An installation id.** A new `installation` table (migration `b8e4f1a6c2d7`, after the
  factory tables' `7bc2258e35b5`, idempotent both ways) holds one UUID, created by the migration
  and read by `src/ee/installation.py`.
- **Software Factory: Jira Cloud and Jira Data Center tracker adapters, not mounted yet.**
  `src/factory/trackers_jira.py` implements the tracker contract twice: Jira Cloud (REST v3, the
  bot's classic API token over Basic auth against the pinned site host, ADF turned into text,
  search through `/rest/api/3/search/jql`) and Jira Data Center (REST v2, a personal access token
  as Bearer, wiki markup kept as text). A webhook is checked against the admin's shared secret
  (`X-Hub-Signature: sha256=…`, or a URL token for Data Center versions without one), reduced to
  a signal keyed by the immutable `issue.id` with `X-Atlassian-Webhook-Identifier` as the dedup
  key, and never calls Jira. Trust is per fragment and comes from the explicit link table only,
  never from an e-mail address: a description is a member's only if everybody who ever wrote it
  is a member, so a member's edit does not launder a customer's text. The bot's own comments are
  dropped, and a 401 or 403 while writing back is `WriteBackRejected`, which the pipeline will
  turn into a notice instead of stopping a run. Tested against recorded synthetic webhooks and a
  fake Jira v3 and v2 with 401, 404, 429 and hidden e-mail addresses.
- **Software Factory engines that speak the Agent Client Protocol: Codex, Gemini CLI,
  Antigravity, Grok Build and OpenCode, nothing mounted yet.** `src/factory/acp.py` is a JSON-RPC
  client over an agent's stdio (ACP v1, schema `schema-v1.39.0`): one line per message, a line
  that is too long or not JSON-RPC is dropped without ending the run, every request has a
  timeout, and stopping terminates the agent's whole process group and then kills it.
  `src/factory/acp_engine.py` runs one stage as one ACP session and turns what the agent streams
  into the factory's numbered events. The agent gets the run's environment and nothing of the
  runner's. It reads and writes files only inside the working tree: a path with `..`, a symlink
  out of the tree, a symlink swapped in after the check, anything under `.git`, and every write in
  a read-only stage are refused. A permission request goes to a policy or waits for a person, and
  an edit in a read-only stage or outside the tree is denied whatever the policy says. A command
  runs only if a policy allows that exact command; by default none does. `src/factory/
  engine_registry.py` refuses what the vendor terms table refuses before any engine starts, keeps
  Claude Code on its own path rather than ACP, and on the server points each engine at the LiteLLM
  proxy with the run's virtual key. Its docstring lists which of those settings each vendor's
  documentation confirms and which are still to be checked on a real install.
- **A new navigation, on by default, and the classic one a click away.** It replaces the eleven
  sidebar sections with seven places (Home, Code, Ask, Review, Factory, Operations, Settings);
  Settings opens its own sidebar in three groups (Personal, Workspace, Instance) with a way back.
  "Back to the classic navigation" is in the account menu, and "Try the new navigation" in the
  classic one's. The choice is remembered per browser in the `celmis-ui-v2` cookie. An operator who
  wants the classic navigation for everyone sets `CELMIS_UI_V2=0` in `.env` and restarts web, and a
  person's own choice still wins. No address changed: every page is where it was, bookmarks and
  links keep working, and each person sees exactly the pages they saw before
  (`web/lib/navigation.test.ts` compares the two navigations for every combination of roles and
  switched-off features). The new navigation uses the names Review, Findings, Ask, Operations,
  Editor access, Models and providers and Connections; the classic one keeps its labels, and so do
  the page headings for now. The workspace switcher is at the top of the new sidebar. The row under
  it opens the command palette (⌘K / Ctrl+K), which finds every page you can open. A tab added to
  Factory can be marked as needing the Software Factory grant (`factoryTab` in
  `web/lib/navigation.ts`); nothing reads a grant yet, so such a tab stays hidden, and the Sessions
  page is open to whoever could open it before.
- **Linear, GitHub issues and GitLab issues as factory trackers, not wired to any route yet.**
  `src/factory/linear.py` speaks to Linear as the customer's own OAuth app (`actor=app`,
  `app:assignable`, `app:mentionable`): it verifies `Linear-Signature`, refuses a delivery more
  than a minute old, deduplicates on `Linear-Delivery`, and turns agent sessions, delegation,
  assignment, the trigger label, mentions, updates and removals into signals.
  `src/factory/issues_github.py` and `src/factory/issues_gitlab.py` reuse review's signature
  checks and provider clients and key an issue by the numeric repository or project id plus
  its number, so a rename keeps the key. Each adapter reads the issue again before anything is
  decided, marks every fragment as member, external or unknown by an explicit account link
  (never an e-mail address), drops the bot's own comments, polls for instances with no public
  webhook address, and comments and links back as the bot. Linear trusts a description only
  when its creator and everybody who edited it are linked members. All five adapters, Jira's
  included, raise the same errors from `src/factory/trackers.py`: `WriteBackRejected` for a
  refused comment or link, `TrackerAuthError` for a refused token on a read, `TrackerIssueGone`,
  `TrackerRateLimited` with `retry_after`, and `TrackerAPIError` with no status when no answer
  came, none of them quoting the token or the tracker's answer.
- **Software Factory: a server runner's patch series becomes bot commits and a pushed ref, not
  mounted yet.** `src/factory/patches.py` reads the series with `git apply --numstat --summary`
  against the API's bare clone, and refuses one that touches a symlink, a submodule,
  `.gitmodules`, `.gitattributes`, `.lfsconfig`, anything under a `.git*` name or a path the
  policy protects, naming each file and why (with a symlink's target), unless a person approved
  that exact series by its hash. It then builds one commit per patch without a working tree (a
  temporary index, `apply --cached`, `write-tree`, `commit-tree`) and reads modes and symlink
  targets back from the objects it wrote. Author and committer are the agent bot, the subject is
  fixed, the agent's own words are quoted with `Fixes #N` and its relatives, `[skip ci]` and its
  relatives, `Signed-off-by`, `Co-authored-by` and Jira smart-commit commands taken out, and the
  last line is `Agent-Run: <id>`. `push_commits` pushes to `refs/celmis/<key>-a<N>` (a branch
  `celmis/<key>-a<N>` only when asked, and never forced), with the token in the environment for
  the existing credential helper and never in argv or the URL, and believes the push only once
  `ls-remote` shows the expected commit. Every factory git call goes through one interface,
  `src/factory/gitops.py`, which states the environment any implementation must apply (no
  system or user config, no hooks, no fsmonitor, no attributes file outside the repository, LFS
  smudge off, https and ssh only); this build ships no implementation, so a factory call to git
  refuses until one is injected, and a test fails the build on any factory module that imports
  `subprocess` or builds a git command line of its own.

### Changed

- **The personal Claude slot takes a subscription token only after a named warning.** Anthropic's
  terms do not allow a third-party product to store a Claude subscription token (`claude
  setup-token`, `sk-ant-oat…`) or to send requests on a subscription on its user's behalf, and
  Anthropic may block such use without notice. The workspace slot already refused one. Saving one
  in the personal slot now returns 422 (`detail.code` `subscription_terms_required`) unless the
  request carries `acknowledge_subscription_terms: true`; the page asks for it with a checkbox, and
  the audit log records who stored one after acknowledging, and when, never the token. While such
  a token is stored, the connection card keeps saying so (`GET /api/claude/connection` reports
  `personal_kind`). An Anthropic API key is unaffected.
- **Help, README and the in-app assistant lead with an Anthropic API key.** They described the
  subscription token as the way to connect, "the way Cursor does it". Celmis will stop using
  stored subscription tokens on the server; a subscription belongs in your own `claude` on your
  own computer.
- **The interface takes the colours and typefaces of the Celmis design system, the same as the
  site.** The action colour moves from teal to green (`#0e5537` in light, `#3dbe83` in dark), the
  greys take a green-grey undertone, and the status colours (info, success, warning, attention,
  danger) take the system's values (light `success` is a notch darker than the design value so
  that it stays at 4.5:1 on a selected row). Only the values in `web/app/globals.css` changed: every
  variable keeps its name, and the header of that file says which design token each one carries.
  `--color-muted-foreground` and `--color-subtle-foreground` are now the same colour (the system
  has three ranks of text, and both were its third); `--color-supporting-foreground` is new and
  carries the middle rank for call sites that want it.
- **`--color-muted` keeps its light value (a shade under the card) and, in dark, is a raised fill.**
  The design token is a "sunken" ground, but every `bg-muted` in the app is a fill that has to be
  seen on a card (a skeleton, a hover wash, an inline code chip, a progress track), and the token's
  dark value was 1.04:1 on the card, so they vanished. In dark it is now `#1e2623`, 1.2:1 on the
  card, with muted text still 5.3:1 on it. The skeleton is filled with `selected`, which shows on a
  card in both themes. A recessed well in dark should use `--color-background`.
- Buttons, inputs, selects and text areas have a 6px corner (was 8px) and cards and dialogs a
  10px one (was 12px). This is set once, in the Tailwind radius scale (`rounded-lg` is 6px and
  `rounded-xl` is 10px), so anything else that says `rounded-lg` is 6px too. Bare `rounded` (chips,
  code boxes) is 4px: Tailwind 4 reads it from `--radius`, which is now 4px and no longer the card
  radius; the tour popover and toasts read `--radius-xl`. Two bordered boxes in the review
  settings still read `--radius` and are 4px until they say `rounded-xl`.
- The typefaces are Archivo (text) and IBM Plex Mono (code and identifiers) in place of Geist and
  Geist Mono. Headings use Archivo's wider cut. **Archivo has no Cyrillic, Greek or CJK glyphs**:
  Ukrainian, Japanese, Korean and Chinese text is drawn in the system's interface font, as CJK
  already was. IBM Plex Mono covers Latin and Cyrillic.
- **Building the web image no longer downloads fonts from Google.** The fonts were loaded with
  `next/font/google`, which fetches them from `fonts.googleapis.com` during `next build`, so a
  build in a closed network had no way to get them. They are files in `web/app/fonts` now (SIL
  Open Font License 1.1, licence texts beside them, origin in `PROVENANCE.md`) and are served
  by the instance like any other asset.
- The brand mark is the soft accent tile with the mono "Cl" of the design system, not a solid
  accent square. The installed app (PWA) opens on the new dark canvas, `#080a09`.
- **The interface takes every colour and every type size from the tokens in
  `web/app/globals.css`.** Release 3.2.10 had 199 raw Tailwind palette classes (`text-red-600`,
  `bg-amber-500/10`) and 252 arbitrary font sizes in `web/app`, `web/components` and `web/ee`;
  21 are left, all in files other work has open (the Claude Code pages, the section tabs). A
  class is mapped by what it means, not by its hue. On the jobs page a running job is now the
  `status-running` blue and a pending one the queued grey (they were amber and blue), a failed
  and a dead job share the failed red, and a deferred one is the attention copper. Log levels
  use the severity scale, so ERROR is copper and CRITICAL red. Warnings, errors and confirmations
  that carried a light and a `dark:` palette class carry one token, which has both values.
- **Nothing is set smaller than 11px.** Two type sizes are added to the theme: `text-2xs` (11px
  on a 16px line) and `text-dense` (13px on a 20px line). Text that was 9px or 10px is 11px, so
  the small badges on the dependency, usage and jobs pages are wider and as tall as an ordinary
  badge. `text-[12px]` is `text-xs`.
- `--color-brand`, `--color-brand-foreground` and `--color-brand-muted` are no longer used in
  `web/`; call sites say `--color-primary`, `--color-primary-foreground` and
  `--color-primary-soft`. The three old names stay defined in `globals.css` for one release.
  The indigo fallback `var(--color-brand,#4f46e5)` is gone.
- The provider tiles (GH, GL, BB, Jira) take their colour from new `--color-provider-*` tokens
  with the values they had. Menus and cards that used Tailwind's `shadow-md` / `shadow-lg` use
  the theme's shadow token, which has a value for each theme. White text on the primary and on the
  danger button is the matching `-foreground` token; on the dashboard's step counter that is
  dark text on the light teal of the dark theme, where it was white.
- **Seats come from the paid keys only, the most generous of them.** An unlimited key wins, and
  with no paid key the community limits apply. Each key's seats and features lapse with that key,
  so a key that runs out while the process runs takes only what it gave (`set_licence_grants` in
  `src/users/seats.py`, `publish_grants` in `src/ee/sso/allowance.py`).
- **A paid key without a `seats` claim is unlimited only if it was minted before this release.**
  Such a key has no `kid` in its header and was issued before 2026-12-22
  (`LEGACY_UNLIMITED_SEATS_BEFORE` in `src/ee/license.py`); every licence you hold today keeps
  working unchanged. `scripts/ee_mint_license.py` now writes `kid: celmis-main-1` on every key,
  and a key minted since that has no `seats` adds no seats, so buying one module (say `factory`)
  does not lift the installation's limit of five people. Mint `--seats 1000000` for no practical
  limit.
- **A key taken out of `CELMIS_LICENSE_KEY` / `CELMIS_LICENSE_FILE` stays in force until the API
  restarts**, as a single key always did; a key removed on `/admin/health` goes at once.

- **Pull requests add changelog fragments instead of editing CHANGELOG.md.** Every pull request used to add its entry at the top of `[Unreleased]`, so each merge made every other open pull request conflict there. Each conflict forced a new push and a full re-run of the suite. Fragments live in `changelog.d/` (see its README). `scripts/changelog_collect.py` moves them into the changelog at release.

- **The Software Factory runbook describes this release as it ships.**
  docs/FACTORY.md no longer marks parts as waiting for a merge. It covers
  local mode, run through the separate desktop companion (`celmis runner
  login`). It says LiteLLM's own Postgres role needs only its password
  (`./scripts/init-env.sh`), since `litellm-init` makes the role itself;
  without it every server run is refused. It also covers
  the egress proxy and its image, the Docker socket's group, the access
  column on the Members page, and the workspace's kill switch. It gives the
  full list of reasons a run is cancelled or a task fails. A server run
  waiting while no server runner is up is shown as blocked.

- **Trying a stopped step again posts once, where the server says it can
  start.** The overview's and the stopped banner's "Try again" reads the
  step's `retry_from` first. It no longer falls back to a fresh start
  (which plans and pays again) when the server refuses. A refused retry
  says so under the button, with the server's words, as well as in a toast.
  While the task's money limit stops it, the banner asks to raise the limit
  first instead of offering "Try again".
- **A retry the money limit refuses says how to lift it.** When the server
  answers that the complex task's limit stops the run, the words appear
  under the button with a link to Factory settings, not as an error.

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

- **One person holds at most one run on their own subscription at a time.** Choosing a second task for your machine is refused while a run of another task of yours is live. The database also allows only one such active run per person. A local runner now takes only the runs its owner started (`factory_runs.started_by_user_id`, migration `e2b7c4d9a153`), and no longer takes every run of a task its owner is accountable for.

- **Stopped work is kept, not thrown away.** When a person's factory access is taken away, when
  the workspace's factory is switched off, or when the licence that grants the factory ends (a
  trial after its 14 days), a run in the server sandbox is asked to stop and hand back its work.
  What the agent wrote so far is pushed to the task's `refs/celmis/…` ref, where no CI runs, and
  the task ends cancelled with a reason that names the ref. No branch or pull request is made
  from it, and changes to protected paths are kept on the task instead of being pushed. Runs
  nobody had started are cancelled with the reason. History stays readable.
- **The end of a factory licence is handled before it comes.** In the last fifteen minutes no new
  task or run starts and running work is stopped with its work pushed; once the licence has
  ended, the tasks an agent was still working on end cancelled with the reason.
- **A Software Factory trial pauses while the server's clock is set back.** When the clock is
  more than a day behind a time the installation has already seen, every factory action and the
  factory's own background work stop, and the Factory page says the trial is paused and why.
  History stays readable, nothing of the trial is used up, and the factory comes back on its own
  once the clock is right again. A paid factory licence is not affected.

- **A model provider that refuses the run's key says so.** When the engine reports an
  authentication failure ("Authentication required", "Invalid API key · Please run /login", a 401),
  the run ends with "the model provider refused the key behind this run …; a workspace admin checks
  the agent model's key on the LLM settings page" instead of only the engine's own words, which
  ask for a sign-in the server has none of.
- **A local-model run on a provider's key is refused with what to change**: the agent profile is
  not an OpenAI-compatible server. An OpenAI-compatible profile without its base URL is refused
  with that reason rather than as "a self-hosted server".
- **A trial key is a closed format.** A claim outside those a trial carries (`seats`, say) refuses
  the key with the claim's name, and each trial issuer key id signs trials only up to its built-in
  last day, that whole day included (`trial-2027-1`: 22 December 2027).

- **The sign-in form no longer says "invalid email or password" when sign-in is paused.** After
  too many failed attempts the API refuses even the right password for a while (429: an hour by
  default, longer if the operator set it, and less for the per-address rate limit); the form now
  says so under the password field, without promising a time, and tells the person to tell their
  administrator if the attempts were not theirs. A deactivated account is still answered like a wrong password, on
  purpose, so that the form does not reveal which addresses have an account.

- **Sessions is a table with filters in the URL, and a session page shows a calm, readable activity
  log.** Starting a session is a dialog, the session's facts sit in a side rail, and a dropped
  background refresh no longer replaces a running session with an error screen. Activity times are
  shown only for events seen live, and "Check a 1C file" is reachable from the Sessions menu.

- **The assistant's full view is a chat with a plan you run yourself.** It has an Assistant header,
  a history menu and a plan card with one Run this plan button; nothing runs until you press it.
  While a plan runs each step stays on screen with its state, the composer keeps focus while a
  request is sent, and history dates follow the interface language.

- **Repositories are one table with a row menu, and each repository has its own page.** The list
  shows name, branch, index status, auto-review switch and last check in one searchable, filterable
  table; indexing, documentation, access, webhook and removal are in the row menu, and bulk actions
  appear when you select rows. Each repository page has a side rail with its facts, and the
  auto-review switch moved here from Review runs. Repositories shared with the workspace stay
  reachable through the Owned/Shared switch even when the workspace has none of its own.

- **Search covers code, documentation and packs in one place.** A scope switch, a preview and
  recent searches sit on one page, and a note keeps its source link and workspace badge.
  Documentation, Architecture, the pack list, the pack page and the join page are redrawn on the
  shared frame, table, rail and states. Documentation stops polling once a run is over, and the
  code viewer can wrap long lines.

- **Ask now has a redesigned chat, and a long answer no longer pulls you to the end while you
  read.** Projects is one table with a composer on top, and each project page has a rail. The chat
  has its own thread, composer and source list, with a Jump to latest button. The status line stays
  visible while a second question streams. Files named in an answer (Makefile, Dockerfile, .toml,
  .proto, .tf and more) now appear in the sources rail.

- **Review runs are a filterable table, and each run opens on its own page.** The list at /reviews
  filters by repository, state and verdict, and keeps the filters in the URL. A run opens to
  Summary, Findings and Changes tabs, with a side rail of details. The new diff viewer replaces the
  hand-drawn panel: it has a file list, line numbers, marks coloured by severity on the lines with
  findings, and loading, error and empty states. A finding's card shows only its own file's lines,
  and a failed background refresh no longer replaces a loaded run with an error. Old
  /reviews?run=<id> links still open the run. The webhook setup and the auto-review switch stay
  where they are for now.

- **Connections and Notification channels are now lists of rows with dialogs and side panels, not
  permanent forms.** Each code host (GitHub, GitLab, Bitbucket) is a row that shows its status, with
  a Connect or Replace token dialog, a Verify action and a collapsed list of the permissions the
  token needs. The webhook setup for the code hosts has moved here from Review runs. Notification
  channels is a table with a menu on each row, a dialog to add a channel and its routes, and the
  Slack, Discord and Google Chat instructions moved here from Alerts. The empty state has one New
  channel button. A host's 403 reply no longer shows as an expired token. If routes or webhook
  status fail to load, the page says so and offers Retry.

- **Review settings is one page with one Save, and it says what you changed from the default.** Pick
  the workspace or a repository in the header, move between sections in the list beside the form,
  and save everything from the bar that appears when something changes. Under a field you changed
  you see the note "Changed from the built-in default: Off" with a Reset link; fields still at their
  default show nothing. A save that is blocked by an invalid value tells you why. The Delivery data
  sources are now a section here, and the hydration warning on this page is fixed.

- **Models and providers is now one page with four tabs.** Providers are rows with a key dialog, and
  saved keys show only 'Saved · ends in xxxx' with Replace and Remove. Prices are edited inline with
  a single Save bar. The model Catalogue is a searchable table. Links from review runs to the review
  agents and fallback settings still open Model choices. Every API call and every per-workspace key
  rule is unchanged.

- **The review models are set in Review settings, under Models.** The review engine, model,
  fallback, base reasoning with Apply to all agents and the per-agent overrides moved there from
  Models and providers and are saved with the page's one Save. Links from Models and providers and
  the old anchors forward to the new place.

- **Members and teams is one page with Members, Teams and Invitations tabs.** People are in a
  table on arrival, and inviting, changing a role, removing someone and deleting the workspace
  each have their own dialog or menu. Code access lists its rules as a table edited in one dialog
  and says what a repository with no rule defaults to. Sharing dims an expired share and opens a
  share's details in a side panel.

- **Appearance and language and Notifications to me are in the Settings navigation.** Both
  navigations list them under the personal pages, between Account and Editor access in the new
  one and after Account in the classic tab row, and the breadcrumb and the command palette name
  them. The two pages no longer carry their own back link to Account.
- **The Celmis agent knows the two new personal pages.** Asked where to change the theme or the
  language, or where to turn on browser notifications for your own work, it now links to
  Appearance and language and to Notifications to me, instead of sending you to Account.

- **The instance pages are redrawn on the new page frame.** Users, access requests and editor
  tokens are lists; System status, server logs, data requests and OAuth clients share one look.
  Server logs share a log viewer and a search box that keeps every letter you type, and the lists
  no longer flash an empty state while the session loads.

### Fixed

- **A section opens with its own tab in view.** On a phone the section tab strip is wider than the
  screen, and a page past the first few tabs (Dependencies, for one) opened with its tab hidden off
  to the right. The strip now scrolls itself so the current tab shows; the page does not move.
- **The new sidebar keeps its parts inside it.** On the collapsed rail each link is the rail's width
  and its tooltip sits next to the icon, instead of an invisible link reaching over the page and a
  tooltip far to the right. The account menu is as wide as the account row and no longer sticks out
  past the sidebar. On a phone, Search in the drawer closes the drawer and opens the command palette
  in its place, and the button that opens the drawer is called Main navigation rather than Expand
  sidebar.
- **The sidebar drawer on a phone behaves like a modal panel.** Opening it moves focus into it, Tab
  and Shift+Tab stay inside it, Escape closes it, and focus goes back to the menu button instead
  of falling to the page. Screen readers hear it as a dialog while it is open. This holds for the
  new and the classic navigation alike.
- **Tabs can be used from the keyboard.** The shared `Tabs` had the roles and nothing else. Left
  and Right now move between tabs and wrap, Home and End jump to the ends, the list is one stop in
  the Tab order (the selected tab, or the first when none is), and a tab and its panel name each
  other where the page renders panels; a tab row used as a plain switch points at nothing. A
  panel with nothing focusable in it is itself the next stop.
- **The language menu is a menu.** It was a hand-made list over a full-screen click-away layer,
  with no menu role and no Escape. It is now the same Radix menu as every other one: arrow keys,
  type-ahead, Escape, focus back on the button, the current language announced as checked.

- **On a phone, Tab stays inside the side panel.** Below 768px the panel covers the whole screen,
  so it is now a modal dialog there: the page under it is inert and Tab and Shift+Tab cycle
  through the panel's own controls instead of reaching footer links and the agent button that
  cannot be seen. The cycle takes every stop the browser does, a scrolling body with only text in
  it included, and skips the tabs of a tab row that Tab passes over, so the footer actions stay
  reachable with Tab. Toasts stay readable and dismissable. From 768px the panel is non-modal as
  before, and the list beside it keeps working. Turning an iPad or zooming across 768px while the
  panel is open keeps focus where it was, in a half-typed field too.
- **Toasts no longer cover a side panel's header.** While a side panel is open they open at the
  bottom-left, just above the panel's footer as it is measured, so footer buttons that wrap to a
  second row stay clear too. At the top-right a "Rule saved" sat on the panel's title,
  previous / next and Close buttons until it timed out. With no side panel open they stay at the
  top-right, clear of the agent chat panel and its composer at the bottom.
- **A key/value list keeps its gap to the next heading.** In a side panel the last row ("Added by")
  touched the heading after it ("Instructions") and read like another key; the list's own `m-0`
  overrode the spacing of the panel around it.
- **A filter is read by its name and its value.** A screen reader heard a FilterBar filter as its
  current value only ("auth.login, button"); every filter, folded or not, the sort and each row of
  the phone sheet are now read as "Event auth.login". Select takes an `aria-label` or an
  `aria-labelledby` and reads it before the value.
- **A meter over its limit says so.** A screen reader heard a budget of 61.2 USD against 50 USD as
  "61.2 of 50 USD"; it now hears "61.2 USD, over the 50 USD limit", in every language, and a page
  can give Meter its own words with `format`. Under the limit it reads as before.
- **A side panel's long title can be read.** The title took one line and was cut with no way to see
  the rest; it now wraps to two lines, breaks a long name with no spaces, and shows the whole text
  on hover. A title a page passes as an element (a mono row name, a file path) is held to the same
  two lines and its text is shown on hover; only an element marked `data-panel-title`, which wraps
  and carries its own hover text, is left unclamped.

- **A page header with many actions keeps its title readable.** The actions
  take at most 60% of the row and wrap, right-aligned, instead of squeezing
  the title to a syllable a line.

- **`analyzer factory add-server-runner` no longer fails after making the runner**: it read the
  workspace's id from a row the commit had expired. With `--token-file` the token is written
  (and synced) into the new file before the runner is committed, so a failed write leaves no
  runner whose token nobody holds.

- No checks run starts in a workspace whose factory is switched off, or while the licence
  ends. The task ends cancelled with the reason, and its applied commits stay on
  `refs/celmis/`.
- A check whose output holds a NUL byte no longer stops its run's report from being stored:
  NUL bytes are left out of the output.

- **The navigation's note on the Factory grant says where it comes from** (the status document's
  `has_access`), no longer that the shell always passes false.

- `runner login` hands no token to a person disabled between confirming and the poll, and its
  start and confirm draw from the strict sign-in rate limit (`CELMIS_RL_AUTH`), so the short
  user code cannot be guessed at the runner protocol's rate and one address cannot fill the
  instance's live codes.

- **On a phone a section opens with its own tab in view.** The tab row
  scrolled to the current tab only once, before the tabs that depend on your
  role (Memories, Usage & cost) had arrived, so /memories and /admin/usage
  opened with their tab cut off at the right edge. The row now scrolls again
  when those tabs appear and once more when the fonts finish loading.
- **An address that does not exist keeps the app around it.** /nope or a
  mistyped repository link showed the bare "404 | This page could not be
  found" with no sidebar and no way back. Signed in, you now see the "Not
  found" state inside the app with a link to the Overview; signed out, a plain
  card with a link to sign in. It fades in like any other page.
- **A closed tooltip no longer widens the page.** An invisible tooltip near
  the right edge still took up room, so /projects scrolled sideways by 78px at
  768px. A tooltip now takes no space until you hover or focus what it
  belongs to, and it still fades in and fades out.
- **Operations offers Audit log only to the people it opens for.** A member or
  an editor saw an Audit log tab that led to a locked page, while Usage and
  cost, locked for them in the same way, was hidden. Both tabs now show only to
  someone who can manage the workspace.

- **A pull request found in the command palette opens that pull request.** The row used to open the whole list;
  it now opens Pull requests showing only that pull request, its repository and its exact number, with the
  other filters cleared and its side panel open. Other pull requests with the same digits in their title or
  author no longer come with it. A "Pull request: #42" filter chip says what narrows the list, and removing
  it lists the repository's other pull requests again. Picking it again after changing a filter or closing
  the panel shows it again. Repository rows open the repository's own page.
- **Enter in the command palette opens the row you highlighted.** The highlight stays on the same row when the
  pull-request results arrive and the rows move. Enter pressed on results from the previous search, or before
  any row is shown, waits for the answer and then opens that row, or the first row if you had not picked
  one. If the answer no longer has the row you picked, Enter does nothing instead of opening another row.
- **Every tab names its panel.** Each tab of a tab row points at its own panel, and each panel is labelled by
  its tab; the tabs of Add repository now have panels at all.
- **The list of repositories in the "visible to admins only" banner is readable in the light theme.** It is
  drawn in the muted text colour (5.4:1) instead of a faded warning colour (3.7:1).

- **Delivery's Data sources fit a phone.** The Sync now and Re-read history buttons of a
  repository wrap onto a second line instead of running past a 375-390px screen and scrolling
  the whole page sideways.
- **Every Insights chart has a table view, and its toggle says Hide table while open.** Outcomes,
  findings by severity, issues by category and size and cycle time gained the "Show as table" the
  other charts had. Every such table has a header row of real column headings, so a screen reader
  names the column of each figure.
- **A chart's description on Insights is shown in full.** It was cut to one line with the rest in
  a tooltip, which a touch screen never shows; it now wraps.
- **On the new navigation, Delivery is part of Insights.** /productivity lights the Insights tab
  and the breadcrumb reads Review › Insights; the More menu no longer lists it or takes its name.
  Someone who cannot see the Insights tab still finds Productivity under More.
- **With no repository switched on, Delivery does not also report an empty period.** The line
  "No pull requests were opened or merged and nothing was deployed in the last 30 days" is gone
  there, and each chart says it appears once a repository is switched on.
- **The phone cards of Delivery's tables name every figure.** A developer card reads "Merged 12"
  instead of a bare 12, and a pull request card says its repository and number once.
- **The Reviews subtitle names the cost only to whoever is shown it.** An editor, for whom the
  cost tile is hidden, reads "What your reviews found".
- **The Reviews subtitle no longer changes its wording as the page loads.** It names the cost
  once the figures arrive with one, at the same moment as the cost tile, instead of first reading
  "What your reviews found" to an owner or admin and then gaining "and cost".
- **Delivery's Data sources note no longer links to a page without them.** The "Review settings"
  link opened that page on General, where there is no Data sources section yet. The note now says
  the sources will move there later and are managed here until then.

- **The Claude connect dialog opens on Personal again.** Closing it with Escape and opening it a second
  time kept the Workspace scope picked last time; now the scope goes back to Personal with the token
  and the checkbox.
- **A subscription token pasted for the Workspace scope turns Save off and says why under the field.**
  The shared slot takes an Anthropic API key only; before, Save stayed on and the refusal came back as
  an error toast.

- **Blocking checks and Deprecations show no button that would be refused.** Adding, editing,
  switching off, deleting and scanning need a global administrator; anybody else now sees the
  lists, a line saying who can change them, and no write control. A refusal that still happens is
  said in that sentence instead of "Admin scope required".
- **Approving or rejecting the open rule or memory in the Pending list opens the next one.** The
  panel used to stay on the item that had just left the list and said it no longer existed.
- **The Rules pages are titled by what is open.** The heading reads Rules, Memories, Blocking
  checks or Deprecations, the same word as the current entry of the strip below it.
- **The Scope picker of Rules and Memories sits on the row of the kind strip.** Beside the title it
  left the title three letters wide at 768px.
- **The Rules, Memories, Blocking checks and Deprecations strip moves with the arrow keys,** and on
  a phone it, and the section tabs above it, scroll the current entry into view instead of
  cutting it to "Mem".
- **A long rule, check or symbol name wraps in the side panel's title** instead of being cut, so it
  can be read in full on a phone.
- **The room in the review prompt says what it counts.** On a repository's memories it notes that
  the workspace memories are included, which is why it is not empty when the list is.
- **The first-use text of Memories no longer points at a button above it**, and the locked page
  says what Memories are instead of saying twice who may open them.
- **An optional field says "Optional" once.** The labels of rule files and examples, a check's
  description, a deprecation's replacement and a memory's directory no longer add "(optional)",
  the replacement field gains the tag, and a check's severity reads Error or Warning, not "error"
  or "warn".
- **The ways to add a rule that need a repository can be reached from the keyboard.** They were
  skipped by the arrow keys, so their note "Choose a repository in Scope first" was never heard.
- **The rule library keeps "Add selected" on screen.** On a phone the dialog fills the screen and
  only the list scrolls, instead of a shorter dialog whose buttons came after every rule.
- **Tables of rules, memories, checks and deprecations fit between 768 and 1279px.** The secondary
  columns (severity, source, effect, replacement, removal date) wait for a wider screen, so the
  name and the state are visible without scrolling sideways.
- **Ukrainian Memories say "робочий простір" like the rest of the page**, and the "Deprecate a
  symbol" dialog has a description of its own instead of its title read twice.
- **At 768px the tables of rules, memories, checks and deprecations show their state column.** The
  name column was as wide as the name, up to 40rem; below 1280px it now takes the room the other
  columns leave and cuts the name there.
- **Closing the panel or searching while an approval is being saved is kept.** When the answer came
  back, the panel reopened on the next rule or memory and the search was undone.
- **An empty Blocking checks or Deprecations list no longer tells a non-administrator to add one.**
  It says what the list is for; the line above it says who can change it.

- **Inviting from your own personal workspace no longer logs a refused
  request.** Opening Invite people there asked the server whether a seat was
  free, which it answers only in a team workspace, and the browser console
  showed a 403. The page no longer asks there.

- **Settings › Editor access lists only editors and apps, not browser sign-ins.** Every sign-in to the web app was listed under "Connected editors" as an editor called "celmis-web" (one member had 123 rows), and a platform administrator saw everybody's browser sessions there. They are no longer listed, and "Revoke" on that page can no longer end a browser session: the connections route answers 404 for one. A platform administrator still sees every editor connection, so one can be cut off from that page.
- **The assistant says in your language that the model has no API key, and links to Models and providers.** With no key for the workspace's model it showed the server's English sentence with the workspace's UUID and sent people to the Connections page, which holds no model keys. The failed reading now carries the `no_api_key` code, the reply shows a translated sentence with a link to Settings › Models and providers, and the server's own message (in the API and in logs) names Models and providers and no workspace id.
- **Only people who can save a model key are told to add one.** The assistant's "no API key" note told everybody to add the key in Models and providers and linked there, but only a workspace owner or admin (or a platform administrator) can save keys on that page. Members, viewers and editors are now told to ask a workspace administrator and get no link to a page where every key control is disabled; the same goes for the "no model provider" note.
- **A saved key that cannot be read is no longer reported as a missing key.** When the key stored for the workspace's model cannot be decrypted, the assistant now says the saved key cannot be read and has to be saved again, instead of "the model has no API key yet". This holds both when reading the request and when answering a question.

- **Notification channels are read-only for anyone who may not change them.**
  A member or an editor was offered New channel and the whole dialog, and
  Save channel answered with the server's English "Requires owner/admin on
  this workspace" under Webhook URL, which turned red as if the URL were
  wrong. They now see the channels and their routes, a line saying that
  adding, testing and changing them is for an owner or admin, and no New
  channel, route, test or delete controls. With no channels yet, they are told
  what channels do instead of being asked to add one. If a save is refused for
  the role anyway, that is said above the buttons in your language and no
  field is marked.
- **A reset link with a short token says the link no longer works.** A token
  shorter than 16 characters showed "Could not load. Try again"; it now shows
  the same "This link no longer works" and Request a new link as any other
  dead link.
- **Forgot password names an address the server does not accept.** An address
  the browser lets through but the server refuses (someone@company,
  x@example.invalid) showed a generic "try again". It is now said under the
  email field: "Enter a full email address, such as name@company.com".
- **Blocking checks is called Blocking checks everywhere.** The breadcrumb and
  the Review tab for /admin/compliance said "Compliance" while the page
  and its own tab said "Blocking checks". They now use the page's name, in
  every language.

- **"Show me" and the guided tour find the review model controls in their new place.** Asking the
  agent where the base reasoning level, its Test button, Apply to all agents, the review model or
  the per-agent list are now opens Review settings › Models and highlights them there, instead of
  opening Models and providers, where they no longer are. The Chat, Agent and embeddings cards open
  on the Model choices tab, and the agent can also open the Models and Delivery sections of Review
  settings.
- **The agent's answers say where the review models are now.** Asked about the review model, its
  fallback, the base reasoning or one agent's model, the agent answers Review settings › Models,
  not Models and providers, and it knows the Models and Delivery sections of Review settings. A
  repository setting that tries to give the compliance agent a model of its own is refused with a
  link to Review settings › Models instead of to Models and providers.

- **Code access tells a member or editor whom to ask.** The page was the administrator's page
  with an empty list and a New rule button that could only fail, and it asked the server for the
  repositories without a rule, which it refuses them. It now says that code access is for owners
  and admins of the workspace and asks an owner or admin for the change, and it asks the server
  nothing until it knows the role.
- **Code access names a repository the same way in its table and in the rule dialog**, by its full
  name (`upload/demo-shop`), not by its slug in one and its full name in the other.
- **Deleting a team no longer asks the server for that team again.** The team leaves the list at
  once and its own requests are dropped, so there is no 404 and no console error per deleted team.
- **The installation administrator is told where to add the sharing licence.** In a build without
  it, a global administrator was told to ask an administrator; Sharing now says to add a licence
  key that grants sharing on System status, with a button that goes there.
- **Closing the invitation link puts focus back on Invite people.** The link replaced the form in
  a second dialog, so focus fell to the page when it closed. It now shows in the same dialog.
- **An email address the server refuses is said under the field.** A test or reserved domain
  (such as `example.test`) used to give a toast with the server's validation text; the dialog now
  says the address cannot receive an invitation and suggests creating a link instead.
- **The Invitations tab counts the invitations still waiting.** Accepted and expired ones stay in
  the list but no longer make the count, so two accepted invitations no longer read as two open.
- **Revoking an invitation says Revoke.** The confirmation is titled "Revoke this invitation?" and
  its button says "Revoke invitation", as the menu does, instead of "Remove".
- **On a phone an invitation card shows its state, its uses and when it ends**, so an expired
  invitation no longer looks like a pending one.
- **"Joined … as …" is shown after accepting an invitation.** The toast fired just before the full
  page load that opens the dashboard and was thrown away with it. It is now kept for the tab and
  shown once by the dashboard, with the workspace's name rather than its slug.
- **Code access and Sharing say so when your role cannot be read.** If the request for your
  workspace membership failed, an owner or admin who is not a global administrator saw a loading
  block that never ended. The pages now show the error with a Retry button.
- **A member or editor is told whom to ask once.** Under "Ask an owner or admin of this workspace"
  Code access and Sharing also printed "Ask a workspace administrator for access."; the second
  line is gone.
- **Sharing sends the installation administrator to System status only where a key can be added
  there.** In a build without the licence module the generic line stays, and when the licence is
  set by `CELMIS_LICENSE_KEY` or `CELMIS_LICENSE_FILE` the page says to put the key there and
  restart the API, with no button to a page that has no form.
- **The Teams tab asks the server nothing it refuses a member or editor.** It asked every visitor
  for the repositories without a code access rule, which only owners and admins are answered, so a
  member or editor got a 403 in the console on each visit. The request is now sent only once the
  role is known to be owner or admin, wherever the notice is used.

- **Ctrl+K and Teams stop knocking on doors that are locked for you.** The
  command palette no longer offers a member or an editor the Audit log, now
  that the tab row does not either, and Teams and Code access no longer ask a
  member or an editor for the count of repositories without a rule, which
  only workspace administrators may read and which answered them with a 403.
- **The workspace switcher works from the keyboard.** Opening it puts focus on
  the active workspace; the arrow keys, Home and End move between workspaces,
  and Escape or Tab closes it and puts focus back on the button. Screen
  readers hear a menu with the current workspace checked. Before, its first
  workspace was some thirty Tab presses away and Escape did nothing.
- **So does the account menu.** Focus moves into it when it opens, the arrow
  keys, Home and End move between language, theme, the navigation switch and
  Sign out, and Escape or Tab returns to the account button. Its first row
  was some twenty Tab presses away.
- **Search on a phone in the classic navigation.** The drawer now starts with
  a Search row that opens the command palette, as the new navigation's
  sidebar does. Before, a phone had no way into search at all.
- **Controls are named by what they show.** The logo link is "Celmis" without
  a label over the "Cl" mark and the account row is named by the name and
  email written on it, so voice control and screen readers hear the words on
  screen.
- **Escape in a menu on a phone closes the menu, not the drawer under it.**
  With the drawer open, Escape in the workspace switcher or the account menu
  closed the drawer and left the menu on the page with focus nowhere. It now
  closes the menu and puts focus back on its button; the next Escape closes
  the drawer.
- **The workspace switcher is a menu even before its list arrives.** Opened
  before the workspaces loaded, it held only the "no workspaces" text, which a
  screen reader hears as a broken menu, and focus stayed on the button. That
  text is now a row that cannot be chosen, the menu takes focus meanwhile, and
  focus moves to the active workspace when the list comes in.

- **A field you tab to is no longer hidden under the Save bar.** While the bar is shown, the page reserves its
  height at the bottom and scrolls a covered field into view; Models and providers does the same for its own bar.
- **Screen readers hear what changed, once.** Answers in Ask announce "Answering" and "Answer ready" instead of
  nothing or every token; the first unsaved change, copy results, test and verify results, a review's running
  stage and run state, filtered counts and loading states are spoken; error details can be reached and read.
- **The diff viewer works from the keyboard and without colour.** Arrow keys move between files, `n` and `p`
  between changes, and added and removed lines are named in words; line numbers are no longer read as content.
- **Buttons and fields say what they are for.** Icon buttons, Connect and Replace token per host, provider
  buttons, Remove route, selects on Repositories and Pull requests, and the fields of Models and providers have
  names that match their labels; errors are tied to their fields.
- **Focus stays where you were after an action.** Closing a finding, cancelling a price edit, deleting a route
  or channel, clearing a selection, saving or discarding settings, and the Send/Stop button in Ask no longer drop
  focus to the page.
- **Small targets are at least 24px.** Checkboxes in the repository table, finding marks in the diff, tag remove
  buttons, the header's back link and small link buttons.
- **The GitLab mark is readable.** Its letters are dark on orange (4.9:1) instead of white (3.6:1).

- **The knowledge graph works from the keyboard and without colour.** Each note in the Links view is a link
  you can tab to and open with Enter; statuses have a shape as well as a colour; a list beside the graph names
  every note, its status and its links.
- **Focus stays where you were after an action.** Sending a reset link or an access request, signing in inside
  an invitation, opening a note in Docs, running or cancelling an assistant plan, opening a version comparison
  and a pending button (it no longer turns natively disabled) no longer drop focus to the page. A chat answer
  that finishes streaming keeps focus inside it.
- **Screen readers hear what changed, once.** The assistant says when an answer is ready, failed, stopped or
  started; background jobs in Review rules, process runs, upload phases, chart and page loading are announced;
  a chat error and a refused sign-in are announced once instead of twice.
- **Fields and buttons say what they are for.** Selects on Docs, Architecture, packs, sharing, versions, Review
  rules and MCP tokens have labels; copy, revoke, sync and remove buttons name their target; the theme toggle
  keeps its visible word in its name.
- **Nothing hides under the top bar.** A focused control or a jump to an anchor stops below the sticky top bar.
- **Insights views are links.** Reviews and Delivery are two links, so an arrow key no longer leaves the page.
- **The assistant button stays off chat pages**, where it covered the send button.
- **Review settings keep focus and name their fields.** Removing a keyword or label chip moves focus to the next
  one; Pick in Jira fields focuses the field list it opens; errors are tied to their fields; the fallback model
  says when it equals the primary; remove buttons and placeholder chips are at least 24px.

### Removed

- `tailwindcss-animate`, `@radix-ui/react-avatar` and `@radix-ui/react-slot` from
  `web/package.json`: nothing imported them.

### Tests

- `tests/web/test_the_interface_paints_with_its_own_tokens.py` fails on a raw palette class, an
  arbitrary font size, a raw shadow, `--color-brand` or a colour token with a literal fallback
  in `web/app`, `web/components` and `web/ee`. It strips comments with a scanner that tracks
  strings, needs no Node, and reports 574 places on the tree of 3.2.10.

- **The Software Factory end to end, against a fake engine and a fake git host.** A harness
  (`tests/ee/factory_e2e_support.py`) drives the real runner API over ASGI: the real ACP engine
  runs a stdlib fake agent (`tests/fixtures/acp/fake_e2e_agent.py`), bare repositories play the
  git host, and a fake runner claims, streams events, heartbeats and reports. The scenarios are
  section 4 of the release test plan: licence and trial, access, server mode (plan, implement,
  bot commits on `refs/celmis`, protected paths held until approved), local runners and the
  engine matrix. The same harness runs on the factory's integration branch, detecting what it
  has: there the pipeline moves the tasks, the runner fetches its bundle and uploads its series
  through the runner API, engines are set up from the run's own model key, and stopped work is
  pushed. Items one branch lacks are strict xfails there that name what is missing; items
  neither has stay strict xfails on both. The harness runs with `CELMIS_FACTORY_ENABLED=1`;
  the off case holds on the integration branch and is a strict xfail on `main`.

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

- A local task reaches a draft pull request from the branch its owner pushed. A reported head that the remote does not have is a failed attempt. A pushed protected path waits at the diff gate. A run cancelled on the laptop cancels the task. The checks run on the pushed head on the server. A second subscription run of the same person is refused, both by the route and on claim. The migration arrives and leaves.

- A clock set back more than a day pauses the factory trial on every factory route and in the
  pipeline's own check; a corrected clock turns it back on; a paid key is never asked.
- Revoking access, switching a workspace off and the licence's end each stop an implementation
  with its work pushed to its `refs/celmis/…` ref and the task cancelled with the reason; only
  the owner or the superadmin switches the factory; a run not handed back in time is cancelled;
  a runner told to stop by the instance hands back its series, and one that stops itself does not.
- The local-model quality note is drawn for the server's local-model source on the run and the
  task page, in every language.
- A GitHub or GitLab label and a Jira Cloud or Data Center assignment to the bot start one task
  for the linked member; a label by somebody not linked, or by a linked person without access,
  the bot's own comment, an assignment already undone, a redelivered or replayed delivery, a
  second trigger on a running task, a switched-off workspace and a used-up trial start nothing;
  comments from people who are not linked never reach the agent; the pipeline plans a tracker
  task; the account links' table arrives and leaves with its migration.
- GitHub and GitLab issue events reach the factory through the review receiver, verified as
  before and only on a workspace's own address; Jira deliveries to the factory's route make one
  task, a forged one is refused, and one the tracker could not answer for is answered for retry.
- Only the owner or the superadmin reads or changes tracker connections and links; no secret
  comes back in a response or an audit row; a stored token is not moved to another site; a link
  names a member of the workspace.
- A polled Linear issue handed to the bot becomes one task that waits for a member; reading it
  again, a finished task, an issue no longer handed over and an unlicensed factory start nothing;
  a connection is read only when its interval has passed.
- A tracker task is linked and told about its plan and its pull request once each; a task
  nobody has taken is not written to; a refused token marks the task, which its page shows,
  notifies the workspace once, is audited and leaves the work alone, and writing starts again
  after the connection is saved.
- A Jira issue moved to another project keeps its task under the new key; a deleted Jira
  issue, a GitHub issue transferred away and a trashed Linear issue seen by a poll stop their
  task, a held run being asked to hand its work back first; a closed issue stops its task only
  before the pull request; a tracker that cannot be asked leaves the delivery for its retry.
- A member with access takes a waiting task with the text they were shown, which is pinned and
  added to the brief; changed text, a task that is not waiting, a person without access and a
  switched-off workspace take nothing; the task page's text is in every language.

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

- The gate client posts each decision to its route with the artifact's sha256, and 409 and 422,
  and nothing else, read as "read the task again"; the protected-paths document keeps its paths and
  symlink targets apart from its diff; a reader without the review permission is told
  `can_review: false` and the owner `true`; a page pin holds the buttons behind `can_review`.
- One matrix: a member, an editor and an admin without the grant get 403 from creating a task,
  taking a tracker task, approving a plan, registering a runner, and a claim by their runner.
- A trial with `seats`, `sso_seats` or another unknown claim is refused; a trial kid past its last
  day, or without one, signs nothing; a paid key without factory beside a trial that ran out (and
  with it removed) reads `trial_used` with the paid seats unchanged; `factoryMode` is
  `buy_module`; the access switch is the owner's and the superadmin's only, and its calls name the
  workspace.
- The list of AGPL web files that import `web/ee` names the gate buttons too.
- The device flow: before confirmation a poll is pending; a member, an editor or an admin without
  the grant cannot confirm; a code confirms once, expires, and gives its token to one poll only;
  access lost before the poll spends the code and registers nothing; the runner takes the
  repositories the person may read; the runner it registers takes its owner's run and leaves
  another person's; only hashes are stored. My runners lists only the caller's and Revoke takes
  one off. The migration matches the model and reverses.
- A person disabled before the poll gets 403 and no runner; start and confirm are in the
  strict rate-limit class and the poll is not.
- OpenCode on a local model gets a key to a listed private endpoint only; an unlisted private
  endpoint, plain http to a public host and a listed host on a link-local address are each a
  reason; a public OpenAI-compatible server takes the workspace's own key for both engines;
  Claude Code is refused on a local model; DeepSeek, xAI and OpenRouter keys stand behind a run;
  the engine choice is the owner's and the superadmin's only (403 for an admin and an editor
  with the grant), refuses a pair the server does not run, and the pipeline's policy takes it; a
  refused key from the fake ACP agent ends the turn with the honest sentence.

- **The egress tests no longer fail on a CI runner whose DNS maps api.github.com to a private address.** "The private-network switch opens the LAN, not the internet" was tested with real DNS lookups of api.github.com, api.openai.com and generativelanguage.googleapis.com. Some GitHub runners resolve api.github.com to a private address that answers, so the guard correctly let the request through and the test failed with "DID NOT RAISE EgressBlockedError" on whichever shard landed on such a runner. It was never test order: the same files failed in shards 1, 2, 3 and 8 across runs and passed on rerun. The fixture `internet_names_resolve_publicly` in `tests/conftest.py` now gives those names fixed public literal addresses for these tests. The egress rule is unchanged.

## [3.2.10] — 2026-12-21

### Security

- **Every Claude Code CLI that Celmis starts now gets only the environment it needs.** The Agent
  SDK starts the CLI with the API process's whole environment and lays the caller's variables over
  it, and runs `claude -v` with no environment of its own at all. So the database URL, the
  credential master key, the JWT secrets, the licence and any git or provider token in the API's
  environment reached the CLI, and through it every hook and stdio MCP server it started. This
  held for the agent sessions, the Claude review engine, the documentation engine and the
  dependency reports. The CLI is now started through a small wrapper (`src/agent/cli_env.py`) that
  `execve`s it with an allowlist: PATH, locale, time zone, temp dir, CA bundles, proxy settings,
  the variables the caller set (HOME, the model credential for that run) and the ones the SDK sets
  for itself. Everything else is absent, not empty.
- **An agent session no longer reads the project settings of the repository it cloned.** The CLI
  loaded the clone's `.claude/settings.json` and ran its hooks (and the stdio servers of its
  `.mcp.json`) as commands in the API container, outside the tool guards: disallowing `Bash` and
  the workspace path hook see tool calls, not hooks. Together with the item above, anybody able to
  commit that file to a repository an agent session ran on, or an agent that wrote it on an earlier
  turn, could run code next to the API with its secrets. Measured with the pinned SDK (0.2.177): a
  project `SessionStart` hook ran and saw a planted variable; it no longer runs. Every
  `ClaudeAgentOptions` in `src/` now passes `setting_sources=[]`, and a test reads the syntax tree
  to keep it so; a second test starts the bundled CLI (no network) against a repository with a
  planted hook and a planted stdio server and checks that neither runs. The repository's `CLAUDE.md`
  is therefore not loaded for the agent either; the agent is told to read it for conventions, as
  repository content that cannot widen what the session may do.
- What the agent could reach through its own tools did not change: it has no `Bash`, and `Read`
  outside the workspace (including `/proc/self/environ`) is refused by the path hook; a test now
  says so.
- No misuse is known. Operators: upgrade. Rotating `CREDENTIAL_MASTER_KEY`, `CELMIS_JWT_SECRET` and
  the database password is advisable where people outside the operators can commit to a repository
  that agent sessions ran on (see `docs/KEY_ROTATION.md`); on an installation where only the team
  that runs it commits, the exposure was to the same people who hold those secrets.

## [3.2.9] — 2026-12-09

### Added

- An answer of `find`, `outline` or `read_symbol` that has hits ends with a `next:` line that
  names the call to make next, with the arguments filled in. After `find` it is `read_symbol`
  (the body) for the best hit, or `refs` when the caller may read only the metadata of the
  repository. After `outline` it is `read_symbol` for the first symbol of the file, or
  `outline` for the first file of a directory. After `read_symbol` it is `refs`. The line is
  plain text, inside the answer's budget, and comes before the cursor line. An answer with no
  hits has none.
- `search_code` (own repositories) and `search_symbols` have a `next` field with the same call.
  A shared repository's `search_code` answers through `find`, so it has the `next:` line.
- Celmis serves its own two skills to every client, so an agent in Codex, Cursor, Gemini CLI or
  Hermes gets the guidance that the Claude Code plugin gave. They are the built-in pack
  `celmis` of the `skills` tool, for every token and every workspace: `skills` lists
  `celmis/celmis-search` and `celmis/celmis-docs` first, `skills name=celmis/celmis-search`
  opens one, `skills query=` finds them, and `brief` names them in one line. Their source is
  `src/mcp_server/builtin_skills/<name>/SKILL.md`; the plugin's copies are byte-identical and a
  test checks it.
  - A workspace pack may also be named `celmis`. Its own skills stay as they are, and a
    workspace skill with the name of a built-in one is listed under its path. The two built-in
    names always open the built-in text.
- Two MCP prompts, `celmis-search` and `celmis-docs`, on both `/mcp/` and `/mcp/dev/`. A prompt
  is the skill without its front matter. A token that cannot call the code-reading tools lists
  no prompt and cannot get one by name.
- The instructions of `/mcp/` and `/mcp/dev/` say that `find` only locates a symbol and the
  body comes from `read_symbol`, and that a checkout whose HEAD differs from the sha on the
  `idx:` line must be read from disk. The `celmis-search` skill says how to check it by hand
  (`git rev-parse HEAD`, `git status`): the plugin does it in a hook, other clients have none.

- Plugin packages for Codex, Cursor and other Agent Plugins clients.
  `packaging/build_plugins.py --client codex|cursor|agent-plugins --url <server>` builds a
  package for one server, and the server serves the same package at
  `/client-plugins/<client>.zip`: public content, no sign-in, no token in the package. The
  Codex and Cursor packages carry the skills, the server entry and the hooks; the Cursor one
  also carries the `celmis-explore` subagent. Install steps and what does not port:
  `docs/CLIENT_PLUGINS.md`.
- The plugin's hook script takes `--client claude|codex|cursor`. Claude Code's output is as
  before.

### Changed

- The descriptions of `find`, `read_symbol`, `search_code`, `search_symbols` and `skills` say
  where the body comes from, and the `skills` description names the built-in pack.

- The source of the plugin's hook script and subagent is `src/client_plugins/assets/`, and of
  its skills `src/mcp_server/builtin_skills/`. `packaging/build_plugins.py --sync` copies them
  into `packaging/claude-plugin/celmis-code`, and a test fails when the copies differ.

### Fixed

- The notice that `/mcp/dev/` is deprecated ran into the last line of an answer in clients
  that join the text blocks of a result. It now starts with a blank line.
- An agent that took the path and the signature from `find` or `search_code` did not know that
  the body comes from `read_symbol` and answered from the signature. The `next:` line, the
  `next` field, the descriptions and the instructions now say it in the result itself.

## [3.2.7] — 2026-12-09

### Changed

- One MCP endpoint: `/mcp/` has all the tools. The code-reading tools of the developer
  endpoint are now on `/mcp/` with the same names, arguments and answers: `repos`, `find`,
  `outline`, `read_symbol`, `refs`, `grep`, `map`, `ask`, `inspect_external` and `docs`, together
  with `howto`, `skills` and `brief`. Before, `/mcp/` gave no source text, and an agent
  connected to it could not read the body of a function.
  - A token with `read:graph` also has `read:code`, so a browser sign-in to `/mcp/` gets the
    code-reading tools. A developer token (`read:code` only) works on `/mcp/` and sees the same
    13 tools as on `/mcp/dev/`.
  - The instructions of `/mcp/` give the order of work: `repos`, `find`, `outline`,
    `read_symbol`, `refs`; `grep` for literals; `brief` and `skills` for the workspace's packs.
  - `/mcp/dev/` is deprecated. It works as before, and a later release removes it. A token
    from a browser sign-in to `/mcp/dev/` does not work on `/mcp/`: connect to `/mcp/` again.
  - `/mcp/dev/` tells its clients that it is deprecated: in the first line of its
    instructions and at the end of every answer. Two new optional settings make the notice
    concrete: `MCP_DEV_SUNSET` (the day the alias stops working) and `MCP_DEV_GUIDE_URL`
    (a page that says how to connect to `/mcp/`).
  - The Claude Code plugin, Settings, MCP, the token page and the CLI give the `/mcp/` address.
- Every token of a person reads the repositories shared with their workspace, also a token
  that can write. Before, a token with a write scope read no shared repository. The browser
  sign-in ticks `write:docs` by default, so a person who connected with the defaults lost all
  shared repositories.
  - Write scopes do not apply to a shared repository. Every tool that changes something takes
    the repository from the workspace's own list and refuses a shared one with the message
    that shared repositories are read-only.
  - A superadmin can put shared repositories on a personal token of either profile, also on a
    token that can write.

### Fixed

- `search_code` with the `repo_slug` of a shared repository answered "Not registered in this
  workspace". Now `kind=search` answers through `find` and `kind=usages` through `refs`.
  `kind=owner` and `kind=architecture` name the tools that read a shared repository.
- `ask_code` on a shared repository whose owner did not allow questions says so, and names
  the tools that read it.

## [3.2.5] — 2026-12-07

### Removed

- The Codebase section no longer has the **Connect an agent** tab (`/codebase/connect`). The
  tab gave the address of the read-only developer endpoint (`/mcp/dev/`), and Settings, MCP
  gave the address of the full endpoint (`/mcp/`) and the browser sign-in. Two pages with two
  addresses for one task made people ask which address is correct. Settings, MCP is now the
  one place in the web app that tells how to connect an agent: the address, the browser
  sign-in and the tokens.
  - The old address opens Settings, MCP, so old links and bookmarks still work.
  - The **Connect an agent** button on an empty Codebase page and the link under the brief on
    Search & brief open Settings, MCP.
  - Settings, MCP no longer links to the guide. The texts of the guide are removed in all
    sixteen languages. The project token card keeps its sentence about the two boxes under
    its own key.
  - The plugin's address prompt, its README, `celmis-pack` and `docs/MCP_DEV.md` say that
    the plugin address is the MCP address under Settings, MCP without `/mcp/`. The plugin
    README and `docs/MCP_DEV.md` are now the full guide to the plugin.

## [3.2.3] — 2026-12-04

### Added

- An uploaded repository can follow a repository on GitHub or Bitbucket, not only on GitLab.
  The new-version dialog asks where the repository is and shows, for each provider, whether
  the workspace is connected to it; one that is not connected links to Connections and the
  form waits for it. A push hook from any of the three checks the uploads that follow that
  repository. On GitHub an archive in Git LFS is read through LFS; Bitbucket serves only the
  LFS pointer, so such a commit is refused with the reason. A folder is cut out of the whole
  repository's archive on GitHub and Bitbucket, which do not archive one folder. A follow set
  before the choice keeps following GitLab.

## [3.2.2] — 2026-12-04

### Added

- An uploaded repository can follow a GitLab project. Celmis looks at the branch head
  every `CELMIS_UPLOAD_FOLLOW_MINUTES` (60). When the head moves, Celmis downloads the new
  commit and applies it as the next version through the same path as a manual upload.
  The download is the named archive, the single archive in the folder, or the folder
  itself. Set it up in the new-version dialog or with `PUT /api/repos/{slug}/follow`.
- `KB_AUTO_IMPORT_PREFIX` (e.g. `docs/kb,docs`) imports and follows a repository's own
  markdown after an index, when the repository has no knowledge base yet. A knowledge
  base that a person removed is not brought back.
- The GitLab webhook takes push events (`Push Hook`). A branch push re-indexes the
  project when its tracked branch moved, as a GitHub or Bitbucket push does, and checks
  at once the uploads of the workspace that follow the project. The hook installer does
  not subscribe to push events; add them to the hook by hand.

### Changed

- In the share dialog, the receiving workspace is found by typing part of its name or
  slug, instead of in a long menu.

### Fixed

- The share dialog no longer offers the personal workspace of an erased or deactivated
  account.
- `skills` and `brief` are served on the full MCP endpoint (`/mcp/`) as well, under
  `read:graph`, the scope a browser sign-in grants there. They were served only on
  `/mcp/dev/`, so an agent connected to the address the settings page shows said the
  workspace had no skills. On `/mcp/dev/` they still need `read:code`.

## [3.2.0] — 2026-12-03

### Fixed
- The Changes view of the knowledge base names a verification and a removed
  verification in every language, instead of showing the dictionary key.
- Imported cards whose files share a name in different folders (several
  `README.md`, `PROMPT.md`) are all imported. A card without an `id` in its
  front matter is named after its file; when another card has that name, it is
  named after its path (`design/logo/README.md` → `design-logo-readme`) and the
  import warns. The shallowest file keeps the plain name. An `id` written in the
  front matter wins over a derived one; a second card with the same written `id`
  is still skipped.

## [3.1.46] — 2026-12-03

### Added
- **A browser connection can write what the person may.** MCP clients ask
  only for the read scopes the endpoint advertises, so signing in through the
  browser always gave a read-only connection, whatever the person's role or
  the superadmin's grant allowed, and writing meant making a token by hand.
  The consent page for `/mcp` now offers the write scopes the person may add:
  the ones their role allows and, under a superadmin's grant, the ones its
  write switch allows. The token carries what was ticked. A scope that was
  not offered is refused; the developer endpoint offers none.
- **Scope `write:docs`** for `import_repo_docs`, held by members and up (the
  same people who may import in the web app). It is offered ticked on the
  consent page. `write:repos` includes it, so tokens issued before keep
  working. It can be ticked on the MCP settings page too.

## [3.1.45] — 2026-12-03

### Added

- **An agent can connect a repository's documentation folder with a token.**
  The new MCP tool `import_repo_docs` on `/mcp` (scope `write:repos`) does
  what **Import cards → From this repository** does on the Documentation
  page: the markdown under a folder (`docs/kb` by default) becomes the
  repository's knowledge base, and with `follow` every index imports it
  again. Both doors run the same function and the same checks: the
  repository must be in the workspace and in the token's list, the token's
  owner must be able to read it, and viewers are refused.
- **`celmis-docs` skill in the Claude Code plugin.** Before a change the
  skill reads the service's documentation through `brief` and
  `docs repo=`. Before the agent finishes, it checks the diff for changes
  that need documenting and updates the cards in `docs/kb/` in the same
  commit. A branch has its own copy of the cards, and Celmis serves the
  merged version.

### Changed

- **Only a person can verify a knowledge-base card.** `status: verified` in a
  card's file is now a request. The card reads as `draft` until a person with
  the `editor` role or higher clicks **Verify** on the Documentation page
  (`POST /api/kb/{repo}/review`). That person must be signed in; no token can
  verify a card. The verification belongs to the text the person read. When
  the text changes, the card reads as `needs-review` until someone verifies it
  again. Verifications and their removal appear in the change log. Cards that
  read as verified before this release keep that status for their current
  text.

## [3.1.44] — 2026-12-02

### Added

- **Add several people and several repositories to a team at once.** On
  **Teams & access**, one search field finds the members of the workspace by
  name or email. Tick the people in the list under the field. The people you
  tick stay above the field when you search again. **Select all** ticks every
  person in the list. Then select one role and click **Add**. In
  **Repository access**, a list with a filter and **Select all** replaces the
  dropdown. Select one permission and click **Grant access**. The new routes
  are `POST /api/teams/{id}/members` and `POST /api/teams/{id}/repos`. Each
  route writes all entries or no entries. The repository route accepts only
  the repositories of the active workspace.
- **Shared repositories on the Teams page.** The repository list of a team
  also shows the repositories that other workspaces share with this
  workspace. These rows are ticked and you cannot change them: a share is
  open to every member of the workspace, so a team does not need a grant for
  it.

### Changed

- **One field to find a person.** The team card had a search field and a
  second dropdown to pick one person. Now there is one field and a list with
  check boxes.

## [3.1.43] — 2026-11-30

### Added

- **Add to Claude in one click.** The claude.ai part of **Connect** now has two
  buttons. **Add to Claude** opens claude.ai with the custom connector form
  filled in: the name is Celmis and the address is this server's MCP address.
  **Add for the whole organization** opens the same form in the organization
  settings, for an Owner of a Team or Enterprise plan. You still read the form and click
  **Add**. claude.ai does not add a connector without you. A server with an
  address that is not `https` shows no button, only the address to copy.
- **Repositories shared with your workspace.** The **Repositories** page has a
  new card, **Shared with this workspace**, for the repositories that other
  workspaces share with yours. Each
  row shows the repository, the workspace that owns it, when the share ends,
  whether `ask` is on, and how many paths the owner hides. The card is empty
  and hidden when nothing is shared. The new route is
  `GET /api/sharing/received`. It lists only the shares that are open to the
  caller: a share that ended or that switches the caller off is not in it.

### Changed

- **A shared repository is open to every member of the workspace it is shared
  with.** Before, a member read a share only through a token where somebody
  had named the share, or when the share's ceiling on people covered every
  member. The token from the claude.ai sign-in (an OAuth grant) kept the shares
  you picked but did not apply them. Now every read-only MCP connection reads
  the live shares of its workspace: the browser sign-in, the claude.ai
  connector and a developer token. The owner can still switch one person off,
  hide paths, turn `ask` off and end the share, and each change applies on the
  next call. A token that can write still reads no share. The ceiling on people
  now limits only the developer tokens that name a share.
- **Apply fix needs the run.** `POST /api/reviews/{run_id}/apply-fix` takes the
  repository and the pull request from the review run. It does not take them
  from the request body. The **Reviews** page always sends the run.
- **A channel URL must go to the provider.** A Slack, Discord or Google Chat
  notification channel must use the provider's own webhook host
  (`hooks.slack.com`, `discord.com`, `chat.googleapis.com`). A
  Slack-compatible server on another host (for example Mattermost) is refused
  unless the operator lists that host in `CELMIS_TENANT_URL_ALLOWED_HOSTS`.
- **The alerts webhook takes its token in a header.** Send
  `X-Celmis-Ingest-Token: {workspace_id}.{secret}` (or
  `Authorization: Bearer …`) to `POST /webhook/alerts`. The old form with the
  token in the URL path still works. The API now masks that path in its access
  log.

### Fixed

- **Java routes and calls between repositories.** With tree-sitter-language-pack
  1.27 and later, the Java grammar gives a string literal no parts. The
  cross-repository index then read every Java path and URL as empty. It now
  reads the literal itself, with both the old and the new grammar.

### Security

Fixes from an external review of a running instance:

- Apply fix writes only to the repository and the pull request of a review
  run that the caller can read.
- An agent session is read, streamed and stopped only by the person who
  started it. A workspace admin can also read, stream and stop it.
- Rotating a webhook secret needs a workspace admin.
- The sandbox compares its token in constant time. The 1C file upload checks
  its ticket before it reads the body.
- Agent sessions and automation sessions and history list only the caller's
  own rows. A workspace admin sees all of them. Review history takes a `limit`
  of at most 200 and an `offset`.
- An agent session attachment must match its file type by content, not only
  by extension (HTTP 415). Errors no longer echo file system messages.
- Sign-in with a password locks the account for one hour after 10 failed
  attempts in one hour (HTTP 429). The web app sends the client address to
  the API, so the lock applies per client.
- A master account web session ends 24 hours after sign-in, even when it is
  active.
- Single sign-on links an existing account to a new identity only when the
  identity provider marks the e-mail as verified. To keep the old behaviour
  for your own e-mail domains, set `OIDC_LINK_TRUSTED_DOMAINS=true`. Then an
  address on `OIDC_TRUSTED_EMAIL_DOMAINS` can link only an account that never
  signed in, and the audit log records `sso.linked_by_trusted_domain`.
- Database errors no longer return SQL text or parameter values. Team names
  are unique per workspace, not across all workspaces.
- Notification channel webhook URLs and headers are stored encrypted. The API
  shows header names and masks their values.
- `query_graph` runs the query read-only in the graph engine
  (`GRAPH.RO_QUERY`). The keyword filter stays as a second check. It now reads
  escaped quotes and comments correctly, and refuses an unterminated string.
- Outgoing requests to an address a tenant gives (notification channels,
  review policy and intel webhooks, MCP sources) must use `https` and a public
  IP address. The request goes to the IP address that was checked and does
  not follow redirects. `CELMIS_TENANT_URL_ALLOWED_HOSTS` lets the operator
  allow named private hosts.
- A background job error shows no traceback. `/api/jobs` shows the error and
  the payload only to workspace admins.
- API responses with private data send `Cache-Control: no-store`.
- The vector store address is shown only to admins.
- Logs name a user by ID, not by e-mail.
- An MCP token is read only after its signature is verified, with the current
  secret or with `MCP_JWT_SECRET_PREVIOUS` / `CELMIS_JWT_SECRET_PREVIOUS`
  during a rotation. The unsigned fallback is removed.
- The web app sends `Strict-Transport-Security` on every route when the
  request came through HTTPS.
- Updated dependencies: dnspython 2.9.2, filelock 4.3.2, litellm 1.108.21,
  tree-sitter-language-pack 1.28.0.
- The images install `pip-audit` from a hashed lock file, and CI and the web
  image use the pnpm version in `web/package.json` (12.23.0).

### Upgrade notes

- Three database migrations run on start: login lockouts, team names unique
  per workspace, and encrypted channel settings.
- If staff sign in with single sign-on and your identity provider does not
  mark their e-mail as verified, invites are no longer accepted at the first
  sign-in. The person can open the invite link, or you can set
  `OIDC_LINK_TRUSTED_DOMAINS=true`.
- If a notification channel or an MCP source uses a private host, add the
  host to `CELMIS_TENANT_URL_ALLOWED_HOSTS`.
- Change an alerts integration to send the token in the
  `X-Celmis-Ingest-Token` header.

## [3.1.42] — 2026-11-25

### Changed
- **The GitLab card on Git connections follows GitLab's current token page.**
  A newer GitLab opens the fine-grained form when you press "Generate token",
  where there is no `api` scope to tick, so the old steps led nowhere. The
  card now has two step-by-step instructions: Legacy token (Generate token →
  Legacy token, scope `api`) and Fine-grained token (Generate token →
  Fine-grained token, with the permissions to add on the User tab and on the
  Group and project tab: what is enough to index and search code, what
  reviews add, and what Apply fix adds). The assistant gives the same answer.

## [3.1.41] — 2026-11-20

### Fixed

- **Signing in to MCP through the browser showed none of the repositories another
  workspace shares.** The self-service token it mints carried the person's own access
  and no share, so a member of a workspace with nothing of its own but a share was
  told "no repositories you can read", while the developer token the superadmin had
  issued them would have read it. A read-only self-service token now reads the shares
  on its holder's own developer token in that workspace and the ones whose ceiling on
  people covers every member (the rule **Check a file** uses), `ask` included where
  the owner allows it. Both are read again on every call, so revoking the developer
  token, blocking the person or ending the share applies at once. A self-service token
  that may write still reads no share.

## [3.1.40] — 2026-11-20

### Added

- **Knowledge packs: configurable limits.** Archive size, files per version, file
  size, total size, packs per workspace and versions kept can be set per workspace
  (owners and admins, **Codebase**, *Limits*; `GET`/`PUT /api/codebase/limits`) or
  install-wide (`CELMIS_PACK_MAX_ARCHIVE_BYTES`, `CELMIS_PACK_MAX_FILES`,
  `CELMIS_PACK_MAX_FILE_BYTES`, `CELMIS_PACK_MAX_TOTAL_BYTES`, `CELMIS_PACK_MAX_PACKS`,
  `CELMIS_PACK_KEEP_VERSIONS`), up to hard ceilings (archive 5 MB until the operator raises
  `CELMIS_PACK_MAX_ARCHIVE_CEILING_BYTES`, 5000 files, 4 MB a
  file, 200 MB in all, 2000 packs, 100 versions). The upload form reads the limits in
  force instead of fixed numbers.
- **Knowledge packs: search by meaning.** Where embeddings are configured, pack items
  are chunked and embedded into their own Qdrant collection (`QDRANT_PACK_COLLECTION`)
  and every search fuses BM25 with the vector order (`skills query=`, `brief`,
  `GET /api/codebase/search`). Without embeddings or an index it is BM25 as before.
  Existing packs are indexed in the background at start-up or with
  `analyzer codebase index`; `CELMIS_PACK_SEMANTIC=0` switches it off.
- **Knowledge packs keep their front matter and can be filtered by it.** The whole YAML
  front matter of a markdown file is stored on the item (and a normalised `status`);
  `skills where='status=verified lang=uk'` and `GET /api/codebase/search?where=` filter by
  it; opened items show their fields.
- **Processes from your own list**
  ([docs/KNOWLEDGE_BASE.md](docs/KNOWLEDGE_BASE.md#processes-from-your-own-list)).
  A team hands Celmis its list of business processes (name, description,
  starting objects: 1C objects in any spelling, or code symbols and paths), as
  `.json`, `.yaml` or `.csv` or typed on **Documentation > Processes**. One
  draft note per process is generated from the call graph into
  `processes/<id>.md`, rechecked after every index and regenerated on request.
  New job kind `generate_processes` and routes under `/api/kb/{repo}/processes`.
- **Cards can replace or relate to notes of another repository.** In
  `replaces` and `related`, a plain path is looked up in the card's own
  repository and then in its code repository, or write `<repo>:<path>`. The MCP
  `docs` tool hides a generated note when a verified card replaces it, the graph
  shows external nodes, a note lists back-links from bound repositories, and a
  module note's callers appear as `called-by` links.

- **Knowledge cards: a team's own markdown, imported into a repository's
  documentation** ([docs/KNOWLEDGE_BASE.md](docs/KNOWLEDGE_BASE.md)). Cards are
  processes, decisions, glossary entries and the like. Import them as `.md`
  files or a `.zip` (drag and drop on **Documentation**), or from a folder of
  the repository itself, re-imported after every push. The front matter is
  kept whole. Celmis reads `type`, `id`, `status` (draft, verified,
  needs-review), `domain`, `author`, `lang`, `tags`, `objects_1c`, `source`,
  `related` and `replaces`, and every key filters the list, the search index
  and the API. Only `verified` counts as checked. Every answer shows the
  status, verified cards rank first, and a verified card hides the generated
  note it `replaces`.
- **1C objects on a card are checked against a configuration.** `Документ.X`,
  `Document.X` and `Documents.X` name the same object. Objects missing from
  the configuration's graph are reported. A card whose objects changed after
  its `source` commit becomes `needs-review` at import time, and again after
  every index of the configuration.
- **Links between notes, and a change log.** `related`, markdown and `[[wiki]]`
  links and `replaces` become a graph with back-links (the **Links** tab).
  Every created, changed, removed or stale note is logged (the **Changes**
  tab, `GET /api/kb/{repo}/changes`).
- **MCP `docs` tool** in the developer profile: search, filter by front matter
  (`where="object=… status=…"`), open by path or id, `changed_since=`. The
  dev profile now has 13 tools.

### Changed

- `skills` takes one more argument, `where`; the dev tool listing cap is 7,800 characters
  (was 7,700). The request-body cap of a pack upload stays 5 MB; once the operator
  raises the archive ceiling it becomes that ceiling plus 1 MB, and each workspace is
  still held to its own archive limit.
- Importing cards on **Documentation** adds and updates cards and removes none unless
  **The upload is the whole knowledge base** is ticked (the API's `replace` now
  defaults to false too). Dropping one card used to remove every other imported card.
- A note's link in the body to a note its front matter already names is one edge of
  the graph, of the declared kind, not two.
- An answer now sees up to 1,500 characters of each matching note (6,000 in all),
  was 300: a match deep in a long note reached the model as the note's title only.

### Fixed

- **Code links in generated notes pointed a few lines above the code they named.**
  A snippet is read with context lines above it, and its `#L` anchor was the first
  context line. It is now the line asked for.

- **The incremental index missed every change to a file with a non-ASCII
  name.** `git diff` quoted such paths in octal escapes by default, so nothing
  matched them, and a 1C dump is nearly all Cyrillic names. The diff now runs
  with `core.quotepath=off`.

## [3.1.39] — 2026-11-18

### Changed

- **Long notes are indexed in chunks.** The vector index kept one point per
  note (its start and the first 6000 characters), so the rest of a long card or
  module note could not be found by meaning. Now the rest follows in windows of
  about 4500 characters on paragraph boundaries (up to 12 points per note), and
  every chunk carries the note's whole front matter, so card filters match the
  tail too. Search, Q&A and the MCP `docs` tool still return a note once, scored
  by its best chunk. Notes already indexed keep working; re-embedding the
  repository rebuilds them in chunks (more embedding calls for long notes).

- **A shared configuration in *Check a file* is offered to the members of the
  receiving workspace,** not only to the people whose MCP token names the share,
  as long as the share's ceiling on people (`max_people`) covers every member the
  owner has not switched off; a bigger workspace keeps the token rule, where the
  ceiling is counted. Everything else the owner decided still applies: people
  switched off read nothing, hidden paths stay hidden, and without permission to
  ask no model sees the code. The empty-search hint says so.
- The authorization server metadata lists `none` first in
  `token_endpoint_auth_methods_supported`: it is what anonymous registration gives.

### Fixed

- **Dynamic client registration refused a client that asked for a secret.** A
  client that picks `client_secret_post` because the metadata lists it got a 400
  and stopped before the sign-in page (claude.ai: "couldn't register with the
  server's sign-in service"). Such a request is now registered as a public client
  and the answer says `none`; no secret is issued anonymously, as before (RFC 7591
  section 3.2.1 lets the server replace requested metadata). Unsupported grant and
  response types next to `authorization_code` / `code` are dropped instead of
  refused, and a refused registration is logged with what was asked (redirect
  URIs reduced to hosts).

## [3.1.38] — 2026-11-18

### Added

- **A shared configuration in *Check a file*.** A repository another workspace
  shares is offered on the same terms as over MCP: only when the share is named
  on one of the person's own live read-only developer tokens in this workspace
  and still holds. Membership alone never reads a share. The list says whose it
  is. When the owner did not allow asking, a chosen model is not called and the
  report says why, so the shared code reaches no model provider. Each report
  built on a share is written to the call log by share id, where the owner
  reads the share's usage.

### Changed

- *Check a file*: one field finds and picks the configuration (type to search,
  the matches open under it, arrows and Enter pick) instead of a search box
  above a separate list.
- The index age reads as words in the tab and in the report ("14 days ago",
  "14 днів тому") instead of `14d`.
- With no model connected in the workspace, the tab says so and links to
  Settings → LLM instead of offering a list with one entry.

### Fixed

- **`/mcp/dev` without the trailing slash answered 404.** It fell through to
  the `/mcp` mount, which has no `dev` route, although it is the resource the
  OAuth metadata names and the address a claude.ai custom connector is given,
  so adding the connector stopped at "not found". The bare `/mcp/dev` is now
  served by the dev endpoint directly, without a redirect (bare `/mcp` already
  redirected to `/mcp/`).

## [3.1.36] — 2026-11-17

### Added

- **Check a 1C file in the web app.** "Ask" and the agent page get a *Check a
  file* tab: drop an `.erf`, `.epf` or `Form.bin`, pick a configuration dump to
  compare with (uploaded archives included) and get a report a person can
  read — verdict, what was compared, blockers with the code from both sides,
  how far the version is behind (sizes, change markers, missing procedures,
  task markers the file lacks), what passed, limits and a recommendation. The
  checks are static and the report is built from their facts; a model is
  optional and only writes the prose (the workspace default for the new
  *1C file check* setting, or one picked on the tab). It rewrites the
  template's own wording, and a field that invents a number, a date or a task
  id, or translates a 1C name, is dropped for the template's text. Download as PDF, DOCX or Markdown. *Connect to MCP* shows how to
  run the same check from Claude Code, Codex or another MCP client with
  `inspect_external`. API under `/api/onec/review`.
- **Agent sessions work on uploaded archives.** A repository uploaded as an
  archive is copied into the session (up to 512 MB,
  `CELMIS_AGENT_UPLOAD_COPY_MAX_BYTES`) on a local base commit instead of
  being cloned, so the session no longer fails on `upload:<slug>`. It is
  read-only: nothing is pushed and no pull request is opened for it, and the
  session says so when the agent changed it.

### Changed

- PDF and DOCX exports take the page label's words from the report's language
  and no longer justify body text.
- Web: Next.js 16.4.6 (16.4.3 was affected by a disclosure advisory fixed in
  16.4.5).

## [3.1.34] — 2026-11-16

### Fixed

- **`inspect_external` answers instead of failing on import.** The upload store
  read a module-level `settings` that `src.config` does not export, so every
  call — with or without arguments — failed with "cannot import name
  'settings'". The tests had replaced the store's folder and never ran that
  line; they now use the real one.

## [3.1.33] — 2026-11-16

### Added

- **A 1C file outside any repository can be checked (`inspect_external`).** A
  task that comes with one external report or data processor (`.erf`, `.epf`)
  or a `Form.bin` could only be checked against a local copy of the
  configuration. The new dev tool hands out a one-time upload link
  (`curl -F file=@…`, 15 minutes, 20 MB); with the handle it describes the file
  (object, synonym, comment, container dates, modules, ordinary forms and their
  handlers, templates with areas and parameters), and with `repo=` it compares
  it with that configuration — counterpart by name, diff by procedure, the
  change markers (task ids and dates) the file lacks, a staleness verdict — and
  runs static checks: block balance, own and common-module calls (exists,
  exported, argument count with defaults), metadata objects, enum values and
  predefined items, query fields, form handlers, templates and areas.
  `outline`, `read_symbol` and `grep` read its code under `repo="ext/<handle>"`.
  Every answer says the file is external and that nothing was run; managed forms
  and data composition schemas are not checked yet. Uploads are kept 24 hours,
  for their uploader only, and never indexed. See `docs/MCP_DEV.md`.
- **The same in an agent session.** An attached `.erf`, `.epf` or `Form.bin` is
  unpacked beside itself on the server, with a `REPORT.md` against the
  session's repository; the agent is told to read it first.
- **The module of an ordinary form is indexed.** Its code lives inside the
  binary `Form.bin`; it is now read out of it and indexed under
  `<...>/Ext/Form.bin/module`, so `find`, `outline`, `read_symbol` and `grep`
  reach it.

### Fixed

- **An agent's push no longer carries the attachments.** A single-repo session
  keeps `_attachments/` inside the clone and `git add -A` took the user's files
  along with the agent's edits; they are now left out of the commit.

- **Line numbers stay right after a padded line.** Redaction cut every run of
  more than 64 whitespace characters to its first 64, line breaks included. A
  comment padded with blanks, a CRLF and the next line's indentation make such
  a run, so two lines were joined and every line number printed after them
  (`read_symbol` pages, bodies, previews) was off by one. The cut now keeps
  every line break inside the same 64 characters, so the rules see the same
  gaps as before and the text keeps its lines.

## [3.1.31] — 2026-11-11

### Added

- **`read_symbol` pages through a long body.** A body longer than `max_lines`
  (at most 300 lines a page) or than the token budget is elided in the middle as
  before, and the marker now carries a `cursor`: passing it back returns the next
  lines, as many as fit, with a cursor while any are left, so a procedure of
  1,200 lines is read to its last line. The cursor is pinned to the indexed
  revision; after a push it answers page 1 and says so. A body that fitted the
  line limit but not the budget used to be cut at the end with the callers list;
  it is now elided with a cursor instead, and the callers list is what the budget
  cuts.

## [3.1.30] — 2026-11-11

### Fixed

- **`read_symbol` reads symbols in big source files, and says why when it cannot.**
  A file over 2 MB (an uploaded 1C module of 27 MB, symbols past line 30000) was
  not readable, and every failure was reported as "the clone no longer has that
  revision; ask an admin to re-index", which cannot help. The span is now streamed
  (an unpacked file is read up to its last line; a clone's blob through
  `git cat-file`, stopped after it), for files up to 64 MB
  (`CELMIS_MAX_READ_FILE_BYTES`). Redaction still covers the whole symbol span.
  A file that cannot be read now names its cause: too big (with the size and the
  limit), binary, not in the repository, timed out, or, only when the revision is
  really absent from the clone, the re-index advice. Whole-file readers (the `find`
  preview, `outline` signatures) keep their 2 MB limit.

## [3.1.28] — 2026-11-09

### Added

- **Connect an MCP client with the URL alone.** `claude mcp add --transport http celmis
  https://<host>/backend/mcp/`, or a claude.ai custom connector with empty client
  id and secret: the browser opens on Celmis, the person signs in as usual (SSO or
  password), picks a workspace, presses Allow, and the connection renews itself with
  rotating refresh tokens. No token is copied.
  - Anonymous dynamic client registration (`POST /oauth/register`) for public clients
    only, with a loopback redirect URI (any port) or https on `OAUTH_ALLOWED_REDIRECT_HOSTS`.
    Rate limited with the other sign-in endpoints; unused registrations are deleted
    after 24 hours. Confidential clients move to `POST /oauth/clients` (workspace admin).
  - A consent page in the web app (`/oauth/consent`, all 16 languages) behind the sign-in
    guard; the API only validates and redirects. Allow and Deny are a bearer-authenticated
    JSON call, not a form post.
  - Tokens: PKCE S256, single-use codes, refresh rotation with reuse detection that
    revokes the chain, `resource` binding (RFC 8707), `iss` in the response (RFC 9207).
    Read-only unless a write scope is requested and the person's role allows it.
  - Settings, MCP, **Connected apps**: name, workspace, scopes, last used, Revoke. A
    workspace admin sees the workspace's connections.
  - Migration `b4d8f2a6c1e7` adds `resource` and `grant_id` columns (nullable).
  - Settings, MCP and the Codebase Connect page show one short section per client (Claude Code,
    the `celmis-code` plugin, claude.ai and Claude Desktop, other MCP clients) with a copyable
    snippet, in all 16 languages; `docs/mcp-access.md` has the same steps.

### Security

- Redirect URIs are read once. A loopback redirect with userinfo, a backslash, a
  fragment, a control character or an encoded backslash (`http://evil.example\@localhost/cb`)
  is refused, and the answer is built from the registered URI plus the integer port,
  never from the caller's text. The consent page refuses the same forms.
- Disconnecting an app now stops its access token even when it runs under an
  administrator's shared `oauth_grant`: the token names its session (`family` claim)
  and the MCP server checks that the session was not revoked, one indexed read per call.
- Replaying an authorization code revokes the sessions it started (RFC 6749 4.1.2). A
  PKCE verifier must be 43-128 characters of the RFC 7636 alphabet.
- Anonymous registration: only clients nobody has used count toward the cap of 2000
  (an approved client can no longer lock everyone out), and one address may register
  at most 100 clients a day.

### Fixed

- Admin, OAuth clients: registering a client posts to `/oauth/clients` again (it hit
  the anonymous endpoint, which refuses a confidential client).

### Changed

- The `/mcp` protected-resource document advertises read scopes only, so a client that
  sends no scope does not ask for write access.
- The plugin's server entry is the URL with no `Authorization` header (a configured
  header turns Claude Code's OAuth off); `celmis_token` is optional.
- A request that fails validation no longer echoes a raw (non-JSON) body.

### Upgrade notes

- New variable `OAUTH_ALLOWED_REDIRECT_HOSTS` (default `claude.ai,claude.com`): https
  hosts a self-registered client may return to. Loopback is always allowed.
- Browser connection follows the existing gate: it works for a person with an
  administrator-issued `oauth_grant`, when `CELMIS_MCP_SELF_SERVICE=true`, or for
  token issuers. Without one of these the consent page says to ask an administrator.
  Turn on self-service if every member should be able to connect.
- Self-service connections last at most `CELMIS_MCP_TOKEN_MAX_DAYS` (90 by default).
- Plugin: update `celmis-code`, then in Claude Code run `/mcp`, choose `celmis`,
  Authenticate. A token already saved is no longer sent by the plugin; to keep token
  mode use your own server entry (plugin README).
- Client metadata documents (CIMD) and RFC 7009 revocation are not implemented yet.
- Existing admin scripts that registered clients on `POST /oauth/register` must use
  `POST /oauth/clients`.

## [3.1.19] — 2026-11-03

### Added

- **Cross-repository impact analysis.** Indexing now records, per repository,
  the routes it exposes (FastAPI, Flask, Starlette, Express/Fastify, Next.js
  `app/**/route.ts` and `pages/api`, Go `net/http`, gin, chi, echo, Spring
  `@*Mapping`), the HTTP calls it makes (httpx, requests, aiohttp, fetch, axios,
  Go `http.*`, RestTemplate, WebClient), the packages it publishes (pyproject,
  package.json, go.mod, Maven) and the external packages it imports with the
  calls of the imported names. They are kept in `graph.fdblite.xrepo.json`
  beside each graph. `src/groups/impact.py` matches them across the
  repositories of one workspace at review time (route to call, package to
  import); a link is strong when the called host maps to the owning repository
  and weak on a matching path alone. Optional `IMPACT_HOST_MAP` maps hosts to
  repository slugs.
- **Opt-in gate `celmis/breaking-change`.** A review setting
  `breaking_change_gate` (off by default; API field, toggle in all 16 locales)
  that posts a commit status on the pull request head: failure for a contract
  change with strong consumers, success otherwise. GitHub, GitLab and
  Bitbucket Cloud, with the token the review already comments with; a missing
  permission is logged at WARNING and noted in the review, never fails it.

### Changed

- **The breaking-change agent compares contracts instead of guessing by name.**
  It pairs old and new definitions (base and head file contents, else the diff)
  and flags a removed public symbol or route, a removed or renamed parameter
  (renames only in Python, where callers use keywords), a newly required
  parameter, reordered positional parameters, and a changed route method or
  path. A body-only change is no longer a finding. Consumers come from the
  recorded facts of the workspace's other repositories, not from a same-name
  search; severity follows strong consumers only (1 warning, 2 or more error,
  5 or more critical), weak links are informational and never notify.
  A strong import link needs the imported module to be the one defining the
  symbol (or a re-exporting package `__init__`); a call path of only holes is
  never strong. Repositories without facts, failed lookups and diff-only
  comparisons are reported ("N repositories not checked") and the status says
  so instead of "none found".

### Security

Fixes for the findings of an external security audit.

- **Content-Security-Policy and security headers.** The web app sends a
  per-response nonce CSP (`script-src 'self' 'nonce-…' 'strict-dynamic'`, no
  `unsafe-eval` outside development, no `unsafe-inline` for scripts;
  `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`; `form-action`
  includes the OIDC issuer, because a sign-in POST ends in a redirect to it;
  `connect-src` includes `NEXT_PUBLIC_API_BASE` when it is another origin).
  `style-src` keeps `'unsafe-inline'`: React renders `style` attributes into the
  HTML and CSP cannot allow those by nonce. Web and API also send
  `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`,
  `X-Frame-Options: DENY` and, over https, `Strict-Transport-Security`.
  `CELMIS_CSP=enforce|report-only|off` (default `enforce`) reverts a production
  breakage with a variable instead of a release. `X-Powered-By` is gone.
- **Sessions of at most 24 hours; the API token lives one hour.** The NextAuth
  session was 30 days and carried a 30-day API Bearer that any script on the page
  could read from `/api/auth/session`. The session now slides within 24 hours
  (`CELMIS_WEB_SESSION_HOURS`), the API token expires in an hour
  (`CELMIS_ACCESS_TOKEN_TTL_SECONDS`), and it is renewed by the web server with a
  refresh credential that lives only in the encrypted session cookie, never in
  the session object the browser reads. Signing out revokes the credential
  (`POST /api/auth/logout`), as do a password reset and account deletion, so a
  stolen access token is dead within the hour. `POST /api/auth/refresh` (a
  Bearer renewing itself, which made a stolen token immortal) now answers 410;
  `POST /api/auth/session/refresh` takes the credential instead. A single
  sign-on-only user's credential does not slide, so the identity provider is
  asked again within a day. Admin-issued MCP tokens are unchanged. Sign-in
  answers gain a `refresh_token` field.
- **API redirects keep https and `/backend`.** `GET /backend/mcp` answered
  `307 Location: http://host/mcp/`, so a client that followed it repeated its
  Authorization header over http, to a path that does not exist. Same-host
  redirects are now rewritten onto the public address (`PUBLIC_BASE_URL`, the
  proxy's `X-Forwarded-*` and `X-Forwarded-Prefix`). The bundled compose file
  starts uvicorn with `--forwarded-allow-ips` set to the project's own Docker
  network (never the sandbox's, never `*`; override with
  `CELMIS_FORWARDED_ALLOW_IPS`) and defaults `CELMIS_TRUST_PROXY` to `1`, so the
  rate limiter sees the real client instead of the proxy.
- **Sign-out also ends the identity provider's session** (OpenID Connect
  RP-Initiated Logout): the browser is sent to the provider's
  `end_session_endpoint` from its discovery document with `id_token_hint`,
  `client_id` and `post_logout_redirect_uri` (`<NEXTAUTH_URL>/login`, or
  `AUTH_OIDC_POST_LOGOUT_REDIRECT_URI`). Skipped for password, master and Google
  sign-in and for providers without an end-session endpoint.
- **PKCE `plain` is refused.** The MCP OAuth server accepted
  `code_challenge_method=plain`, whose challenge is the verifier. Only `S256` is
  accepted; anything else is `invalid_request`, and the discovery document
  advertises only `S256`.
- **`/api/capabilities` no longer names the version or edition to an anonymous
  caller**; they are returned to a signed-in one (the footer, the edition card).
  `scripts/deploy-on-server.sh` reads the version from the container instead.
- **Dependencies.** `urllib3` is floored at 2.8.0 (2.7.0: two HIGH advisories)
  and `msgpack` at 1.2.4 (1.1.2: DoS on untrusted data). npm in the image is
  12.2.1. osv-scanner is now compiled from its v2.7.0 tag with Go 1.27.3: every
  published release is built with Go 1.27.0, whose standard library has
  advisories fixed in 1.27.2. `uv.lock` is regenerated, the image installs from
  it (`uv sync --frozen`, every file hash-checked), and CI runs `uv lock --check`.

### Upgrade notes

For whoever deploys this (a wrapper around the bundled compose file included):

- Set `PUBLIC_BASE_URL=https://<your host>` if TLS is terminated in front of the
  bundled Caddy; redirects and the MCP sign-in documents are built from it.
- Everyone is signed out once: sessions from before this release hold a
  month-long API token and no refresh credential, and are ended on first use.
  To also kill the old month-long tokens at once, rotate `CELMIS_JWT_SECRET`
  (`docs/KEY_ROTATION.md`); admin-issued MCP tokens are signed with the same
  secret unless `MCP_JWT_SECRET` is set separately, and would be invalidated too.
- With single sign-on, register `<NEXTAUTH_URL>/login` as a valid post-logout
  redirect URI of the Celmis client at the provider, or set
  `AUTH_OIDC_POST_LOGOUT_REDIRECT_URI`. Without it some providers show an error
  page after sign-out; the Celmis session is already ended either way.
- New variables, all optional: `CELMIS_CSP` (`enforce`), `CELMIS_WEB_SESSION_HOURS`
  (`24`), `CELMIS_ACCESS_TOKEN_TTL_SECONDS` (`3600`), `CELMIS_FORWARDED_ALLOW_IPS`
  (the project network), `CELMIS_TRUST_PROXY` (`1` in the bundled compose file),
  `AUTH_OIDC_POST_LOGOUT_REDIRECT_URI`. Pass them to BOTH `api` and `web` if you
  maintain your own compose file; the bundled one does.
- If a page misbehaves after the upgrade, `CELMIS_CSP=report-only` on `web` (and
  `api`) and a restart is the first thing to try.
- Anything that read `api_version` or `edition` from `/api/capabilities`
  without a token must send one, or read the version from the container.
- A scripted client that renewed its token with `POST /api/auth/refresh` must
  sign in again when the token expires (or use `refresh_token` from sign-in).
- Repositories indexed before this release have no cross-repository facts.
  They are reported in the review as "not checked" (never as "no consumers")
  until they are reindexed: use "Index all" or the reindex job. Nothing
  reindexes automatically. Incremental sync keeps facts current afterwards.
- `breaking_change_gate` is off everywhere. To make it block merges, enable it
  per repository (or workspace default) and mark `celmis/breaking-change` as a
  required status check in the branch protection (see `docs/REVIEW_SETTINGS.md`).
  A database migration adds the column; no manual step.

## [3.1.18] — 2026-11-03

### Added

- **Search in the repository list.** The Repositories page has a filter above
  "Your repositories": type any part of a name, the owner, the slug, an uploaded
  archive's name or the provider, words in any order, and the list narrows as
  you type, with "N of M" beside the field and a plain message when nothing
  matches. Escape clears it. It filters the list already loaded, so it adds no
  request.

### Fixed

- **The "Index all" button, its note and its notices are translated.** They
  were written into the page in English and showed in English in every
  language.

### Security

- **The breaking-change check names only its own tenant's code.** It looked
  for consumers of a changed symbol in every repository indexed on disk, and
  put their slugs, file paths and caller names into the pull-request comment
  and the workspace notification. Under `multi_tenant` that is every tenant's
  code. It now reads only the repositories bound to the pull request's
  workspace (none if the registry cannot be read), through the same
  `tenancy.within_workspace` filter the deprecation consumer scan now uses.
  `single_tenant` installations are unchanged.

## [3.1.17] — 2026-11-03

### Added

- **A new version of an uploaded repository.** A repository added from an
  archive can now be updated with a newer archive instead of being removed and
  added again: its name is unchanged, so every MCP token that names it (by name
  or by pattern), every share to another workspace, repo grant, project, chat
  and review setting keeps working with nothing re-issued. The new archive is
  unpacked with the same checks as the first upload and indexed in a staging
  area first; only then are the served files, graph and search index swapped in
  together. An archive that is not acceptable, does not index, or holds no code
  where the current version has some leaves the old version served and says why.
  What the old version had and the new one lacks cannot be found afterwards
  (symbols, graph and 1C data edges, the grep index, and generated notes of
  deleted files). Every version is recorded (number, time, who, file name, size,
  files, added/removed/changed); the repositories page shows `v<N>` and an
  "Upload new version" dialog with the history, upload progress and the result,
  and MCP answers print the version in the `idx:` line (`slug v3@abcd1234 …`).
  Routes: `GET /api/repos/{slug}/versions`, `POST …/versions/sessions`,
  `POST …/versions/sessions/{id}/complete` (queues the job),
  `GET …/versions/updates/{id}`; parts go to the existing
  `PUT /api/repos/upload/sessions/{id}/parts/{n}`. Same people as the first
  upload (the superadmin); anyone who cannot see the repository gets 404.

### Changed

- Admin > MCP tokens, "Issue token": the person and the workspace are now one
  searchable combobox each (type in the field, matches drop down under it; arrow
  keys, Enter, Escape and a click work; the chosen value shows in the field with a
  clear button). The person search waits for a pause in typing before asking the
  server. Workspaces are listed team workspaces first, then personal ones, A-Z, and
  can be found by name or slug.
- The repository lists of the form, the workspace's own and "Shared with us", have a
  tri-state "Select all" with an "N of M selected" counter, and a filter when the list
  is long. "Select all" acts on the rows the filter shows; for shared repositories it
  stops at the per-token limit and skips full shares. The "Shared with us" tab's
  workspace field is the same combobox.

### Fixed

- Deleting someone's personal workspace now sticks. Sign-in used to create it again
  on the person's next login, so it came back into the pickers. The delete leaves a
  marker (table `deleted_personal_workspaces`, migration `e2b7c4d9a1f3`); sign-in leaves
  a marked workspace deleted while the person belongs to another workspace. A person
  with no workspace at all still gets a personal one (and the marker is cleared), so
  nobody falls into the shared tenant.
- Creating or deleting a workspace refreshes every cached workspace list (the Users,
  Access requests and MCP tokens pickers kept offering a deleted workspace for up to
  30 seconds).
- `GET /api/admin/workspaces` (the workspace picker of the Users, Access requests and
  MCP tokens pages) no longer lists the personal workspace of an account that was
  erased or deactivated, and `POST /api/admin/mcp-tokens` and `/mcp-grants` answer
  404 for such a workspace. `?include_dead=true` lists them again. Each row now
  carries `kind` (`team` or `personal`).

## [3.1.15] — 2026-10-30

### Added

- A real PDF export of the dependency audit: `GET /api/deps/{run_id}/export?format=pdf`,
  generated server-side from the same report as the Word and markdown exports
  (title block, KPI cards, tables, severity colours, "Page X of Y", embedded
  Noto Sans so Cyrillic renders). Built with `fpdf2` (pure Python, no
  cairo/pango); the OFL fonts and their licence are in `src/docs/fonts/`.
  The dependencies page now downloads it with the same loading state as the
  Word button instead of calling `window.print()`, and a manual Ctrl+P hides
  the page's controls (`@media print`). New locale key `deps.exportPdf`.

### Changed

- The dependency-audit report is restructured and shared by all three formats
  (`src/deps/document.py` builds blocks, `src/docs/blocks.py` renders markdown).
  Order: summary, what to do now (fixable and unfixable vulnerabilities grouped
  across repositories), coverage (check statuses, `version_provenance`,
  `dropped_inapplicable`, not-checked repositories), findings per repository as
  tables (package, current, source pin/lock/resolved/range, fixed in, latest,
  severity, advisories) with the worst repository first, then appendices:
  outdated packages without a vulnerability (one compact table, capped at 250
  rows), range-hygiene and npm-chain notes, supply-chain hygiene.
- The Word export is no longer typed bullets and stripped markdown: real
  heading/list/table styles, tables with a repeating header row and fixed
  column widths, severity cell colours, a "Page X of Y" footer and document
  properties (`src/docs/docx_blocks.py`). Italic markers no longer leave a
  stray `_` behind. The documentation export's `to_docx_document` uses it too.

### Fixed

- Dependency audit accuracy. A range floor (`>=4.2`, `^8`) is no longer reported
  as the installed version: direct dependencies take the version from the
  nearest lock file, Python trees without a lock are resolved with
  `uv pip compile` for the repository's target Python, and a bare range is
  shown as a range (advisories hitting only its floor become a hygiene note).
  osv-scanner runs with `--no-resolve`. Finding rows are kept per package
  version. "Fixed in" comes from the affected range that contains the installed
  version, and advisories that do not apply to it are dropped and counted in the
  run summary. npm `fixAvailable` downgrades and `npm-chain-*` entries are no
  longer reported as fixes or vulnerabilities. Coverage no longer calls
  workspace members, Go (via OSV), pnpm/yarn locks or repositories without
  manifests "not checked". Gradle version catalogs are read.

## [3.1.13] — 2026-10-28

A question about 1C code gets the whole algorithm into its context, not one
function, and the graph knows which methods read and which write each register,
catalog and document. A 1C repository indexed before needs a reindex for the
data-flow edges; everything else works on the graph it has.

### Added

- 1C data flow in the code graph: READS and WRITES edges from a method to the registers, catalogs
  and documents its statements touch, each with the statement's line. Reads come from query tables
  (FROM/JOIN; a virtual table or a tabular section counts as its object) and manager calls; writes
  from register movements, record sets and objects written through a variable, and constants set.
  An object the configuration does not hold gets no edge and no placeholder node.
- `refs` takes `reads`, `writes` (method → objects) and `readers`, `writers` (object → methods); a
  file the caller may not see shows on neither end.
- Q&A on 1C code brings in the whole algorithm: a matched object or module is expanded into its
  methods, and the best methods' callees are followed within a character budget — their callers
  for a "what depends on it" question, the other writers and the readers of the same data for a
  data question.
- The one search-terms model call also names the question's intent (explain, trace, impact, data);
  a plain-array reply or a failed call still works.

### Changed

- The question's own words outweigh terms the model added, and a method matching several of them
  ranks higher. Repositories without 1C code are unchanged and still cost no model call.

## [3.1.12] — 2026-10-28

`read_symbol` and `refs` find a 1C method by the name a reader gives, short or
full. The graph is unchanged: a repository indexed by 3.1.10 needs no reindex.

### Fixed

- `read_symbol` and `refs` find a 1C method. A 1C symbol's name carries its container
  (`Documents.Acme.ObjectModule.Post`), and both tools looked up only the last segment as a whole
  name, so every 1C method answered "no symbol", with the missed name itself under "similar". The
  lookup now takes a dotted name whole first, then the last segment as a whole name or as the last
  segment of one: `Post` alone is every method of that name, the full name is that one method.

## [3.1.10] — 2026-10-28

1C:Enterprise code joins the graph and the Q&A: modules, methods, calls and
metadata objects with their synonyms are symbols, and a question in one
language reaches code named in another. The platform moves to Python 3.14 with
its dependencies brought up to date.

### Added

- 1C:Enterprise (BSL) in the code graph: `.bsl` modules and OneScript `.os` files. Procedures and
  functions (Russian or English keywords, `Async`/`Export`, compiler directives, the comment block
  above as the docstring) are symbols named `<Module>.<Method>`, where the module comes from the
  configuration dump's layout (Designer `Ext/` folders and EDT `src/` folders alike), so `find`,
  `outline` and `map` answer for a method, an object and `CommonModule.Method`. Calls inside a
  module, `CommonModule.Method(` and `Manager.Object.Method(` become `CALLS` edges; BSL names are
  matched case-insensitively. A repository indexed earlier gets this graph on its next full index.
- 1C metadata in the code graph: each object of a Designer configuration dump (`Catalogs/<Object>.xml`,
  documents, registers, reports, enums, subsystems ...) is a symbol `<Type>.<Object>` (kind
  `vendor.onec.<type>`) whose docstring holds its synonyms in every language of the file, plus its
  fields. `find` matches a synonym (what the users call the object), a module is linked to the
  object it belongs to, a method to each data object its code or query text names, and a subsystem
  to its content (`DEFINED_IN` / `REFERENCES`).

- Q&A (`ask`, the web chat) over a 1C repository matches the question's words
  against every symbol's name, docstring and signature — so a metadata
  object's synonyms too — as stems that ignore case endings and Russian /
  Ukrainian spelling, and, when a model is reachable, one short call restates
  them in the language of the repository's identifiers. The matched method
  bodies go first into the prompt as line-ranged excerpts. Rows are filtered by
  the asker's access before they are scored. A repository without 1C code is
  left to the tiers it had, with no model call added.
- `.bsl` modules are chunked one chunk per procedure or function.

### Changed

- Python 3.14 (images, CI, `requires-python`); 3.15 waits for tree-sitter
  wheels.
- Dependencies brought up to date: `cryptography` 50 (the 45 line carried
  thirteen advisories), `google-genai` 2, `cachetools` 7, `structlog` 26,
  `rich` 15, `unidiff` 1, newer floors for the rest; uv 0.13.6 and
  osv-scanner 2.7.0 in the images; `next` 16.4.3 and `motion` 14 in the web
  app. `mcp` stays below 2 (2.x removes the server API in use) and
  `tree-sitter` below 0.26 (it crashes the interpreter in the Vue extractor).
- The Q&A identifier targets accept identifiers in any script.

### Fixed

- `find` tokenises Cyrillic camelCase names (it gave them no tokens, so a Russian or Ukrainian
  identifier could not be found by part of its name).

## [3.1.9] — 2026-10-28

`grep` finds text in a large uploaded archive, and a lowercase pattern matches
non-ASCII text in any case.

### Fixed

- **`grep` over an uploaded archive timed out with no hits.** The unpacked tree
  was searched with `git grep --no-index`, which walks every path through the
  secret-file pathspecs before it reads a line; on an archive of some twenty
  thousand files that outlasted the 5 s git was given. A search index now sits
  beside the archive (never inside the tree): a git dir of intent-to-add
  entries, made when the archive is installed and, for an archive installed
  before, on the first search. `git grep` runs on it in work-tree mode, the
  first hit comes at once, and the archive's own `.gitignore`, the secret-file
  floor and the revision check hold as before; symlinks are skipped. If the
  index cannot be built the search falls back to `--no-index`.
- **`git grep` was given the rest of the call, not a fixed 5 s** (within 3–20 s).
- **A lowercase pattern did not match Cyrillic (or any non-ASCII) text in
  another case.** git ran under `LC_ALL=C`, where `-i` and `-w` work byte by
  byte; it now runs under `C.UTF-8`. Where that locale is missing git falls
  back to `C`, the old behaviour.

## [3.1.8] — 2026-10-28

An uploaded repository reaches the MCP tools and the people it is shared with, and an SSO
account that was made without an address takes the real one when the identity provider
starts sending it.

### Upgrade notes

- No migration and no new setting. Repositories uploaded as archives appear in `repos` and
  the other MCP tools of every token that may read them as soon as the new version runs.

### Fixed

- **An uploaded repository was invisible to MCP.** Every list of the repositories on disk
  looked for `.git`, and an archive is unpacked without one: the repository was indexed and
  shown as indexed on the web, yet missing from every MCP token, its owner's included, and a
  share of it answered its holder "no repositories you can read". An unpacked archive now
  counts as a checkout (the record written at upload tells it), and the readers take its
  files at its one revision, the SHA-256 of the archive: `grep` searches them with the
  secret-file floor and the archive's own `.gitignore`, a file is read only inside the
  unpacked tree, and the idx line reads `upload@<sha>`, `fresh` while that archive is the
  one indexed and `STALE` once a newer upload waits for its index.
- **An SSO stand-in address stayed forever.** A person whose first sign-in carried no
  address got the stand-in `sso-<subject>@<issuer host>` (3.1.6), and the account kept it
  after the directory filled the address in, so invites and shares addressed to the real
  mailbox missed them. On a later sign-in a trusted address (verified, or on a domain of
  `OIDC_TRUSTED_EMAIL_DOMAINS`) now replaces the stand-in of that same subject, together
  with a name that was only the stand-in's local part, and the change is in the audit log as
  `auth.oidc_address_set`. An address another account holds is never taken: the stand-in
  stays and the two accounts are not merged. A real address is never rewritten by a later
  token, as before.

## [3.1.6] — 2026-10-28

Company single sign-on lets in everyone the directory signs in: an operator can vouch for
the addresses of a directory that never marks them verified, and a token without an email
claim no longer stops the sign-in.

### Upgrade notes

- No migration. Nothing changes until you set one of the two new variables on the `api`
  service (both are passed through `docker-compose.yml`):
  - `OIDC_TRUSTED_EMAIL_DOMAINS=example.com,example.org` — addresses on these domains count
    as verified. Exact domains only: `sub.example.com` is not covered by `example.com`.
  - `OIDC_REQUIRE_VERIFIED_EMAIL=false` — trust every address the identity provider sends.
  Set them only for a directory where people cannot pick their own address; otherwise
  someone could register a colleague's address and sign in under it.

### Fixed

- **SSO refused every new person whose directory account was not marked
  `email_verified`.** Celmis accepts a new SSO identity only with a verified address, so
  that nobody can claim somebody else's address before its owner signs in. Many company
  directories never set the flag at all: everyone there was refused with a 403
  (`unverified-email-signup` in the audit log) and the sign-in page said only "could not
  sign in with SSO". An address is now trusted when the IdP verified it, when its domain
  is in `OIDC_TRUSTED_EMAIL_DOMAINS`, or when `OIDC_REQUIRE_VERIFIED_EMAIL=false`; the same
  rule decides linking an existing account and redeeming the invites addressed to it.
- **A token without an `email` claim was a 401.** The address is now the
  `preferred_username` when it looks like one, and otherwise a stand-in
  `sso-<subject>@<issuer host>`. A stand-in names no mailbox: it creates the account but
  never links an existing one or redeems an invite. The person is found by issuer and
  subject from then on, as before.

## [3.1.4] — 2026-10-27

`grep` now reaches every repository you can read: it searches 41 per call and its cursor
walks on into the next 41, and every cut line says it is a cut of the call, not the size of
the index.

### Upgrade notes

- No migration. A `grep` cursor issued by 3.1.3 is not accepted by 3.1.4 (it is now bound to
  the user and workspace); the call answers with page 1 and a note, so an agent that holds
  one simply starts over.
- Plugin users get the updated `celmis-search` skill text with the next plugin update.

### Changed

- **`grep` searches every repository you can read, 41 per page.** It searched at most 10
  repositories per call and answered `searched 10 of 39 repos; pass repo= to target one`;
  its cursor only paged hits inside those 10, so the rest were reachable one by one with
  `repo=`. An agent read the line as "the index covers 10 of 39 repositories" and gave up on
  Celmis. The per-call cap is now one shared number, `MAX_REPOS_PER_CALL = 41`, and when
  more repositories are readable the cursor continues first through the hits left in the
  batch and then into the next 41 repositories. The answer says so in words:
  `searched repositories 1-41 of 120 (a cut of this call, not the index); cursor=<next> continues with the
  next 41; repo= targets one`, and so does the tool description. The cursor stays tamper-safe
  (query hash, revision digest, and for later batches the batch start with a digest of the
  repositories before it); a repository that appeared, vanished or was re-indexed between
  pages is reported and the walk restarts from page 1. `find` and `search_symbols` keep
  one ranking over all repositories, so they only say `(a cut of this call, not the index)` in their cut line.
  A repository without an index yet is named (`N of these have no index yet`), repositories
  that hit the 5 s `git grep` timeout or the 15 s call deadline are named too, the grep
  cursor is bound to the user and workspace, and a stale cursor in a later part says it
  shows the first page of that part.
  `ask` stays at 8 repositories (it is paid).

## [3.1.3] — 2026-10-26

A review whose model is down now waits for it instead of failing, the **Connect** page
walks a first-time user to a working MCP connection, and a refused MCP token is answered in
words instead of a JSON parse error.

### Upgrade notes

- One migration (`c8d3a5f1b762`) adds the `deferred` state to the job queue. It runs when
  the API starts, as every migration does; back up the database first, as for any upgrade.
- New settings, all optional with defaults (`.env.example`, `docs/REVIEW_SETTINGS.md`):
  `CELMIS_REVIEW_MODEL_PREFLIGHT` (`on`), `CELMIS_REVIEW_MODEL_PREFLIGHT_TIMEOUT_SECONDS`
  (20), `CELMIS_REVIEW_DEFER_CHECK_SECONDS` (60), `CELMIS_REVIEW_DEFER_MAX_HOURS` (24) and
  `MCP_OAUTH_ISSUER` (empty: derived from the proxy's forwarded headers and
  `PUBLIC_BASE_URL`).
- The bundled Caddyfiles now send `X-Forwarded-Prefix`; restart the proxy
  (`docker compose restart caddy`) after the upgrade so it reads the new file.

The **Connect** page walks a person who has never connected an agent to a working
connection, in all sixteen languages, from what went wrong when someone did it for real.
The token step follows the install: with self-service on it links to the token settings;
with it off it gives a request to send, with the workspace's name filled in, and a
superadmin sees how to issue the token (developer profile, read-only, "Shared with us").
When the page cannot ask who issues tokens it says so and offers both, rather than
deciding.
A token made with "Allow changes" ticked does not work with the plugin, and the guide says
so before the 403 does. The plugin steps name both ways to install (inside Claude Code, from
a terminal), say that the marketplace comes first (Discover finds nothing before it) and that
installing from a terminal does not ask for the address and token (the `/plugin` menu may
not either): `/plugin configure celmis-code@celmis` does, in a masked field, and is the only
entry the page recommends. A list of four mistakes (a token inside
`${...}` or in any shell command, several lines pasted at once, `claude mcp add` next to the
plugin, a token in a chat) and a troubleshooting section with nine symptoms, each with what
it means and what to do, close the page: `bad substitution`, an empty Discover, no prompt
after install, `Failed to save configuration`, the refused token that shows as `JSON Parse
error` with an Authenticate button, 403, a missing shared repository, `repo not found`, an
address that does not connect. A token that was shown anywhere is revoked at once by its
owner on the MCP settings page, without waiting for the administrator. Restarting is explained
for the terminal and for VS Code.

### Added

- **A review waits for its model instead of failing.** Before a queued review starts,
  Celmis sends one tiny request through the review's own LLM client (cached 60 s when it
  answered, 15 s when it did not). When the model cannot be reached (provider down or
  timing out, rate-limited, no or invalid key, unknown model, exhausted budget or quota)
  nothing is posted to the pull request, the run is **deferred** with a short reason and the
  job moves to a durable deferred list (`sync_jobs.status = 'deferred'`, migration
  `c8d3a5f1b762`) without using an attempt. If every agent fails for such a reason in the
  middle of a review, the review is postponed the same way and a placeholder already posted
  is edited to say so, in the review language. The worker checks the list at startup and
  every `CELMIS_REVIEW_DEFER_CHECK_SECONDS` (60), probes once per workspace and set of
  models, releases the oldest first and backs off 1, 2, 5, 10, 15 minutes; it is safe with
  several workers. After `CELMIS_REVIEW_DEFER_MAX_HOURS` (24) the job dies, the run fails,
  the placeholder says the review was not done and one ERROR is logged. The Jobs page and the
  review run views show the waiting state with **Retry now** for workspace owners and admins,
  in all sixteen languages. `CELMIS_REVIEW_MODEL_PREFLIGHT=off` skips the preflight. The
  synchronous trigger, the CLI and the inline fallback cannot queue and fail at once with
  the same reason. A waiting review can be cancelled from the Jobs page (the run is
  closed and the placeholder rewritten); a review parked before any comment existed leaves
  one short "Review not done" note when it gives up; a manual review request for a waiting
  pull request says it is waiting for the model; the pull request view refreshes itself
  while a review waits; a 429 on the probe no longer postpones a review; causes that need a
  person (key, model name, budget) send one `review_model_blocked` notification per job.
  See `docs/REVIEW_SETTINGS.md`.

### Changed

- **The MCP settings page no longer puts the issued token in the `claude mcp add` command.**
  The command names `CELMIS_MCP_TOKEN`; a line of its own, `read -rs CELMIS_MCP_TOKEN &&
  export CELMIS_MCP_TOKEN`, fills the variable without echoing the token, so it is not typed
  into a shell command and left in its history. The note says the shell expands the name
  before Claude Code runs, so the value, not the name, is saved. The same line is on the
  Connect page's by-hand route. The page links to the Connect guide. The JSON snippet, a
  file, still carries the token.
- **Project token card (Projects).** The project token card no longer writes the issued token into the `claude mcp add` command: the token is shown once in its own field and the command names `${CELMIS_MCP_TOKEN}`, filled with `read -rs` as in the connection guide; its copy buttons also work over plain HTTP.
- **The plugin README and `docs/MCP_DEV.md` say the same.** The plugin's `userConfig` is
  asked for by `/plugin configure`, not by the install; the clipboard one-liner for a person
  is gone, and `--values-stdin` is described for provisioning scripts only. Each command is
  in a block of its own, and the troubleshooting table lives in the README alone;
  `docs/MCP_DEV.md` points to it.

### Fixed

- **A refused MCP token is now answered in words, and sign-in discovery works behind the
  bundled proxy.** A wrong or revoked token used to end in `JSON Parse error: Unrecognized
  token '<'` and an Authenticate button that cannot help. Two things caused it. The 401
  pointed `resource_metadata` at a made-up host (the JWT audience), and the discovery
  documents named `http://api:8000/mcp`: behind the TLS proxy the API saw neither the public
  `https` scheme nor the `/backend` prefix. The client then fell back to
  `/.well-known/oauth-*` on the web host, where the web app redirected to `/login` and the
  client read an HTML page as JSON. Now:
  - The 401 carries `error="invalid_token"`, a plain `error_description` ("Authentication
    required: add your Celmis token as an `Authorization: Bearer` header" with no token;
    "The token was not accepted: it is unknown, revoked or expired" with one, followed by
    where to get a new one, which follows the install's self-service setting), a JSON body
    and `Cache-Control: no-store`, and a `resource_metadata` that is the public `https`
    address of that endpoint's own document (`/mcp` and `/mcp/dev`). A token that never
    existed and one that was revoked get the same words. `403 insufficient_scope` keeps its
    text and gets the same pointer.
  - The protected-resource and authorization-server documents (and the new
    `/.well-known/oauth-protected-resource/mcp`) carry the public address the client used.
    The host and scheme come from `X-Forwarded-Host` / `X-Forwarded-Proto` / `Host`. With
    `PUBLIC_BASE_URL` set, a host is only named when the MCP endpoint would serve it
    (localhost, the `PUBLIC_BASE_URL` host, `MCP_ALLOWED_HOSTS`); without `PUBLIC_BASE_URL` and
    without a declared host (an install that has not been configured yet, where the MCP
    endpoint itself answers 421) the server hands the caller back the host and scheme it sent.
    The prefix comes from `X-Forwarded-Prefix`, else `/backend` for a proxied request on the
    `PUBLIC_BASE_URL` host. New and optional: `MCP_OAUTH_ISSUER` (the full public base, checked
    like the other parts: scheme, host, and a prefix of plain path segments) overrides the
    derivation. The JWT audience and issuer checks are unchanged. `service_documentation` of
    the authorization server document is now a bare URL; the sentence that used to follow it
    is in a separate `note` member.
  - The web app serves `/.well-known/oauth-protected-resource` and
    `/.well-known/oauth-authorization-server` by forwarding them to the API at run time, and
    answers any other `/.well-known/*` (and the bare `/.well-known`) with a JSON 404. None of
    them redirects to `/login` any more or answers HTML. (A trailing slash is still normalised
    by Next with a 308 to the path without it, which then gets the same JSON.)
  - Celmis does not sign MCP clients in through a browser: registration needs a signed-in
    workspace admin and the consent step needs a bearer header. A client that presses
    Authenticate (or is sent to register with a refused token) now gets the OAuth error
    `access_denied` with "Celmis does not sign MCP clients in through the browser, so
    Authenticate cannot help. Connect with a Celmis token instead", and shows that instead of
    a parse error. Nothing is opened up: registration still needs an admin.
  - The Connect page's troubleshooting entry (all sixteen languages), the plugin README and
    `docs/MCP_DEV.md` describe the new messages and keep a note that an older server still
    shows the parse error.

  **Upgrade note:** the bundled Caddyfiles (`deploy/Caddyfile`, `deploy/hetzner/Caddyfile`,
  `deploy/oracle/Caddyfile.http`) now send `X-Forwarded-Prefix: /backend` to the API. Restart
  the proxy after the upgrade (`docker compose restart caddy`; a file bind-mounted into a
  container can keep the old content after an update, so a reload may not see it); without it the prefix is still inferred for an install whose
  `PUBLIC_BASE_URL` is set, and `MCP_OAUTH_ISSUER` covers any other layout.

  **TLS in front of the bundled proxy:** if a TLS terminator of your own (a load balancer, a
  tunnel) sits in front of the bundled Caddy, Caddy sees plain `http` and reports it. The
  scheme is corrected only for the host of an `https://` `PUBLIC_BASE_URL`; a host declared
  only in `MCP_ALLOWED_HOSTS` is named `http://` in the sign-in documents and the 401. Set
  `PUBLIC_BASE_URL=https://your.host` or `MCP_OAUTH_ISSUER=https://your.host/backend`. The
  421 message, `.env.example`, `docs/MCP_DEV.md` and the API log (`mcp_public_base_plain_http`)
  say so.
- **The MCP settings page lost the dark theme when it loaded.** The server address was read
  from `window` while rendering, so the server and the first browser render disagreed, React
  rebuilt the page from the root and the theme class on `<html>` was lost. The address now
  comes from a store that has a value for each side. The Connect page does the same.

## [3.1.1] — 2026-10-22

A review now tells the pull request only what reaches it. A finding below the comment level is
stored for the web app and is not counted, listed or hinted at in the summary or the
description, and a review with nothing at or above the level approves. The closing comment and
the inline comments are short: the problem, the reason, the fix. Every sentence a person reads,
the "why" line included, is in the review language, with one cheap check that has a comment in
the wrong language written again. The web app starts in the browser's language and follows the
system's theme. The web image moves to Next.js 16.4.2, which closes two critical advisories.

### Upgrade notes

- **Deploy the server and the web image.** There is no migration and no new setting.
- **The comment level now decides the verdict.** A review whose findings are all below
  `comment_min_severity` approves where it used to comment, and under a "critical only" level
  errors no longer request changes. A repository that wants warnings to hold a pull request
  back sets the level to `warning`.
- **The language check can add one model call to a review**, only when a comment fails it,
  booked under `review_language` in the run's usage.

### Security

- **Next.js 16.4.0 → 16.4.2** (and React 19.3.1). 16.0.0–16.4.0 are affected by two critical
  advisories, unauthenticated remote code execution in the image optimisation API with SVG
  files (GHSA-2464-fhr4-w9xw) and in `use cache` functions returning typed arrays
  (GHSA-673q-mjm6-r5xr), and by a denial of service through Server Actions; `next build`
  refuses to run on the old version. The lockfile's other packages are refreshed within their
  ranges, which clears the build-time advisories as well. One remains, `braces` under the
  ESLint plugin, which is build-time only and has no fixed release yet.

### Changed

- **A finding below the comment level is never mentioned on the pull request.** The level
  (`comment_min_severity`) only kept such findings out of the inline comments; the summary
  and the description still counted them ("1 warning" with nothing to read), and they still
  turned an approval into a comment. Now the counts, the breakdown, the verdict and the
  description are computed from the findings at or above the level, and the others are
  stored for the web app and nothing else. A review with nothing at or above the level is an
  approval, and the provider approves the pull request as it does for a clean review.
  What forbids an approval still does: a failed critical agent, a blocking compliance
  finding (even below the level — it is named in one short line), an incomplete review, an
  installation that has approvals switched off; the comment says in one line why it did not
  approve. Under a "critical only" level, three errors no longer request changes: they are
  below the level.
- **The closing comment is short.** One verdict line, then only what the author can act on:
  the number of inline comments, the findings that did not fit under the per-review cap, and
  one line with the two commands that matter (`start-review`, `help`) and a link to the
  settings. An approval is a heading and one line. The analysis time, agent names, token
  counts, the `<details>` blocks, the "powered by" footer and the long command guide are gone
  from this layout. The `classic` layout (`completed_comment`) keeps its shape but counts and lists only findings at or above the level. English and Ukrainian are in step.
  The wording of the pointer comment a provider posts next to its approval follows the same
  rule.

- **A comment is the problem, the reason and the fix, and nothing around them.** The finders
  are asked for a title that is one line stating the problem, at most two short sentences of
  body that do not repeat the reason, and the concrete fix (with code when there is code); no
  preamble, no retelling of the code, no hedging, no advice that fits any code. The same goes
  for the Claude Code engine, the overview (two or three sentences, a file line of at most
  twelve words) and the answers to `@celmis` questions. In the comment itself: an empty body
  leaves no "(no details)" line, the fix has one label ("Fix", for replacement code or for a
  hint that stands alone; a hint that comes with code is the "Hint" block after it), and a
  finding that could not be anchored keeps its reason in the summary's list. A merge of several
  agents' findings on one line keeps the two most severe reasons instead of all of them. The
  footer (`agent`, `rule`, `confidence`) is unchanged: the benchmark harness reads it.
- **The words the bot adds around a model's sentences follow the review language.** The "Why",
  "Fix" and "Hint" labels, the sentence a merged comment gets ("Also at lines 3, 9."), the note
  under a performance finding whose severity was lowered and the labels of a compliance verdict
  were English literals in the code; they are in the message catalogue now (English and
  Ukrainian, in step). A language with no catalogue still gets the English labels.
- **The Claude Code engine and the PR overview use the repository's language.** The engine
  took the workspace's alone and the overview the repository's alone, so a repository that
  chose Ukrainian got an English review from one and a workspace that chose it an English
  overview from the other. Both now use the repository's, else the workspace's, and the
  overview knows every language the setting offers, not fourteen.
- **A review in a language without a message catalogue is still written in it.** The model is
  told the real language (Polish, Bulgarian, ...); the chat answer used to be asked for in the
  catalogue's language, so a Polish repository got English answers.
- **The missing-test gate reads Ukrainian.** The gate that refuses a "no test covers this"
  complaint matched English sentences only, so the moment a model obeyed the language setting
  its complaints about tests were posted. The Ukrainian shapes are narrow on purpose (a test
  noun in one of its case forms, never the bare stem).

- **The web app starts in the browser's language and the system's theme.** With no saved
  choice, the language is the first of the browser's preferred languages that the interface has
  a dictionary for (`uk-UA`, `pt-BR`, `zh-TW` and the like count as their base language), and
  English when none does. It is decided on the server from `Accept-Language`, so the first HTML
  is already in that language; where a proxy strips the header, the page asks
  `navigator.languages` once instead. The detected language is not saved: only the language
  switcher writes the `locale` cookie, so changing the browser's language later still takes
  effect. A `locale` cookie that is not one of the sixteen languages is ignored instead of
  being put into `<html lang>`.
- **The theme follows the system while the page is open.** It already did on load; now a change
  of the system's light/dark setting is applied without a reload, and a choice made with the
  toggle in another tab is picked up too. A saved choice still wins over the system, and
  blocked browser storage no longer makes a dark system open light.

### Fixed

- **The "why" sentence could come back in English in a review written in another language.**
  The language instruction named titles, bodies and suggestions and not the `reasoning` field
  that opens every finding; a model reads that field as the first line of a scratchpad, the
  prompt's examples for it are English, and the instruction came before the output format, so
  the examples were the last thing it read. Now the instruction names every field a person
  reads (the reason included, as "part of the comment, not a scratchpad"), says that the
  examples show the shape of a sentence and not its language, comes after the output format
  and is repeated as the last line of the user turn. The performance agent's `input_size`,
  which a program reads, stays English.
- **A comment still in the wrong language is written again, once.** After the findings are
  final, the text of the comments that will be posted is checked with a cheap deterministic
  test (a sentence in the wrong script; for Latin-script languages, a sentence made of
  English function words). What fails goes to one batched rewrite call (a "Language check"
  stage in the run, booked under `review_language`). A finding is never dropped for its
  language, one a program proved (its title feeds the issue fingerprint) is never touched,
  a rewrite that lost a piece of code or is still in the wrong language is not used, and a
  failed call leaves the review as it was. It cannot tell Ukrainian from Russian, and it is
  best-effort for Latin-script languages.
- **The sentences a program writes into a finding are in the review language.** A structural
  rule ("Empty except clause…"), an undefined class constant, a dependency advisory, a
  breaking-change notice and the title of a compliance finding were English templates under
  an otherwise Ukrainian comment. Each finding now records its template, and the comment, the
  summary list and the folded list of comments a provider refused are written from the
  translation (Ukrainian has one; any other language shows the English, as the rest of the
  bot's fixed text does). The stored finding and its fingerprint stay English. The same
  change closes a hole in the language check above: a breaking-change or compliance finding,
  which is not "proven", could be sent to the model to be rewritten, its title included, and a
  title the model words differently on the next push is a new issue.
- **The notice about a stage that did not run is in the review language, and counts what
  the comment shows.** "PARTIAL REVIEW — … their 3 comments are below" came in English in a
  Ukrainian review and counted findings under the comment level that the comment never lists.
  The notice, the reasons it gives (the provider's quota, a rejected key, …), the
  "thinner than a full review" note and the "ADJUSTED" lines come from the message catalogue
  now; the English is word for word what it was, and the run record keeps its English
  sentences.
- **The other places that counted every finding now count what the pull request is told.**
  The requirements checklist no longer names a gap that sits under the comment level, the
  notification sent to a channel no longer reports "3 warn" under an approval, and the list of
  earlier issues found fixed leaves out the ones under the level.
- **"…and N more" no longer promises inline comments.** Under the per-review cap the summary
  said "…and 3 more in the inline comments" next to "6 over the 2-comment limit"; the line now
  only counts, and the cap line says where the rest went.
- **A language the browser asks for is on the first screen.** Only English and Ukrainian are in
  the page's bundle, so a German browser got `lang="de"` around English text until the
  dictionary downloaded. The server now loads the dictionary of the language it detected and
  hands it to the page. The hint under the comment level in the review settings, in all sixteen
  languages, no longer says that findings under it are still counted in the summary.

## [3.1.0] — 2026-10-22

A workspace can share one repository with one other workspace for research: for a fixed
time, with paths hidden, a ceiling on how many people may read it, and questions off unless
the owner turns them on. The superadmin names the share on the developer tokens of the
few people of the receiving workspace who should have it, and everybody else in that workspace
gets the answer they get for a repository that does not exist. Making a share and giving
more of one are enterprise features; everything that keeps a share safe is in every build.
The release also stops `refs` and `map` from giving away names that only a hidden file
defines, in every repository and not only in shared ones, and reads the deny patterns of a
share the way they were meant.

### Upgrade notes

- **Run the database migration** (`alembic upgrade head`; one revision, `017a06ecb85d`).
  It adds one table (`repo_shares`) and two nullable columns (`mcp_tokens.shared_repos`,
  `mcp_call_log.shares`). It is additive and can be run twice. There is no new setting. An
  installation that shares nothing behaves as it did.
- **Making a share needs a licence that grants `sharing`.** The claim is signed into the
  licence, so an installation that already has one does not gain it by upgrading: whoever
  holds the signing key re-issues the licence with `sharing` among its features (for
  example `scripts/ee_mint_license.py --features sso,analytics,sharing`) and the customer
  enters it as before; the licensed routes are mounted as soon as it is. This project does not
  ship, generate or hold a signing key. Until then 3.1.0 deploys and runs, and no share can
  be made. Narrowing, blocking a person, revoking, reading the usage and putting a share on
  a token stay in the community edition, and a licence that lapses or is removed ends no
  share that exists: each runs to its own end or until its owner revokes it.
- **Questions over a shared repository are off.** `allow_ask` is false on every share until
  its owner turns it on, because a question sends excerpts of the owner's code to the
  receiving workspace's language-model provider, on that workspace's budget.
- **This release needs a server deploy** (and the web image, for the new pages). The Claude
  Code plugin and `celmis-pack` are unchanged apart from the version they report.
- **Rolling back:** `UPDATE repo_shares SET revoked_at = now(), revoked_by = 'operator',
  revoke_reason = 'superadmin' WHERE revoked_at IS NULL` ends every share from the next call
  on. `alembic downgrade -1` then removes the table and the columns; the previous release
  ignores them, so a token that carried shares simply loses them and keeps its own
  repositories.
- **Write deny patterns from the root of the repository.** A pattern that begins with `/`
  or `./` (the way a `.gitignore` is written) matches nothing in an access rule. 3.1.0 reads
  such a pattern as meant where a share applies it (the share's own list and the owner's
  rules for the shared repository, see *Security*); in the rules you set for a workspace's
  own reading of its repositories the matcher is unchanged, so write `secrets/**` there, not
  `/secrets/**`.

### Added

- **Share a repository with another workspace for research.** An owner or admin of the
  workspace that holds a repository shares it with one other workspace of the installation
  (`POST /api/sharing-grants`, enterprise): for a fixed time (30 days unless said, at most
  `CELMIS_MCP_TOKEN_MAX_DAYS`), with extra hidden paths, a ceiling of 1 to 25 people (5
  unless said), and questions off. Reading only: no review, no write, no webhook, no web
  page, no team rule of the receiving workspace and no REST call ever reaches the
  repository. Only a repository registered in the owner's own workspace can be shared, so a
  share cannot be passed on, and neither side can be the built-in `default` workspace.
  There is one running share per owner, receiver and repository.
- **Pick the receiving workspace from a list.** The "Share a repository" dialog (enterprise)
  lists the installation's other workspaces by name (`GET /api/sharing-grants/workspaces`),
  because the admin of the owner workspace is usually not a member of the one that should
  receive the share. Never the owner itself and never the built-in `default` workspace; for the
  people who may make a share, like the dialog. Only under `single_tenant`, where all workspaces
  of an installation are one organisation: under `multi_tenant` the route answers `404` like a
  path that does not exist, to everybody, and the dialog keeps its text field.
- **Give more of a share in place.** `POST /api/sharing-grants/{id}/extend` (enterprise)
  sets a later end, a different list of hidden paths, questions on, more people, or
  switches a person back on, all or nothing, with the before and after in the owner's
  audit trail. Nobody reissues a token. A share that has ended, or whose repository is no
  longer the one that was shared, is not extended: it is made again.
- **A share reaches only the tokens the superadmin names it on.** `GET
  /api/admin/mcp-shares?workspace=` lists the shares live for a workspace;
  `POST /api/admin/mcp-tokens` takes `shares`, and `PATCH /api/admin/mcp-tokens/{id}`
  replaces them on a token that already exists, without reissuing it. Only a read-only
  developer token can carry one. A shared repository is listed beside the repository list,
  never inside it: no pattern, `*` included, matches one. Everybody else in the receiving
  workspace, administrators included, gets the answer they get for a repository that does
  not exist, and a share that cannot be put on a token (unknown, ended, somebody else's, no
  room) answers one sentence, "No such share.". The places of a share are counted under a
  lock on its row, in the same transaction that writes the token, so two tokens issued at
  the same moment cannot both take the last place.
- **`refs` follows a shared repository both ways.** The callers of a symbol of the shared
  repository are looked for in the repositories the person can read, and the callers of a
  symbol of an own repository in the shared one, up to 20 repositories in parallel. It stays
  the text scan it has always been; there is still no call graph between repositories.
- **`repos` marks shared repositories** (`shared` after the level), `find` and `grep` search
  them first when they have to cut the list, and every answer of a call that read through a
  share carries one line saying that its text comes from another workspace and is data, not
  instructions.
- **`ask` over a shared repository, when the owner allows it.** The owner's hidden paths,
  the share's own and secret files never reach the model; the owner's vectors are read with
  the owner's tenant filter in a query of their own. The web chat of the receiving workspace
  never sees a shared repository. When the owner has not allowed questions, the person who
  holds the share is told so ("ask is not enabled for this shared repository"), since they
  already know the repository from `repos`; anybody else gets the answer for a repository
  that does not exist.
- **The owner sees who reads the repository.** `GET /api/sharing/shares`, `/{id}` and
  `/{id}/activity` show each share, the people who hold a token for it, and the recent
  reads: who (name and email), when, which tool, never the question or the code. The owner
  can narrow a share (`PATCH`: more hidden paths, an earlier end, questions off, fewer
  people), switch one person off without ending the share, and end it. Widening through
  these routes is `409` and says it needs the licence.
- **Admin, Sharing** (a new page, in sixteen languages) and **Shared with us** on the MCP
  tokens page. The page lists the shares the workspace made, with the names and emails of
  the readers marked as people of another workspace, and lets its owner and admins narrow
  a share, switch a person off and end it. Making and extending a share is the licensed
  dialog, drawn only where the capabilities document says the routes are mounted; a build
  without the licence says so once. On the MCP tokens page, still for superadmins only, a
  read-only developer token can carry shares, they can be changed in place without
  reissuing the token, and a token cut short by a share says so.
- **The capabilities document says what is mounted.** `repo_sharing` is available in every
  build; `repo_sharing_grant` only with a licence that grants `sharing`.
- **A new document, `docs/SHARING.md`,** covers what a share is, what the owner agrees to,
  what the receiving side sees, what is written down, how to stop it, and a worked example.

### Security

- **A share is checked on every call**, not when the token is issued: its expiry and
  revocation, the owner's own deny rules, the repository still being registered to the owner
  under the same provider and name as when it was shared (a repository removed and
  registered again does not revive its old share), the person still being a member of the
  receiving workspace and not switched off. A share whose lists cannot be read is refused.
  Removing or purging the repository, deleting either workspace, or deleting the account
  whose personal workspace it was ends its shares and writes `sharing.auto_revoked`.
- **`refs` no longer reports symbols that only a hidden file defines.** It looked a name up in
  the whole graph, so a name defined only in a file the caller may not list (a deny rule, a
  secret file, a share's hidden path) answered "callers: 0", while a name that is nowhere
  answered "no symbol": a probe for which names a hidden file defines. Both now answer
  alike. This applies to every repository, not only shared ones.
- **`map` no longer prints names from hidden files.** It named the most used symbols of each
  directory from every file in it, so `top: helper` could give away `helper` of a file that
  was hidden. It now names symbols of the files the caller may list. This applies to every
  repository.
- **A deny pattern written from the root of the repository hides what it says.** The
  matcher compares patterns with paths that have no leading `/` or `./`, so `/secrets/**`,
  `./secrets/**` and `src/**/` matched nothing, and an owner who saw no error believed the
  directory hidden. A share's own list is now written down in the form the matcher reads
  (leading `/` or `./` dropped, `src/**/` read as the directory and everything under it,
  a pattern that is only the root as the whole repository), and the owner's deny rules are
  read the same way every time a share applies them, so a row written earlier or by hand
  hides the same. Patterns never hide less than they did.
- **Question answering over a shared repository** reads the owner's vectors with the owner's
  tenant filter in a query of its own; the receiving workspace's vectors keep theirs. The
  language-model provider and the budget are the receiving workspace's, which is why
  questions are off by default. The audit line of such a question, which the receiving
  workspace's administrators read, lists the files of a shared repository as one entry
  with their number, never as slugs and paths.
- **A token never searches the whole installation.** Q&A started from a token held by a
  global administrator used the installation-wide vector scope; it now uses the tenant scope
  of the workspace that holds the data, like every other token. What it keeps on its own
  repositories is the notes that carry no tenant (written before notes were stamped, or by
  the built-in `default` workspace, which is never stamped), so an upgrade does not empty
  the vault part of its answers; a note stamped for another workspace is never read, and a
  shared repository is always read under its owner's tenant alone.
- **Raw graph queries refuse a shared repository** (they cannot filter by path).
- **The receiving workspace's logs never name the repository or its owner.** The call log
  keeps the ids of the shares a call read, which only whoever issues tokens sees expanded;
  the action audit page shows only how many shared repositories a token has. What happens
  to a share is written to the owner's audit trail (`sharing.created`, `sharing.extended`,
  `sharing.narrowed`, `sharing.revoked`, `sharing.token_attached`, `sharing.token_detached`,
  `sharing.auto_revoked`).

### Changed

- **Making a share is licensed; everything that makes one safer is not.** `sharing` joins
  `sso` and `analytics` as a licence claim (`KNOWN_FEATURES`, in `src/ee/license.py` and in
  `scripts/ee_mint_license.py`). An older build given a licence that names `sharing` ignores
  the claim it does not know. `ee/README.md`, `LICENSING.md`, `docs/MCP_DEV.md`,
  `docs/CODEBASE.md` (a library of packs shared across workspaces stays a separate, later
  idea), `docs/ROLES_AND_ACCESS.md` and `docs/mcp-access.md` describe it.
- **The call log has a `shares` column** (ids only), and `mcp.token_issued` carries
  `shared_repos`, a count.

## [3.0.2] — 2026-10-21

The Claude Code plugin keeps its address and token as plugin options instead of
environment variables, and the server reads files, notes and links more carefully:
every reader withholds secret files, links and hard links, `ask` and the documentation
pages stay inside their own repository, and removing a person revokes their MCP tokens.

### Upgrade notes

- **Plugin users run one command once.** The Claude Code plugin no longer reads
  `CELMIS_URL` and `CELMIS_TOKEN` from the environment. After updating it, run
  `/plugin configure celmis-code@celmis` in Claude Code, give the address the web
  app's Connect page shows and your token, and restart Claude Code. Until then the
  plugin's `celmis` server does not start (no `celmis` entry in `/mcp`, no Celmis
  tools) and the start-up note says the plugin is not configured. Afterwards remove
  the two `export` lines from your shell profile if nothing else reads them.
- **`celmis-pack` is unchanged**: it still reads its own `CELMIS_URL`,
  `CELMIS_PACK_TOKEN` and the keychain entries `celmis-pack-token` and
  `celmis-token`. A server entry you wrote yourself, with `headersHelper` and
  `bin/celmis-auth-header`, keeps working as before.
- **The address must be `https://`, and the plugin's entry cannot enforce it.** Claude
  Code has no option type that validates a scheme, so the entry sends the token to
  whatever address was saved. The start-up note warns when it is not https (localhost
  excepted) and the Grep nudge stays silent; the README says so.
- **This release needs a server deploy.** Besides the plugin it carries fixes to the
  server (see *Server* below): secret files, links and hard links are withheld by every
  reader (`ask`, the dev tools, ingest, the documentation pages, the review's prompts),
  `ask` and the documentation pages read only the notes of their own repository, removing
  a person from a workspace revokes their MCP tokens, `find` and `search_symbols` say
  when they cut the search, and `ask` gives up before the call timeout. There is no
  migration and no new setting.
- **Revoke by hand the MCP tokens of people removed from a workspace before 3.0.2.** The
  release revokes at the removal, not after the fact, and such a token would work again
  if its holder were re-added. Look through **Administration, MCP tokens** or let them
  expire. A person removed from a workspace from now on loses their tokens for it, and
  re-adding them does not bring a token back: issue a new one.
- **Some files you could read before are now withheld.** A file with a second hard link (a
  checkout made by `cp -al`, `rsync --link-dest` or a build cache) is refused under every
  name; copy it without sharing files (`cp -a`, `git clone --no-hardlinks`). A data file
  above 2 MiB is withheld (rename it to a source or prose extension, or accept the loss).
  A glob in `SECRET_PATH_GLOBS_EXTRA` now follows `.gitignore` rules (`config` and
  `**/secret.txt` reach the repository root, `config/` names a directory), so one that
  matched less before hides more. An uploaded folder or zip that still carries its
  `.git/` is ignored for that part instead of being refused.

### Changed

- **The Claude Code plugin keeps its address and token as plugin options.**
  `plugin.json` declares `userConfig`: `celmis_url` (the address the Connect page
  shows) and `celmis_token` (`sensitive`, so Claude Code stores it in the macOS
  Keychain, or in `~/.claude/.credentials.json` where there is no keychain, and in no
  settings file). `.mcp.json` expands them as `${user_config.celmis_url}/mcp/dev/` and
  `Authorization: Bearer ${user_config.celmis_token}`. Claude Code asks for both when
  the plugin is enabled; change them with `/plugin configure celmis-code@celmis` or,
  from a script, `claude plugin configure celmis-code@celmis --values-stdin`, which
  reads a JSON object on standard input so the token is not on a command line. The
  server keeps the name `celmis`, so the tools stay `mcp__plugin_celmis-code_celmis__*`.
  Before, the token had to be exported in the environment of the shell that starts
  Claude Code. A helper script was tried in its place and does not work for a plugin:
  Claude Code removes every variable with `TOKEN`, `SECRET`, `PASSWORD`, `KEY` or
  `AUTH` in its name from the environment of a plugin's or a project's `headersHelper`.
- **The plugin's hooks read the plugin's options.** Claude Code gives a hook every
  option as `CLAUDE_PLUGIN_OPTION_<KEY>`; the start-up note, the Grep nudge and the
  plain-http warning now look at `CLAUDE_PLUGIN_OPTION_CELMIS_URL` and
  `CLAUDE_PLUGIN_OPTION_CELMIS_TOKEN`, and nothing else, so they agree with whether the
  tools can connect. The token is only tested for being non-empty and is never printed
  or logged. When the plugin is not configured the note says to run
  `/plugin configure celmis-code@celmis`.
- **The web app's Connect page** (Codebase, Connect) describes the same flow: install
  the plugin, give Claude Code the address shown on the page and the token, change
  them later with `/plugin configure`. It no longer asks you to `export` the token. All
  sixteen languages are updated.
- **`bin/celmis-auth-header` is documented for your own server entry only**, where
  Claude Code runs the helper with your full environment. Its README example now quotes
  the path inside the JSON string, because a shell runs the command and a path with a
  space in it (`/Users/Ann Lee/...`) is otherwise two words. The plugin README,
  `docs/MCP_DEV.md` and `docs/CODEBASE.md` describe the new setup, a team roll-out
  (`pluginConfigs` is read from user and managed settings, not from a project) and
  troubleshooting (no tools yet, HTTP 401).
- **`scripts/dev_mcp_journey.py` follows the new manifest.** It expands the entry's
  `${user_config.KEY}` placeholders from the throwaway stack's address and a token
  issued for the run, instead of reading `headers.Authorization` as a literal.

### Server

- **`ask` hides secret files the way the other tools do.** The Q&A pipeline behind
  `ask` (and the web chat, which shares it) read a file by its path alone, so a
  `.env`, a key or a file under `secrets/` that the access rules did not name could
  be put into the question sent to the model and quoted or listed as a source. One
  check now decides, in one place (`src/security/secret_files.py`, `is_secret_path`),
  and the dev tools and the Q&A pipeline both use it: every way a file enters the
  pipeline (vault hits and notes, text search, the graph, the no-vault fallback, the
  code reader that opens the file) drops a secret path, symbols and callers included,
  and the reader also refuses a symlink or a data file whose content looks like a
  credential. It applies to owners and to every access level, and a secret file is
  absent from the answer, not reported as hidden. A directory named `secrets` is now
  skipped by the text search too.
- **Source code is no longer hidden for its name.** `credentials.*` now matches only
  data extensions (`.json`, `.yml`, `.toml`, `.ini`, `.txt`, `.csv`, `.xml`, `.env`,
  backup and template spellings, and the bare `credentials`); `src/auth/credentials.py`,
  `Credentials.java`, `credentials.ts`, `docs/credentials.md` are ordinary files again
  for the indexer, the code reader, `howto`, ingest, drift and `ask`. The directories
  `secret/` and `private_keys/` hide only what is not source code or prose (Go's
  `internal/secret/secret.go` is visible, `secret/prod.yml` is not); every name rule
  still applies below them.
- **Names are judged the way the disk reads them.** Case folding (`casefold`) plus NFKC
  replaces `lower()` for built-in globs, directories and operator globs, so
  `ſecrets.json`, `id_rſa`, `.pgpaß`, `Kubeconfig`, a fullwidth `.env` are all the
  secret they alias. On macOS 15 of 15 aliases found by brute force are now recognised
  (9 slipped through before).
- **The content sniff reads the whole file.** A `kind: Secret` document after 8 KiB of
  other manifests, a private key at the end of `notes.txt`, a PEM in `data/key.dat`, a
  service-account JSON behind a long preamble are found; every extension that is not
  source, prose, binary media or a lockfile is read (`.dat`, `.bak`, `.log`, `.cfg`, no
  extension). A data file above 2 MiB (`SNIFF_MAX_BYTES`) cannot be inspected and is
  withheld; lockfiles, source and media are exempt. Results are cached on path, size,
  mtime, ctime and inode, so a second walk of an unchanged repository reads nothing. The
  plain-text search and ranking behind `ask` (`text_search.iter_text_files`) ask the
  same question, and so does the `howto` source tracer.
- **A value that spans lines is withheld whole.** `mask_env_values` (used for
  `.env.example`-style files by the code reader, `howto` and the exploration agent)
  tracks quotes, PEM blocks, JSON/array blobs, `$( )`, heredocs, YAML block scalars and
  backslash continuations; continuation lines come out empty so line numbers still
  match. A value that never closes withholds the rest of the file; a line that is not an
  assignment is withheld unless it is a bare upper-case variable name.
- **Readers that mask look at the file they actually open.** The verdict is the
  strictest of the requested name, the resolved name and the content, so a link called
  `notes.txt` that reaches `.env.example` is no longer returned unmasked. A file that is
  itself a symlink, and a regular file with a second hard link, are refused by
  `safe_join` / `plain_file` (git never creates either).
- **Operator globs (`SECRET_PATH_GLOBS_EXTRA`) also hide the example env files**
  (`keys_only` names), and they reach `git grep` as case-insensitive pathspecs.
- **A path the system cannot resolve is a generic refusal.** An over-long name, a
  symlink loop or a NUL byte no longer raises an `OSError` whose message carries the
  clone's path on the server; every reader answers as for a missing file.
- **More credential stores are hidden:** the clone's own `.git/` (config with remote
  tokens, every object), `.dockerconfigjson`, `*.jceks`, `*.bks`, `keystore`, `.boto`,
  `.azure/accessTokens.json` (and the MSAL cache, service-principal file),
  `.config/gh/hosts.yml`, `local.settings.json`, `sftp-config.json`, `.ftpconfig`,
  `.yarnrc` / `.yarnrc.yml`, `settings-security.xml`, `.m2/settings.xml`,
  `.composer/auth.json`, and `auth.json` at the repository root only (a translation file
  `locales/en/auth.json` stays visible). Also Cloudflare Workers' `.dev.vars`, `rclone.conf`,
  `.databrickscfg`, `kaggle.json`, `.mylogin.cnf`, `.pg_service.conf`, `.smbcredentials`,
  Hugging Face's `token` (`.huggingface/token`, `.cache/huggingface/token`), an
  extensionless `secrets` file, `credentials.cnf` / `.config` / `.hcl` / `.tfrc`, Android's
  `keystore.properties` and `signing.properties`, Terraform's `.terraformrc`, an FTP
  `.ftppass`, the user-level `~/.gradle/gradle.properties`, and the CLI tokens of hcloud,
  doctl, ngrok, glab and gcloud. A project's `gradle.properties` and `.dev.vars.example`
  are shown like an example env file: names kept, values withheld. A WireGuard config is
  withheld by what it holds: a `PrivateKey` or `PresharedKey` line with a 44-character key
  in any data file, whatever the file is called (`wg0.conf` and its siblings are also
  denied by name).
- **A Kubernetes `Secret` and a service-account key are found however the file is
  written.** The sniff for `kind: Secret` was strict about spaces and line ends, so a
  manifest saved with Windows (CRLF) or classic Mac (lone CR) line ends, with a byte order
  mark, as UTF-16 or UTF-32 (with or without a BOM), indented (an item of a `List`, the
  shape of `kubectl get -o yaml`, a list entry), with a quoted key or value, with a YAML
  tag, in YAML flow style (`{kind: Secret}`), or `type: service_account` written as YAML,
  was read like any file. Data files are now read in all those spellings. Source code and
  prose are not read from disk for the sniff at all (they merely mention the words); the
  strict shapes (a private key, a bare `kind: Secret` at the start of a line, the JSON
  `"kind": "Secret"` and `"type": "service_account"`) hold them only where a caller passes
  the content to `classify(rel, data)`: the knowledge ingest and the `howto` tracer. So a
  TypeScript `kind: "Secret";`, `kind: SecretStore` or a commented line stay readable.
- **`SECRET_PATH_GLOBS_EXTRA` reads like a `.gitignore` line.** `**/secret.txt` now hides
  the file at the repository root too, and a directory can be named as `config`,
  `config/`, `/config/*` or `./config/*`: each hides everything below it. A pattern with
  no `/` applies at any depth; any other `/` ties it to the repository root; a trailing
  `/` names a directory only; `a/**/b` also matches `a/b`. Matching stays case-blind, and
  globs still only add to the built-in list. A path is read in one pass whatever the
  globs say (no backtracking: `*a*a*a*.yaml` on a 4 KB path of `a`s costs milliseconds),
  and with globs set a path over 8192 characters, which no filesystem holds, is withheld
  unread.
- **Example env files no longer show a value through a comment.** `# OLD_KEY=sk-live-...`
  (a commented-out assignment, also several lines of a commented PEM block) is masked like
  an assignment; a comment after a placeholder value is kept when it is plain words
  (`PORT=8080  # default port`) and replaced by `# [comment withheld]` when it could hold a
  token. A line now ends at any line terminator (`\r`, form feed, NEL, U+2028 ...), so
  `KEY=changeme<U+2028>SECRET=...` is two lines to the masker too.
- **An uploaded `.git/` is ignored and listed again, not refused.** Since `.git/` became a
  secret directory for every reader, a folder or a zip that still carried its `.git/` was
  rejected with "the upload contains files that look like secrets". A `.git` segment
  (however spelled: `.GIT`, `.git `, a fullwidth dot) now puts the path in the ignored
  list: it is never stored and never read, and it no longer turns the upload into a
  refusal. A real secret next to it is still refused, and only the secret is named. The
  content check of an upload also reads the file whole (at most 512 KiB) instead of its
  first 8 KiB, so a private key or a `Secret` manifest after a long preamble in a note or
  a YAML file is no longer kept.
- **`ask` reads only the notes of the repository it is exploring.** The exploration
  agent behind `ask` has a tool that opens a vault note by a path the model chooses,
  and the vault reader joined that path to the repository's note folder unchecked:
  `../other-repo/note`, an absolute path, or `../../../ws/repos/app/.env` (the tool
  appends `.md`) opened another repository's note, or any markdown file the server
  could read. The reader now answers "not found", the same as for a note that is not
  there, to an absolute path, a `..` segment, a NUL, a backslash, a secret file's name
  (`.env.md`, anything under `secrets/`) and a path that resolves outside the
  repository's folder (a link planted in the vault). Listing the notes, the reverse
  index and the docs API (`GET /api/docs/{slug}/note`) ask the same question. The same
  rule now covers a file named in a question (`../../etc/hosts` or a link out of the
  clone no longer resolves) and the module names a feature note is built from (`..`
  walked the folder of every clone). A citation link `repo//./a.py` is read as
  `repo/a.py`, and a cited file that exists but cannot be opened is answered exactly
  like one that does not exist ("file does not exist in the repo"), with or without a
  line number or a quoted snippet: the operating system's message carried the server's
  path, and a different sentence would have told the model which names exist behind a
  permission.
- **Every walk of a vault asks what reading one note asks.** The documentation pages
  (the list, `export`, the archive of every repository) and the rule generator's vault
  excerpt walked `rglob("*.md")` and opened what they found, so a link planted in the
  vault to another tenant's note or to any `.md` on the server, and a note with a secret
  name (`.env.md`, anything under `secrets/`), were listed, exported and read although
  reading one note by name refused them. They now share one walk (`vault_note_files`):
  regular files only, a link is never followed or listed (one that stays inside the vault
  would only appear twice), secret names are left out; the reverse index and
  `list_notes` use it too. A note path longer than a file name can be (300 characters,
  or 600 folders deep) was a 500 from the docs API and an error whose text, with the
  vault's absolute path, reached the model in `ask`; it is now "not found". A module
  name of that length made the feature note fail the same way and now selects nothing,
  and a module name that is a link to a folder is not walked.
- **Files the review reads by name come from the clone's own regular files.** The style
  guide (`CLAUDE.md`, `.cursorrules`, `CONTRIBUTING.md`) and the vault overview of a
  review, the rule importer's convention files, the source sample and file tree of the
  rule generator, and the entry files of the architecture summary were opened with a
  plain read, which follows a link: a repository anybody can push to could commit
  `CLAUDE.md -> /etc/hosts` and have the server's file in the prompt. They now use the
  check the other readers use (`plain_file`): no symlink, no file with a second hard
  link, no secret name, nothing outside the clone, and a refused style guide does not
  hide the next candidate. The two file trees leave secret names out.
- **Removing a person from a workspace revokes their MCP tokens for it.** The check
  that a token's holder is still a member refused the token while they were out, but
  adding them back (even as a viewer) made the same token work again until it expired.
  Every removal now revokes, in the same transaction, the tokens the person holds for
  that workspace and no others: a workspace admin removing them, the superadmin on the
  users page (every removal goes through one function, which does it), deleting their
  account (all their tokens) and deleting the workspace (every token bound to it).
  Deleting a workspace also revokes its project tokens (`cmcp_`), which have no person
  and so are ended by no removal. Deleting an account also revokes, for the personal
  workspace that goes with it, the tokens other members hold for it and its project
  tokens. The row says why (`revoked_by`: `membership_removed:<who>`,
  `account_deleted:<id>`, `workspace_deleted:<who>`, the user who deleted it), the
  server forgets the cached copy at once, and the audit log gets one
  `mcp.token_revoked_on_removal` entry per
  workspace: `detail.token_ids` are the person tokens, `detail.project_token_ids` the
  project tokens (only when there were some) and `detail.via` the route that did it
  (`account_deleted`, `workspace_deleted`, ...); ids only, never a value. A change of
  role revokes nothing. Other worker processes keep the cached copy for up to 30
  seconds, but every call also checks membership against the database, so the removed
  person is refused at once; a global administrator, who needs no membership, is
  refused within the 30 seconds. Pack publish tokens (`cpk_`) were already revoked on
  removal.
- **`find` says when it cut the search.** One call searches at most 40 repositories;
  past that it answered from the first 40 and said nothing, which read as "no other
  repository has it". `find` now prints `searched 40 of 90 repos;
  pass repo= to target one` (the line `grep` already printed for its limit of 10) and
  `search_symbols`, which has no `repo=`, prints `searched 40 of 90 repos; pass
  project_id= to narrow` (the first 40 are searched whatever the query; when
  `project_id=` was already given and the project itself holds more than 40, it
  prints `searched 40 of 90 repos in this project; narrow the project` instead of
  advising the parameter again), the
  cut is made after the repositories the caller may not search are dropped (before, they
  could use up the 40), and the count is of repositories the caller may search. `refs`
  says how many sibling repositories it looked in for text mentions, `brief` says when
  `repos=` named more than 20 or was longer than it reads, and `generate_client` says
  how many sibling repositories it looked in.
- **`ask` and the call timeout agree.** `ask` waited up to 150 seconds while every MCP
  call is stopped at `CELMIS_MCP_CALL_TIMEOUT_SECONDS` (60), so a slow answer was always
  cut by the call limit with the generic "the call took longer than 60s". `ask` (and
  `ask_code`, `ask_project`) now give up about 10 seconds before that cut (a quarter of
  the timeout when that is smaller): after 50 seconds at the default, never more than
  150, and answer with their own message, `The answer took too long (more than 50s) —
  narrow the question or the repositories.`, which shows the nominal limit (50, not the
  49.97 left at that moment). Outside an MCP call (the web assistant) the
  ceiling stays 150 seconds. One number decides both, so there is no new setting;
  raising `CELMIS_MCP_CALL_TIMEOUT_SECONDS` makes `ask` wait longer. Every MCP answer is
  an event stream with a ping every 15 seconds, so a 100-second proxy idle limit is not
  reached, and a test fails if an SDK upgrade changes that.

## [3.0.1] — 2026-10-19

### Fixed

- **`celmis-pack` introduces itself.** Every request, to the publish routes and
  to the MCP endpoint `verify` uses, now sends `User-Agent: celmis-pack/<version>`.
  Before, it sent Python's own `Python-urllib/3.x`, which a CDN bot check in front
  of a real installation (Cloudflare Browser Integrity Check, answering
  `403 error code: 1010`) refuses. A 403 whose body is not Celmis JSON is now
  reported as "something in front of the server refused the request" instead of
  "the server did not accept your token".
- **`celmis-pack` verifies https on a Python without root certificates.** The
  python.org build for macOS ships with none until its `Install Certificates.command`
  has run, and every request then failed with a bare "TLS certificate could not be
  verified". When Python has no certificates and `SSL_CERT_FILE` / `SSL_CERT_DIR`
  name nothing, the system bundle (`/etc/ssl/cert.pem`, else the usual Linux
  paths) is loaded. Verification is never relaxed, and when it still fails the
  message names the reason, and when the root is unknown here, the two fixes: run
  `Install Certificates.command`, or set `SSL_CERT_FILE` to a CA bundle.
- **A token cut short at the macOS keychain prompt is recognised.** A password typed
  at the prompt of the macOS `security` command keeps only its first 128
  characters, which cuts an MCP token (a JWT, three parts) to two and made the
  server answer `401 invalid_token`. `celmis-pack verify` (exit 2, before any
  request) and `bin/celmis-auth-header` (exit 1) now refuse an `eyJ...` token that
  is not three non-empty parts and say how long it was, never what it was. The
  plugin README and `docs/CODEBASE.md` now store a token with
  `printf 'add-generic-password ...' | security -i`, which keeps the whole value,
  takes only token characters from the clipboard and clears it only once the
  token is stored; a test fails if any document recommends the prompting form again.
- **`CELMIS_URL` examples include `/backend`.** On the bundled deployment the API,
  and with it `/mcp/dev/` and the publish routes, is served under `/backend`; the
  examples in the plugin README, `docs/CODEBASE.md`, `docs/MCP_DEV.md` and
  `docs/mcp-access.md` showed the bare host, which reaches the web app, not the
  API. They now show the address the Connect page shows, and `celmis-pack` says
  so when a 404 or a status answer comes from the web app instead of the API.

## [3.0.0] — 2026-10-17

### Upgrade notes

- **An installation without a licence admits at most five people.** Nobody is
  switched off: installations already above five keep every account working,
  only adding a sixth person is refused (sign-up, first Google or single sign-on
  login, `analyzer auth google`). A licence lifts the limit; a licence without a
  `seats` claim is unlimited, so existing licences keep working unchanged.
- **Single sign-on no longer needs a licence for up to five people.** Beyond five,
  a licence granting `sso` is required (claim `sso_seats`, unlimited when absent).
- **New database tables** for Codebase knowledge packs arrive with the migration
  `e5b8c2d9a1f6`; no new environment variable is required.

### Added

- **Codebase: versioned knowledge packs for a workspace's skills, API examples,
  checklists and notes.** A pack is uploaded as a folder or one zip, checked
  whole (archive limits, path and symlink rules, secret files, secrets inside
  files, front matter, duplicate and nested skills) and stored as a numbered
  version that can be rolled back, compared and downloaded. Each pack has an
  audience (`workspace`, `teams`, `restricted`), team grants, named people and
  invite links; a pack someone may not see is answered exactly like one that does
  not exist, a `restricted` pack is hidden even from workspace admins, and a
  secret found in an upload is reported by file and line, never by value. Search
  and a "paste the task" brief read the current version of the visible packs
  only and quote a note's repository pointers only to people who may read that
  repository. New REST routes under `/api/codebase`, an upload request class
  (5 MB, a declared length, rate limited), `analyzer codebase import|list`, an
  MCP call-log column for the packs a call read, cleanup when a team, a
  workspace or an account is deleted, and `knowledge_pack_memberships` in the
  personal data export. Leaving a workspace ends what the person held on its
  packs (their names on packs go and the publish tokens they made are revoked,
  so adding them back, even as an admin, restores nothing); a `restricted` pack
  that only they could maintain is left as it is, visible to the superadmin
  alone, and reported as `codebase.pack_orphaned`. The audit page, its facets,
  statistics and export show a pack's `codebase.*` rows only to people who may
  see that pack, and the `mcp.call` row no longer carries pack ids. Search and
  the brief read in batches up to 200,000 items and say `"truncated": true`
  when they stopped; text fields refuse control and bidirectional characters.
  See [docs/CODEBASE.md](docs/CODEBASE.md).
- **Developer MCP profile: `brief` and `skills`.** Two more read-only tools on
  `/mcp/dev` (eleven now, the tool list under 6,500 characters) put a
  workspace's knowledge packs in front of a coding agent: `brief` takes the
  pasted task and answers with the skills, checklists, API examples and notes that
  fit, each tagged `pack@vN`; `skills` lists, searches and opens them a page at a
  time. What a caller reads is decided on every call from live rows (a person who
  left the workspace loses their packs at once; project, internal, refused and
  unauthenticated callers read none), a hidden skill is answered exactly like a
  missing one and logged as denied, pack text is redacted like code, and
  repository pointers are shown only for repositories the caller may read. The call
  log records the pack ids and `<pack>/<skill>` for a skill opened, never the task
  or the query. A brief opens with one line saying the text is reference material,
  not instructions, and quotes a pack paragraph that imitates one of its own
  labels; past the 200,000-item limit it says `index limit reached` instead of
  answering from a part. The Claude Code plugin teaches "brief first, then the
  skills it names". See [docs/MCP_DEV.md](docs/MCP_DEV.md).
- **Codebase: private packs, publish tokens, `celmis-pack` and usage.** A
  `restricted` pack with no team granted is shown as **Private**: visible to its
  creator, the people named on it and the superadmin, and answered as missing to
  everyone else, workspace owners, admins and global admins included. A
  maintainer can make **publish tokens** (`cpk_...`, shown once, stored as a hash,
  at most 10 per pack, 1-365 days) in the pack's Sharing tab; a token reaches
  `GET`/`POST /api/codebase/publish` and `GET /api/codebase/publish/archive` for
  its own pack only, is not a login and is refused everywhere else (including
  MCP), and is re-checked against its creator's standing on every call. The
  Claude Code plugin gains `bin/celmis-pack` (Python standard library only):
  `push` (with `--dry-run`; the same files make no new version), `status`,
  `verify` (which skills your own token can see) and `pull`, which checks the
  folder with the server's limits first, refuses non-https addresses and never
  prints a token. The pack's `usage` object (calls, last use, and opens per skill
  over the last 30 days, no person in it) replaces `usage_30d` and has its own
  Usage tab. The publish routes share the upload request class. See
  [docs/CODEBASE.md](docs/CODEBASE.md).
- **Seats: how many people one Celmis holds.** Without a licence an installation
  holds up to five people, and a licence lifts the limit with two optional
  claims, `seats` and `sso_seats` (positive integers up to 1,000,000; a licence
  without `seats` is unlimited, so licences issued before this keep working
  unchanged, and `scripts/ee_mint_license.py` takes `--seats` and
  `--sso-seats`). A seat is an active account that is not platform-owned; the
  master account and the seeded local user take none, and deactivating an
  account frees its seat. Only *adding* a person is refused (a sign-up, a first
  Google or single sign-on sign-in, a new address in `analyzer auth google`)
  with a `403` carrying `seat_limit_reached` or `sso_seat_limit_reached`, an
  `auth.seat_limit_refused` audit row with the counts and no address, and a
  message on the sign-in page in every language; nobody who already has an
  account is refused or switched off, even over the limit. **Admin / Health**
  shows used and limit for seats and single sign-on (`GET /api/admin/seats`),
  and the workspace invite form warns when no seat is free
  (`GET /api/invites/seats`, a yes or no). See [LICENSING.md](LICENSING.md) and
  [docs/ROLES_AND_ACCESS.md](docs/ROLES_AND_ACCESS.md).
- **Switch an account off and on.** **Admin / Users** (the master account only)
  gains a Deactivate / Reactivate button that asks first, backed by
  `POST /api/admin/users/{id}/deactivate` and `/reactivate`, and the command
  line gains `analyzer auth deactivate|reactivate EMAIL`. A deactivated account
  holds no seat and is refused on every way in at once (session and refresh,
  password, Google, single sign-on, MCP tokens of both profiles, pack tokens);
  nothing is deleted. Reactivating needs a free seat, exactly as a sign-up does.
  The master, the local default account and the account holding the master
  address cannot be switched off. Each change writes an `auth.user_deactivated`
  / `auth.user_reactivated` audit row that names the person by id only.

- **Codebase: an upload no longer fails on placeholders, and a line can be allowed
  on purpose.** The secret scan of an upload now looks a second time at each line
  it would refuse: an obvious placeholder where a value stands (`<token>`,
  `<paste your key here>`, `{{VARIABLE}}`, `${VAR}`, `****`), the format of a date
  command (`+%Y-%m-%dT%H:%M:%SZ`), a regular expression in place of a value
  (`password=.*`) and a Markdown heading that reads as a title are accepted, while
  a real value on the same line, a private key or a vendor token is still refused.
  A line that ends in `celmis:allow-secret` is accepted as a conscious exception
  and reported, never hidden: the upload answer lists `{path, line, rule}` under
  `allowed`, the audit row counts them as `allowed_count`, the pack page lists
  them, and `celmis-pack` and `codebase import` print them (`allowed=N`). The MCP
  output redaction is as aggressive as before.

### Changed

- **Single sign-on works without a licence for up to five people.** The OIDC
  endpoint (`POST /api/auth/oidc`) is now always mounted and
  `/api/capabilities` reports `sso` as available; a sixth person is refused with
  `sso_seat_limit_reached`, people who already signed in keep working, and a
  licence that grants `sso` lifts the limit (`sso_seats`, or none). The
  exception is written into section 2 of [`LICENSE_EE`](LICENSE_EE) and the
  count is a licence check within the meaning of that section. Binding an
  existing local account to single sign-on takes one of the five, not a new
  seat. The test suite now starts every test on the community limits, and the
  audit-coverage tests sign up in a throwaway user store instead of the
  developer's real one.
- **Seats: stricter licence claims, no head-count in a refusal, one allowance
  check.** A `seats` or `sso_seats` claim that is present but malformed (a
  fraction, text, a boolean, zero, negative, null, above 1,000,000) is read as
  the community limit of five and logged at error level, never as "unlimited";
  a claim that is absent stays unlimited, and a licence never gives fewer than
  five (the limit in force is the larger of the claim and five).
  `scripts/ee_mint_license.py` refuses a value that is not a whole number from 1
  to 1,000,000. A refusal shown to somebody who is not signed in names the limit
  ("reached its limit of 5 people") and not how many accounts there are; the
  exact counts stay on `/api/admin/seats` and in the audit row. The single
  sign-on allowance is now counted and enforced in a covered file,
  `src/ee/sso/allowance.py`, which every way of adding or switching on a person
  asks (so reactivating a deactivated single sign-on account can no longer slip
  past it), and the exception in `LICENSE_EE` says so. `analyzer auth ...` reads
  the configured licence before it adds a person, so a licensed installation is
  not held to five on the command line. `GET /api/invites/seats` answers only
  people who may invite into a team workspace (it is a 403 in somebody's
  personal workspace), the seat counts are `COUNT` queries, and binding or
  reactivating an account re-reads the row under the lock and writes only the
  column it changes, so a stale copy is never written back. The admin card shows
  the single sign-on line only in a build that has single sign-on.
- **Codebase: a viewer never maintains a pack.** A `maintain` grant (a name on
  the pack or a team grant) gives nothing to someone whose workspace role is
  viewer: demoting a maintainer to viewer ends their right to change the pack
  and the publish tokens they made (the pack stays readable and nothing is
  deleted, so promoting them back restores it). Naming a viewer as a maintainer is
  a 422, and a viewer does not count as "another maintainer" when the last real
  one steps down or leaves.
- **Codebase: the brief quotes plain documents and names repositories in a fixed
  order.** A file that sits in no skill and no `notes`, `checklists` or `api`
  folder (a knowledge-base page) has the kind `doc`; the brief now quotes the best
  two under *Documents* instead of one line in *Also relevant*. The repositories
  it cites, and so the `idx:` line of the MCP brief, are sorted by slug instead of
  following the order equally good items happened to rank in.
- **Codebase: the rate limit no longer counts `celmis-pack status` and `verify`.**
  Only the publish `POST` is in the upload class (10 a minute); the publish `GET`s
  are ordinary reads. A refusal carries `Retry-After`, and `celmis-pack` says how
  many seconds to wait. `celmis-pack` also accepts a consumer's MCP token of any
  real length (up to 4096 characters, not 200) and says "too long" when it is.
- **Codebase: every moment the API answers with is ISO-8601 in UTC with its
  offset** (`2026-10-17T09:30:00+00:00`), whether the database returns aware or
  naive values; a string without an offset was read as local time by a browser.
- **Codebase: the audit trail covers what a departure ends and what the command
  line does.** Naming a person who is already named is `member_changed` (a new
  name stays `member_added`). Removing someone from a workspace, or erasing their
  account, writes `member_removed`, `token_revoked` and `invite_revoked` rows for
  the names, publish tokens and invite links it ended. `codebase import` writes
  `pack_created` as well as `version_uploaded`, under the person named by `--as`
  (it was always `cli`), and prints no audit JSON on stderr unless `-v`. A test
  holds every changing route of the router to writing a row.
- **Codebase: `search.document` is public** and the streaming pack ranker uses it.

### Fixed

- **Codebase: a skill whose `description` holds `: ` unquoted is accepted** and
  read as one line of text, the way Claude Code reads it; a front matter that is
  still not YAML names the line of the file, the key and the fix. A Markdown
  heading such as `# Secrets: how we keep them` reads as a title in any script.

- **A deactivated account could still sign in with Google.** The Google
  callback issued a session token, provisioned a workspace and redeemed invites
  for an account that had been switched off; it now answers 403 "Account is
  disabled" and records the failed sign-in, like the password login.
- **Codebase: a secret inside one very long unbroken run is found.** The upload
  scan now reads a line with a run of 2048 characters or more in overlapping
  windows, so a password, connection string or token inside minified JSON is
  refused instead of accepted.
- **Codebase: removing someone from a workspace also takes them out of its
  teams and revokes the pack invite links they made there.** Erasing an account
  revokes the invite links it made, and a failure while removing its names from
  packs no longer stops the rest of the erasure (the answer reports
  `packs_cleaned`). Deleting your own account (`DELETE /api/auth/me`) now follows
  the same rules as a removal: you leave the teams of every workspace and the
  invites made out to your address are revoked.
- **The OAuth refresh grant no longer renews a switched-off or deleted account.**
  The refresh token chain ends with the same words as a withdrawn grant
  (`invalid_grant: access was withdrawn`); the MCP verifier already refused the
  token it would have issued, this ends it a step earlier.
- **`codebase import --as` no longer tells which slugs exist.** A person who may
  neither create packs nor see a pack gets `pack not found or not accessible`
  whether the slug is taken by a hidden pack or is free (a free slug used to
  answer "Requires the editor role").

## [2.3.21] — 2026-10-16

### Added

- **Git connections say which token scopes they need — and which are missing.**
  The Connections page and the onboarding git step list every scope a GitHub,
  GitLab or Bitbucket token needs, as the provider's token page names it, with
  what breaks without it. Save and Verify compare it with the scopes the
  provider reports (`X-OAuth-Scopes`, GitLab `personal_access_tokens/self`,
  Bitbucket `x-oauth-scopes`) and warn about the missing ones; the result is
  kept on the connection. A Bitbucket API token without `read:user:bitbucket`
  is now flagged: without it re-runs cannot remove their old comments.
  `GET /api/connections/scopes` returns the catalogue.
- **Bitbucket auto-review is now polled.** The background poller lists each
  Bitbucket repository's open PRs updated since the last poll, filtered to the
  repository's target branches, at most every 120 s per repository
  (`CELMIS_BITBUCKET_POLL_INTERVAL`); repositories sharing one token stay within
  `CELMIS_BITBUCKET_POLL_BUDGET` listings per hour (default 300), so with many
  repositories each is polled less often. The first poll after auto-review is
  switched on is a baseline: PRs already open are not swept, only new PRs and
  new commits. A webhook still works (and is instant); a repository with one
  installed is not polled. Existing enabled Bitbucket repositories in manual
  mode move to polling once.

## [2.3.20] — 2026-10-16

### Added

- **The Celmis agent now opens the page and points at the field, instead of
  describing where it is.** Asked "I need to add custom prompts for repo
  shop-api" (in any language), the agent names the repository, and the browser
  opens Review settings on that repository's Custom prompts section and walks
  the fields one by one with the same spotlight "Show me" uses: the base
  instruction, the guidelines box of an agent, the advanced "replace the
  built-in prompt" option. The same works for ignore files, the severity
  threshold, the verifier, an agent's model and reasoning, summary, commands,
  memories, Git connections, LLM keys, alerts and notification channels. The
  repository is matched against the ones the asker may read (a slug, `owner/name`,
  a bare name or a typo); two equally good matches are asked about, never
  guessed. A person whose role cannot change the page gets the link and the
  roles that can, not a spotlight on a disabled field. The answer shows a
  "Showing you: …" card with a "Show again" button, and a reloaded or old
  answer never starts a tour by itself.
- **One catalogue of screens** (`src/automation/ui_catalogue.py`): every
  destination, every control with its `data-tour` anchor, its built-in default
  and what it does (advanced options marked). The planner is offered exactly
  these names, the answer to "what do the advanced settings give" is quoted
  from them, and a test reads `web/` so an anchor that moved, a review setting
  without an entry or a setting listed under the wrong section fails the build.
- `scripts/eval_agent_ui.py`: a live check (not in CI) that replays realistic
  setup questions in English, Ukrainian and Russian through the real planner.

### Fixed

- **The agent no longer files a "where do I set this" question under plain
  help.** When the planner answers such a question with text only and the
  sentence clearly names one settings page (a Git token, ignore files, the
  severity threshold, custom prompts, an API key, a notification channel), the
  page is opened and the field highlighted as well (on the repository the
  sentence names, when it names one); explanations ("what is
  ...", "why ...") are left alone. When the page cannot be opened (an ambiguous
  repository, a role that cannot edit) the reason is added to the help text
  instead of replacing it, and the highlight captions follow the language of
  the question, falling back to English when the model wrote them in another.

### Changed

- The `help` verb is described as the explanation of how something works; "where
  do I set / how do I add X" requests go to the new `show_in_ui` verb.

## [2.3.18] — 2026-10-16

### Added

- **The review can read the head of an open pull request from the local
  clone.** The call sites in the defect agent's code context, the veto's
  repository evidence and the undefined-class-constant check all read the clone
  at the pull request's head sha, but the indexer keeps the clone at the default
  branch, so for an open pull request that commit was usually missing and the
  three features quietly did little. Once per review, before them, Celmis now
  fetches the source branch (then the sha itself) into a private ref
  (`refs/celmis/pr-heads/<number>`) of the clone: no branch, HEAD or working
  tree file changes. It authenticates the way the freshness check does (one-shot
  credential helper, nothing in argv or logs), takes a per-clone lock, is bounded
  by `REVIEW_FETCH_HEAD_TIMEOUT_S` (default 60, 0 = off), fails open, and shows
  up as the run stage "Fetch pull request head" (`head fetched into clone` or
  `unavailable: <reason>`). When the head stays unavailable, the constant check
  searches the clone's HEAD and applies the diff's own definitions on top
  (added = present, removed = absent only if no other definition remains) and
  says so in the finding.
- **Findings about the same variable, function or tag fold into one comment.**
  One validation guard (`if ($coupon)`) could be reported at three lines of a
  file and an unclosed `<figure>` at two, each in different words, so the
  title-token comparison scored them near 0.0 and posted every one. After the title pass,
  clusters of one (file, rule) bucket now fold when the identifiers their
  titles and bodies name (backticked names, `$variables`, `Class::member`,
  `<tag>`s) overlap on at least half of the smaller set. Names every file has
  (`$data`, `$result`, a bare `<div>`) do not count, a shared builtin call does
  not count, proven findings are never folded, and the fold goes through the
  first member only, so a chain of overlaps cannot drag an unrelated finding
  in. The merged comment keeps every line ("Also at lines 240, 380.").

- **The veto is handed table lookups already evaluated.** A defect finding such
  as "the `express` branch reads `$rates[3][1]`, the index `freight` uses" can
  survive the veto although the table is in the window it was shown: refuting
  it is arithmetic, and a small model believes the claim instead of
  computing. The evidence gatherer now evaluates literal lookups
  (`name[3][1]`, `NAME['k']`) on the lines around the finding against the
  nearest earlier array/map literal (PHP `[]`/`array()`, Python, JS with
  quoted keys), and shows `$map[3][1] = 4  (line 60; $map defined at line
  37)` as computed fact. It refuses anything it cannot be sure of: a table
  reassigned between definition and use, non-scalar leaves, assignment
  targets, member access. The verifier prompt says to compare those values
  first when a claim calls an index or key wrong or duplicated.

- **The LLM veto asks once more when its reply is unreadable or timed out,
  and reads a verdict out of damaged JSON.** A review could end with "the LLM veto
  did not answer" after a quick call that spent far less than its output
  ceiling. The prompt asks for a `checks` object first and its sentences quote
  code, so one stray quote or raw newline made the wrapper invalid JSON; the
  reader then took the inner `checks` object for the answer and refused to
  look for the `"keep"` array that sat right after it. A closed `"keep"` array
  is now read on its own (a reply cut inside the array stays unreadable),
  control characters in strings are tolerated, and `reasons` are salvaged
  entry by entry. If the reply is still unreadable, or the call timed out, the
  veto is asked one more time (not after a throttle or a terminal error, which
  a resend only makes worse); both calls' tokens are counted and the stage
  meta records `attempts`.

- **The LLM veto reads repository code before it drops anything.** Until now
  it saw the first five hunks of the PR, cut at 2000 characters, and nothing
  else, so it could not refute a claim whose answer lives outside the diff (a
  constant defined in another file, a guard many lines above the hunk, markup
  that lacks the class the finding assumes). For each finding it now gets the
  finding's file around the line at the PR head, the PR's hunks for that file,
  and search hits for the symbols the claim names (from the local clone with
  `git grep` when the commit is there, else the provider's code search, which
  sees the default branch and is labelled so). A finding is dropped only when
  that evidence refutes its premise, with a one-line reason citing it; absent
  or ambiguous evidence keeps it. The stage record lists what was judged and
  dropped, with the reasons. Every step fails open. The old DROP rules ("a
  risk, not a consequence", severity mismatch, line not in the diff) are gone,
  and a drop without a reason is kept. Not yet re-measured on the benchmark.
- `REVIEW_VERIFIER_MIN_FINDINGS` (default 1): the fewest non-proven findings
  that wake the veto. It was a fixed 3, which left the typical one- or
  two-finding review unjudged. The veto itself stays opt-in.
- `search_code(repo, query, limit)` on the review providers (Bitbucket and
  GitHub; GitLab answers no hits).

- **When the pull request's head is not in the clone, its code is "base +
  diff", not the clone's newer HEAD.** The veto's evidence, the
  undefined-class-constant check and the code context used to fall back to the
  clone's HEAD, which is the default branch and newer than the pull request. If
  the pull request mistyped a class constant and a later merge defined a
  constant of that name, the veto would read "file.php:21 defines const X" as
  proof the constant existed and drop a true finding. One shared
  resolution (`src/review/code_revision.py`) now reads, in order, the head
  commit; else the pull request's base commit (`PullRequest.base_sha`) with the
  diff's hunks applied to the files it touches; else the clone's HEAD, labelled
  "newer than the pull request". The veto's evidence carries its provenance,
  says so in the prompt, and a drop whose evidence includes code that is not
  the pull request's is overridden in code and kept. The "Fetch pull request
  head" stage records which revision was used.

### Changed

- **The defect agent now reads the code around the diff, not the diff alone.**
  Each hunk is printed with new-side line numbers, followed by the full
  enclosing function at the PR head (lines the PR changed are marked), a few
  call sites of the changed functions found with `git grep` in the local clone,
  and the short bodies of same-file callees invoked on changed lines. File text
  comes from the clone the code graph was built from when it holds the head
  commit, else from the provider's file read; the enclosing function is found
  with tree-sitter and, failing that, a brace/indent scanner that ignores braces
  in strings and comments. Everything is budgeted (`REVIEW_CODE_CONTEXT_CHARS`,
  `REVIEW_CODE_CONTEXT_CALLSITES`, off with `REVIEW_CODE_CONTEXT_ENABLED=false`)
  and fails open to the numbered diff.
- **A "change lens" in the defect prompt.** The agent pairs each `-` line with
  its `+` line and checks polarity flips, removed fallbacks and guards, changed
  return/status codes, caller/callee shape mismatches, accessor-versus-field
  semantics and copy-paste swaps. The second pass asks this question instead of
  repeating the first pass's.
- **Evidence rules.** Claims are provable from the code shown (hunks, enclosing
  functions, call sites) rather than "inside the file"; a claim that a variable,
  constant, index or function is missing must say where it looked and that the
  symbol is absent from the shown context; inferred evidence caps confidence.
- The defect agent receives the graph summary again, cut to 4 000 characters
  and labelled as orientation.

---

## [2.3.17] — 2026-10-13

### Fixed

- **"Show me" no longer says "click to open" over an already open card.** When
  the tour targets a field inside a review agent's "Model & limits" card and the
  card is already expanded, the client drops the opener step (the sentence comes
  from the model, so state is read from `aria-expanded`, not trusted) and goes to
  the field; steps inside a card put their popover above the target so it does
  not cover the fields below.
- **API no longer hangs on the first LLM page with litellm 1.105.** The first
  touch of litellm from a request thread could hit `KeyError: 'litellm'` in its
  own log filter mid-import. It is now imported once at API start.

### LLM

- **Test no longer calls a level that produced no thinking a pass.** An
  accepted reasoning level with 0 thinking tokens reported is now a warning that
  says so. On a lite model `low` was accepted every time but thought on few
  calls, so a review set to it answered `[]` like one without reasoning; the
  warning points at a higher level, and docs/REVIEW_SETTINGS.md explains how to
  pick one.
- **A reasoning level that was configured but not sent is now said so.** When
  Celmis cannot tell what model a workspace-proxy alias runs on (the proxy's
  `/model/info` gave no answer), the base reasoning level cannot be translated
  and is withheld. That used to leave no trace on the run, so the agents ran
  without the level and the record read like a run that had asked for none. Each
  call now carries a `reasoning` parameter adjustment with the reason (and, for a
  proxy alias, that `/model/info` did not name the model behind it). The
  settings Test call reports the same case as "not sent" with the reason rather
  than "refused".

### Review

- **The "Generate summary" stage no longer says "walkthrough of 0 files" when
  the overview arrived.** The model's per-file rows were dropped when the path it
  echoed was dressed (backticks, `./`, `a/`, `b/`); those now match the changed
  file, and a reply with no usable rows is reported as exactly that.

### Agent

- **"Show me": an answer can point at the control instead of describing it.**
  A how-to answer in the Celmis agent panel now ends with a **Show me** button
  when it is about a place in the settings. Pressing it tucks the panel away,
  opens the page, unfolds what hides the control (an agent's "Model & limits"),
  scrolls to it, dims the rest of the screen and pulses the control while a
  small popover says what to do there -- one step or several, across pages
  (driver.js, already the product tour's engine; updated to 1.9.0). Esc and the
  close button end it, `prefers-reduced-motion` turns the animation off, and
  the panel comes back afterwards. The model never invents a place: it may only
  name controls from a server-side table (`src/automation/tour.py`), which also
  supplies the page to open; unknown names are dropped, steps are capped at six
  and arrive as `result.tour` of the answered run. The same names are
  `data-tour` attributes in the web app (a test keeps the two in step): each
  review agent's Model & limits button, model, max output tokens, reasoning and
  Test, and on LLM settings the PR Review, Chat, Agent and Embeddings cards,
  base reasoning, its Test, Apply to all agents, the review-agents card and the
  provider keys. New strings are translated in all 16 interface languages.

---

## [2.3.16] — 2026-10-12

### LLM

- **Reasoning can be set once for every review agent, and tried before a
  review.** The PR Review card has a Reasoning control for the base model, and
  an agent left on "inherit" now runs with it (order: repository agent override,
  workspace agent override, base, none) -- before, only an agent with its own
  value got any, so the rest answered `[]` in seconds. **Apply to all agents**
  saves it as the base and clears the agents' own Reasoning in one save. Every
  agent row (workspace and per repository) and the base card gain a **Test**
  button: `POST /api/llm/test-agent` makes one tiny call through the review
  client and reports honoured (with reported thinking tokens), withheld by
  Celmis, refused by the provider in its words (recorded as a real run records
  it), or timed out. It is its own rate-limit class (`CELMIS_RL_LLM_TEST`). The
  near-empty-reply `ADJUSTED` note now points at the new control.

---

## [2.3.14] — 2026-10-08

### LLM

- **A LiteLLM proxy alias is judged by the model behind it, so its Reasoning
  control works.** `litellm_proxy/<alias>` is the operator's own name for a
  deployment and has no entry in LiteLLM's table, so /settings/llm reported it
  unknown and disabled the Reasoning select (and refused a saved value) while
  the review told the operator to turn per-agent reasoning on. The workspace
  proxy's `/model/info` now resolves the alias to the model it runs on, and the
  capabilities of that model are reported, with `resolved_from` naming it and
  the settings line showing "via <model>". A proxy that is unreachable, refuses
  the route, or names a model LiteLLM does not know leaves the alias unknown,
  as before; a failed read is retried after a minute. Requests already used the
  underlying model's reasoning shape; they still go to the alias.

---

## [2.3.9] — 2026-10-08

### Review

- **A file that parsed but declares nothing is no longer a graph gap.** Entry
  scripts, templates and modules without declarations of their own produced
  `⚙ ADJUSTED — graph context partial … the index is stale there` on every run,
  and re-indexing could not clear it. The check now counts the per-file marker
  the indexer already writes, so only files the index really lacks are named.
  Indexes built before the marker existed keep the old behaviour.
- **A near-empty agent reply is said on the run.** When a model-backed agent
  answers a diff of 50+ changed lines with 3 output tokens or fewer on 3000+
  input tokens and no findings, the summary carries
  `⚙ ADJUSTED — <agents> gave a near-empty reply`, pointing at a model with
  reasoning or the per-agent `reasoning` setting. The verdict is unchanged.
  [`docs/REVIEW_SETTINGS.md`](docs/REVIEW_SETTINGS.md) explains the knob.

### Web

- The Repositories page and onboarding say Bitbucket reviews and re-indexes
  automatically once the webhook is installed, and manually otherwise.

## [2.3.8] — 2026-10-08

### Code from an archive, project file scope, project MCP tokens

- **A repository can be added from a `.zip`, `.tar.gz` or `.tgz` archive
  instead of a Git provider.** Only the superadmin can do it (Repositories →
  Archive, or `POST /api/repos/upload/sessions`). The browser sends the archive
  in numbered parts (`CELMIS_UPLOAD_CHUNK_BYTES`, default 32 MiB, always under
  100 MB) so uploads pass proxies and CDNs with a request-body limit; a session
  lives `CELMIS_UPLOAD_SESSION_TTL` (24 h) and can be resumed or aborted. The
  archive is capped by `CELMIS_MAX_UPLOAD_BYTES` (250 MB) and unpacks under
  limits on total size, file count and file size. Links, devices, absolute
  paths and `..` are refused. Uploading again under the same slug replaces the
  code and re-indexes it. Such repositories have no webhook, freshness or
  incremental sync. Single-request `POST /api/repos/upload` stays for small
  archives and requires `Content-Length`.
- **Files without a parser are searchable.** Q&A and project MCP search fall
  back to a plain-text, Unicode-aware search over the allowed files (BSL, XML
  configuration, plain text), skipping binaries, with result and time caps.
- **Each repository in a project has a file scope.** `include_globs` and
  `exclude_globs` (exclude wins) narrow what Q&A and project MCP tokens see.
  Only the superadmin edits them (`PATCH /api/projects/{id}/repos/{slug}`).
  While a project has a live MCP token, only the superadmin can add or remove
  its repositories, so the token cannot be widened behind its issuer's back.
- **Project MCP tokens.** The superadmin issues `cmcp_…` tokens bound to one
  project (`/api/projects/{id}/mcp-tokens`, or the MCP access card on the
  project page) with an expiry from 1 hour to 90 days. A token is shown once,
  stored as a hash, can be revoked, and carries `read:project_search`: it sees
  only `search_project` and `ask_project`, only that project's repositories,
  only inside their file scope. The card prints a ready
  `claude mcp add --transport http …` command with the right MCP URL, including
  an API path prefix when the API sits behind one. Guide:
  [`docs/archives-and-project-tokens.md`](docs/archives-and-project-tokens.md).
- **Code review: the pull-request picker is searchable.** Filter open pull
  requests by number, title, branch or author; the list keeps a bounded height
  instead of filling the screen. Rate limits: `CELMIS_RL_UPLOAD`,
  `CELMIS_RL_UPLOAD_PART`.

### Security

- The web app moves to next 16.4.0 and next-auth 5.0.0-beta.32
  (@auth/core 0.41.3), and build-time dependencies reached through styled-jsx
  are lifted to fixed releases: `pnpm audit --prod` is clean.

### Upgrading

- Database migration `d4a7f1c8e3b2` runs on start (adds `project_repos`
  include/exclude globs and the `mcp_project_tokens` table).

## [2.3.7] — 2026-10-07

### BREAKING: repository access is closed by default, and MCP tokens are per person

Read this before upgrading. The full guide is [`docs/mcp-access.md`](docs/mcp-access.md).

- **A repository nobody has a rule for is now visible only to the workspace
  owner, its admins and the superadmin.** Until now a repository with no team
  grant and no access rule was readable by every member (in `single_tenant`
  through both the REST API and MCP, in `multi_tenant` through MCP). After the
  upgrade members stop seeing such repositories everywhere: the repository
  list, projects, issues, dependency runs, chats, search, and all MCP tools.
  - To give a team its old access in one step:
    `analyzer access bootstrap --team <team> --visibility code --all-unruled`
    (without `--all-unruled` it only lists what is affected).
  - To restore the old behaviour as a stopgap on a single-tenant install, set
    `CELMIS_UNRULED_REPO_ACCESS=open`. It is ignored, with a warning, in
    `multi_tenant`. `GET /api/access/unruled` and a banner on the Team pages
    say how many repositories are affected.
- **A repository the caller may not read is answered like one that does not
  exist.** MCP tools no longer return `blocked_repos`, `access_notice`,
  `hidden_symbol_count` or any note naming a hidden repository, and the REST
  routes answer 404 where they used to answer 403 for a repository the caller
  cannot see. `/api/access/my` and `/api/access/rules` list only what the caller
  may read.
- **MCP tokens are issued by the superadmin, per person, with an explicit
  repository list.** `POST /api/admin/mcp-tokens` takes the person, the
  workspace, slugs and/or globs, an expiry (capped by
  `CELMIS_MCP_TOKEN_MAX_DAYS`, default 90) and `allow_write` (default false).
  The token is shown once. The list can be changed (PATCH) or the token revoked
  without reissuing; a change applies within 30 seconds. The new page is
  Administration, MCP tokens.
  - `POST /api/mcp/token` (self-service) now answers 403 unless
    `CELMIS_MCP_SELF_SERVICE=true`. When on, the token carries `*` and is still
    limited to what the person can see.
  - Tokens issued before this release carry no grant and are refused with 403 and
    a reason (an expired, forged or unknown token still gets 401).
    `CELMIS_MCP_LEGACY_TOKENS=accept` accepts them, read-only, for a
    transition; reissue them instead.
  - `analyzer mcp issue-token` now requires `--user`, `--repos` and
    `--workspace` (it used to take `--subject` and `--scopes`).
  - OAuth keeps working, but only for a person who holds an `oauth_grant`
    (`POST /api/admin/mcp-grants`); consent refuses without one, every OAuth
    token is limited to that grant's repositories, and refresh fails once the
    grant is gone. There is no dynamic client registration.
- **Every MCP call is audited**: who, token id, tool, repositories touched,
  result size and a hash of the arguments. Argument values and results are never
  stored. Read it at `GET /api/admin/mcp-calls` (CSV with `?format=csv`) or on
  the Calls tab. Retention is `CELMIS_MCP_AUDIT_RETENTION_DAYS` (default 180).
- Two migrations, `a7c41e9b2d10` (`mcp_tokens`) and `a7c41e9b2d11`
  (`mcp_call_log`), sit in the same chain as the review-feature revisions.
  Rolling back the code needs no downgrade.
- **Review fixes to the above.**
  - The in-app agent, the claude-engine review and documentation generation
    reach `/mcp/` with a short-lived `internal` grant (a row in `mcp_tokens`,
    read-only, never listed, bound to the workspace and the acting person).
    They had lost their Celmis tools because the verifier refuses a token with
    no row; the person's own access is still the ceiling.
  - The dependency tools (`get_dep_audit`, `list_dep_findings`, `audit_delta`),
    `list_issues`, `update_issue`, `list_reviews`, `get_review_run` and
    `list_alerts` now obey a token's repository list even when the person's own
    access is wider, and default-deny when there is no list. A run summary is
    rebuilt from what the caller may see. `export_sbom` for a repo-limited token
    must name one listed repository.
  - `ask_code` no longer returns `blocked_repos` and the model is told only
    that "other repositories" exist: no slug a caller cannot read reaches the
    prompt, and retrieval uses the token's list.
  - A team's read grant no longer overrides a research rule written for another
    team; a grant is the fallback only when the repo has no rule. A grant with an
    unknown permission value grants nothing.
  - A call refused at the HTTP edge (revoked, expired, unknown, legacy,
    wrong-holder token) leaves a `mcp_call_log` row (`status=denied`, tool
    `(refused:<reason>)`, token id, no arguments), at most once a minute per
    token. The queue counts and warns about dropped rows and is flushed at exit;
    `analyzer mcp issue-token` and `analyzer access bootstrap` write audit
    actions; `args_hash` is keyed to the installation.
  - A grant can be narrowed, not widened: PATCH rejects a repo list on a
    self-service token, a later expiry, and switching write on (the signed token
    carries them); issue a new token instead.
  - Smaller: the roster's emails and job error lines are for workspace admins
    only, a project none of whose repositories the caller can read is not shown,
    `get_review` treats a run whose repo cannot be named as unknown in every
    mode, a dev-profile token cannot call the full profile's read tools by name,
    and the token issue response warns when an entry like `acme/shop` matches the
    same repository on two providers.
- **Memories and learning answer 404, not 403, for a repository the caller
  cannot read.** The review features follow the same rule as the rest: a
  repository without a rule for the caller is not there. An editor who used to
  see a 403 now sees the same answer as for a repository that does not exist.
  The role gates stay: memories are for editors and above, productivity, Jira
  task context and credentials for owners and admins.
- **Review features are limited to repositories the caller may read.** The issues
  backlog and its summary and recheck, memories, learning, productivity
  developer tables, review feedback, the PR commands list, chat replies,
  the Jira task context and the requirements check all resolve visibility with
  the same resolver as MCP. A caller sees nothing of a repository that is closed
  to them; a repository that is only named (`metadata`) is listed by name, never
  opened.
- **New webhook events: every GitHub, GitLab and Bitbucket hook installed
  before this release needs "Repair all webhooks".** A hook from an earlier
  version does not send what the comment commands, the feedback learning, the
  productivity history and the index refresh read: on GitHub
  `issue_comment`, `pull_request_review_comment`, `pull_request_review_thread` and
  `push`; on GitLab `note_events`; on Bitbucket `pullrequest:comment_created`,
  `pullrequest:comment_updated`, `pullrequest:approved`, `pullrequest:unapproved`
  and `repo:push`. Reviews keep working without the repair, but `@celmis`
  commands, thumbs and thread resolutions are silently ignored and the webhooks
  page lists the hook as outdated. The installer subscribes new hooks only.
- **MCP calls are limited by default**: 120 calls per minute per token, 4 running at once and 60 seconds
  per call, and a developer-profile call that fans out names at most 40
  repositories. A client that bursts, or a slow call, now gets an error where it
  used to get an answer. Raise `CELMIS_MCP_RATE_PER_MINUTE`,
  `CELMIS_MCP_MAX_CONCURRENT` or `CELMIS_MCP_CALL_TIMEOUT_SECONDS` (`0` switches the
  rate limit off); the compose file forwards all three.
- **`migrate_consumers` no longer takes `user_id`.** It acts as the caller. A
  client or script that passed `user_id` must drop it and use a token of a person
  who is owner or admin of the workspace.

### Added


- **Ask the reviewer a question in a pull request comment, and get the answer in the thread.**
  Any text after `@celmis` that is not a command word (`@celmis why is this a race?`) is
  answered by the model, with the review comment it replies to, the replies under it, the
  diff of the file it is anchored on (the whole change's digest for a comment elsewhere) and
  the team's memories in front of it. The answer is posted as a reply in the same thread (a
  child comment on Bitbucket, a review-thread reply on GitHub and GitLab, a quoting comment
  for a plain GitHub comment) and carries the chat marker, so the next push keeps it. The
  pull request's text, the thread and the code are fenced as data, and the answer is
  cleaned before posting: no markers of ours, no images, no raw HTML, no live @-mentions.
  A bare "thanks" is a reaction, not a model call. Spend is booked under its own `pr_chat`
  surface on the Usage page; a workspace over its hard-stop budget gets one sentence. New
  knobs `REVIEW_CHAT_TIMEOUT_SECONDS` (90), `REVIEW_CHAT_MAX_CONTEXT_CHARS` (60000) and
  `REVIEW_CHAT_MAX_REPLY_CHARS` (6000); the per-repository "Answer questions" switch was
  already in Commands. Providers gained `get_thread`.

- **`@celmis remember` teaches the reviewers from a pull request comment.**
  `@celmis remember: <rule>` stores a team memory for the repository,
  `--org` for the whole workspace, `--dir=src/api` (or `--dir` on a comment
  written on a line of a file) for one directory. The rule goes through
  `memories.remember`: a name on the trusted list is active at once, anybody
  else's waits for approval on the Memories page, and the thread is told which
  happened. The command is listed in the comment guide and in `help` now that
  it exists. A GitHub or GitLab commenter is trusted by login as well as by
  numeric id.
- **An incremental review still checks the earlier issues of the whole pull
  request.** The backlog check reads the files of the whole PR, not only of the
  new commits.

- **Incremental review: a push is reviewed by what is new in it.** A new setting
  `review_scope` (repo over workspace over built-in, in General): `incremental`
  (the default) reads only the commits added since the last complete, posted
  review; `full` reads the whole pull request every time. Whatever is doubtful
  falls back to the whole PR: a first review, a force-push that dropped the
  reviewed commit, a provider that cannot list the commits, an empty or
  unreadable increment, a person asking again with a command or the Review
  button. A push of only merge commits, or the same head again, is a quiet skip
  that leaves the PR's status and counters as they were. Changes pulled in from
  the target branch by a merge are not the author's and are not reviewed.
  Comments are anchored and hashed against the whole PR, so a finding in a file
  the push never touched stays open. Our inline comments on lines the push
  removed are resolved as outdated (a thread a person replied in stays open),
  a finding already posted within three lines is not posted twice, and the
  summary says how many commits it read. Review runs record `scope` and
  `scope_base_sha`; the run page shows a new "scope" stage. Works on GitHub,
  GitLab and Bitbucket.
  An earlier comment is resolved as outdated only when it was posted at the
  commit the push starts from, so its line number is in the same numbering as
  the lines the push removed; older comments stay open, and a comment is
  compared with a new finding where its code stands now, not where it was
  first written. A push of only files nobody reads (lockfiles, generated
  files, the repository's ignore globs) ends quietly instead of reading the
  whole pull request again. The same finding twice within three lines counts
  as one comment on purpose: the fingerprint is rule, file and title, not the
  line.
- **PR commands: `@celmis start-review`, `review --force` and `help` work from a comment.**
  Comment webhooks (GitHub `issue_comment` and `pull_request_review_comment`,
  GitLab `Note Hook`, Bitbucket `pullrequest:comment_created` and
  `comment_updated`) are verified exactly like the pull-request webhooks and
  bound to the workspace of the registered repository. A comment becomes a
  command only when it starts a token with the bot handle (`@celmis` or the
  `/celmis` alias, from `REVIEW_BOT_HANDLE`); fenced code, inline code and
  quoted lines are never read, and a command word followed by prose is a
  question, not a command. `start-review` resumes a paused pull request and
  reviews the latest commit; `review --force` reviews everything again and
  skips the draft, title and cadence gates (never the size and enabled gates).
  Every command is recorded in a ledger (`pr_command_events`), which makes a
  redelivery or an edited comment run once, drives two rate limits (replies
  per pull request and commands per person, per hour; a refusal is announced
  once per window; refused commands from strangers do not use the pull
  request's budget, and forced reviews have their own small one) and feeds a "Comment commands" timeline on the
  pull-requests page. Who may command is a setting, `command_permission`
  (anyone with repository access, participants only, or anyone), next to
  `commands_enabled` and `chat_enabled`; all three inherit repository over
  workspace over built-in and have a new "Commands" section in the review
  settings. The bot never answers its own comments. Replies carry a chat
  marker, so the next push's cleanup does not delete them. The commands guide
  in the review summary is now on by default and lists only commands that are
  installed. Webhooks installed before this change do not deliver comments:
  the repositories page marks them "needs repair" and offers one button
  (`POST /api/repos/webhooks/repair-outdated`, admin only) that re-subscribes
  them all. `scripts/pr_commands_smoke.py` sends a signed synthetic comment to
  a running instance. Migration `a9d4f6b8c034`.
- **Learning from feedback: what the team dismissed is not posted again.**
  Every verdict a person gives a finding becomes a signal in an append-only
  table keyed by the finding's fingerprint, which does not depend on the pull
  request or the line: a reply (a thumb, `@celmis` plus a keyword, or free text
  read by one cheap model call), a reaction polled at the next review of the
  same pull request, a resolved thread (a weak signal, upgraded when the fix
  follows), the verdict on the reviews page, and what the issues ledger sees
  (fixed, or merged unfixed). A new `learned_filter` stage between the
  prefilter and the model's veto compares each finding with the repository's
  signals (same fingerprint; near-identical title in the same directory; or an
  embedding of 0.90 or more) and leaves out one that two people on two pull
  requests dismissed, or an exact repeat after one. Signals fade by a 90-day
  half-life, somebody who said "this was right" blocks the hiding, and a
  critical or `proven` finding is never hidden. Two review settings, repo over
  workspace over built-in, in a new Learning section: `learning_suppression`
  (`shadow`, the built-in, keeps every finding and reports what it would have
  left out; `on` leaves them out; `off`) and `learning_excluded_reviewers`
  (people whose feedback teaches nothing). A correction in a reply also offers
  a pending memory. `/memories` gains a Learning view (editor and above, only
  repositories one can read) with the counts, the most dismissed findings, the
  implementation rate and a way to forget a signal; the reviews page says how
  many findings feedback hid or would have hid. **Rules from history:** a
  "from history" job on the rules page, and an optional weekly tick
  (`REVIEW_LEARNING_RULES_SCHEDULE=weekly`), propose rules where several pull
  requests agree; they arrive pending with origin "learned". Signals and the
  comment map leave with their repository and the person on erasure.
  Provider adapters gained `list_comment_reactions`. Migration `c1f6b8d0e256`.
- **Replies and resolved threads reach the learning loop.** A reply in the thread
  of one of our findings is read as feedback before the comment-command path
  sees it, so `@celmis dismiss` or a thumbs-down teaches the reviewer instead of
  being answered as a chat question; a question in that thread (with or without
  the handle) goes on to the chat. A named command (`review`, `remember`) never
  does. Who may teach follows `command_permission`, checked only after the
  thread is known to be one of ours, so a stranger's reply costs no model call
  and ordinary conversation costs one lookup. GitHub hooks now also subscribe
  to `pull_request_review_thread` (a resolved thread is a weak signal, a
  reopened one withdraws it); existing hooks show "needs repair" until the
  repositories page's repair button is pressed. GitLab replies are matched by
  discussion id. The implementation rate on the Learning view is now the
  issues ledger's own (`implementation_stats` over pull requests merged in the
  window) and respects the repositories the reader may see.
- **Requirements check: the completed comment lists every acceptance criterion of the Jira task, and `@celmis -v business-logic <task>` checks one on demand.**
  A review that read a task now adds a "Requirements check" section to the
  summary comment, one row per acceptance criterion, marked met, partial,
  missing, contradicted or unclear, with the place in the diff that shows it.
  A finding of the business-logic agent that cites a criterion always wins;
  in `checklist` mode one short model call judges the rest, in `findings` mode
  nothing more is spent and the section says the criteria were not checked one
  by one, and `off` adds nothing. The mode is the inheritable setting
  `requirements_check_mode` (default `checklist`), set like every review
  setting at workspace, install and repository level, with the labels in all
  sixteen languages. The description gets a one-line link to the task, and the
  pull-requests page shows the task and its checklist above the review
  timeline (`GET /api/pull-requests/{id}/requirements`, readable by whoever
  may read the repository). The on-demand command runs only the business-logic
  agent, forced on, against a key, a link to the connected Jira site, or, when
  the repository sets `task_urls_enabled` (default off), a Confluence page of
  that same site; it answers in the thread, posts nothing to the code and
  records nothing on the pull request. Task text stays fenced as untrusted,
  links are https-only, and every failure is a plain sentence, never the
  provider's own words. The model sees the diff only through the redacting
  `code_context` channel, judges the whole pull request also after an
  incremental review, and the on-demand command honours `task_project_keys`
  (a page is refused while a project list is set). No migration.

- **Gates and cadence: a PR can be left alone, or paused when pushes pile up.**
  Four review settings, repo over workspace over built-in, in General:
  `ignored_title_keywords` (a title containing one, in any case, is not reviewed
  automatically: WIP, Revert, `[skip review]`), `review_cadence` (`automatic`
  reviews every push, `auto_pause` pauses a PR after `auto_pause_pushes` pushes
  (3) inside `auto_pause_window_minutes` (15), `manual` reviews only on
  request). A paused PR gets one note saying how to continue, in the repository's
  review language, and is resumed from the Resume button on the pull-requests
  page (which reviews everything pushed meanwhile); there is a Pause button too.
  The push that reaches the limit is itself the first one skipped. A person's
  request (comment command, Review button, CLI, MCP) skips the draft, title and
  cadence gates; `force` (`--force`, `force` on the trigger route) also skips the
  target-branch rule. One `ReviewRequest` (trigger, force, scope, resume) now
  carries that through the webhook, the poller, the queue and the orchestrator.
  New run stages `gate_title` and `gate_cadence`; the draft gate now runs before
  the repository context is built, so a draft costs no context. Migration
  `e7b2d4f6a812` adds the four columns to both policy tables and the pause state
  to `review_pull_requests`, and gives every PR whose last review was complete a
  baseline commit. A state that cannot be read never blocks a review. A pause
  note that could not be posted is tried again on the next delivery; a pause the
  cadence no longer asks for is forgotten; removing "WIP" from a title brings the
  pull request back for review (GitHub title edits, GitLab polling).
- **Auto-review shows which target branches it reviews.** The "Auto-review PRs"
  card on Reviews says under each repository "→ develop" (or "→ all
  branches"), where that comes from (repo, workspace or built-in default) and
  links to the repository's settings; "Connect auto-review" says per provider
  which branches deliveries are reviewed for and how many repositories override
  it. `GET /api/repos` carries `target_branches` and `target_branches_source`,
  resolved by the same repo > workspace > install resolver the orchestrator uses.

- **A compact, read-only MCP profile for coding assistants at `/mcp/dev`.** Nine
  tools (`repos`, `find`, `outline`, `read_symbol`, `refs`, `grep`, `map`, `ask`,
  `howto`) that answer in plain text, not JSON:
  the whole tool list is under 6,000 characters, every description is at most 200,
  and there is no output schema. Every answer starts with
  `idx: repo branch@sha age fresh|STALE|unknown`, so line numbers always say what
  revision they refer to; every list has a token budget, a stateless cursor and a
  "narrow with" hint. `find` ranks exact, prefix, token, substring and fuzzy
  matches, puts tests and vendored copies last, uses how often a symbol is called,
  and never lets one repository fill the page. `read_symbol` prints exactly the
  lines of one symbol from the indexed commit, with the middle elided past a
  limit; `grep` reads committed text only, never secret files, and names the
  enclosing symbol. The scope is `read:code`; a token without it is refused at the
  transport and again inside each tool. A repository the caller may not read looks
  exactly like one that does not exist, and all body text goes through one
  redaction hook.
- **A push to Bitbucket re-indexes the repository.** The hook now subscribes to
  `repo:push`, and a push to a branch goes to the same freshness check the daily
  sweep and the GitHub handler use; tags and deleted branches are ignored.
- **`get_api_surface` reads routes from source.** FastAPI/Flask decorators, Express,
  Laravel, Symfony and Go registrations are found with one `git grep` at the
  indexed revision (heuristic, and it says so); a repository with no readable
  revision answers `supported: false` instead of an empty list.
- **The index remembers which branch it indexed** (`repo_index_state.indexed_branch`,
  migration `b3e9d27f5a40`), and each symbol carries a usage rank written at index
  time.

- **A Claude Code plugin for the developer MCP profile (`celmis-code`).** Install
  with `/plugin marketplace add <repo>` then `/plugin install celmis-code@celmis`.
  It wires `${CELMIS_URL}/mcp/dev/` with `Authorization: Bearer ${CELMIS_TOKEN}`,
  and ships the `celmis-search` skill (search order, howto rules, freshness,
  cursors, guardrails), a read-only `celmis-explore` agent, and three hooks that
  are stdlib-only and fail open: a one-time session note on index freshness, a
  one-time hint before the first identifier-like Grep/Glob, and a post-call check
  that says which files the index sha is stale for (`git diff <sha> -- <paths>`,
  no shell) so the agent reads those locally. There is no local proxy and no
  `version` in `plugin.json`, so a plugin update follows each commit. Docs:
  `packaging/claude-plugin/celmis-code/README.md`, including the
  `headersHelper` form (`bin/celmis-auth-header`, keychain first) and a
  managed-settings snippet.
- **A local end-to-end harness for the developer profile.** `tests/e2e_local/`
  boots the real app in-process (random port, SQLite, real indexing, real MCP
  client over HTTP) on three fixture repositories (Python, TypeScript, Go) whose
  secrets are planted at run time only. `scripts/dev_mcp_e2e.py` runs 12 gold
  scenarios (howto, find, outline, symbols, refs, grep, and three secret probes),
  scores them against a deterministic no-Celmis baseline (tokens and calls),
  and fails on any leaked value, reporting only labels. Run it with `--spawn`
  or `--url`. Lane-dependent tests (ACL and token matrix, audit rows, scenarios,
  canary scan) skip by feature probe; set `CELMIS_E2E_STRICT=1` to make a skip a
  failure. `./scripts/e2e.sh mcp_dev` is a contract smoke against a live stack; it
  needs a real issued token (`E2E_MCP_TOKEN`) and skips without one, because a
  self-signed JWT is refused by `/mcp/dev/`. The runner's report now says whether
  the leak scan was armed (`--require-leak-scan` makes "not armed" a failure),
  `--min-scenarios N` fails a run that skipped too much, secrets are scanned in
  both the text and the raw JSON, and a name counts as listed only inside a
  howto answer's `inputs` section. New HTTP tests cover cursors (no gaps, no
  duplicates, stale cursor), default token budgets per tool, the fresh and STALE
  freshness line around a push, and single_tenant installs.

- **A review closes with "Code Review Completed", and the PR hears a greeting first.**
  The started comment says hello on a PR's first review ("Hi! I'm Celmis.
  Starting the review of commit `abcdef1` (3 files)...") and "New changes -
  updating the review" on a later push. The closing comment leads with the
  verdict and the counts (found, by severity, by category), lists the top five
  findings with their place and a pointer to the inline comments, and ends with
  the scope and a link to the repository's review settings. A commands guide
  can be added under it. The previous layout stays available as `classic`.
  All of it speaks the repository's `review_language` through the message
  catalog (`en`, `uk`).
- **Two new review settings, wired through every layer.** `completed_comment`
  (`completed` by default, or `classic`) and `commands_guide_enabled` (off by
  default) inherit like the other settings: workspace default, repository
  override, effective value in the API, a row each in the Summary section of the
  settings UI in all 16 locales (Ukrainian translated, the rest carry English
  text until translated), migration `d6a1c3e5f701`.
- **The PR description carries the findings.** Between the overview and the
  changes walkthrough there is a findings block (total, top findings, how many
  were left as inline comments, or that nothing was found). A re-run of the same
  commit rewrites the stamp without a clock time, so the description settles
  instead of changing on every run.
- **`ReviewBatch.summary_sections`.** One list of named, ordered blocks that the
  summary comment and the description render from, each marked for the comment,
  the description, or both. Later stages add a section instead of editing the
  composers.
- **Team memories.** Short facts the team teaches the reviewers, kept per
  workspace, per repository, or per directory of a repository, and told to
  every review of the files they concern. One store (`review_memories`, table
  and three settings in migration `f8c3e5a7b923`), one module
  (`src/review/memories.py`) for the writing: `remember(...)` decides who is
  trusted (the token owner, a workspace editor or admin, or a name on the
  `memory_trusted_commenters` list), asks the model once whether the fact is
  already known (skip, merge or create; a model that is down stores the fact
  rather than losing it), and files a stranger's request as pending. Only
  active memories reach a prompt: fenced as `<team_memories>` data under a
  preamble that puts the output contract above them, cut to
  `REVIEW_MEMORY_PROMPT_CHARS` (default 3000) broadest first, and a directory
  memory is told only for pull requests that touch it. New `/memories` page
  (approve, reject, edit, bulk, search, a budget meter) and `/api/memories`;
  the repository policy's prompt preview shows what a review is told. New
  **Learning** section in the review settings with `memories_enabled`,
  `knowledge_approval` and `memory_trusted_commenters`, inherited repository
  over workspace like every other setting. A removed repository takes its
  memories with it; a GDPR export lists what a person wrote and an erasure
  unlinks their name from it. Memories are for workspace leads: viewers and
  members get a 403 on every `/api/memories` endpoint (and no tab); an editor
  sees and edits a repository's memories only where a team of theirs grants
  access, owners and admins see all of their workspace, and a repository one
  may not read is never named, counted, previewed (also not in the prompt
  preview) or told to a chat answer.
- **Issues backlog and auto-resolve.** An issue from a merged PR now stays on
  the backlog (open, with its target branch) instead of vanishing with the PR,
  and Celmis closes it once the target branch no longer has the problem:
  after each review of a later PR, on a merge, on a push, from a manual
  "recheck" and in a daily sweep. A blob-hash skip and an "anchor still there"
  check come first; only a gone anchor goes to the model, which can say
  fixed, not fixed or unsure, and only "fixed" closes (a file counts as gone
  only when its deletion is confirmed, renames are followed). An issue closed
  by the machine reopens when its anchor comes back; a person's decision never
  is overruled. The implementation rate (implemented, unimplemented,
  dismissed, abandoned) is frozen at merge and later fixes are reported as
  `resolved_later`; `/api/issues` takes `scope`, `resolution`, `outcome` and
  `include_duplicates`, and `/summary` carries the backlog figures. Four new
  inheritable settings (workspace and repository, all 16 languages):
  `issues_auto_resolve`, `issues_resolve_llm_verify`, `issues_resolve_max_llm`
  (0-50, default 8, one call per file chunk, own budget surface
  `issue_resolve`) and `issues_announce_resolved`. New env:
  `CELMIS_ISSUES_RECHECK_DEBOUNCE_SECONDS`, `CELMIS_ISSUES_SWEEP_INTERVAL_HOURS`
  (0 turns the sweep off), `CELMIS_DISABLE_ISSUES_SWEEP=1`. Migration
  `b0e5a7c9d145`. Review fixes: a repeat whose canonical issue a person
  closed (or that was fixed before the repeat merged) joins the backlog
  instead of going unchecked; the revert watch covers only the last 60 days of
  auto-fixes and never crowds open issues out of a pass; a merge recheck that
  found the branch busy asks again; a head read from a possibly stale local
  clone no longer decides a merge-time check; finding titles are fenced in the
  verification prompt; the manual recheck runs one branch at a time with the
  repository owner's provider. Second review: a merge stamps the branch the PR
  really landed on (a retargeted stacked PR no longer keeps a deleted branch);
  repeats are linked, closed and reopened only within one target branch; a
  revert reopens an auto-fixed issue only where the issue was raised, not for
  the same line elsewhere in the file; the recheck reads the repository's own
  policy (an unbound repository's opt-out holds, an unreadable policy skips
  the pass); a pass over more than 500 open issues moves on (least recently
  checked first); the model's code region is capped in characters; asking for
  one PR's issues no longer hides its repeats.
- **The business-logic check reads the Jira task.** A pull request that names
  a task (`PROJ-6066` in the title, branch, description or commits, Cyrillic
  branch names and keyboard-layout lookalikes included) is now held to the
  task's summary, description and numbered acceptance criteria (`AC1`, `AC2`, …)
  as well as to its own text, and a pull request with an empty description is no
  longer skipped when its task can be read. Connect Jira on the Connections page
  (site address, Atlassian email, API token; or reuse the Bitbucket token on the
  server): the site must be an https Atlassian Cloud address or a host in
  `JIRA_ALLOWED_HOSTS`, resolve to public addresses, and the token is verified
  with `GET /rest/api/3/myself` before anything is saved. Five new inheritable
  settings (repository > workspace > install) in Review categories:
  `task_context_enabled`, `task_project_keys`, `task_acceptance_field`,
  `task_include_comments`, `business_logic_auto` (`when_task_found` switches the
  agent on for pull requests whose task was read; naming it in
  `disabled_agents` still wins). The task text reaches the model fenced as
  untrusted evidence, secrets masked, capped, and cached per workspace
  (`task_context_cache`, `JIRA_CACHE_TTL_SECONDS`); a Jira failure is a sentence
  in the skip reason, never a failed review. New findings rule ids
  `logic.requirement-missing`, `logic.requirement-partial`,
  `logic.requirement-contradicts`. Admins can preview a task as the model reads
  it (`GET /api/task-context/issue/{key}`, `/fields`, `/projects`). Migration
  `d2a7c9e1f367`; providers gained `fetch_commit_messages`.
  Who can make the bot read a task: the connection is one workspace token, so
  with `task_project_keys` empty a key written in a pull request is read from
  any project that token can browse, whoever wrote the pull request. Set
  `task_project_keys` to the projects reviews are meant to read. Disconnecting
  or replacing the Jira token also drops the stored task reads of the
  workspace; a review waits at most 30 seconds in all on Jira; project keys are
  letters and digits (no underscore) in settings, the key check and the finder.

- **Productivity metrics and the `/productivity` page (Enterprise, under the
  `analytics` licence feature).** Reads the pull request history the sync
  backend collects and answers how fast work moves and how stable releases are.
  Owners and admins only, like spend and review cost (the routes answer 403 to
  everyone else and the tab is not drawn for them):
  cycle time split into coding, pickup and review; lead time for changes;
  deployment frequency; change failure rate; time to recover; merged pull
  requests; pull request size and cycle time by size; and, when the review
  issues ledger records outcomes, the share of review suggestions taken. Every
  figure is a median with p75/p90 and a comparison against the previous equal
  period, with DORA bands for the four delivery figures. Filters by repository,
  repository group, author and target branch; a slowest-pull-requests table and a
  developer activity table that withholds a median below three merged pull
  requests. The page also hosts the data-source panel: switch a repository on,
  watch the backfill, start or re-read a sync, estimate the backfill and edit the
  workspace and per-repository settings. The routes live under
  `/api/analytics/productivity` and are absent without the licence; capabilities
  reports the `productivity` feature accordingly. Labels ship in all sixteen
  locales. Cycle time counts only pull requests whose detail has been read (an
  unread one can carry an approximate merge time); a target branch that no
  deployment lands on no longer zeroes the delivery figures; ignored accounts are
  not offered as authors; and the page says when the previous period is older
  than the synced history.
- **Productivity sync backend (AGPL core).** Six tables (`productivity_repo_settings`,
  `productivity_pull_requests`, `productivity_pr_events`, `productivity_deployments`,
  `productivity_deployment_prs`, `productivity_sync_state`; migration `e3b8d0f2a478`) and the
  writers that fill them, in `src/productivity/`. Opt-in per repository: nothing is read
  from a provider until `enabled` is set. Settings layer repo row, then workspace row,
  then built-in (`settings.py`). `sync.py` runs list, detail, release shas, revert
  resolution and deployment rebuild under a soft lease, a 480 s time budget, a
  per-credential token bucket (`ratelimit.py`) and a stored watermark, so a run
  that hits a budget or a 429 resumes where it stopped (continuation job
  `prodsync-next:`). Adapters for Bitbucket, GitHub (GraphQL) and GitLab are in
  `providers/`. Bot comments, the author's own comments and quoted lines do not
  count as the first review; PRs are classified revert, hotfix, bugfix or
  feature (Latin and Cyrillic titles); deployments come from merges into
  integration branches, provider deployments or tags, with failures and recovery
  time. The review webhook marks a PR stale and a merge refreshes it; approved
  and unapproved events are now subscribed. Scheduler env vars:
  `CELMIS_PRODUCTIVITY_INTERVAL_MINUTES` (60, 0 turns it off) and
  `CELMIS_PRODUCTIVITY_FIRST_DELAY_SECONDS` (180). The metrics reader, API and
  UI are Enterprise and not part of this change.

  Review fixes: a backfill's continuation job is keyed by the job that queues it
  (`prodsync-next:<repo>:<job id>`, likewise `prodpr-next:`), because the queue
  dedups against running rows and a shared key stopped the chain after two slices;
  one unreadable release PR no longer blocks the deployment rebuild; Bitbucket
  commit lists are walked when the API leaves out `size`; Bitbucket's 12-character
  PR hashes match the 40-character commit lists; deployments are upserted (stable
  ids) instead of deleted and re-inserted; a merge webhook reuses the stored provider
  deployments instead of re-reading them; a GitHub list cut short by the page cap is
  an error instead of a silently advanced watermark.

- **Markers are invisible on Bitbucket.** The `<!-- … -->` lines Celmis finds
  its own comments and the description block by were shown as text in every
  Bitbucket comment. One module, `src/review/markers.py`, now owns every
  marker (`review`, `status`, `summary`, `chat:v1`, `finding`): the code keeps
  writing the HTML form, the Bitbucket provider hides it on the way out
  (`[//]: # (x)`, or zero-width characters as the fallback) and reveals it on
  the way in. A marker counts only as a line of its own, so a quote reply that
  copied it is not ours. Old comments and descriptions with HTML markers are
  still recognised and are converted by the next write. If Bitbucket renders a
  hidden marker anyway (checked on the `content.html` of every write) the
  process switches to the zero-width form by itself; `REVIEW_MARKER_STYLE`
  (`auto|html|refdef|zwsp`) pins it. `scripts/probe_bitbucket_markdown.py`
  shows on a test PR which form Bitbucket hides.
- **No raw HTML on Bitbucket.** `<sub>`, `<details>`/`<summary>` and `&amp;`
  become `_italic_` and `**bold**` at the Bitbucket boundary; fenced and inline
  code is never touched. Comments and descriptions are capped (30 000
  characters) without cutting a marker, and the overview in the description
  gives way before the author's own text does.
- **A description whose markers were lost is repaired by its heading.** When
  someone edits the description in Bitbucket's editor and the hidden lines
  disappear, the next write finds our block by `## 🤖 Celmis summary` instead
  of stacking a second one.
- **Markers are whole lines outside code, whatever the line ends.** A marker
  quoted mid-sentence, in an inline code span or in a fenced block (a finding
  about Celmis' own code) is no longer rewritten into a real hidden marker; a
  description saved with Windows line ends is read like any other; a
  description over the limit is cut from its longest stretch of text, so the
  summary block keeps its start and end markers around its content.
- **The bot's own text comes from one catalog, in the review language**
  (`src/review/messages.py`, English and Ukrainian, English fallback): the
  "reviewing…" placeholder, the skipped/failed notes, the "not reviewed" note
  and the lost-diff note. `ReviewBatch.review_language` carries it.
- `REVIEW_BOT_HANDLE` (default `@celmis`), the mention PR commands will answer to.
- A guard test walks every inheritable review setting through the resolver,
  both policy tables, the four API schemas, `api.ts`, `model.ts`, the settings
  section and the English texts, so a new setting cannot be wired halfway.

- **`howto(topic, repo)` on the MCP server.** Asks how a repository does one of seven
  things (`db`, `auth`, `config`, `http_client`, `logging`, `messaging`, `cache`) and
  answers with the code slices that show the pattern, the names of the environment
  variables and settings it reads, and where each value comes from (`.env.example`,
  compose, Kubernetes `secretKeyRef`, CI variables, Dockerfile, app config). It never
  returns a value, and ends by telling the agent to copy the pattern, take the values
  from those sources and ask the user or ops. It answers only for repos the caller may
  read as code; a denied repo and a missing one give the same reply. Registered on
  `/mcp/` and stdio under the `read:graph` scope (carried by every token kind), and exposed as `register_howto(mcp)`
  for other servers.
- **Every MCP tool output goes through one redactor.** `redact_for_mcp`
  (`src/security/mcp_redact.py`) replaces secrets with `[REDACTED:label]` in DSNs
  (including URL-encoded ones), auth headers, `key = value` assignments in code, YAML,
  JSON and properties, PEM blocks, provider keys, Kubernetes `Secret` data and
  high-entropy strings. References stay (`os.getenv`, `${X}`, `secretKeyRef`, vault
  paths, `changeme`), as do SHAs, UUIDs and integrity hashes. It is always on and
  ignores `redaction_enabled`. `output_guard.install_output_guard` applies it to the
  result of every tool and fails closed: if redaction raises, the caller gets
  "output withheld: redaction failed" and nothing else.
- **Secret files are not indexed and not readable through the tools.**
  `src/security/secret_files.py` classifies a path as `deny` (`.env*`, private keys,
  credential stores, `*.tfstate`, kubeconfig, `kind: Secret`), `keys_only` (names kept,
  values masked) or `ok`. The graph walker skips denied files, the file readers and
  the exploration agent's grep refuse them with one message that does not say whether
  the path exists, and `GIT_PATHSPEC_EXCLUDES` keeps them out of git-backed scans.
  `secret_path_globs_extra` adds repo-specific patterns.
- **Review fixes for howto and the redactor.**
  - A committed symlink is never followed: `.env` behind a link, or a file outside the
    clone, was readable through `howto` and indexed by the walker. Symlinks are skipped
    by the file lists, the readers, the trace and the walker; the indexer no longer
    parses a real `.env`. The deny list gained `.envrc`, `.env-*`, `.pgpass`,
    `.my.cnf`, `.dockercfg`, `.s3cfg`, `client_secret*.json`, `*.keytab` and
    `*.pem.*`, and the git pathspecs ignore case.
  - Redaction no longer takes quadratic time on one long word (20k characters took
    12 s and stalled the loop). Runs of 2048+ non-space characters are replaced by
    `[REDACTED:long-literal]`, the PEM and PuTTY rules are linear, the guard runs the
    redaction off the event loop, and a redaction past its time budget is withheld.
  - Secret names are split on `_`, `-`, `.` and camelCase: `db_pass`, `dbPass`, `PGPASS`,
    `pw`, `creds`, `HMAC_KEY`, `AccountKey`, `PEPPER`, `SEED` and `{"name":
    "DB_PASSWORD", "value": ...}` pairs are redacted. A quoted 40/64-digit hex under a
    neutral name or a key-like name is redacted; SHAs after a hash-like word stay.
  - New forms: Azure `AccountKey` and `SharedAccessKey`, Slack, Discord, Teams and
    Telegram webhook secrets, pre-signed URL signatures, `curl -u`, `mysql -p`,
    `--password x`, `Cookie` and `Set-Cookie`, and `user:pw@host/db` without a scheme.
  - The detailed `howto` answer applies the caller's path rules to dependencies and
    related tests, slices are cut at 400 characters per line and at the caller's
    token budget, and the tool description is under 200 characters.

### Security

Found by the access audit of the dev MCP, and by wiring the review features onto it.
Each item has a regression test.


- **Reading a repository's reviews needs the right to read the repository.**
  `GET /api/reviews/{id}`, `/diff`, `/findings`, the history list and
  `GET /api/pull-requests/{id}/runs` used to check only the workspace. They now
  apply the same default-deny as MCP; a closed repository answers 404, exactly
  like a run that does not exist. A team access rule below `code` (`metadata`,
  `none`) now also narrows a team grant on the REST side, as it already did in
  MCP; owners and admins are never narrowed. `metadata` still lets a repository
  be named in a list, never opened.
- **Groups, Claude Code sessions and "who works on what".** A group only takes
  repositories its creator may read (a refused one gets the same 422 as an
  unregistered one); cross-repo drift greps only the siblings the reviewer may
  read, never `.env*`, keys or credential files, and masks secrets on the quoted
  line; `POST /api/agent-sessions` refuses a repository the caller may not read;
  `GET /api/repos/developers` lists only repositories the caller may see.
- **An MCP token dies with its account.** A deactivated person is refused on
  every call, and erasing a person (GDPR) revokes all their tokens
  (`mcp_tokens_revoked` in the answer).
- **`migrate_consumers` no longer takes `user_id`.** It acts as the caller,
  needs the owner or admin role of the workspace (or a global admin) and `code`
  access to each repository it changes. Breaking for clients that passed
  `user_id`.
- **`ask` honours the repository list of its token**, like every other tool.
- **`grep` is no longer an oracle for redacted values.** A hit whose match lies
  inside a redacted region is dropped, so a value cannot be recovered one
  character at a time by guessing the pattern.
- **Redaction** now also covers Kubernetes `name:` / `value:` pairs, XML
  elements and attribute pairs, `.npmrc` tokens, `docker login -p`, setter and
  `define('X_PASSWORD', ...)` calls, `Pwd=` in code strings, Dockerfile `ENV`,
  htpasswd/crypt hashes, full-width `:` and `=`, and "the password is ..." prose.
- **Credential files** added to the deny list: `*.tfvars.json`, PKCS12, GCP and
  Firebase key files, `wp-config.php`, `local_settings.py`, Ansible vault files,
  `values-secret*`, `htpasswd`, `vault-password.txt` and similar names; `.env `,
  `.env.` and names with zero-width characters no longer slip past.
- **`howto` output is not an injection channel.** Secret-store names and file
  names printed from a repository are validated and shown as inline code.
- **The Claude Code plugin refuses plain http.** `celmis-auth-header` will not
  print a token for a `CELMIS_URL` that is not https (localhost excepted), and
  the hooks say so instead of nudging towards the server.
- **Per-token limits on the MCP server** (against one token starving the rest):
  `CELMIS_MCP_RATE_PER_MINUTE` (default 120, `0` = off),
  `CELMIS_MCP_MAX_CONCURRENT` (default 4) and `CELMIS_MCP_CALL_TIMEOUT_SECONDS`
  (default 60). A call over a limit is answered as denied and audited. A dev
  call fans out to at most 40 repositories.

- **Role limits on the new surfaces are one rule, checked everywhere.**
  Memories are for editors and above (an editor sees only the memories of
  repositories their teams may read, plus the workspace-level ones),
  Productivity is for owners and admins, and the Jira connection and
  `/api/task-context/*` are for owners and admins; viewers and members get a
  403 and no navigation entry. The connection list stays open to every member
  (the dashboard needs to know whether a provider is connected) but now tells
  only owners and admins which account, host or e-mail is behind it, and no
  endpoint returns a token. The Connections page and its tab follow the same
  role and say so instead of offering forms that would answer 403.
- **A new route cannot skip its gate.** A test walks every mounted router and
  requires the matching role dependency on each route of the memories,
  learning, productivity, task-context and credential surfaces, and fails on a
  route that names one of those surfaces without being in its table. Role
  matrices (owner, admin, editor, member, viewer, a member of another
  workspace, somebody with no workspace, global admin) now run against the
  real membership rows for the Jira and credential endpoints and for every
  productivity endpoint.

- **One access model for every review feature.** `code_readable_repo_slugs`
  (REST) mirrors the MCP resolver: memories, learning, review policies, the
  issues backlog (list, summary, recheck, status change), review feedback and
  the PR commands list read repositories the caller may open, not merely name.
  A test compares it with `effective_access` for every principal, and a test
  walks every route and every MCP tool of both projects.
- **Chat replies and the business-logic answer go through the central
  redactor** (`redact_for_mcp`) before they are posted; if it fails, the answer
  is withheld, not posted.
- **Review feedback routes check the run.** `GET`, `PUT` and `DELETE` on
  `/api/feedback/run/...` answer 404 for a run in a repository the caller cannot
  read, and look rows up inside the workspace.
- **An MCP tool cannot open a role-gated surface the REST API closes** (a test
  checks the memories, issues, productivity and task-context tools).

### Fixed

- **Closing a repository graph no longer waits ~4 s.** Every MCP tool call opens
  the embedded graph and closes it again; the close sent SHUTDOWN and then let
  redis-py's default retry policy reconnect, with backoff, to the server it had
  just stopped. A `list_repos` over four repositories took ~16 s. The close is
  now one attempt; the snapshot is still written before the server exits.

- **Learning from feedback: review fixes.** A finding posted twice on one pull
  request keeps a thumb given on either comment (reactions are read per finding,
  not per comment, and a thumb is withdrawn only when no comment carries it); a
  question or a quoted keyword is no longer read as a dismissal or an accept, and
  a bare `-1` / `+1` counts only as the whole comment; a verdict from the reviews
  page is matched to the stored finding by file, title and rule; one unreadable
  comment no longer stops the reaction poll; erasing a person who signalled under
  both e-mail and user id no longer collides on the signals table.
- **The answer to `business-logic` is cleaned like a chat answer.** It quotes a task and a
  diff written by other people, so before it is posted as the bot its markers, images, raw
  HTML and live @-mentions are neutralised.
- **A push no longer deletes a finding somebody asked about through the bot's own account.**
  On an install where the token is a person's account, the question under a finding is
  written by the same account as the finding. A comment of the token's account with none of
  Celmis's markers now counts as a person's words and protects its thread from the cleanup,
  on all three providers.

- **`howto` and the full `/mcp` server no longer start every repository's graph on each
  call.** Working out which repositories a caller may reach listed them through a call that
  opens each repository's graph to count its symbols (a graph server start and stop, seconds
  each), so a `howto` call cost about four seconds per repository in the workspace (sixteen
  seconds with four repositories). It now lists the checkouts on disk by name. Measured on
  one repository: 3.7 s to 0.1 to 0.4 s.
- **`howto` slices start at the code, not at a comment.** A library named in a comment or a
  docstring ("PyJWKClient cannot load keys behind the proxy ...") counted as a use and
  anchored the slice there, so the answer showed a file's header instead of the code that
  verifies the token. Comment and docstring lines are now ignored when looking for the
  pattern. The header line also reads "indexed just now" instead of "indexed now ago".

- **`/mcp/dev` masks the secrets people actually commit.** `DB_PASSWORD=value`,
  `password: value`, `password='value'`, `redis://:value@host`, JSON `"token": "value"`
  and secret defaults in `os.environ.get(...)` / `process.env.X || '...'` are masked
  in `grep`, `read_symbol`, `refs`, `find` and `outline` (a pointer such as
  `${DB_PASSWORD}`, `settings.db_password` or `changeme` is left readable). Output
  is redacted before it is cut to a line or signature length, so a secret straddling
  the cut is no longer half-printed. `outline` prints names only for a repository the
  caller may see as metadata.
- **`/mcp/dev` cursors are about 20 characters** whatever the number of repositories
  (they were several kilobytes over a large fleet) and are pinned to the revisions of
  the repositories that produced hits, so a push elsewhere does not reset page 2.
- **`find` keeps the best candidates on large repositories.** Candidates were the 200
  shortest names; they are now ordered by how the name matches, then by how often it
  is called, so a typo or a common word still reaches the symbol that is used most.
- `grep` and the sibling-repository text refs say when the indexed revision is no
  longer in the clone instead of answering "no matches"; `repos` pages exactly as many
  repositories as the `idx:` line can describe; `ask` never lists a secret file as a
  source; root-level `.env`, `.npmrc` and similar are recognised as secret paths; a
  symbol that lost its last caller loses its usage rank on the next index pass.
- **`search_symbols` finds what was meant.** `kind` filters inside the query before
  the limit (twenty variables called `user` no longer hide the one function),
  matching is ranked and tolerates a typo (`mode`: auto, exact, prefix, fuzzy),
  repositories are interleaved, `end_line` is returned, `project_id` is optional,
  and the answer no longer lists repositories the caller may not read
  (`blocked_repos`, `access_notice`, `hidden_symbol_count` are gone from
  `search_symbols`, `find_consumers` and `get_api_surface`).
- **An incremental index no longer fails for ever on a busy repository.** When the
  shallow clone has moved past the revision the index was built from, the pass
  rebuilds from the checkout instead of asking git for a diff that cannot be taken.
- **Tool descriptions over 300 characters on `/mcp` are shortened.**
- **`howto` follows the code into its config loader.** A connection or auth pattern
  that reads `config.databaseUrl` now also shows the loader that reads
  `process.env.DATABASE_URL` or `os.Getenv(...)` (TypeScript, Go and others, not only
  pydantic settings), lists the names it reads that belong to the topic, and the
  secret-store path it names. Helper calls such as `required("DATABASE_URL")` count
  as reads inside a loader file.
- **Credential files named `<anything>credentials<anything>.json` are never indexed or
  returned**, and a JSON file whose content says `"type": "service_account"` is
  refused by the content check whatever its name.
- The `celmis-mcp` skill gave the tool count as 18; the server has 48 on `/mcp`, and the
  developer profile adds nine more on `/mcp/dev`. The skill now says so.
- **A refused finding folded into the summary no longer breaks it.** A body cut inside a
  code fence is closed again, so the rest of the summary (and Bitbucket's tag
  rewriting) is not swallowed as code; a malformed `Retry-After` on Bitbucket no
  longer aborts the review; the GitHub review body and the classic layout follow
  the review language.

- **Bitbucket: an inline comment the API would not place is no longer lost.**
  A refused finding is folded into the summary comment ("Findings without a
  place in the diff") with its position and explanation; GitLab does the same
  for a refused discussion.
- **Bitbucket: comments on unchanged lines are anchored by both sides** (`from`
  and `to`), a 429 is waited out once (honouring `Retry-After`, capped at 30 s)
  before the comment counts as refused, and the description update sends back
  every field it read (`draft`, `close_source_branch`) so a rewrite does not
  reset them.
- **A Bitbucket pull request is no longer "skipped, no diff" when it has one.**
  Bitbucket answers `/pullrequests/{id}/diff` with a 302 and an empty body;
  the guarded client never follows a redirect on its own, so the diff read as
  empty and the pull request got only a quiet "no diff content" note. The provider
  now follows the redirect itself — at most three hops, same host only — asks
  for `text/plain` and reads the bytes as UTF-8. When the diff is still empty
  and the diffstat lists files it retries (by commits, then 2 s and 5 s later)
  and then fails the run and says so on the pull request; a PR with no files
  stays a quiet skip. When the diffstat cannot be read either, the run fails
  with a sentence of its own (the diff could not be verified) instead of
  skipping quietly, and a transport error on a Bitbucket read is reported as
  "Bitbucket request failed (<error type>)" without the exception's text. GitHub and GitLab treat a 3xx as an error instead of an
  empty answer, and both now report how many files the PR has
  (`PullRequest.reported_files`), which the "check reviewable changes" gate
  uses to tell a lost diff from an empty change-set.
- **Cyrillic (and other non-ASCII) file names are anchored.** git writes such
  paths quoted with octal escapes in diff headers; they are decoded, so hunks,
  findings and inline comments name the real file.
- **Applying a fix on Bitbucket follows the redirect on the file read** and
  quotes the path.
- **Editing a pull request's title or description no longer starts another
  review** of a commit that is already reviewed (Bitbucket `pullrequest:updated`,
  GitLab `update`). A failed or skipped last run, a new commit and a PR never
  seen are still reviewed. This also keeps `summary_target=description` from
  re-triggering itself.
- **Integration pass over the new surfaces.**
  - Comments written through the token owner's account are that person's: the
    reviewer ignores only comments that carry its markers or come from a bot
    account, so a person on a personal token can use the commands and teach it.
  - The business-logic agent reads the whole pull request, also in an
    incremental review, so a requirement met by an earlier commit is not
    reported missing.
  - A thread the reviewer resolved itself after a push is not read as feedback
    from a person, and a reply, thumb or resolved thread from somebody who may
    not command the reviewer in that repository teaches nothing.
  - The guide at the end of the completed comment lists only the commands the
    repository has not switched off (chat, memories, task context), and the
    wording of `start-review` and `review --force` says what each really does.
  - "Same commit already reviewed" is decided only by the commit of the last
    complete, posted review, so a failed or partial run is retried.
  - `GET /api/pull-requests/{id}/commands` answers 404 to somebody who may not
    read the repository.
  - Memories hide the repository, pull request and author they were taught from
    when the reader may not read that repository.
  - A redundant index on the productivity events table was removed from its
    migration (the model never had it), so the migration chain and the models
    agree; every new revision downgrades.

### Tests


- `scripts/dev_mcp_journey.py` runs the whole developer journey over real HTTP on an
  in-process Celmis: users in six roles, teams and rules over REST, tokens issued by the
  superadmin over REST (developer A, developer B, expired, revoked), the scenarios through
  a real MCP client with per-call size and latency against a grep-and-read baseline, a
  security matrix (84 checks), and a leak scan of every captured output, log and audit row.
  `--real` runs the three developer requests on clones of real local services and keeps the
  results outside the repository. Two scenarios were added to the gold file (auth like
  service X; credentials of service X used in service Y).

- Leak tests plant runtime-generated fake secrets in a synthetic repo (DSNs, headers,
  YAML/JSON, PEM, base64, URL-encoded) and assert none reaches the output of `howto`
  or of any existing tool; a table of every tool on both servers fails when a tool is
  missing from it, and a negative control proves the check can fail.

### Integration review fixes

- **The pull-requests list names only repositories the caller may read.**
  `GET /api/pull-requests` (rows, the total and the repository facet) filters by
  the same per-repository permission as the other review routes; a member no
  longer sees titles and authors of a closed repository.
- **REST and MCP read a repository the same way.** When an access rule names only
  another team, a team that holds a read grant on the repository is now refused by
  REST too, as MCP already did: a rule narrows, a grant is only the fallback.
- **The repository groups API is scoped.** The list shows only the repositories
  the caller may read (a group with none is hidden, except from workspace
  managers); creating, renaming, adding to, removing from and deleting a group
  needs editor or above and `review` permission on every repository in it. A
  group the caller cannot see answers 404.
- **An access rule names a registered repository.** `PUT /api/access/rules`
  resolves the slug (`provider:owner/name`, a bare `owner/name`, or the registry
  slug) to the registered one and answers 404 for an unknown repository, so a
  rule can no longer be written against a spelling that never matches.
- **A self-service token carries exactly the write scopes it was granted**, not
  every write scope the profile allows.
- **Redaction ReDoS closed.** The central redactor and the secret scanner no
  longer take quadratic time on a long run of whitespace: runs longer than 64
  whitespace characters are collapsed before matching and every whitespace
  quantifier is bounded. One crafted file could pin a worker for minutes.
- **More real secret shapes are redacted:** markdown table rows and bold or
  code-quoted names, XML name/value pairs in either order, SQL
  `PASSWORD '...'` and `IDENTIFIED BY`, `sshpass -p`, and `netrc` entries.
- **The literals floor reaches every model-bound text.** `howto`, the PR chat,
  the cross-repository drift check and the exploration agent mask the values of
  secrets the instance itself knows, on top of the central rules. The floor moved
  to `src/security/secret_literals.py`.
- **Two more grep oracles closed.** The developer profile's `grep` and the
  exploration agent's `grep_in_file` match against the redacted text, so whether
  a guessed prefix "hits" no longer says anything about the hidden value.
- **The issue resolver's first check of a branch no longer waits on another
  pass.** On PostgreSQL the state row is created in its own transaction with
  `ON CONFLICT DO NOTHING`, so a second pass sees the row locked and reports
  busy at once.
- **The productivity migration is idempotent.** `e3b8d0f2a478` skips tables and
  indexes that already exist and its downgrade tolerates a second run, so a
  database that had them created by hand upgrades cleanly.
- **The compose file forwards every documented setting** the API reads (MCP
  limits, the previous JWT secrets, trusted proxy, extra secret path globs, the
  background-job intervals and budgets, the PR chat and bot-handle settings and
  the learning thresholds). The API service has no `env_file`, so a variable not
  listed there never reached it.
- **Docs corrected.** `@celmis pause` never existed (the Pause button does; the
  dead `command` pause reason is gone); `@celmis remember:` trust follows the token
  owner and `memory_trusted_commenters`, and workspace roles apply on the
  Memories page; the productivity API lives under `/api/analytics/productivity`;
  the MCP skill and `server.json` teach `issue-token --user --workspace --repos
  --days`; a refused token answers 403 with the reason; the howto scope is
  `read:graph` on `/mcp/` and `read:code` on `/mcp/dev/`; the MCP tool count is 49
  (33 read, 16 write) everywhere, and a test now reads it from the loaded tool
  map instead of the source literal; the Jira, learning, issue-sweep and
  productivity settings are documented; the plugin README says `CELMIS_URL` must
  be `https://`.
- A tracked merge leftover (`models.py.orig`) was removed and `*.orig` and `*.rej`
  are ignored; `scripts/dev_mcp_journey.py` and `scripts/dev_mcp_e2e.py` are
  executable.

### Upgrade notes

- Every GitHub, GitLab and Bitbucket webhook installed before this release lacks the
  comment, thread, approval or push events (see the BREAKING section for the list per
  provider) until it is repaired: use "Repair all webhooks" on the webhooks page. The
  installer subscribes new hooks only, so a hook nobody repairs keeps reviewing but
  ignores `@celmis` commands and feedback.
- The database moves in one chain with a single head. From v2.3.5 run
  `alembic upgrade head`: twelve revisions apply in order, ending at
  `b3e9d27f5a40`, and each one downgrades. The MCP token and audit tables sit
  between the feedback-learning revision and the index-branch column.
- Before the first start of this release: issue per-person MCP tokens, and run
  `analyzer access bootstrap --team <team> --visibility code --all-unruled` for
  the teams that need their old access (see the BREAKING section).
- The webhook repair above, the per-person MCP tokens and the access bootstrap are the
  only manual steps.
- `CELMIS_UNRULED_REPO_ACCESS=open` also restores the old reading of the review
  features on a single-tenant install. It is a stopgap.

## [2.3.5] — 2026-10-06

### Security

- **The in-app agent is bound to the asker's workspace membership.** Every
  agent verb (and the MCP tools built on the same actions) now refuses a
  caller who is not a member of the workspace; before, several reads and
  writes (spend, alerts, jobs, repository list, audits, docs, auto-review)
  ran for a non-member holding a workspace id.
- **Only the author of a plan — or the workspace owner — may press it.**
  `POST /api/automation/execute` let any member run another member's plan
  (plan ids are visible in history). Other members, other admins and global
  admins who are not the owner now get 403. Roles are still re-read at
  press time.
- **Issues without a named repository no longer include repositories the
  asker's team may not read** (rows, totals and status counts). New optional
  `exclude_repo` filter on `/api/issues`.

### Changed

- **Spend and budget are for workspace owners and admins** (and global
  admins): `/api/spend/summary`, `/daily`, `GET /budget`, the agent's and
  MCP's `get_spend` / `get_budget`, the Usage page and the settings spend
  card (shown as admin-only instead of an error). `/api/usage/summary` is
  unchanged.
- **Review cost is for workspace owners and admins**: `cost_usd` is left out
  of review history, run detail, PR runs, review analytics and the MCP
  `get_review` tool for other roles; the analytics cost tile is hidden, not
  shown as $0.
- **Workspace owners and admins hold every repository of their workspace**
  — in the grant check every per-repo route and agent/MCP action uses, and
  in code (research) access. Owners/admins of another workspace get
  nothing. Viewers, members and editors keep team grants.
- **Repository lists show only what the asker may read**: `GET /api/repos`,
  the agent's `list_repos`, MCP `list_workspace_repos`, the review-settings
  overview and the agent's settings snapshot (including its auto-review
  count).

### Fixed

- **Agent: changing a repository-scope review setting or guidelines always
  failed** (`TypeError` — the policy upsert gained an argument the action
  never passed).
- **Agent: the review-a-PR card refused viewers** that the action and route
  allow with a review grant.

### Tests

- `tests/automation/test_agent_role_matrix.py`: every agent verb × every
  role (viewer … owner, team grants, non-member, other workspace, global
  admin, superadmin), card-vs-action and agent-vs-MCP parity, cross-workspace
  ids, plan press. A new verb without a row fails CI.

## [2.3.3] — 2026-10-05

### Added

- **The in-app agent reads and explains, and does far more.** The chat went
  from 10 verbs to 33. New reads: the review settings in force for the
  workspace or one repository (each value with where it comes from — repo,
  workspace or built-in), review history and one run's findings, issues,
  questions about the code (the Q&A pipeline) and code search (symbols,
  usages, owners, architecture), spend, usage and budget, alerts, jobs, the
  dependency-audit delta and SBOM link, and workspace members. Settings,
  review runs, spend, usage, alerts, jobs and the audit delta are answered by
  a second model call that explains the real data rather than generic text.
  New writes, each shown as a plan and run only on a second press with the
  same role checks as the pages: review a PR or every open PR of a
  repository, re-index repositories, change an issue's status, set the
  budget, acknowledge an alert, retry or cancel a job, cancel an audit.
- **MCP: 48 tools on the HTTP mount (32 read, 16 write).** Every new agent
  verb is a tool too, plus the review-configuration verbs
  (`get_review_settings`, `update_review_setting`, `propose_review_rules`,
  `generate_review_rules`). New scope `write:config`. `/api/mcp/token` and the
  MCP settings page can issue write scopes on explicit request, bounded by
  the caller's role (`write:config` / `write:repos`: owner or admin;
  `write:reviews`: editor and above); the default token stays read-only.
- **Pull Requests summary cards.** Reviewed today, Awaiting review (open PRs
  into a targeted branch with no completed review at their current head,
  read from the providers' cached listings, so repositories in manual mode
  count too; partial results are shown as "≥N") and Needs attention (latest
  review failed, requested changes, or an open critical/error finding).
  Clicking a card filters the list to exactly those PRs.

### Changed

- **Target branches are applied before queueing.** Bulk review (page, agent
  and MCP — one shared action) no longer queues PRs whose base branch the
  repository's target branches leave out; they are returned as skipped and do
  not count toward the bulk limit. The open-PR list marks them, sorts them
  last and leaves them out of the "review all" count; reviewing one by hand
  asks for confirmation. Webhooks (GitHub, GitLab, Bitbucket) and the GitLab
  poller record the gate skip without running a review job. The
  orchestrator's target-branch gate stays the authority.
- **MCP write tools enforce their scope on every call** on the HTTP mount,
  not only in `tools/list`. Legacy scope-less tokens and `admin` still pass.

## [2.3.2] — 2026-10-05

### Added

- **Self-hosted GitLab.** A GitLab connection takes a "GitLab URL" (own domain
  or a sub-path such as `https://host/gitlab`; gitlab.com when empty). Every
  GitLab operation — clone and fetch, merge requests, branches, review
  comments, approvals, descriptions, webhook install, polling, reviewer
  assignment, apply-fix, links — goes to the workspace's instance. The URL is
  checked like the LiteLLM proxy: https, no credentials or query, public
  addresses only, the address pinned on every connection; an internal host is
  allowed only by the operator (`GITLAB_ALLOWED_HOSTS`, plain http only by
  `GITLAB_HTTP_ALLOWED_HOSTS`), a private CA through `GITLAB_CA_BUNDLE`. TLS
  verification cannot be turned off. The token no longer appears in clone URLs,
  process arguments or `.git/config`; a webhook from another instance than the
  workspace's is refused.
- **The review settings panel folds**: Global, the repository list and every
  repository have a chevron; Global lists its sections with counts too; the
  state is remembered per user; tree keyboard navigation and Collapse all /
  Expand all.

### Fixed

- The full repository name no longer covers the "Per repository" heading; it is
  shown beside the panel and only when the name is cut off.

### Changed

- **Agent prompts are customised with guidelines that are ADDED, not swapped
  in.** Each agent in Code review settings → Custom prompts (Global and per
  repository) now has "Guidelines (added to the built-in prompt)": up to
  2,000 characters, appended after the agent's own prompt in a delimited
  `Team guidelines for <agent>` block that says they refine focus and
  wording but never override the prompt's scope, evidence, severity and
  output rules. A repository's guidelines replace the workspace's for that
  agent (as in Kodus, Qodo and Bito) unless "Also keep the workspace
  guidelines" is switched on (as CodeRabbit's `inheritance: true`), in
  which case both apply and the repository's win a disagreement. Replacing
  the whole prompt moved to "Advanced: replace the built-in prompt", with a
  warning; guidelines are still added to a replaced prompt. The preview
  folds the agent's own prompt and highlights the blocks added to it. The
  Claude Code engine gets every running agent's guidelines; the chat
  assistant can set them (`agent_prompt_guidelines`); the API accepts
  `agent_prompt_guidelines` / `agent_guidelines_extend` on repository
  policies and `PUT/DELETE /api/agents/{name}/guidelines` for the workspace.

### Migration

- **`c5d6e7f8a9b0` sorts the existing per-agent prompts.** Until now every
  per-agent prompt REPLACED the built-in one, so a short list pasted into
  "Defect" or "Security" silently dropped the tuned prompt. Each stored
  repository override is now classified: at most 2,000 characters, no
  output contract (no JSON, no `"reasoning"`/`"severity"`/`"file"` field,
  no "reply with"/"output format") and no `You are …` opening → moved to
  guidelines; anything else stays a replacement and behaves as before. Each
  conversion is logged by repository and agent (never the text). The
  workspace prompts (credential store) are sorted by the same rule once, at
  the first API start, and logged the same way. Downgrade restores every
  converted repository entry; `python -m src.review.prompt_guidelines_cli
  revert` does the same for the workspace prompts.

## [2.3.0] — 2026-10-05

Code review reaches parity with Kodus and goes past it: one settings page for
the workspace and every repository, pull-request actions, new review
categories, a rules library, a visible review pipeline, a chat assistant that
remembers and acts, and a refreshed visual system. Three new migrations run on
start (`f1a2b3c4d5e6`, `a7b8c9d0e1f2`); no repository reviews differently right
after the upgrade except where noted under Changed.

### Added

- **One settings page for code review** (`/review-settings`): "Global"
  (workspace defaults) and "Per repository" with search and an
  "Overridden N" count per repository; sections General, Review categories,
  Filters, Prompts, PR summary, Rules, Messages, Advanced. Every field says
  whether it is overridden here, inherited from Global or the built-in, and can
  be reset to what it inherits. The old Review defaults, Review policies and AI
  Agents pages redirect to the matching section. Resolution everywhere is
  repository → workspace → install → built-in.
- **New settings at both levels**: run on draft pull requests, approve when
  clean, request changes on critical findings, status feedback on skips,
  committable suggestions, apply filters to rules, summary placement and
  behaviour, base instruction, custom messages, opt-in agents
  (`enabled_agents`). `GET /api/review-settings/overview`.
- **Target branches take patterns**: globs (`release/*`) and exclusions
  (`!master`); an exclusion wins, a list of exclusions only means "every other
  branch". The skip reason names the pattern that decided.
- **Review categories Performance (on) and Business logic (opt-in)** next to
  Bug, Contract and Security; findings are grouped "By category" in the summary.
  Business logic checks the change against the PR description and its
  acceptance criteria and skips quietly without one. A **base instruction**
  (up to 2,000 characters) tells every agent how to write its comments.
- **The review pipeline is visible**: every run records its stages (received,
  settings, each gate, each agent with model and tokens, summary, publish,
  issues) with status, duration and reason; skips at the webhook and duplicate
  requests are recorded too. The Pull requests page expands a PR into its
  reviews and a review into its stage timeline.
- **Manual review of every open pull request** on GitHub, GitLab and
  Bitbucket: all target branches, every page, search, branch filter, "Review"
  and "Review all open PRs" (up to 25, through the queue).
- **The Celmis agent remembers the conversation** (last 8 exchanges, per chat)
  and can propose review rules, generate them for a repository, or change a
  review setting — each only after you confirm, with the same permissions as
  the settings page. It knows how to give another team access to explore code.
- **Visual system**: a teal primary (green now means only success), a warm
  "changed from default" tone, severity and status colour scales used
  everywhere with an icon beside every colour, WCAG AA contrast in both themes,
  option cards, segmented controls, slider, skeletons, empty states, motion that
  respects reduced-motion; the review pages (pull requests, issues, rules,
  analytics, history) are rebuilt on it. Code review tabs: Review history, Pull
  requests, Issues, Review rules, Settings, Analytics, More.
- **Pull-request actions on GitHub, GitLab and Bitbucket.**
  `approve_when_clean` approves a complete review with nothing to post and
  takes the approval back on a later run that is not clean (GitHub dismissal,
  GitLab unapprove, Bitbucket DELETE approve). `request_changes_on_critical`
  blocks on a critical finding (GitHub REQUEST_CHANGES, Bitbucket
  request-changes; GitLab has no such action, so it withdraws its approval and
  says so in the summary) and lifts the block when the next run has none.
- **The summary in the PR description** (`summary_target: description`),
  between `<!-- celmis:summary:start/end -->`, with
  `summary_existing_description` (append / replace / complement — one short
  LLM call that falls back to append) and `summary_on_new_commits`
  (nothing / append / replace). The summary comment then keeps the verdict and
  findings only.
- **Custom messages**: `message_started` and `message_finished_header`, with
  `{commit}`, `{agents}`, `{files}` and `{pr_number}`; anything else in braces
  stays as typed.
- Bitbucket Cloud renders a suggested change as a ```diff block: its "Suggest
  code" feature is editor-only and has no documented markdown for API comments.
- **Review rules** (Code review → Review rules, `/admin/review-rules`,
  `/api/review-rules`). Rules every review agent enforces, for the whole
  workspace or for one repository — a repository rule with the same title
  replaces the workspace one. Rules come from four places: written by hand,
  copied from a built-in library of about forty (PHP, JS/TS, Vue, Python,
  SQL, security, performance, general), generated for a repository by the
  workspace's review model (booked as `rules_generate`), or imported from
  the repository's own CONTRIBUTING / CLAUDE.md / AGENTS.md / Cursor and
  Copilot instructions / .editorconfig / ESLint / PHPCS / Ruff files.
  Everything a machine wrote arrives pending and reaches no review until it
  is approved. Agents cite the rule a finding violates; the finding takes
  the rule's severity and shows the rule's name on the pull request.
  Migration `a7b8c9d0e1f2`.

### Fixed

- **Bitbucket pull-request lists work with access tokens** (Bearer); they
  failed with 401 and showed only the first 50 pull requests on every provider.
- **A queued review whose provider credential was missing no longer stays
  "running" forever**; it ends as failed with the reason.
- **Access rules now cover every way into the code**: code search, generated
  documentation and the MCP graph tools apply the team's research rules (also
  on single-tenant installs); free Cypher is refused where a rule restricts the
  repository; every MCP tool re-checks a refused caller.
- **An MCP token answers for the workspace it was generated in**, not the
  user's highest-ranked one, and stops working when they leave it.
- **A team member can be added by email** or picked from the workspace's
  members; the field used to accept only an internal id it never showed.
- **The theme toggle drives dark mode**; `dark:` styles followed the operating
  system before.

### Changed

- **A GitHub review no longer approves or requests changes on its own.** The
  review event used to follow the verdict, so every clean review was an
  APPROVE and every blocking one a REQUEST_CHANGES. It is now COMMENT unless
  the repository turns on `approve_when_clean` or `request_changes_on_critical`
  (both off by default). Approvals left by earlier versions are not touched.
- **A fix hint is no longer rendered as a committable block.** `suggestion`
  (often prose, e.g. "=== / !==") is shown as a plain block; only the new
  exact replacement, `suggested_code`, can become a GitHub ```suggestion /
  GitLab ```suggestion:-0+N block, and only with `committable_suggestions` on.
- **A skipped review says so.** With `status_feedback` (on by default) a draft,
  oversized, empty or off-target pull request with no placeholder to rewrite
  gets one brief marked note, rewritten in place on later skips.

### Compatibility

- A repository policy's existing per-folder rules (`folder_rules`) are not
  converted and keep working exactly as before, edited where they always
  were; the rules page lists them read-only beside the new rules.

## [2.2.4] — 2026-10-04

### Fixed

- **A branch picker opens in about a second on a repository with thousands of
  branches.** 2.2.3 listed every branch, but did it by walking every provider
  page before answering: ~19 s on a real Bitbucket repository with 2,092
  branches. Where the provider can search branch names (GitLab, Bitbucket) the
  full walk is now off the request path: a search goes to the provider
  (~0.7 s, every branch still findable), an empty query reads only the newest
  page with the default branch on top (~1.2 s) and says there is more, and a
  full listing already in the cache answers anything at once. GitHub, which
  has no branch-search API, keeps the capped full walk. The cache now keeps a
  listing for 5 minutes instead of 90 s.

## [2.2.3] — 2026-10-04

### Added

- **Workspace review defaults** (Code review → **Review defaults**, `/admin/review-defaults`). A workspace now
  sets, once for all its repositories: which agents take part (verifier included) and each agent's model and
  output limit, the comment threshold, the inline-comment cap, the PR summary and its instructions, the
  "review started" comment, the review language, ignore paths and target branches. Every repository inherits
  them and can override any field on its own policy page, which shows "overridden here" / "inherited from
  workspace" / "install default" with a reset to the inherited value. Resolution everywhere — orchestrator and
  API — is repository → workspace → install default → built-in. `GET|PUT /api/review-defaults` (owner/admin
  or global admin write, members read; audited). Per-agent models and the language stay where they already
  lived, in the workspace LLM settings, so there is one copy of each. Migration `e4c8a1f7b2d9`: repository
  fields that only held the old defaults (`[]`, `true`) become "inherit", explicit values stay — no
  repository reviews differently right after the upgrade. The "Agents & prompts" tab of a repository now shows
  each agent's participation switch together with its model and output limit.

### Fixed

- **Branch pickers show every branch and can search them.** The branch lists
  on Repositories (the branch chip and the PR filter), Dependencies (the
  run-wide override and the per-repository table) and the review policy's
  target branches read one provider page — 100 names — and presented it as the
  whole list. The server now follows every page (GitHub `Link`, GitLab
  `X-Next-Page`, Bitbucket `next`) up to 5,000 names, caches the listing for
  90 s per repository and credential, and searches it (`?q=`, case-insensitive
  substring; GitLab and Bitbucket are also searched server-side when the cap
  cut the listing). The default branch comes first, then the most recently
  updated where the provider says so (GitLab, Bitbucket), else A→Z. Every
  picker is one searchable, keyboard-accessible combobox that says how many
  matches it is not showing. The review-policy list now comes from the
  provider too; it read the local clone, which is single-branch.

### Changed

- `PUT /api/review-policies/{slug}`: `target_branches` and `disabled_agents` follow the other optional fields —
  absent keeps the stored value, `null` inherits, a list (even `[]`) is the repository's own. Policy reads may
  return `null` for `target_branches`, `disabled_agents`, `ignore_globs`, `summary_enabled` and
  `started_comment_enabled`, with the resolved value in the matching `*_effective` field and its origin in
  `sources`.
- `GET /api/repos/{slug}/branches` returns an object —
  `{repo_slug, branches, default_branch, total, truncated, source, error}` —
  instead of a bare list, and takes `q` and `limit` (default 100, max 1000).
  `GET /api/review-policies/{slug}/branches` takes the same parameters and
  gains `total`, `truncated` and `source`.

## [2.2.1] — 2026-10-04

The version jumps from 0.2.1 to 2.2.1 by the maintainer's decision; nothing in
the compatibility promise changed with it — upgrade the same way as before
(new images, migrations run on start).

### Added

- **The review announces itself and ends in one Kodus-style summary.** On
  GitHub, GitLab and Bitbucket a "🔄 Celmis is reviewing this PR…" comment is
  posted as soon as a review starts (commit, agents, file count), and the same
  comment is rewritten in place into the summary: verdict, **Summary** (a short
  overview of what the PR changes), **Changes walkthrough** (one line per file,
  up to 30), **Findings** (by severity and by agent, top findings with links),
  and scope/performance in a collapsed block. The overview and walkthrough come
  from one extra cheap LLM call on the review's own client (booked as
  `review_summary`, 45 s timeout, no retries); if it fails the summary is
  rendered without those sections — the review never fails because of it.
  Skipped and failed runs finalize a placeholder ("⏭️ Skipped: …" /
  "❌ Review failed: …") but never overwrite a finished summary. A summary that
  could not be written now marks the run PARTIAL with `post_error` on every
  provider (it already did on Bitbucket).
- **Per-repository review customization, Kodus-style.** The review policy page
  is organised into tabs — General, Agents & prompts, Rules, Comments & summary,
  Ignore paths, Models & limits, MCP sources (deep-linkable with `?tab=`).
  - Every overridable agent, the verifier included, can have its own system
    prompt per repository, with preview, an inherited/overridden badge and
    reset. The verifier's prompt override was stored but never read; it is now
    honoured (repo → workspace → built-in).
  - Structured custom rules: title, file glob, severity hint and the agents a
    rule applies to; old `{pattern, prompt}` rules work unchanged.
  - Suppressed rule ids, per-repo review language, inline-comment cap (1–100),
    summary on/off, summary instructions and the "review started" switch.
    New nullable columns on `repo_review_policies` (migration `d7a3e9c51b64`).
  - The AI Agents page says that a repository override wins and shows, per
    agent, in how many repositories it is overridden, with links
    (`GET /api/review-policies/overrides-summary`, workspace-scoped).
- **Webhooks install themselves.** "Install webhook" / "Repair webhook" on every
  repository row creates (or updates in place, never duplicates) the review
  webhook on GitHub, GitLab or Bitbucket with the workspace's secret, and turns
  auto-review on. Registration through the API with `auto_review` tries it too;
  a refusal never fails registration and comes back with the reason and the
  token permission to add. Manual setup stays one click away. Requires a public
  `PUBLIC_BASE_URL`. `POST|GET|DELETE /api/repos/{slug}/webhook`. Repository
  lookups for webhooks are case-insensitive (fail-closed on ambiguity).
  The empty Issues and Pull requests pages now say that nothing has been
  reviewed yet and link to installing the webhook or running a review.
- **The Celmis agent knows the product.** A packaged knowledge base (29
  sections, EN/UK/RU keywords) is searched per question and sent with the
  prompt; answers are concrete numbered steps with real page names, in the
  user's language, and say whether the asker's role allows the action.

### Changed

- **Embeddings are an installation-wide setting** edited by a global admin
  from any workspace (`PUT /api/llm/embeddings`), and LiteLLM is offered for
  them: the installation embeddings proxy is the default workspace's proxy and
  can be connected inline from the Embeddings card. Saving embeddings from a
  non-default workspace used to be silently discarded; it is now stored where
  it is read, or refused with a reason. A workspace owner who is not a global
  admin can no longer change embeddings.
- **A workspace owner grants admin and editor** (and member/viewer) in their
  own workspace; the owner role itself stays with the superadmin, and an admin
  still manages only members and viewers.

### Fixed

- Review policies help no longer says the verifier always runs (it is opt-in).

## [0.2.1] — 2026-10-03

### Added

- **Access requests.** A signed-in person whose only workspace is their
  personal one — password, Google or SSO — can ask for access in general
  (dashboard banner, `/access-request`, optional comment up to 1000
  characters; one pending at a time, cancellable, re-askable after a
  rejection; a cancel racing an approval is 409, never a "cancelled" request
  over granted memberships; access given another way — the Users page, an
  accepted invite — closes it as approved). The request names no workspace and the requester sees none
  until it is approved. The superadmin alone decides on **Administration →
  Access requests**: approve with one or more (workspace, role) pairs, applied
  atomically through the membership writer (`change_memberships`, one audit
  row each, `via="access_request"`), or reject with a required reason.
  Deciding twice is 409; create, cancel, approve and reject are audited. The
  decision shows on `/access-request` and as a toast on the next visit, the
  switcher re-reads its list, and with SMTP configured the requester is
  emailed. New table `access_requests` (migration `f6b1d3a8c240`). API:
  `POST|GET|DELETE /api/access-requests[/me]`, `GET
  /api/admin/access-requests?status=`, `POST
  /api/admin/access-requests/{id}/approve|reject`.
- **Administration → Users: "No team access" filter**
  (`GET /api/admin/users?no_team_access=true`) — accounts with no workspace
  but their personal one, any sign-in method, newest first, with their
  sign-in methods and sign-up date.
- **Invites reach people without an account, end to end.** The landing page
  says who sent the invite, and signed out offers sign-in, sign-up (when
  password login is on), Google and SSO, each returning to the link. A dead
  link says whether it expired, was revoked or was used; opening a used link
  again as the person it was for opens the workspace. The inviter is told
  when the link was also emailed.
- **Invites are redeemed at a verified Google / SSO sign-in.** Pending
  email-bound invites for the address the identity provider marks verified
  are redeemed automatically, through the same path as accepting the link —
  the inviter's right re-checked, audited, single use. Password accounts are
  never redeemed by their address (it is not verified), including one that
  also has Google/SSO linked; they accept through the link. The automatic
  path never changes an existing member's role (the invite is used up,
  `invite.auto_redeem_skipped`), and removing a member revokes the live
  invites addressed to them for that workspace (`invite.revoked_on_removal`).

- **Administration → Users (`/admin/users`), for the superadmin.** Search
  accounts, see each person's workspaces and role in each, change a role, add
  a membership, remove one — so one person can be admin of several
  workspaces and editor of several others. API: `GET /api/admin/users?q=`,
  `GET /api/admin/workspaces`, `GET|PUT|DELETE
  /api/admin/users/{user_id}/memberships[/{ws_id}]`. Every membership change
  from any page is now audited as `workspace.member_role_changed` (actor,
  person, workspace, old → new role, which path).

- **Manual prices for LiteLLM proxy aliases.** An alias on a workspace's own
  LiteLLM proxy names whatever the proxy maps it to, so Celmis could price it
  only when the model behind it was in LiteLLM's table; a fine-tune or a
  custom upstream was recorded with an unknown cost. Settings → LLM now shows
  a **Model prices** table under the connected proxy: every alias, its mode,
  the model behind it, the effective price in USD per 1M input/output tokens
  and where that price came from (Manual / Proxy / LiteLLM table / Unknown).
  A workspace admin can set a price per alias or reset it to automatic;
  members see the table read-only. One resolver
  (`src/llm/proxy_pricing.py`) now prices every workspace-proxy call — review
  and agent calls, chat streaming, embeddings and the spend ledger — in this
  order: the manual price, an amount the response says was charged, the price
  the proxy declares in `/model/info` (`input_cost_per_token` /
  `output_cost_per_token`, which was ignored until now), LiteLLM's table price
  of the underlying model, unknown. New `cost_source` values `manual_price`
  and `proxy_price`. Embeddings use the default workspace's prices, because
  they run on its proxy. Prices are stored per workspace in the LLM config
  (`model_prices`), set through `GET`/`PUT /api/llm/litellm/prices`
  (admin-only write, validated before anything is written, audited as
  `llm_model_price.updated`), and apply to calls made after they are saved —
  past ledger rows are not rewritten. The installation gateway is unchanged.
  An alias is no longer priced by its own name: one called `gpt-4o` that runs
  something else, or whose `/model/info` the proxy refuses, is Unknown both in
  the table and in the ledger (the two share one resolver). The proxy's
  declared prices are cached for up to an hour; **Refresh from proxy**
  (`GET /api/llm/litellm/prices?refresh=true`) re-reads them. Writers of the
  workspace LLM config are now serialised per workspace, so saving the main
  LLM form at the same moment as a price no longer drops the price.
- **The enterprise licence can be entered from the UI.** A global admin
  pastes the key into the Edition card on **Admin → Health**
  (`GET`/`PUT`/`DELETE /api/license`, `src/ee/license_router.py`). It is
  verified first — an invalid, expired, not-yet-valid, wrong-issuer,
  featureless or oversized key is refused with the reason and nothing is
  stored — then kept encrypted in the credential store under an
  installation-wide slot, and applied without a restart: the granted features
  are mounted, `/api/capabilities` reports `enterprise` at once, and the
  Analytics tab and the SSO button appear without a reload. Removing it, or
  replacing it with one that drops a feature, unmounts those routes at once,
  and the per-request licence check now reads the licence in force rather
  than the one captured at start-up. Save, replace and remove are audited
  (customer, features, expiry — never the key). See
  [`ee/README.md`](ee/README.md#installing-a-licence).

### Changed

- **Licence precedence is `CELMIS_LICENSE_KEY` > `CELMIS_LICENSE_FILE` >
  the key entered in the UI.** While either variable is set the UI shows the
  licence as managed by the server environment and the API answers 409 to a
  save or a removal instead of storing a key the variable would shadow.
- **Who may grant a workspace role.** The superadmin is the env master
  account (`CELMIS_MASTER_EMAIL` + `CELMIS_MASTER_KEY`) and nobody else; other
  global admins keep their platform pages but are not superadmins. Granting,
  changing to or from, and removing **owner, admin or editor** is the
  superadmin's alone; a workspace's owner/admin manages **members and
  viewers**. A workspace admin can no longer demote the owner or another
  admin, nor mint a password-reset link for one. One rule (`can_change`,
  `src/users/roles.py`) behind every path: member PUT/DELETE, invite create
  and accept, the Users page. Invites carry only a role their creator may
  grant (403 otherwise), re-checked against the creator when accepted.
- **Creating a shared workspace is the superadmin's** (`POST
  /api/workspaces`); personal workspaces are still provisioned at sign-up.
  Deleting a workspace takes its owner or the superadmin — no longer any
  admin.
- **`editor` is the prompt editor.** Agent system prompts (`PUT/DELETE
  /api/agents/{name}/prompt`) and review policies (`PUT/DELETE
  /api/review-policies/{slug}`) need editor, admin or owner of the workspace;
  the policy write also needs the repository to be registered in that
  workspace, plus the team grant as before. A member with a `review` grant
  can no longer rewrite the prompts a repository is reviewed with. Resetting
  a policy needs `review` on the repo, like saving it (was `admin`).
- **Team roles** come from the shared role table (`TEAM_ROLES`): the
  workspace roles plus the team-only `reviewer`; `editor` is now accepted.
- The workspaces page draws only the controls the signed-in person can use:
  role pickers offer grantable roles, members above the actor show no
  change/remove/reset buttons, and a card's invites now act on that card's
  workspace rather than the active one.

### Security

- **Repository routes no longer reach another workspace's repository.** Every
  by-slug route under `/api/repos` (index, freshness, vault, pulls,
  branches, auto-review and branch settings) fell back to "a row this user
  registered", which could sit in a different workspace: a person removed
  from a workspace kept indexing its repositories, listing their pull
  requests and toggling their auto-review — with that workspace's stored
  token. Now only the active workspace's registration counts.
- `GET /api/review-policies/{slug}/branches` read any clone on disk by slug;
  it now requires the repository to be the workspace's.
- Team/repo grants are looked up among the active workspace's own teams. A
  grant written in one workspace decided access to another workspace's copy
  of the same repository.
- A team can no longer take a person who is not a member of its workspace.
- Signing up with the master address is refused: the master login adopts a
  password account holding it, which made a pre-emptive signup a route to
  superadmin.
- New test module `tests/security/test_tenant_isolation_matrix.py`: the
  admin, editor and member of one workspace against ~55 routes of another,
  via `X-Workspace`, the cookie and direct ids/slugs, with the other
  workspace's state read back afterwards.
- **No account takeover through membership.** Inviting an existing account
  by email enrolled it on the spot, without consent, and the workspace
  reset-link route then treated that membership as authority to mint a
  password-reset link. Since every account owns a personal workspace, any
  signup could take over any non-global-admin account, including the owner
  or admin of another workspace. Now a direct add happens only for somebody the
  inviter already shares a workspace with (everyone else gets an invitation
  to accept), and a workspace reset link requires the right to change the
  target in *every* workspace they belong to. In multi_tenant mode that in
  practice leaves the superadmin, or the account itself.
- Neither reset-link route (`/api/users/{id}/reset-link`,
  `/api/workspaces/{id}/members/{user}/reset-link`) mints a link for the
  master identity any more, including a password account the master login
  adopted by address. Previously a global admin could reset it and log in
  as the superadmin.
- `is_superadmin` no longer matches a Google/OIDC-bound account by the
  master address. It now follows the same rule as the master login's
  adoption, so tokens such an account already holds do not become superadmin
  tokens.
- An invite's granting authority is resolved by the issuer's user id (new
  column `workspace_invites.created_by_id`, migration `e5a7c2f19d63`). Older
  rows fall back to the email. Changing `CELMIS_MASTER_EMAIL` no longer voids
  the superadmin's pending invites.
- Creating a workspace writes its owner row through the membership writer,
  so the grant leaves a `workspace.member_role_changed` audit row like every
  other grant.

### Security

- **MCP graph tools are confined to the caller's workspace under
  `multi_tenant`.** `find_symbol`, `get_symbol`, `find_callers`,
  `find_callees`, `query_graph`, `cross_repo_edges`, `list_repos` and
  `list_groups` on the `analyzer mcp serve` server checked the `read:graph`
  scope and nothing else, and graph files live flat at
  `<data_dir>/<repo_slug>/graph.fdblite`. Any token with `read:graph` could
  read another tenant's symbol graph and run read-only Cypher against it by
  naming its slug. Each tool now requires the repository (or group) to be
  registered to the caller's workspace and researchable under the access
  rules; deny-globbed files are filtered from results, and raw Cypher is
  refused on a repository with path restrictions. Unknown, foreign and refused
  targets answer exactly like a missing graph. `single_tenant` behaviour is
  unchanged apart from the slug check below.
- **Repo slugs are validated before they become paths.** `repo_path`,
  `repo_data_path`, `repo_graph_path` and `repo_vault_path` refuse anything
  outside `[A-Za-z0-9._-]`, `..`, `.` and empty strings, and check that the
  result is a direct child of its base directory. `../` in a slug reached any
  graph file on the box. The API answers 404 for a refused slug.
- **The `/mcp` mount's research-access check now includes the tenant binding
  under `multi_tenant`**, for global admins too, so `get_api_surface`,
  `get_owner`, `get_architecture`, `route_incident`, `get_review_policy`,
  `get_my_access` and the project tools refuse a repository registered to
  another workspace. `list_deprecations` and `get_review` read only the
  caller's workspace.
- **REST:** under `multi_tenant`, routes guarded by `require_repo_permission`
  (`/api/intel/ownership|architecture|reverse-index/{repo_slug}` and their
  rebuilds, policy writes, repo delete) return 404 for a repository outside
  the active workspace, global admins included.
  `GET /api/review-policies/{repo_slug}/branches` no longer runs `git` in an
  unregistered or traversal path, in any mode. The deprecation consumer scan
  only walks the deprecation's own workspace's repositories under
  `multi_tenant`, and the branches route no longer accepts a user's
  registration row from a workspace they have left.
- **MCP project tools and `bootstrap_client`.** Under `multi_tenant`,
  `search_symbols`, `find_consumers`, `migrate_consumers` and
  `bootstrap_client` resolve a project's repositories only for a project in
  the caller's workspace; another tenant's project reads like a missing one
  instead of naming its repositories in `blocked_repos`. `bootstrap_client`
  returns `top_owners` only for a target the caller may research (it read
  any slug's ownership snapshot, so it handed out another tenant's top
  committers).
- **Raw group reads need unrestricted members.** `query_graph(group_name=…)`
  and `cross_repo_edges` return ids and files from member repositories, which
  cannot be filtered by path afterwards, so under `multi_tenant` they now
  require every member to be readable without path restrictions, as
  `query_graph(repo_slug=…)` already did.
- **Registering a repository whose slug is not a safe path segment is refused
  (422)** on `POST /api/repos` and the automation surface, before anything is
  stored. A row stored earlier with such a slug no longer breaks the
  repository listing, "index all" or the docs export.

## [0.2.0] — 2026-10-03

### Added

- **Celmis Enterprise Edition, and the licence that switches it on.** Two new
  features ship under [`LICENSE_EE`](LICENSE_EE) rather than the AGPL, in
  `src/ee/`, `web/ee/` and `tests/ee/` (see [`ee/README.md`](ee/README.md)).
  They are enabled by an offline signed licence — an Ed25519 (`EdDSA`) JWT
  verified at API start-up against a public key in `src/ee/license.py`, set
  through `CELMIS_LICENSE_KEY` or `CELMIS_LICENSE_FILE`. It never calls home.
  No licence, or an invalid or expired one, is the **community edition**: the
  enterprise routers are not mounted, the reason is logged as a warning
  (never the token), and everything else works as before. Each feature is
  mounted only if the licence lists it; a licence that lapses while the
  process runs stops serving them with a 403. `scripts/ee_mint_license.py`
  mints a licence from a private key kept outside the repository.
- **[EE] Single sign-on with Keycloak or any OIDC provider.** `POST
  /api/auth/oidc` verifies the id_token against the issuer's JWKS (issuer,
  audience/azp, Keycloak `typ`, expiry; RSA/PSS/EC algorithms only), links an
  existing account only for a verified email, never the master account, and
  can grant — or with `OIDC_ADMIN_ROLE_SYNC=true` revoke — global admin from
  an IdP role. The "Sign in with …" button appears only when the web side is
  configured (`AUTH_OIDC_*`) **and** the API reports the `sso` capability.
  A local Keycloak to try it with is in `deploy/keycloak/`.
- **[EE] Review analytics** at `/analytics`: reviews run, review time
  (average, p50, p90), cost per review from `review_runs.cost_usd`, findings by
  severity and category, and what came of them — fixed in the next commits,
  left open on merged PRs, fix rate — over 7, 30 or 90 days. For a global
  admin or the owner, admin or editor of the workspace. Without a licence the
  tab is hidden and the page says it is part of Celmis Enterprise.
- **`/api/capabilities` reports the edition.** `edition` is now `community`
  or `enterprise` (it used to be `full`/`partial`, which moved to
  `complete`), and `license` carries the granted features — plus, for a
  signed-in caller only, the customer and expiry. `/admin/health` shows them
  as an Edition card. `schema_version` is 2.
- **LiteLLM proxy as an LLM provider**: point Celmis at an existing LiteLLM
  gateway and use the models it routes, with the gateway's own keys, budgets
  and logging. Configured only in the UI by a workspace admin: the URL must be
  public `https` (no userinfo, query or fragment; private, loopback,
  link-local, metadata and CGNAT addresses refused after DNS resolution; the
  connection is pinned to the checked address; no redirects; 2 MB cap), and
  it is saved only after `/v1/models` answers with that key. URL and key are
  stored encrypted; the API shows a masked key and a fingerprint, the host to
  admins only. Model pickers list what the proxy serves. A LAN proxy needs
  `LITELLM_PROXY_ALLOWED_HOSTS`. Proxy aliases get no `cache_control`
  breakpoints unless the proxy reports Claude behind them (forwarded to a
  Gemini free tier they failed every call with a 429).
- **Issues**: findings followed across a PR's pushes by a line-free
  fingerprint, marked fixed when a later commit removes them, with status
  tabs, filters and per-row status changes (`/issues`, `GET/PATCH
  /api/issues`). "Fixed" needs the flagged line itself gone, not just its
  file changed; a finding the model re-words (new title, new rule id) on the
  same line re-finds its issue instead of opening a second one.
- **Pull requests**: every reviewed PR with its state from close/merge
  webhooks, review count and open suggestions (`/pull-requests`).
- **Ignore globs** per repository review policy: matching paths are skipped
  and cut from the diff the agents read. Matched without backtracking; at most
  eight `*` per pattern.
- **Comment threshold** per policy: findings below the chosen severity are not
  posted inline, and the summary says how many were held back.
- **Editor workspace role** between member and admin: may read analytics, has
  no workspace-admin powers. One role table (`src/users/roles.py`) now serves
  workspaces, invites and the MCP identity resolver.
- **`AUTH_PASSWORD_LOGIN=false`** turns off email+password sign-in and signup
  for SSO-only installs; the master-key login keeps working as break-glass.
- **The Celmis agent as a floating panel on every page**, sharing one
  conversation with `/automation`, and able to answer "how do I…" and "where
  is…" from a curated product guide with links to the right pages.
- **Sidebar**: no width flash on first paint (state in a cookie), Cmd/Ctrl+B
  to toggle, tooltips on the collapsed rail, theme and account menu in its
  footer.

### Fixed

- A review's cost is no longer "unknown" because agents that call no model
  (cve, structural) ran in it.
- Tests that pinned LiteLLM's model table (red on `main` since 2026-09-16)
  read it from the installed version instead.
- **Google sign-in** no longer links or creates an account for an email
  Google has not verified.
- **An SSO-only session is not renewed** by `/api/auth/refresh`, so disabling
  a user in the IdP takes effect when their session expires.
- **Dark mode followed the operating system instead of the theme toggle** for
  every `dark:` utility; it now follows the toggle.
- `isAdmin` in the web session is re-read every five minutes instead of once
  at sign-in.

## [0.1.31] — 2026-09-14

### Fixed

- **`celmis-web`'s release build failed on `v0.1.30`**, silently: the
  `publish` job needs all three images, so no GitHub Release was cut for
  that tag even though `celmis-api` and `celmis-sandbox` published fine
  (`fail-fast: false` keeps a matrix leg's failure from hiding the others).

  `pnpm install --frozen-lockfile` errored with `ERR_PNPM_IGNORED_BUILDS`.
  Two things, and only the second one bit: `web/pnpm-workspace.yaml`
  already named `sharp` and `unrs-resolver` under `allowBuilds`, correctly —
  but `web/Dockerfile`'s `COPY` line never carried the file into the build
  context, so pnpm never saw it. Fixed by copying it in. The second: the
  Dockerfile's own fallback — `--config.dangerouslyAllowAllBuilds=true` —
  stopped working in pnpm 12, which reads neither that flag nor
  `package.json`'s old `pnpm.onlyBuiltDependencies` field, both silently,
  with no error at parse time to say so. That second fact made the first
  invisible: the flag used to cover for the missing `COPY` line, until
  `corepack prepare pnpm@latest` picked up v12 on some build between
  `v0.1.29` (31 August) and this one and the cover stopped working. Also
  dropped `onlyBuiltDependencies` from `pnpm-workspace.yaml` itself — the
  pre-v11 spelling of `allowBuilds`, dead since, kept alongside it in a way
  that implied two mechanisms where there is now one.

## [0.1.30] — 2026-09-14

### Added

- **The runtime image now carries `LABEL io.modelcontextprotocol.server.name`.**
  The official MCP registry checks this against the image itself before it
  will accept a `server.json` package entry — a JSON claim alone isn't
  enough, the image has to say the same thing GHCR is actually serving.
  `server.json` is added at the repository root, published under
  `io.github.constantinemakoid/celmis`. The `io.github.celmis-labs/*`
  namespace is what the entry should carry, and could not be used this time:
  the registry's GitHub-organization auth has an open upstream bug (public
  membership confirmed, fresh tokens, no effect — several other reporters hit
  the identical 403), not anything wrong on this repository's side. The
  record moves to the org namespace once that is fixed.

## [0.1.29] — 2026-08-31

### Fixed

- **A paused session reconnected every two seconds, for as long as the tab was
  open.** Measured on production: **36 event-stream connections in 75
  seconds**, under an amber "Reconnecting…" badge, on a conversation that was
  perfectly healthy and simply waiting for somebody to type.

  Two causes that compound. The retry loop stopped only on `final` — "cannot
  continue at all" — while a paused session reports `resumable`, which
  continues when a person sends a turn and never on its own. And the backoff
  reset on any frame, `stream_end` included, so every reconnect that found
  nothing reset the counter it was supposed to grow.

  What still reconnects is the state between the two: a RUNNING session whose
  API restarted under it, which reports neither flag. That is the deploy case
  the server comment describes, and stopping on any `stream_end` would strand
  it. Sending a turn now wakes the stream, because stopping the loop is only
  safe if typing restarts it.

## [0.1.28] — 2026-08-31

### Fixed

- **A notification with a relative link arrived as an empty card.** Google
  Chat validates `openLink.url`; `/claude/<session-id>` fails that validation
  and the whole card is dropped, so what lands in the room is the bot's name
  with nothing under it — while the log records `notif_delivered … delivered=1`.
  Seen on a phone, as a hole in the feed between a firing alert and its
  recovery, at the exact minute an agent session finished.

  The alerts path already knew this rule and wrote it down; the agent path did
  not. It now lives in one place — `dispatch.public_link`, absolute or nothing
  — and a guard reads every `notify(link_url=…)` call site with `ast`.

- **`**0** critical · **4** error` reached a chat card with the asterisks in
  it.** `body_md` is markdown and every other adapter is right to treat it as
  such — Slack takes mrkdwn, Discord takes markdown — but a Google Chat
  `textParagraph` renders a small HTML subset and prints the rest verbatim.
  Bold, italic, inline code and links are converted now, and the text is
  escaped first: a notification body carries an alert title from somebody
  else's monitoring, and that must not be able to put markup into a card sent
  under this product's branding.

### Changed

- The agent's own notification was titled "Claude Code finished a step". The
  page it links to is called **Agent** in all sixteen locales.

## [0.1.27] — 2026-08-31

### Fixed

- **A recovery paged exactly as hard as the outage did.** Grafana sends the
  same labels when an alert resolves as when it fires — the labels identify
  the rule, not the event — and only `status` says which happened. The parser
  read the labels and ignored `status`.

  Reproduced end to end on production, not deduced: a test gateway came back
  up at 14:45 and the workspace was paged `critical` with the title
  `5xx rate 100% over 1m`, byte for byte the card it had sent at 14:30 when
  the service actually broke. A false page is noise; a false page
  indistinguishable from the real one teaches people that a critical card
  might mean nothing. A resolved alert now says so in its title and arrives as
  `info`. It still arrives — coming back is worth knowing — it just stops
  impersonating an incident.

## [0.1.26] — 2026-08-31

### Changed

- **The agent page was headed "Claude Code" while the sidebar entry that
  opens it said "Agent".** Both were on screen at once — sidebar, breadcrumb
  and H1 in one frame — and that frame is the screenshot published in the
  guide. Two things were wrong and only one is about a trademark: a page whose
  title contradicts the entry you clicked to reach it is a bug at any name.
  `claude.title` now equals `nav.agent` in all sixteen locales.

  Every descriptive mention stays, because the terms allow saying a product
  runs Claude Code: the connection card, the token walkthrough, the engine
  pickers, the MCP client list, `AI report: Claude Code` beside `off` and
  `API`. The guard that was supposed to protect the permitted half had picked
  `claude.title` as its specimen — a heading, not a sentence — so it asserted
  the one string that had to change. It now watches `claude.helpTitle`, on the
  same page, and two new guards hold the heading: it must agree with its nav
  entry, and neither may carry the engine's name.

## [0.1.25] — 2026-08-31

### Security

- **The sandbox firewall covered one of the two ways in.** The INPUT rule was
  in place and the deploy logged "sandbox→host blocked"; probed from inside
  the running container, `host:22` timed out and `host:80` answered. A
  container port published on the host is destination-NAT'd and then
  forwarded, so INPUT never sees it.

  Nothing was exposed by it — the only `0.0.0.0` port is Caddy, which the
  internet reaches anyway, and postgres, the api and the web app are bound to
  `127.0.0.1`; cross-network isolation was probed too and holds. The rule is
  here because the next published port is the one nobody re-checks. A second
  rule in `DOCKER-USER` matches `--ctstate DNAT`: exactly the packets that
  arrived through a published port, leaving the sandbox's internet egress and
  the api on the sandbox network alone. Verified on production after applying
  it — 22 blocked, 80 blocked, internet open, api open.

### Fixed

- **CI could not see the history it was asked about.** `actions/checkout`
  fetches one commit and no tags. The guard that recomputes PROVENANCE.md's
  numbers failed with "the record pins v0.1.23, which is not a tag in this
  repository" — a true sentence about the clone and a false accusation against
  the file — and the guard that no commit ever weakened that record and its
  own test together walked a log of one commit and passed on nothing. Proven
  on a `--depth 1` clone. `fetch-depth: 0`, and both now fail loudly on a
  shallow clone rather than answering a question they cannot see.

## [0.1.24] — 2026-08-31

### Security

- **The sandbox firewall step said it was not optional and continued without
  it.** Both failure branches logged a `WARNING:` and carried on, five lines
  after a real `fail` on a missing `.env` — so a host without iptables shipped
  a container that runs a tenant's own build commands with a route to the host.
  It now tries iptables, then nft, then stops, with
  `CELMIS_ALLOW_UNFIREWALLED_SANDBOX=1` as a typed decision for a host isolated
  another way.

  And it did not survive a reboot. Measured on the production box: the rule was
  in place, `iptables-persistent` was absent and crontab was **empty** — so the
  gap after a restart was not until the next scheduled deploy, it was until
  somebody deployed by hand. A systemd unit ordered `Before=docker.service`
  reinstates it at boot.

### Added

- **Publishing is a workflow now, not a person with a token.**
  `publish-verifier.yml` uses PyPI Trusted Publishing, so upload rights belong
  to this workflow in this repository for the length of a run. The tag prefix
  is `pypi-`, and the first letter is the reason: `release.yml` triggers on the
  glob `v*`, which `verifier-0.2.1` matches, because "verifier" starts with a
  v — that tag would have built three container images.

- **Images carry a signed build attestation.** `gh attestation verify` now
  answers "built from which commit, by which workflow" for somebody holding
  only the image; before this the OCI `revision` label was the only claim, and
  a label is text anybody can write. Buildkit's own `provenance: false` stays —
  different mechanism, and the comment there is right.

- **`packaging/pypi/DIGESTS.md`** records the sha256 of every published file in
  the git repository, because PyPI is the same channel that serves them. It
  says plainly what it is: the 0.1.0 and 0.2.0 digests were read from PyPI and
  written down, which is a trust-on-first-use anchor and not independent
  attestation. From the first workflow-published release the digests are
  printed before upload and the artefacts carry a PyPI attestation.

### Fixed

- **The lint gate everybody believed in enforced nothing.** `ci.yml` said the
  rules-of-hooks rule was blocking as a test in the python job; those tests
  carry `skipif(not _eslint_available())` and that job never installs
  `web/node_modules`, so they reported SKIPPED in green — while this step ended
  in `|| echo`. Measured for the first time: 42 findings, 31 errors, 24 of them
  in the react-hooks family whose breach took every authenticated page down.
  `scripts/eslint_gate.py` makes rules-of-hooks fatal at any count and ratchets
  the rest from 42.

- **The verifier read whatever an archive told it to.** A zip declares each
  member's size before you read it, and neither copy checked. Measured against
  the published `celmis 0.2.0`: an archive of 200 KB on disk declaring 200 MB
  verified as `OK` with a 215 MB peak, and the number was the sender's to
  choose. The person running that got the file from the party they are
  checking, on their own laptop, precisely because they do not trust them.

  Sizes are checked before anything is read — per member, and in total, which
  is what a spread of medium files defeats — and hashing streams a megabyte at
  a time, counting what actually arrives so a header that lies in the other
  direction is refused too. Limits are three orders of magnitude above a real
  pack, and identical in both copies, held so by a test.

- **A manifest that was valid JSON and not an object crashed the verifier.**
  `manifest.get(...)` on a list raised AttributeError: plain output reported it
  as a problem found (exit 1) and `--json` printed a traceback, also exit 1.
  Neither was true — nothing had been checked, which is exit 2. Both modes now
  agree, and the refusal says what the manifest actually was.

## [0.1.23] — 2026-08-31

### Security

- **`/healthz` handed out the installation's configuration, to anybody, now.**
  `main.py` copies the webhook sub-app's routes into the main app; the sub-app
  declares its own detailed `/healthz`, and a copied route lands ahead of the
  plain one declared below — first match wins. `middleware.py` exempts the path
  from authentication and Caddy proxies `/backend/*`, so the public answer
  carried every model name, deadline, budget, the cache size and which backends
  are configured. Observed answering exactly that on production.

  The route is no longer copied. The reason the block existed is real and is
  kept: `env_file` points at a `.env` that does not exist in the container, so
  a setting the compose file does not forward silently takes the code default
  and nothing outside could tell which had happened. It is served from
  `/api/ops/review-settings`, behind an admin.

- **`/readyz` and `/metrics` were public by the same route.** `/readyz`
  returned per-dependency detail including a user count and `str(exc)[:200]`
  from a failed connection — for a bad DSN, a fragment of the DSN. It now
  answers `{"ok": …}` and the status code, which is a probe's whole contract;
  the detail is at `/api/ops/readyz` behind an admin.

  `/metrics` returned the entire Prometheus slice — queue depths, spend, review
  counts, error rates. It now needs `CELMIS_METRICS_TOKEN` when the request
  passed a proxy, and is served unconditionally when it did not: the bundled
  Prometheus scrapes `api:8000/metrics` directly over the compose network and
  keeps working. A caller can add `X-Forwarded-For` and lose access; they
  cannot remove Caddy's, so the public path fails closed.

## [0.1.22] — 2026-08-31

### Added

- **A finding now says whether your own code names the package.** A findings
  list is hundreds of rows and every one reads the same, so a direct dependency
  the service imports on its hot path and a transitive package pulled in four
  levels down by a build tool looked identical to whoever had to triage them.
  `named_in_code` carries an import-position answer with up to five
  `file:line` sites.

  **Three states, and the third is the point.** `imported`, `not_found`, and
  `unknown` — because a package name does not determine its module name.
  `beautifulsoup4` imports as `bs4`, `pillow` as `PIL`; reporting those as "not
  imported" would be the silent zero this subsystem is built to refuse. The
  rule is exact for npm, Go and crates.io, so absence means something there;
  for PyPI it is not, and the answer says so.

  **This is not reachability, and nothing in it is named as though it were.**
  Reachability would need the dependency's own source in the index — excluded
  on purpose — advisories that name the vulnerable symbol, which OSV carries
  for a small minority, and a notion of where execution starts, which does not
  exist here. A test fails the build if any identifier in the feature is
  called `reachable`, because a column name reaches an API response and
  eventually a filing, where nobody reads the docstring that qualified it.

### Fixed

- **Four caps bounded a dependency audit in silence.** Twenty lock files, four
  thousand entries per lock file, forty manifests, six hundred transitive
  candidates — every one a plain slice or `break`, with nothing logged and
  nothing recorded. A monorepo with twenty-five lock files produced an SBOM
  missing five, and the evidence pack built from it read as a complete
  inventory. The caps themselves are right; an audit has to end. Not saying
  they bit is what turned a bounded read into a false statement about what is
  installed — and `document.py` already writes the rule down: "count of what
  was dropped is printed rather than silently truncated".

  Each now logs what it dropped and records it, and the run summary carries
  `truncated` per repository so the SBOM and the pack can say the list was
  short. A test asserts the caps still bound the work, because lifting them
  would turn a warning into an audit that never finishes.

- **Two texts still promised verification without trust.** The README
  scenarios table and `home.html` were missed when the evidence-pack claim was
  corrected, and the site build reads README — so the old promise was live on
  the published docs page.

## [0.1.21] — 2026-08-31

### Security

- **The evidence pack's hashes prove consistency, not authenticity — and the
  product said otherwise.** `MANIFEST.json` records a sha256 for every other
  file and none for itself, because a file cannot contain its own hash. So
  anyone who opens the zip, edits a file and rewrites that file's entry in the
  manifest passes verification. Demonstrated against a real production pack:
  the edited archive verified as `OK` and exited 0.

  README, the dependencies page and the onboarding tour all said a third party
  could "check nothing was edited afterwards without trusting us". That is
  false of an unsigned manifest that does not hash itself, and it is the
  sentence a CRA filing would lean on.

  The fix is the manifest's own hash, obtained from somewhere the sender does
  not control. `GET /api/deps/{run_id}/evidence` now returns it in
  `X-Celmis-Manifest-SHA256` and logs it; `celmis verify --manifest-sha256
  <hex>` checks against it; and every text now says which of the two things it
  establishes. A malformed hash is a usage error (exit 2), not a mismatch
  (exit 1) — losing characters to a line wrap must not read as tampering.

## [0.1.20] — 2026-08-31

### Added

- **`celmis` is on PyPI, and the pack now says so.** Published 0.1.0 and
  verified from the live index: installed on Python 3.9.25 in a clean
  container, all five commands run against a real production pack, one flipped
  bit reported as `findings.json: sha256 mismatch` with exit 1, a missing file
  with exit 2. `summary.md` inside every pack said "recompute them and
  compare", which was true and had no executable form; it now names
  `pip install celmis` and `celmis verify`, and says in the same breath that
  you are not required to use it — the manifest is plain JSON and sha256 is
  sha256. A tool that made checking us require trusting us would defeat the
  point of the pack.

- **`packaging/pypi/` — the evidence-pack verifier, as a standalone package.**
  `summary.md` inside every pack tells a third party they can check it without
  trusting the tool that made it, and until now the only way to reach
  `verify_pack()` was to clone an AGPL repository and install forty
  dependencies under Python 3.13. The claim was true and unexecutable. The
  verifier is a few hundred lines of `hashlib`, `io`, `json` and `zipfile`, so
  it lifts out with no dependencies at all and runs from Python 3.9 — which is
  where a locked-down audit box usually is. Two commands, `verify` and `show`,
  with exit codes an auditor's CI can read: 0 intact, 1 problems found, 2 could
  not check.

  A fixture pack is committed in both trees and a drift test builds a fresh
  pack from `build_evidence_pack()` and runs the *packaged* verifier over it.
  Without it, the day somebody adds a file to the producer every installed
  `celmis verify` starts reporting `present but not in the manifest` — a false
  accusation of tampering, produced by our own tooling, against the operator.

### Changed

- **The platform's distribution is `celmis-platform`.** `celmis` on PyPI is the
  verifier above, and while both were called the same thing two failures were
  one command away: `python -m build` from the repository root would publish
  the entire server under the verifier's name, and in a shared environment
  `importlib.metadata.version("celmis")` would answer with the verifier's
  version — which `src/vault/provenance.py` stamps into every generated
  document and `/api/capabilities` reports as the running platform. Both
  `DISTRIBUTIONS` tuples now ask for `celmis-platform` first, and the root
  carries a `Private :: Do Not Upload` classifier, which is not a real
  classifier and which PyPI therefore rejects — a hard stop rather than a note.

- **Two sentences kept the mark after the labels above them lost it.** The
  navigation entry and the tour heading were renamed to "Agent"; the subtitle
  and the tour's own description still said "Dispatch a bug straight to the
  Claude agent" and "Claude agent: code-editing sessions on your repos". A scan
  for "Claude agent" found seven locales of sixteen — the other nine inflect it
  ("agentovi Claude", "à l'agent Claude", "al agente de Claude"), which is why
  the first pass missed them. All thirty-two strings are fixed, and the guard
  now covers the keys that name a section of ours, not only the button.

  Naming Anthropic's product is untouched: "Claude Code agent — researches the
  code" is an engine the operator picks between, and erasing the mark there
  would leave them guessing what they chose.

## [0.1.19] — 2026-08-30

### Fixed

- **A refusal of ours was blamed on Anthropic.** Every `TokenRejected` reached
  the caller as "Anthropic rejected that token: …", including the new rule that
  a shared slot may not hold a subscription. That reads as a claim about the
  operator's Anthropic account and sends them to look for a problem that is not
  there. The refusal now carries who made it; a real provider verdict still
  says so, because that one *is* the cue to go and check.

### Added

- **The evidence pack declares its format version.** The manifest carried
  `product`, `generated_at`, `run_id`, `algorithm` and `files` — and nothing
  about the shape of the thing. A verifier meeting a newer pack had no way to
  tell "I do not understand this" from "this has been altered", and would have
  reported the first as the second: an accusation of tampering aimed at
  whoever produced a perfectly good pack. `verify_pack` now answers with
  "upgrade the verifier" instead, reads a missing field as version 1 so packs
  made before today keep verifying, and still names the changed file when one
  really has changed.

## [0.1.18] — 2026-08-30

### Security

- **A workspace could share one person's Claude subscription.** The shared slot
  accepted the `sk-ant-oat…` token from `claude setup-token`, and
  `resolve_connection` fell back to it for any member without one — so one
  person's plan ran everybody else's sessions. Anthropic's terms name it
  directly: "Customers may not pay for, resell, or intermediate Claude usage on
  their end users' behalf. Each end user must authenticate with their own
  Anthropic API key, Claude subscription plan credentials, or 3P inference
  provider credential." The UI carried a warning about this and saved it
  anyway; a warning is not a control.

  The slot survives and now takes an **API key**, which the same terms permit —
  "configuring an API key in a development environment, secrets manager, or
  machine image for use by the customer's own authorized users" — because the
  bill lands on the key's owner. Refused at write time and again at read time,
  so an installation whose slot was filled before this rule stops using it
  rather than keeping it for ever.

### Added

- **An Anthropic API key works everywhere a subscription did.** Measured
  end to end against the CLI: a session driven by `ANTHROPIC_API_KEY` alone
  starts, edits the checkout and reports success. `ClaudeConnection` now
  carries which credential it holds and hands out the variable that belongs to
  it — the two are not interchangeable, since with both set the API key wins
  outright. A key is verified against `GET /v1/models`, which costs nothing and
  also tells the two credential types apart.

### Changed

- **The agent section is no longer named after somebody else's product.**
  "Claude agent" in the navigation and the tour is now just "Agent", in all
  sixteen languages. Saying the product runs Claude Code stays — that is
  accurate and permitted; naming your own section with the mark is not.

## [0.1.17] — 2026-08-30

### Fixed

- **Freshness asked the remote about a branch the clone was not on.** With no
  branch configured, `remote_head` fell through to the provider default while
  `RepoSync.clone_or_update` takes `branch="dev"` and `_advance_to_remote`
  resets onto whatever branch the checkout is standing on. A repository with a
  `dev` branch, added without naming one, was indexed from `dev` and compared
  against `main`: two shas that never converge, so it read as behind for ever
  and re-indexed daily to no effect. The check now asks the clone — the thing
  that was actually indexed — so the check and the advance name the same ref
  by construction.
- **`CELMIS_DEPLOYMENT_MODE` could not reach the process.** README documents it
  and `docker-compose.yml` never passed it; there is no `env_file`, so the
  container gets the variables its block names and no others. Confirmed on a
  running box: `env | grep CELMIS_DEPLOYMENT_MODE` returned nothing. Passed
  through now, empty by default, which `parse_mode` reads as `single_tenant` —
  so no existing installation changes.
- **The Hetzner proxy served the app and not `/backend`.** The published web
  image is built with an empty `NEXT_PUBLIC_API_BASE`, so its bundle calls the
  relative `/backend`; that overlay routed only the app on `APP_DOMAIN` and put
  the API on a second domain, so every API call from a browser 404'd on an
  otherwise healthy stack. The test that exists for this read every Caddyfile
  into one string and asked whether the prefix appeared anywhere, so one
  correct file covered for the one that was wrong. It checks each file now.
- **`docs/ORACLE_CICD.md` documented a pipeline that had been removed** — rsync
  and `compose up --build` on the box, and an Actions workflow that does not
  exist — and told the reader to set `API_HOST_PORT=127.0.0.1:8000`. Compose
  already writes the address in front of that variable, so the documented value
  produces `invalid IP address: 127.0.0.1:127.0.0.1` and the stack does not
  start.
- **The middleware docstring called webhooks exempt from rate limiting** after
  the exemption was narrowed to the three git provider routes, and called a
  fixed-window limiter sliding. Both matter to an operator: the first is how
  the alert ingest came to be exempt in the first place, and the second
  promises that a burst cannot cross a window boundary at twice the limit.
- **`.env.example` told a new installer to fill in four secrets by hand.**
  `init-env.sh` generates fourteen and asks for none of them.
- **`src/ops/build.py` described deploys as rsync + build on the server**, and
  said there was no image digest to read back — while the deploy script reads
  exactly that OCI label to stamp the version.
- **A compose comment promised a test that did not exist.**
  `test_a_setting_the_deployment_drops_is_not_settable` was named in
  `docker-compose.yml` as the thing that would catch a compose default
  overriding a settings field. It has been written: it compares every
  pass-through default against its field, and checks the other half too — that
  a setting the README documents actually reaches a container.

### Changed

- **The README no longer promises a web push on every alert.** Web push is
  real and two things send one — an agent turn finishing, and the test-send
  endpoint. The alert path sends none; what it does is fan out to the
  workspace's bound channels.

## [0.1.16] — 2026-08-30

### Fixed

- **The incremental re-index could not move a single production clone.**
  `RepoSync.clone_or_update` finishes with `_chmod_readonly` so analysers
  physically cannot edit the code: directories under the repository root become
  0550 and files 0440. Unlinking a file needs write on its *directory*, so
  `git reset --hard` died on the first path inside any subdirectory —
  `error: unable to unlink old 'src/contract.ts': Permission denied` — measured
  on a copy of a production clone. `_advance_to_remote` returned False, the
  pass recorded "unchanged", and the row carried `last_indexed_at = now` beside
  a stale `last_indexed_sha`: one column saying indexed-just-now and the next
  saying behind, re-queued daily, for ever. `RepoSync._pull` already brackets
  its own pull with `_chmod_writable`; this path did not, so it worked in a
  test whose clone was writable and never once where it shipped.

  The tests that were written to prove this path really pulls all pass with the
  bug reintroduced — they used a writable clone with only top-level files. The
  fixture now applies the project's own `_chmod_readonly` and keeps a file in a
  subdirectory, which is where the mode bites.
- **A fetch that failed was reported as a successful advance.** The fetch ran
  with `check=False`, so an unreachable remote or an expired token left
  `origin/<branch>` at whatever it last said, and the reset then "succeeded"
  onto that stale ref and returned True — the confusion between "could not
  update" and "nothing to update" that this function's own docstring says it
  exists to end.

## [0.1.15] — 2026-08-30

### Security

- **The OAuth consent screen echoed the query string into the page.**
  `_render_consent` builds HTML with an f-string. `client_id`, `redirect_uri`
  and `scope` are checked against the registered client first, but `state` and
  `code_challenge` are not checked against anything — they cannot be, they are
  the caller's own opaque data — and both land inside `value="..."`. Measured
  against a running box, `state='"><b>PWNED</b>'` produced a live element on
  the API's origin, which is the web app's origin too, so a script there runs
  as the signed-in operator.

  The precondition is self-serve: signup is open, a new account owns its
  personal workspace, `require_workspace_admin` accepts an owner, and
  `POST /oauth/register` then hands out a `client_id` with attacker-chosen
  `redirect_uris` and `name`. `client_name` is rendered too, so the same
  payload also works with no query string at all. Every value is escaped now.

### Fixed

- **You could register an OAuth client and then never see or revoke it.**
  Registration takes a workspace admin — deliberately, "registering one grants
  no authority the registrant does not already have" — while listing and
  deleting took a platform admin. The argument that lets you make a credential
  is the same one that lets you unmake it. Both now take a workspace admin and
  narrow by ownership: platform admins still see and delete everything, and
  everyone else sees and deletes their own, which is strictly more than the
  403 they used to get.
- **A missing setting in `.env` ended a deploy after the containers had
  swapped.** `deploy-on-server.sh` read the sandbox subnet with a `grep`
  pipeline, and grep exits 1 when the line is simply absent. Under
  `set -euo pipefail` that ends the script — three lines below the comment
  promising a deploy must not stop over a hardening rule, and one line above
  the default written for exactly this case, which was never reached. It
  aborted after `up -d`: new containers running, the version never stamped,
  the health check never run.

## [0.1.14] — 2026-08-29

### Security

- **The sender of an alert chose where its Open button pointed.** The link on
  an alert card was built from the incoming request's `Host`, and that request
  comes from somebody else's monitoring — the sender writes that header, and
  the reverse proxy passes it through (Caddy overwrites `X-Forwarded-Host`, not
  `Host`). Measured against a running box: an alert POSTed with
  `Host: evil2.example.test` was delivered into the workspace's chat room as a
  card carrying this product's branding, a title and body the sender wrote, and
  an Open button on `http://evil2.example.test/alerts`. The only requirement is
  the ingest token, which is handed to third-party monitoring on purpose.

  The address now comes from `PUBLIC_BASE_URL` — the only party in that
  exchange who is not the sender — and unset means no button rather than a
  guessed one. Deriving a URL from the request stays correct where it goes back
  to whoever made it, which is what the webhook-setup page does and why it is
  untouched. What decides it is not the header, it is who receives the URL.

## [0.1.13] — 2026-08-29

### Fixed

- **An alert's link was correct and would not open.** Google Chat refuses a
  plain-http link to a bare IP address: the card's Open button renders inert,
  and following it reports the site as unavailable — while
  `http://<ip>/alerts` was serving a redirect to the login page the whole
  time. Reached by IP is how an installation works before somebody puts a
  hostname in front of it. The address now goes into the card as text as well,
  which no link policy can switch off, so it can be copied when the button
  will not move.

## [0.1.12] — 2026-08-29

### Fixed

- **A published image named a commit that was not inside it.** The release
  checks out `inputs.tag`, but labelled the images with `github.sha` — the head
  of the branch the run was started from. `deploy-on-server.sh` reads that label
  back as the version the API reports, so v0.1.11 announced itself in production
  as `0.1.11+f2a2b39` while running the tree at `c2a5e48`. One CI-only commit
  apart this time; the mechanism can be off by anything. The AGPL §13 footer
  offers source *at that revision*, which is the one thing it exists to get
  right. The label now comes from the checkout.
- **The release job went red after the release succeeded.** Its last line asked
  `gh release view --json tagName,isLatest`; `isLatest` is a field of `release
  list`, not of `release view`, so gh printed the valid names and exited 1 —
  after all three images had published and `latest` had moved. The line was
  decorative. It now checks the thing the step is for: that `/releases/latest`
  resolves to this tag when we asked for it.

## [0.1.11] — 2026-08-29

### Security

- **The observability overlay published to every interface.** Prometheus,
  Loki and Grafana had bare `PORT:PORT` mappings, and a mapping with no
  address binds `0.0.0.0` — so switching on monitoring opened three ports,
  including Loki, which has no authentication of its own and accepted
  `POST /loki/api/v1/push` from anyone who could reach it. All three are on
  `127.0.0.1` now, reached over `ssh -L`, which is what docker-compose.yml has
  always done for postgres and says why in its own comment.
- **Grafana no longer defaults to `admin`/`admin`.** The overlay refuses to
  start without `GRAFANA_ADMIN_PASSWORD`; `init-env.sh` generates it.
- **Alert bodies are redacted before they are stored, dispatched or sent to a
  model.** An alert is somebody else's text about a failure, which is where a
  connection string or an Authorization header turns up. The redactor existed
  and this path did not call it. Fail-closed on the secret, not on the alert:
  a redactor that breaks costs the text, never the alarm.
- **Incoming alerts have a retention window** — 90 days by default, settable
  with `CELMIS_ALERT_RETENTION_DAYS`, purged on the nightly loop. There was no
  DELETE and no sweep, so a transient leak was a permanent one and an erasure
  request had no answer.
- **The alert ingest is rate-limited.** `/webhook/` was exempt because "HMAC +
  dedup already guard these", which is true of the git webhooks and false of
  `/webhook/alerts/{token}` — it has a compared token, not a signature over
  the body, and no dedup. The exemption names the three provider routes it was
  reasoned about.

## [0.1.10] — 2026-08-27

### Added

- **The index notices when the branch moves.** Until now "Ask the code"
  answered from whatever was indexed the last time somebody pressed a button,
  and said nothing about it — a repository indexed on Tuesday answered
  Friday's questions from Tuesday's code. Three ways in, one decision: a daily
  sweep (`git ls-remote` per repository, no clone, no model call), a `push`
  webhook, and a **Check** button on each repository. All three call the same
  `check_repo`, so a schedule, a provider and a person cannot disagree about
  what "current" means.
- **The repositories list says when the remote was last asked**, and what it
  answered: "No new changes · checked 2 h ago", "New commits on the branch —
  re-indexing", or "Could not reach the remote". Four states, not two — a
  check that could not reach the remote must never render as "no new changes",
  so `up_to_date` is `true`/`false`/**null** and null renders as "never
  checked", never as green.
- `CELMIS_REFRESH_INTERVAL_HOURS` (default 24; `0` disables the sweep),
  `CELMIS_REFRESH_STAGGER_SECONDS`, `CELMIS_REFRESH_FIRST_DELAY_SECONDS`.
- `POST /api/repos/{slug}/check-freshness`.

### Fixed

- **The incremental indexer never actually pulled.** `run_index` ran
  `git fetch --all` under a comment saying it pulled; fetch advances
  `origin/<branch>` and leaves HEAD, the index and the working tree where they
  were. So it compared the old local commit against itself, recorded
  "unchanged", and returned a no-op for a repository whose remote had moved —
  with the pushed files not even on disk. It survived because nothing called
  it: every enqueuer used the full path. This is what made the whole feature
  above possible.
- **A `git ls-remote <url> main` glob could answer about the wrong branch.** A
  repository that also has `feature/main` gets both, sorted, with
  `feature/main` first. Refs are fully qualified and matched by name now.
- **Bitbucket freshness checks could never have authenticated.** The username
  slot depends on the token type, not the host, and the stored username for a
  legacy app password was being dropped; both now come from `git_auth_kwargs`.
- **A typo in a scheduler setting killed the sweep permanently.** Two of the
  three settings were parsed with a bare `float()` inside the task, before its
  loop.

## [0.1.9] — 2026-08-27

### Security

- **The agent's git push carried its token in the command line.** The module's
  own "Credential hygiene" paragraph said the token arrived "via a one-shot env
  askpass"; no askpass in this repository supplies a token — `GIT_ASKPASS:
  "echo"` suppresses a prompt, it does not answer one. The credential was
  inside the push URL, passed as an argument, and therefore in `ps auxww` for
  the duration of the push. It now reaches git through a credential helper
  reading the environment, and the URL git is handed carries none.
- **The inherited credential-helper list is cleared first.** `-c
  credential.helper=<x>` appends rather than replaces, so a helper configured
  in the environment answers before ours and can hand git a different
  account's credential — a failure that reads as `Permission … denied` on an
  account with admin rights.

### Fixed

- **`:latest` moved to whatever tag was built last.** Rebuilding an old
  release silently repointed the tag that a first-time `docker compose up`
  pulls, with every log line green. It now moves only for the newest release,
  decided by a script the tests can run rather than a YAML expression they
  cannot. A tree that predates that script — any older tag being rebuilt —
  answers "no" instead of failing on a missing file.

## [0.1.8] — 2026-08-27

This entry exists because the sentence that used to stand here — "Nothing has
been tagged or released. The version has read `0.1.0` since the root commit" —
was false in every clause by the time anyone read it. Eight tags were public
and the file said none were. A changelog that reports no releases is worse
than an empty one: it answers the question, and answers it wrongly.

### Fixed

- **The version literal caught up with the tags, and cannot fall behind
  again.** `src/__init__.py` holds the release number as a literal on purpose
  — it is readable without installing the package, which is why
  `pyproject.toml` points at it — but a literal is exactly what drifts. Tags
  `v0.1.1` through `v0.1.7` were cut without touching it, so an install of
  `v0.1.7` answered `/api/capabilities` with `0.1.0`. Nothing broke visibly:
  the AGPL footer builds its source link from the sha after the `+`, and that
  sha was always right, so the offer of source kept resolving while the number
  in front of it was false. A wrong number that hurts nothing is the kind that
  survives.

### Added

- **The release workflow refuses to build a tag that disagrees with the
  literal**, checked before buildx starts, so a mismatch costs seconds rather
  than three multi-arch images. It is the only place that can make this
  comparison — a test cannot see a tag that does not exist yet.
- **A test pins the byte format that guard depends on.** The guard reads the
  literal with `sed`; Python reads it by import. Five ordinary edits — single
  quotes, a missing space, a doubled space, a trailing comment, CRLF endings —
  keep every other test green while making the two disagree, and since
  `ci.yml` does not run on tags the first signal would be a failed release.
  The test extracts the `sed` program out of the workflow and compares its
  output against the imported value, so editing either side alone goes red.

## [0.1.7] — 2026-08-27

### Fixed

- **The execution sandbox could call the API and reach the host it runs on.**
  Measured from inside it, as the code under review would: `api:8000` answered
  `/healthz` with the review configuration, and `172.17.0.1:22` — the docker
  host — was open. `SandboxNetworkGuard` now refuses anything whose peer
  address is on the sandbox subnet, before routing, because the route it
  closes is the one with no dependencies to hang a check on. The deploy script
  drops sandbox→host traffic at the firewall, which is the only layer that can
  tell the host apart from the internet it routes for. Outbound internet stays
  open on purpose: `pip install` and `npm ci` need it.
- **`max_attempts=5` ran a job six times.** `claim()` returned the attempt
  count from before it incremented, so the fifth run reported four and retried.
  The same stale number logged the first attempt as `attempt=0` and made the
  first backoff half the base delay. For a review job the extra run was an
  extra billed model call on work already failing.
- **The sandbox was unreachable on every install.** `.env.example` set
  `SANDBOX_URL=http://sandbox:8080`; the sandbox listens on `8900`. An existing
  test asserted the port against `docker-compose.yml`, which is not the file
  anybody edits.

## [0.1.6] — 2026-08-27

### Fixed

- **MCP over HTTP answered `421 Invalid Host header` on every install**, naming
  neither the host it rejected nor the setting that would admit it. The guard
  is correct — refusing an undeclared host is what DNS-rebinding protection is
  for — so the refusal now prints the arriving host and the exact line to add.
  It hides behind the `401`: without a valid token the same request reports an
  authentication failure, so the real cause only surfaces once the token works.

## [0.1.5] — 2026-08-27

### Fixed

- **`/alerts` still said alerts are not forwarded**, one commit after they
  were. Copy describing an absent behaviour outlives the absence. Corrected in
  all 16 locales.

## [0.1.4] — 2026-08-26

### Fixed

- **Ingested alerts were stored and dispatched nowhere.**
  `POST /webhook/alerts/{token}` wrote a row and returned; `severity` and
  `repo_hint` were being stored for a routing step nobody took. Dispatch now
  happens after the response, because the sender retries on anything but a
  `2xx`.
- **The event dropdown offered three events nothing emits** —
  `compliance_failed`, `deprecation_used`, `apply_fix_applied` — and hid one
  that does, `agent_turn_done`. A binding on a phantom event looks configured
  and is silent for ever.
- **A fresh install sent every logged-out visitor to `http://localhost:3000`.**
  `.env.example` shipped `NEXTAUTH_URL=http://localhost:3000` and `init-env.sh`
  copies it verbatim, overriding the `trustHost` setting that exists precisely
  so a self-hosted app derives its address from the request.

## [0.1.3] — 2026-08-26

### Fixed

- **Testing a notification channel returned the webhook it was testing.** A
  Google Chat webhook URL carries `key` and `token` in its query string — the
  URL *is* the credential — and `httpx` puts the request URL in its error
  string, which the endpoint returned verbatim.
- **A channel's kind is checked against its URL's host.** A Google Chat URL
  saved as `slack` failed only at the first send, and until somebody pressed
  Test the sole symptom was alerts quietly not arriving.

## [0.1.2] — 2026-08-26

### Fixed

- **A bare `owner/name` was qualified for parsing and stored raw**, so the slug
  said GitHub while the clone said Bitbucket. Half a fix is the same defect
  wearing the fix's name.

## [0.1.1] — 2026-08-26

### Fixed

- **The repository form recommended a spelling that meant a different
  provider.** `owner/name` parsed as Bitbucket while the placeholder above it
  showed a GitHub URL; a bare name is now resolved against the connected
  provider when exactly one is connected.

## [0.1.0] — 2026-08-26

First tagged release, and the first published images
(`ghcr.io/celmis-labs/celmis-{api,web,sandbox}`, `linux/amd64` and
`linux/arm64`). The entries below this line describe changes made after the
19 August rebuild and before that tag.

### Fixed

- **The container image builds on arm64.** The runtime stage fetched
  `osv-scanner_linux_amd64` by name, so on the arm64 hosts both deployment
  guides recommend — `docs/HETZNER.md` picks a Hetzner CAX21, `docs/ORACLE_CICD.md`
  builds natively on an Oracle Ampere A1 — the download succeeded, the checksum
  matched, and the `--version` gate immediately after it failed with `exec
  format error`. The documented setup could not build at all. The artifact name
  and its expected digest are now selected from BuildKit's `TARGETARCH`.

### Changed

- **Pinned binaries are verified per architecture, and an unknown architecture
  aborts the build.** `amd64` and `arm64` each carry their own SHA-256; any
  other `TARGETARCH` — including the empty value the legacy non-BuildKit builder
  supplies — stops the build with a message naming the platform, instead of
  falling through to amd64. Guessing is what produced an image that could not
  run its own scanner.

- **`uv` is pinned to 0.12.5 and installed from a checksummed release
  artifact.** The builder previously ran
  `curl -LsSf https://astral.sh/uv/install.sh | sh`, which was unpinned (each
  rebuild silently adopted whatever uv was current that day) and unverified
  (the build executed whatever that URL returned). The second half is the
  same finding this project's own dependency scanner raises against npm
  packages that run install scripts; it is not a rule we can enforce outward
  and not inward. Digests are Astral's published `.sha256` files, checked
  against a local download of both tarballs.

- **One version, one place.** `0.1.0` was written independently in
  `pyproject.toml`, `src/__init__.py`, and two FastAPI constructors.
  `pyproject.toml` now declares `dynamic = ["version"]` and reads
  `src.__version__`, which setuptools resolves by parsing the file rather than
  importing it. `src/__init__.py` was chosen as the source because it is the
  copy readable without an install — `importlib.metadata.version()` answers
  only after one, and returns `"unknown"` otherwise, which is how every
  generated document once ended up stamped `version: unknown`
  (`src/vault/provenance.py`).

  The resulting value is unchanged: `0.1.0` before and after. Distribution
  metadata still carries it, so the vault's provenance stamp keeps working.

### Added

- This file.

### Known

- Two FastAPI applications still hardcode the version string in their OpenAPI
  documents: `src/api/main.py` (`Celmis API`) and `src/review/webhook.py`
  (`code-analyzer review webhook`). Both need `from src import __version__`;
  neither was changed here, because `src/` was outside this change's scope.
- `web/package.json` carries its own `"version": "0.1.0"`. It is an npm
  package version for a private Next.js app and is deliberately not coupled to
  the Python distribution — coupling them needs a build step, and nothing reads
  it today.
- `docker-compose.yml` still passes `CLAUDE_CODE_VERSION` as a build arg to the
  `api` service. The `ARG` it fed was removed when the Claude Code CLI install
  was dropped from the image, so BuildKit now warns that the argument is
  unconsumed. Harmless, but it is a stale line.
