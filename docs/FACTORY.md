# Software Factory — operator runbook

The Software Factory takes a task (written by hand or picked up from a
tracker), has an agent plan it, waits for a person to approve the plan, has
the agent implement it in a sandbox, and opens a draft pull request with the
evidence and a Celmis review attached. It is an Enterprise feature.

It is **off by default and stays off** until you turn it on deliberately. This
document covers the whole procedure: what to set, in what order, how to check
that it works, and how to turn it off again.

> **Draft.** This runbook is written ahead of the factory's integration
> branch. Parts marked **(integration)** describe services and settings that
> are not on `main` yet. They become true when that branch is merged. Parts
> without a mark are on `main` today.

---

## 0. What runs where

There are two ways to run a task. They differ in where the agent runs and
whose model account pays for it.

| Mode | Where the agent runs | Model account | Started by |
|---|---|---|---|
| **Server (b)** | an engine container on this host, one per run | the workspace's own provider key, through the gateway and the forwarder | the factory, for any granted person |
| **Local (a)** | the developer's machine, through `analyzer runner` | the developer's own API key or subscription | the developer, for their own tasks only |

A runner is a client the API does not control. It claims a run over HTTP
(`/api/factory/runner/*`), reports events and a heartbeat, and ends the run
with a result. A runner never holds `DATABASE_URL`, the credential key or a
git token. A server runner's patch series reaches git only through the API,
which turns it into bot commits on `refs/celmis/<task>-a<N>`.

## 1. The switches

All of them must be on for a task to run. They are checked in this order:

| Switch | Where | What it controls |
|---|---|---|
| `CELMIS_FACTORY_ENABLED=1` **(integration)** | server `.env` | the operator's own switch, **`0` by default**: whether the factory **exists on this server at all** |
| A licence that grants `factory` (a paid key or a trial key) | `CELMIS_LICENSE_KEY` / `CELMIS_LICENSE_FILE`, or the licence page | whether the factory's write routes (create task, access grants, runner protocol) are **mounted at all** |
| A factory grant per person | Factory → Access (workspace owner or superadmin) | **who** may create tasks, start runs and register runners |
| `COMPOSE_PROFILES=gateway,factory` **(integration)** | server `.env` | whether the server-mode **containers exist** (runner, engine host, forwarder) |

Without a licence the factory pages still open. They show the trial offer,
and the read routes answer `licensed: false`. Every write route answers 404,
and creating a task answers 405.

The workspace owner and the superadmin hold factory access without a grant.
A workspace admin can neither use the factory nor grant access without one.

With `CELMIS_FACTORY_ENABLED` unset or `0` **(integration)**:
- no factory route is mounted, neither the UI's API nor the runner API, and
  every one answers 404;
- the lease sweeper and the pipeline worker do not start;
- Factory is not in the navigation.

Setting it to `1` does not turn anything on by itself. The licence feature
and the per-person grants still apply. The variable is not on `main` yet;
until it lands there, the licence is the only switch.

Two switches stop the background workers and nothing else:

| Variable | Default | Effect |
|---|---|---|
| `CELMIS_DISABLE_FACTORY_SWEEPER=1` | unset | the lease sweeper does not start, even with the factory on. A run whose runner went silent then stays `active` instead of going `stale` |
| `CELMIS_DISABLE_FACTORY_PIPELINE=1` **(integration)** | unset | the pipeline worker does not start: tasks stop moving between stages |

## 2. Variables

The api service in `docker-compose.yml` has no `env_file`. A variable reaches
the api only if the api's `environment:` block names it. A line you add to
`.env` that compose does not pass on is silently ignored.

### On the api (on `main`)

```bash
# (integration) The operator's switch. 0 (the default): no factory at all.
CELMIS_FACTORY_ENABLED=1

# The licence. The key wins over the file.
CELMIS_LICENSE_KEY=...            # or CELMIS_LICENSE_FILE=/path/to/licence

# Signs each run's MCP token: read:code and read:graph on the run's own
# repositories, valid for at most 24 hours. Falls back to CELMIS_JWT_SECRET.
# Without either, a claim answers 503 and the run stays pending.
MCP_JWT_SECRET=...

# Seconds without a heartbeat before a held run goes stale (minimum 60).
CELMIS_FACTORY_LEASE_SECONDS=120
```

The installation id is not a variable. It is created in the database on first
use and shown on /admin/health. A trial key is bound to it, so a trial key
minted for another installation is refused.

### On the api (integration)

```bash
# The model forwarder: the only way a server engine reaches a model.
# http(s)://host[:port], with no path.
CELMIS_FACTORY_FORWARDER_URL=http://factory-forwarder:4100

# A Postgres role of LiteLLM's own, so per-run keys never use the main role.
# Refused if it equals POSTGRES_USER, or if its password equals POSTGRES_PASSWORD.
LITELLM_DB_USER=litellm
LITELLM_DB_PASSWORD=$(openssl rand -hex 24)

# Minutes between checks of the factory's open pull requests.
CELMIS_FACTORY_PR_POLL_MINUTES=5
```

### For the server runner (integration)

