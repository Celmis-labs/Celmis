# Software Factory — operator runbook

The Software Factory takes a task, has an agent plan it, and waits for a
person to approve the plan. Then the agent implements it in a sandbox, and
the factory opens a draft pull request with the evidence and a Celmis review
attached. It is an Enterprise feature.

It is **off by default and stays off** until you turn it on deliberately. This
document covers what to set, in what order, how to check it, and how to turn
it off again.

> **Written ahead of the factory's release.** Each part is
> marked by where it holds:
> - no mark: on `main` today;
> - **(integration)**: on the branch `feat/factory-integration`, true once it
>   is merged;
> - **(planned)**: decided, but on no branch yet.
>
> On `main` alone nothing runs. A task can be created, but no product code
> makes a run of it (there is no pipeline), and there is no runner process.
> `main` carries the API that runners speak, the licence and access rules, and
> the read pages.

---

## 0. What runs where

| Mode | Where the agent runs | Model account | State |
|---|---|---|---|
| **Server (b)** | an engine container on this host, one per run | the workspace's own provider key, through the LiteLLM gateway and the model forwarder | **(integration)** |
| **Local (a)** | the developer's machine | the developer's own API key or Claude Code subscription | **(integration)** through the desktop companion (`celmis runner login`, the celmis-desktop repository) and "Start on my machine" on a task |

A runner is a client the API does not control. It claims a run over HTTP
(`/api/factory/runner/*`), reports events and a heartbeat, and ends the run
with a result. It never holds `DATABASE_URL`, the credential key or a git
token. **(integration)** A server runner uploads a patch series, and the API
turns it into bot commits on `refs/celmis/<task-key>-a<N>`. Nothing is pushed
to a branch a person did not approve.

**(integration)** A local runner pushes the branch `celmis/<task-key>-a<N>`
itself, with the developer's own git. The pushed commit is authored by the
developer's git identity, not the Celmis bot. It must be one commit on the
run's base; Celmis checks it on the remote, runs the checks on its own server
against it, and holds it at the diff gate as for a server run. Runs on the
developer's subscription do not count against the task's cost limit: the
task's page shows the CLI's estimate for them apart.

