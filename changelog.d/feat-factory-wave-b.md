### Added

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

### Changed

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

### Fixed

- **The navigation's note on the Factory grant says where it comes from** (the status document's
  `has_access`), no longer that the shell always passes false.

- `runner login` hands no token to a person disabled between confirming and the poll, and its
  start and confirm draw from the strict sign-in rate limit (`CELMIS_RL_AUTH`), so the short
  user code cannot be guessed at the runner protocol's rate and one address cannot fill the
  instance's live codes.

### Tests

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