```bash
# The host path of the runner's token file (see §4, step 5). A path, not a secret.
CELMIS_FACTORY_RUNNER_TOKEN_FILE=./secrets/factory-runner.token
# Server engines the runner offers: ACP engines only
# (opencode, grok-build, codex, gemini-cli, antigravity).
CELMIS_FACTORY_RUNNER_ENGINES=opencode
```

Compose sets the runner's own variables from these:
- `CELMIS_RUNNER_URL=http://api:8000`;
- `CELMIS_RUNNER_TOKEN_FILE=/run/celmis/runner-token`;
- `CELMIS_RUNNER_STATE_DIR=/state`;
- `CELMIS_RUNNER_WORK_DIR=/work`;
- `CELMIS_RUNNER_ENGINES`.

All five are required. The token file must be mode `0600` or `0400`, and the
state and work directories `0700`.

The runner refuses to start if its environment holds anything secret-shaped:
- `DATABASE_URL`;
- `CREDENTIAL_MASTER_KEY`;
- any GitHub, GitLab or Bitbucket token;
- `LITELLM_MASTER_KEY`;
- a provider API key;
- `CELMIS_JWT_SECRET`, `MCP_JWT_SECRET`, `CELMIS_MASTER_KEY`, `CELMIS_OPS_TOKEN` or `POSTGRES_PASSWORD`;
- a URL with a password in it;
- a readable project `.env`.

### For the engine host (integration)

| Variable | Default | Meaning |
|---|---|---|
| `CELMIS_ENGINE_IMAGE` | `celmis-engine:local` | the image every run container is made from (§5) |
| `CELMIS_DOCKER_GID` | `0` | the group that owns `/var/run/docker.sock` (`stat -c %g /var/run/docker.sock`) |
| `CELMIS_ENGINE_MAX_RUNS` | `2` | run containers at once |
| `CELMIS_ENGINE_MAX_RUN_SECONDS` | `14400` | a run container is removed after this long, whatever it is doing |
| `CELMIS_ENGINE_MEMORY_MB` / `_CPUS` / `_PIDS` | `2048` / `1.0` / `512` | limits of each run container |
| `CELMIS_ENGINE_MAX_TREE_MB` | `1024` | the largest working tree a run may carry |
| `CELMIS_ENGINE_VOLUME_MB` | `4096` | the run's tmpfs. Must be at least `MAX_TREE_MB` |
| `CELMIS_ENGINE_NETWORK_HOST_ADDRESS` | `off` | `off`: the run network's bridge has no address on the host |

### For the forwarder (integration)

`FACTORY_FORWARDER_UPSTREAM=http://litellm:4000` is set by compose. The
optional settings are:

| Variable | Default |
|---|---|
| `FACTORY_FORWARDER_PORT` | `4100` |
| `FACTORY_FORWARDER_MAX_BODY_BYTES` | `33554432` |
| `FACTORY_FORWARDER_READ_TIMEOUT` | `600` |

## 3. The `factory` compose profile (integration)

Every service below sits behind `profiles: ["factory"]`, so `docker compose
up -d` never creates any of them unless the profile is active.

| Service | Runs | Network | Holds |
|---|---|---|---|
| `factory-runner-init` | once, before the runner: prepares `/state` (owner and mode) | none | nothing |
| `factory-runner` | `analyzer factory runner`: claims server runs and drives them | `factory_net` (internal) | its runner token only, read-only. No database, no credentials, no git token |
| `engine-host` | creates one short-lived container per server run | `factory_engine_host_net` (internal) | the Docker socket, and its own bearer secret (`0600`, created on first start) |
| `factory-forwarder` | passes model calls from run containers to the gateway | the engines' network and `factory_llm_net` (both internal) | nothing. It accepts only per-run virtual keys |

The forwarder needs the `gateway` profile to have anything to forward to, so
server mode is `COMPOSE_PROFILES=gateway,factory`.

Every container is hardened the same way:
- a read-only root filesystem;
- `cap_drop: ALL` and `no-new-privileges`;
- pids and memory limits;
- no published ports.

## 4. Turning it on — order matters

0. **(integration) The switch.** Set `CELMIS_FACTORY_ENABLED=1` in `.env`,
   and check that the api's `environment:` block passes it on. Recreate the
   api: `docker compose up -d api`.
1. **Licence.** Apply a key that grants `factory`, through the licence page
   or `CELMIS_LICENSE_KEY`. Check: `GET /api/factory/status` answers
   `licensed: true`. On a trial it also answers `trial: true` and the
   limits: 2 tasks and 1 repository.
2. **Gateway.** Turn the LiteLLM gateway on first (docs/LITELLM_GATEWAY.md).
   Server runs reach models only through it.
3. **The workspace's own provider key.** Add it on the Connections page. A
   server run never spends the operator's environment key. Without the
   workspace's own key, a run is cancelled with `NO_OWN_KEY`.
4. **(integration) LiteLLM's own role, and the forwarder's URL.** Set
   `LITELLM_DB_USER`, `LITELLM_DB_PASSWORD` and `CELMIS_FACTORY_FORWARDER_URL`
   (§2).