**A check that fails on the base too.** When a check fails, Celmis runs the
failed checks again on the base the change was made on (a VERIFY run of its
own, offline, no model, not one of the task's attempts). A check that fails
there too says nothing of the change (the repository was red already, or the
server lacks something), so no new attempt is made: the diff waits for a
person, told which checks, and the PR body says so. A check that passes on
the base and fails on the change goes back to the agent, told which ones were
red already. The checks container's `/tmp` is executable, so a test that
writes a program into a temporary directory and runs it works there.

**Sending a diff back, trying a task again.** At the diff gate a person can
approve it, send it back, or reject it. Send back (`POST
/api/factory/tasks/{id}/diff/send-back`, with a reason) starts the
implementation again at once, on the approved plan, with its attempts and
budget counted afresh. That run gets the person's reason and the sent-back
series, and starts from that work rather than from nothing. Reject cancels
the task. A cancelled task, like a failed one, can be tried again from its
start or from its implementation (`POST …/retry`); for a step of a complex
task this is how its dependants are freed.

**What reaches the git host, and when.** `refs/celmis/<task-key>-a<N>` is
pushed as soon as an attempt's commits are built, before the diff gate (after
the protected-path gate, when there is one). It is not a branch: no CI runs
on it, no PR is opened from it, and a host's branch list does not show it. It
keeps the attempt's work on the host, so a stopped or failed task still hands
it back. The branch `celmis/<task-key>-a<N>` and the draft PR come only once a
person approves the diff; `push_before_diff_review: true` in the workspace's
policy lifts that gate. A change to `.github/workflows/*` needs a repository
connection whose token may change workflows (GitHub: the Workflows permission,
read and write; a classic token's `workflow` scope); without it the push is
refused and the task says so.

## Quick start (server mode)

On the api, in `.env`, all of these (each is explained in §2):

```bash
CELMIS_FACTORY_ENABLED=true
COMPOSE_PROFILES=gateway,factory
CELMIS_FACTORY_FORWARDER_URL=http://factory-forwarder:4100
# LiteLLM's own Postgres password: 16+ characters, not POSTGRES_PASSWORD.
LITELLM_DB_PASSWORD=<generated>
# The server engines the runner offers (claude-code is the default engine).
CELMIS_FACTORY_RUNNER_ENGINES=claude-code,opencode
```

Then, in this order: a licence that grants `factory`; the workspace's own
provider key on Connections; `docker build -f Dockerfile.engine -t
celmis-engine:local .`; a server runner token **for the workspace the tasks
are in** (§4 step 6); `docker compose up -d`; grant people access. Each
missing piece answers with a sentence that names it.

## 1. The switches

All of them must be on for a task to run:

| Switch | Where | What it controls |
|---|---|---|
| `CELMIS_FACTORY_ENABLED=1` **(integration)** | server `.env`, passed to the api | whether the factory **exists on this server at all**. Default `0` |
| A licence that grants `factory` | `CELMIS_LICENSE_KEY` / `CELMIS_LICENSE_FILE`, or the licence page | whether the factory's licensed routes are **mounted** |
| A factory grant per person | `PUT /api/factory/access/{user_id}` (there is no UI for it yet) | **who** may create tasks, start runs and register runners |
| `COMPOSE_PROFILES=gateway,factory` **(integration)** | server `.env` | whether the server-mode **containers exist** |

**(integration)** With `CELMIS_FACTORY_ENABLED` unset or `0`:
- no factory route is mounted, neither the UI's API nor the runner API, and
  each answers 404;
- the lease sweeper and the pipeline do not start;
- Factory is not in the navigation.

Setting the flag to `1` turns nothing on by itself: the licence and the grants
still apply. Until the flag exists, the licence is the only server-wide switch.

**Without a licence** that grants `factory`:
- `GET /api/factory/status` answers `licensed: false`, and the task and run
  pages still read;
- `POST /api/factory/tasks` answers 405;
- `/api/factory/access` (including its GET), the plan and diff gates
  **(integration)** and every `/api/factory/runner/*` route answer 404.

A key that **expires while the api runs** answers 403 ("… has expired") on
those routes instead, until a valid licence is applied.

A licence set in the environment stays in force until the api restarts, even
after you remove it from `.env`. `CELMIS_LICENSE_FILE` is a path **inside the
api container**, and compose does not mount one: mount the file, or use the key.

**Trial keys** are refused today, because the trial issuer's public key is not
shipped yet. When they are accepted, a trial grants `factory` only. Its limits
(at most 2 tasks and 1 repository) are the ones the key states. It is bound to
this installation's id, shown on /admin/health; a key minted for another
installation is refused.

**Who may use it, and who may grant it:**
- The workspace **owner** and the **superadmin** use the factory without a
  grant.
- They are also the **only** people who can give or take access, the owner
  in their own workspace and the superadmin in any.
- A workspace admin, editor, member or viewer needs a grant to use it. With
  or without one, they can never grant access.
- Each grant and each revocation is audited with who made it
  (`factory.access_granted`, `factory.access_revoked`).

**(integration)** Approving or rejecting a plan, a patch series or a diff
takes factory access **and** `review` or `admin` on every repository of the
task.

Two variables stop background work and nothing else:

| Variable | Effect |
|---|---|
| `CELMIS_DISABLE_FACTORY_SWEEPER=1` | the lease sweeper does not start: a run whose runner went silent stays `active` instead of going `stale`. **(integration)** It also stops the sweep of left-over per-run model keys |
| `CELMIS_DISABLE_FACTORY_PIPELINE=1` **(integration)** | the pipeline does not start, so tasks stop moving between stages. Not passed to the api by compose yet |

## 2. Variables

The api service in `docker-compose.yml` has no `env_file`. A variable reaches
the api only if the api's `environment:` block names it. A line you add to
`.env` that compose does not pass on is ignored, silently.

### On the api

```bash
# (integration) The operator's switch. 0, the default: no factory at all.
CELMIS_FACTORY_ENABLED=1

# The licence. The key wins over the file; the file is a path inside the container.
CELMIS_LICENSE_KEY=...

# Seconds without a heartbeat before a held run goes stale (minimum 60).
CELMIS_FACTORY_LEASE_SECONDS=120
```

Each run gets an MCP token that reads code and the graph (`read:code`,
`read:graph`) on the run's own repositories only. Its lifetime is the run's
deadline, clamped to 60 seconds to 24 hours, and it is revoked when the run
ends. It is signed with `MCP_JWT_SECRET`, or `CELMIS_JWT_SECRET` when that is
unset. Compose requires `CELMIS_JWT_SECRET`, so under compose a claim always
has a key to sign with.

**(integration)** The model forwarder and LiteLLM's database password:

```bash
# The only way a server engine reaches a model: http(s)://host[:port], no path,
# no credentials, no query.
CELMIS_FACTORY_FORWARDER_URL=http://factory-forwarder:4100

# The password LiteLLM signs in to Postgres with: at least 16 characters, and
# not POSTGRES_PASSWORD. Without it, every server run is refused.
LITELLM_DB_PASSWORD=$(openssl rand -hex 24)
```

`CELMIS_FACTORY_PR_POLL_MINUTES` (default 5) sets how often the factory checks
its open pull requests. Compose does not pass it to the api yet.

### For the server runner (integration)

```bash
# The host path of the runner's token file (§4, step 6). A path, not a secret.
CELMIS_FACTORY_RUNNER_TOKEN_FILE=./secrets/factory-runner.token
# The server engines the runner offers. It must include the engine the
# workspace's policy uses, which is claude-code by default; a run whose engine
# no runner offers stays pending.
CELMIS_FACTORY_RUNNER_ENGINES=claude-code,opencode
```

From these, compose sets the runner's own variables:

| Variable | Value |
|---|---|
| `CELMIS_RUNNER_URL` | `http://api:8000` |
| `CELMIS_RUNNER_TOKEN_FILE` | `/run/celmis/runner-token` |
| `CELMIS_RUNNER_STATE_DIR` | `/state` |
| `CELMIS_RUNNER_WORK_DIR` | `/work` |
| `CELMIS_RUNNER_ENGINES` | from `CELMIS_FACTORY_RUNNER_ENGINES` |

All five are required. The token file must not be readable by group or other.
The state and work directories must not be writable by group or other.

The runner refuses to start if its environment holds anything secret-shaped:
- `DATABASE_URL` or `CREDENTIAL_MASTER_KEY`;
- a GitHub, GitLab or Bitbucket token;
- `LITELLM_MASTER_KEY` or a provider API key;
- `CELMIS_JWT_SECRET`, `MCP_JWT_SECRET`, `CELMIS_MASTER_KEY`,
  `CELMIS_OPS_TOKEN` or `POSTGRES_PASSWORD`;
- any name shaped like a secret;
- a URL with a password in it;
- a readable project `.env`.

### For the engine host (integration)

| Variable | Default | Meaning |
|---|---|---|
| `CELMIS_ENGINE_IMAGE` | `celmis-engine:local` | the image every run container is made from (§4, step 5) |
| `CELMIS_DOCKER_GID` | `0` | the group that owns `/var/run/docker.sock` (`stat -c %g /var/run/docker.sock`) |
| `CELMIS_ENGINE_MAX_RUNS` | `2` | run containers at once |
| `CELMIS_ENGINE_MAX_RUN_SECONDS` | `14400` | a run container is removed after this long, whatever it is doing |
| `CELMIS_ENGINE_MEMORY_MB` / `_CPUS` / `_PIDS` | `2048` / `1.0` / `512` | limits of each run container |
| `CELMIS_ENGINE_MAX_TREE_MB` | `1024` | the largest working tree a run may carry |
| `CELMIS_ENGINE_VOLUME_MB` | `4096` | the run's tmpfs; at least `MAX_TREE_MB` |
| `CELMIS_ENGINE_NETWORK_HOST_ADDRESS` | `off` | `off`: the run network's bridge has no address on the host |

### For the forwarder (integration)

The forwarder listens on port 4100, fixed in compose. It forwards to
`http://litellm:4000`. Two settings are optional:
- `FACTORY_FORWARDER_MAX_BODY_BYTES` (default 33554432);
- `FACTORY_FORWARDER_READ_TIMEOUT` (default 600 seconds).

## 3. The `factory` compose profile (integration)

The services below sit behind `profiles: ["factory"]`. `docker compose up -d`
does not create any of them unless the profile is active.

| Service | Runs | Network | Holds |
|---|---|---|---|
| `factory-runner-init` | once, before the runner: makes `/state` the runner's (uid 10010, mode 0700) | none | nothing. It runs as root with only CHOWN and FOWNER |
| `factory-runner` | `analyzer factory runner`: claims server runs and drives them through the engine host | `factory_net`, `factory_engine_host_net` (both internal) | its runner token, read-only. No database, no credentials, no git token |
| `engine-host` | one short-lived container per server run | `factory_engine_host_net` (internal) | the Docker socket and its own bearer secret |
| `factory-forwarder` | passes model calls from run containers to the gateway | the engines' network and `factory_llm_net` (both internal) | nothing. It accepts per-run virtual keys only |

The forwarder needs the gateway to have anything to forward to, so server
mode is `COMPOSE_PROFILES=gateway,factory`.

Hardening:
- `factory-runner` and `factory-forwarder` run with a read-only root,
  `cap_drop: ALL`, `no-new-privileges`, and pids and memory limits.
- `engine-host` runs with a read-only root, `cap_drop: ALL` and
  `no-new-privileges`, but with no pids or memory limit.
- No factory service publishes a port.

## 4. Turning it on — order matters

0. **(integration) The switch.** Set `CELMIS_FACTORY_ENABLED=1` and recreate the
   api: `docker compose up -d api`.
1. **Licence.** Apply a key that grants `factory`. Check that
   `GET /api/factory/status` answers `licensed: true`.
2. **(integration) Gateway.** Turn on the LiteLLM gateway first
   (docs/LITELLM_GATEWAY.md). Server runs reach models only through it.
3. **(integration) The workspace's own provider key.** Add it on the
   Connections page. A server run never spends the operator's environment
   key. Without the workspace's own key, the run is cancelled (§7).
4. **(integration) The forwarder's URL and LiteLLM's password.** Set
   `CELMIS_FACTORY_FORWARDER_URL` and `LITELLM_DB_PASSWORD` (§2).
5. **(integration) The engine image.** It is not published. Build it on the
   host:

   ```bash
   docker build -f Dockerfile.engine -t celmis-engine:local .
   ```
6. **The server runner's token.** One runner serves one workspace. The token
   is shown once, and only its hash is stored. The command reports errors on
   stdout, so check its exit code before you trust the file:

   ```bash
   mkdir -p secrets
   docker compose exec -T api analyzer factory add-server-runner -w <workspace> \
     > secrets/factory-runner.token || { echo "failed:"; cat secrets/factory-runner.token; }
   chmod 0400 secrets/factory-runner.token
   sudo chown 10010:10010 secrets/factory-runner.token
   ```

   `-r` limits the runner to some repositories: comma-separated slugs or
   globs, default `*`. `--name` names it. The command is audited as
   `factory.runner_registered`.

   **(integration)** `--token-file <path>` writes a new file (0600) itself and
   never overwrites one. That path is inside the container, though, so under
   compose use the redirect above.

   The token file must exist before step 7. Compose does not create it, and
   `up` fails without it.
7. **(integration) Profiles.** Set `COMPOSE_PROFILES=gateway,factory` in
   `.env`, then run `docker compose up -d`.
8. **People.** As the workspace owner, grant the people who may use it, with
   `PUT /api/factory/access/{user_id}`.

## 5. The engine host (integration)

The engine host is the only component that holds the Docker socket. A runner
asks it for a run container naming only:
- a run id and its lease;
- a command and an environment;
- paths.

A request can never name an image, a mount, a capability, a network or a user.

Each run container:
- is made from `CELMIS_ENGINE_IMAGE` and runs as uid 30000, with no
  capabilities, `no-new-privileges` and a read-only root;
- has fixed memory, CPU and pids limits;
- has only one volume: the run's working tree, on a tmpfs of
  `CELMIS_ENGINE_VOLUME_MB`;
- sits on a network of its own, internal, whose only other member is the
  forwarder;
- gets the working tree as a tar with no git directory. A symlink that points
  out of the tree is refused, and hard links become copies.

**The agent's commands (implement).** The agent's container runs no command.
Claude Code's shell tool is off there; an implement run's agent gets the
runner's `run_command` tool instead (MCP served over the ACP connection, so
nothing listens on a network). The tool takes any command, a shell line
(`sh -c`) included: what bounds it is where it runs, not a list of
commands. Each command runs in the run's sandbox: a
second container, made at the first command, with the checks image and uid
(30001), no forwarder and no model key in any environment. Before each
command the agent's tree is copied over the sandbox's (what installs put in
`node_modules`, `.venv` stays). It is offline, except an install command:
`npm install`/`npm ci` or `uv lock`/`uv sync`/`uv add`, with plain package
names only (no URL, path or git spec), given as its own argv: inside a shell
line it runs offline. While one runs, the egress proxy joins
the sandbox's network and lets through the registries of its allowlist; it
leaves when the command exits. npm runs no package's install scripts then
(`npm_config_ignore_scripts`); `npm rebuild` runs them afterwards, offline. After an install, the `package.json`,
`package-lock.json`, `pyproject.toml` and `uv.lock` it changed are written
into the agent's tree; nothing else a command changes leaves the sandbox.
Commands run one at a time, each for at most 15 minutes. A sandbox whose
proxy cannot leave runs nothing more. OpenCode does not take the tool: its
shell and web tools are denied in its config, so it runs no command. The sandbox takes one of `CELMIS_ENGINE_MAX_RUNS` while it
lives.

