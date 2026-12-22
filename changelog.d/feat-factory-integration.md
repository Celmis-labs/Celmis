### Added

- **Every server run's agent runs in a container of its own, never in the runner.** The
  factory runner opens each run's engine container through engine-host, copies the tree into it,
  starts the engine there, copies back the tree the agent left (refusing whatever would leave
  it) and builds the patch series from that copy; the container, its network and its volume are
  removed however the run ends. A tree crosses through the runner's work volume, not its small
  `/tmp`. A run handed out again after a restart replaces the container its first delivery made.
  The runner does not start when engine-host does not answer its health check or its shared
  secret cannot be read; compose gives the runner that secret read-only, through a group it
  shares with engine-host (`CELMIS_ENGINE_HOST_SHARED_GID`, default 10020), and starts it after
  engine-host is healthy.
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

### Changed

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
