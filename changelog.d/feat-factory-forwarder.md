### Added

- **A Software Factory run on the server reaches its model only through the model forwarder, with
  a LiteLLM key made for that run, on the workspace's own provider key.** The claim of a server run
  on an API key carries `model_base_url`, `model_key` and `model`; the key allows the run's one
  deployment, spends at most its budget, expires at its deadline, is named `celmis-run-<run id>`
  in the workspace's team, and is deleted however the run ends (result, cancel, lease sweeper,
  revoked runner, ended access; replaced when a lost claim answer is delivered again). The
  deployment behind it holds the workspace's own stored key for its agent model, never the
  operator's environment key: a workspace without one, an instance without the gateway or
  `CELMIS_FACTORY_FORWARDER_URL`, a run without a budget, and Claude Code on a model that is not
  Anthropic's are cancelled with the reason. The new `factory-forwarder` service (compose profile
  `factory`, on two internal networks: the engines' and one it shares with LiteLLM alone) passes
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
  not sign in to Postgres with a password of its own (the api now gets `LITELLM_DB_PASSWORD`, the
  password of LiteLLM's own role; it must be set and not `POSTGRES_PASSWORD`), when `CELMIS_FACTORY_FORWARDER_URL` is not a bare `http(s)://host[:port]`, or when the
  engine is one the forwarder does not serve (Codex, Gemini CLI, Antigravity). A LiteLLM answer
  about itself (401, 403, 408, 409, 429) leaves the run pending instead of cancelling it; minting
  a key takes at most 10 s however slow the proxy is; the claim is checked against the contract
  before it is committed; keys are deleted whenever the gateway is configured, and the lease
  sweeper deletes, every ten minutes, the run keys and deployments LiteLLM still holds for runs
  that ended or are gone; `revoke_workspace_key` takes the workspace's run deployments too.
  The engines' network is named
  `<compose project>-factory-engines` by default (`celmis-factory-engines` for a checkout in
  `celmis/`), so two installations on one host never share it.