Run containers, networks and volumes are made outside compose and labelled
`io.celmis.engine-host`. The engine host removes them when the run ends, at
its deadline, and again when the engine host starts. `scripts/engine_nightcheck.py`
checks, from a run network, that the host and the internal services cannot be
reached.

## 6. The forwarder (integration)

For every server run, the api creates two things on the gateway:
- a deployment carrying the workspace's own provider key;
- a virtual key that may reach only that deployment, with a budget equal to
  the run's budget and a lifetime equal to its deadline.

The engine sees only the virtual key; the real one stays in the gateway. The
key is deleted when the run ends, and keys left by a crash are swept about
every 10 minutes.

The forwarder passes only three routes: `POST /v1/messages`,
`/v1/messages/count_tokens` and `/v1/chat/completions`. It answers 404 on
every other path and 405 on any other method. It refuses:
- server-side tools, MCP and search tools;
- media referenced by URL or by file id.

It serves claude-code, opencode and grok-build only.

## 7. Turning it off

- **For one person:** revoke their grant with
  `DELETE /api/factory/access/{user_id}`. Their runners are revoked, and their
  running work is cancelled with "factory access ended".
- **For one runner:** call `POST /api/factory/runner/runners/{id}/revoke`. Its
  owner, the workspace owner or the superadmin may call it; anyone else gets
  404. The run it held is cancelled with "the runner was revoked". There is no
  runner list yet.