5. **(integration) The engine image.** It is not published. Build it on the host:

   ```bash
   docker build -f Dockerfile.engine -t celmis-engine:local .
   ```
6. **The server runner's token.** One runner serves one workspace. Its token
   is printed once and only its hash is stored. Write it to the host, not
   inside the api container:

   ```bash
   mkdir -p secrets
   docker compose exec -T api analyzer factory add-server-runner -w <workspace> \
     > secrets/factory-runner.token
   chmod 0400 secrets/factory-runner.token
   sudo chown 10010:10010 secrets/factory-runner.token    # (integration) the runner's uid
   ```

   `-r` limits the runner to some repositories (slugs or globs; the default
   is `*`). The command is audited as `factory.runner_registered`.
7. **Profiles.** Set `COMPOSE_PROFILES=gateway,factory` in `.env`, then run
   `docker compose up -d`.
8. **People.** As the workspace owner, open Factory → Access and grant the
   people who may use it. Each grant and each revocation is in the audit log,
   with who made it.

Local mode needs none of steps 2–7 on the server. A granted developer runs
`analyzer runner login`, which registers a local runner through the browser
and keeps its token in the OS key store. Their runner takes only runs of
tasks they started themselves.

## 5. The engine host (integration)

The engine host is the only component that holds the Docker socket. A runner
can ask it for a run container naming only a run id, its lease, a command, an
environment and paths. A request can never name an image, a mount, a
capability, a network or a user.

Each run container:
- is made from `CELMIS_ENGINE_IMAGE` and runs as uid 30000, with no
  capabilities, `no-new-privileges` and a read-only root;
- has fixed memory, CPU and pids limits;
- has only one volume, the run's working tree on a tmpfs of
  `CELMIS_ENGINE_VOLUME_MB`;
- sits on a network of its own. The forwarder is that network's only other
  member, and with `CELMIS_ENGINE_NETWORK_HOST_ADDRESS=off` the host has no
  address on it;
- receives the working tree as a tar, with no git directory. A symlink
  pointing out of the tree is refused, and hard links become copies.

Containers, networks and volumes are removed when the run ends, at its
deadline, and again at the engine host's start (found by label).
`scripts/engine_nightcheck.py` checks from a run network that the host and
the internal services cannot be reached.

## 6. The forwarder (integration)

For every server run, the api creates on the gateway:
- a deployment that carries the workspace's own provider key;
- a virtual key that may reach only that deployment, with a budget equal to
  the run's budget and a lifetime equal to its deadline.

The engine sees only that virtual key, and the real key stays in the gateway.
The key is deleted when the run ends. Keys left behind by a crash are swept
every 10 minutes.

The forwarder passes only `POST /v1/messages`, `/v1/messages/count_tokens`
and `/v1/chat/completions`. It refuses:
- server-side tools, MCP and search tools;
- media referenced by URL or by file id.

It answers 404 to everything else.

## 7. Turning it off

- **For one person:** revoke their grant. Their runners are revoked, and
  their running work is cancelled with "factory access ended".
- **For one runner:** revoke it from the runner list, or through
  `POST /api/factory/runner/runners/{id}/revoke`. The run it held is
  cancelled with "the runner was revoked".
- **Server mode:** remove `factory` from `COMPOSE_PROFILES` and run
  `docker compose up -d --remove-orphans`. Tasks and history stay readable.
- **The whole factory:** set `CELMIS_FACTORY_ENABLED=0` **(integration)**
  and recreate the api. Every factory route then answers 404 and the workers
  stop. The tasks and runs stay in the database and come back when the switch
  is on again. Removing the licence instead keeps the read routes, so history
  stays readable.

Not yet available: a kill switch that stops every run in a workspace, and a
stop by budget sent to a running engine. Today the heartbeat's control answer
is always `continue`.

## 8. Troubleshooting

A run the factory can never start is cancelled with its reason. It does not
wait forever. The reason is on the run page.

| Reason on the run | Meaning |
|---|---|
| the runner's owner has no factory access in this workspace | grant the person, or the run was theirs and the grant was revoked |
| `SERVER_NEVER_SUBSCRIPTION` | a subscription never runs on the server. Use an API key, or local mode |
| … does not satisfy the runner contract: `setting_sources` | a local run may load only the developer's user settings, never the repository's |
| no heartbeat from the runner | the runner went silent for `CELMIS_FACTORY_LEASE_SECONDS` |
| `NO_GATEWAY` / `NO_FORWARDER` **(integration)** | the gateway or `CELMIS_FACTORY_FORWARDER_URL` is not set |
| `NO_OWN_KEY` **(integration)** | the workspace has no provider key of its own |
| `NO_BUDGET` **(integration)** | the run has no budget. Set the workspace's run budget |
| `ENGINE_NOT_SERVED` **(integration)** | the forwarder serves claude-code, opencode and grok-build only |
| `NO_LITELLM_ROLE` **(integration)** | `LITELLM_DB_USER` is unset or equals the main role |

A run that stays `pending` with no reason usually names an engine that no
runner offers. Check `CELMIS_FACTORY_RUNNER_ENGINES`, or the engines a local
runner registered with.