- **(integration) Server mode:** stop and remove the factory services first,
  then drop the profile. Compose does not treat services of an inactive
  profile as orphans, so dropping the profile alone leaves them running:

  ```bash
  docker compose --profile factory rm -sf factory-runner engine-host factory-forwarder factory-runner-init
  # then remove `factory` from COMPOSE_PROFILES in .env
  docker ps -a --filter label=io.celmis.engine-host        # run containers left behind
  docker network ls --filter label=io.celmis.engine-host
  ```

  Stop the runner before the engine host, so its runs end cleanly. Remove any
  leftovers the two `--filter` commands show.
- **(integration) The whole factory:** set `CELMIS_FACTORY_ENABLED=0` and recreate
  the api. Every factory route answers 404 and the background work stops. The
  tasks and runs stay in the database. Removing the licence instead keeps the
  task and run pages readable.

Not yet available:
- a kill switch for every run in a workspace;
- a stop by budget sent to a running engine (the heartbeat's control answer is
  always `continue` today; the per-run model key's own budget is what bounds
  spending **(integration)**).

## 8. Why a run was cancelled

A run that can never start is cancelled with its reason, shown on the run
page. It is not left waiting.

| Reason on the run | What to do |
|---|---|
| the person accountable for the task has no Software Factory access here | grant them access |
| the person the run works for no longer has Software Factory access | the grant was revoked during the run |
| factory access ended | the same, seen by a run that was held at the time |
| the runner was revoked | register a new runner |
| no heartbeat from the runner | the runner was silent for `CELMIS_FACTORY_LEASE_SECONDS` |
| A subscription is used only on your own machine … | a subscription never runs on the server. Use an API key |
| the run's work does not satisfy the runner contract: … | the run's settings break the contract between API and runner. For example, a local run may load the developer's user settings only, never the repository's, and a server run loads no settings files |
| **(integration)** the instance has no LiteLLM gateway (LITELLM_PROXY_URL, LITELLM_MASTER_KEY) … | turn the gateway on |
| **(integration)** the instance has no model forwarder for server runs (CELMIS_FACTORY_FORWARDER_URL …) | set the forwarder's URL; a URL with a path, credentials or a query is refused as well |
| **(integration)** the workspace has no … key of its own … | add the workspace's provider key on the Connections page |
| **(integration)** the run has no budget, so its model key could spend nothing | the workspace's policy has a run budget of 0. The default is 5 USD; the owner sets it with `PUT /api/factory/policy` `{"run_budget_usd": 5}` |
| **(integration)** … on the server needs an API the model forwarder does not pass … | use claude-code, opencode or grok-build on the server |
| **(integration)** LiteLLM does not sign in to Postgres with a password of its own (LITELLM_DB_PASSWORD …) | set `LITELLM_DB_PASSWORD` |

A run that stays `pending` with no reason names an engine no runner offers.
Compare the policy's engine (claude-code by default) with
`CELMIS_FACTORY_RUNNER_ENGINES`.
