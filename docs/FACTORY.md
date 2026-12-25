# Software Factory — operator runbook

The Software Factory takes a task, has an agent plan it, and waits for a
person to approve the plan. Then the agent implements it in a sandbox, and
the factory opens a draft pull request with the evidence and a Celmis review
attached. It is an Enterprise feature.

It is **off by default and stays off** until you turn it on deliberately. This
document covers what to set, in what order, how to check it, and how to turn
it off again.

> This runbook describes the Software Factory as this release ships it.

---

## 0. What runs where

| Mode | Where the agent runs | Model account |
|---|---|---|
| **Server (b)** | an engine container on this host, one per run | the workspace's own provider key, through the LiteLLM gateway and the model forwarder |
| **Local (a)** | the developer's machine | the developer's own subscription, in the vendor's own program signed in by them |

Server mode is all on this host: §1 to §7 set it up.

Local mode needs a client on the developer's machine: the companion, a
separate application (`celmis runner login`, in the Celmis-labs/celmis-desktop
repository). It signs the developer in through the browser with a device
code (`/api/factory/runner/device/*`, docs/factory-device-flow.md) and
registers a runner of their own. On a task's page, "Start on my machine"
(`POST /api/factory/tasks/{id}/placement`, `{"placement": "local"}`) then sends
the task's next clarify, plan and implementation runs to that person's
runners. It takes factory access, `review` on every repository of the task,
and a live runner of their own for all of them. One person has at most one
run on their own subscription at a time. The checks Celmis runs itself
(VERIFY, below) stay on the server, so a task whose plan or policy names
checks needs a server runner as well. "My runners" (`/factory/runners`) lists
a person's own live runners.

A runner is a client the API does not control. It claims a run over HTTP
(`/api/factory/runner/*`), reports events and a heartbeat, and ends the run
with a result. It never holds `DATABASE_URL`, the credential key or a git
token. A server runner uploads a patch series, and the API turns it into bot
commits on `refs/celmis/<task-key>-a<N>`. Nothing is pushed to a branch a
person did not approve.

A local runner pushes the branch `celmis/<task-key>-a<N>` itself, with the
developer's own git. The pushed commit is authored by the developer's git
identity, not the Celmis bot. It must be one commit on the run's base; Celmis
checks it on the remote, runs the checks on its own server against it, and
holds it at the diff gate as for a server run. Runs on the developer's
subscription do not count against the task's cost limit: the task's page
shows the CLI's estimate for them apart.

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
task this is how its dependants are freed. Tried again from its
implementation, a task whose last implementation stopped at its run budget
with work goes on from that work: the new start's first attempt is handed it
(up to 400 KB), as the next budget step would have been. So raise the run
budget or the limit, then try it again, and nothing is lost. A failed task
keeps that series until it is tried again.

**What reaches the git host, and when.** `refs/celmis/<task-key>-a<N>` is
pushed as soon as an attempt's commits are built, before the diff gate (after
the protected-path gate, when there is one). It is not a branch: no CI runs
on it, no PR is opened from it, and a host's branch list does not show it. It
keeps the attempt's work on the host, so a stopped or failed task still hands
it back. The branch `celmis/<task-key>-a<N>` and the draft PR come only once a
person approves the diff. The workspace's policy lifts that gate with
`push_before_diff_review: true` or with autonomy `L1` or `L2` (the default is
`L0`, every gate); the hard stops (protected paths, CI files, the secrets
check, the budget) hold the diff for a person at `L0` and `L1`. There a
protected path (a workflow file among them) is asked about once: a person
approves its exact change before anything is pushed, and the diff gate does
not hold again for that same change; a series that changes it otherwise is
held again before its push. At `L2` no person is asked about protected
paths or files that run in CI at all, neither in the plan, before the push,
at the diff nor at the merge (the owner's decision, 23.12.2026); a
`protected_paths` evidence row lists them as pushed unasked. A symlink or a
submodule, which may point outside the repository, is still asked about,
and a PR head moved outside Celmis was approved by nobody, so its CI files
and protected paths hold the merge. A change to
`.github/workflows/*` needs a repository connection whose token may change
workflows (GitHub: the Workflows permission, read and write; a classic
token's `workflow` scope); without it the push is refused and the task says
so.

**A task's own autonomy level.** A task may be held to `L1` or `L2` instead
of the workspace's level: `"autonomy": "L1"` (or `"L2"`) when it is created
(`POST /api/factory/tasks`), or later `POST /api/factory/tasks/{id}/autonomy`
with `{"autonomy": "L2"}`, and `{"autonomy": null}` to go back to the
workspace's. Only who may change the policy (the workspace owner, the
superadmin) gives a task its own level; anyone else gets 403. A step of a
complex task has its complex task's level and cannot have its own (409), and
a merged task keeps the one it had (409). The level holds from the task's
next gate or decision: a run under way goes on as it was, and a gate that
already waits for a person still waits. The hard stops hold at every level.
Every read of a task says `autonomy` (the level it is held to),
`autonomy_source` (`task`, `parent` or `workspace`) and `autonomy_override`
(its own setting, or null); the task's page also says `can_set_autonomy`,
and `GET /api/factory/status` says `workspace_autonomy`. Each change is a
version of the task's `autonomy` artifact (its content the level, empty when
it went back; its author the person) and is audited
(`factory.task_autonomy_set`, from and to).

**A PR whose CI fails, or whose review finds errors.** At `L1` and `L2` the PR
poll hands it back to the agent: a rework of the same PR, told each failed
job (a matrix job names its platform) with the lines of its log that say
why, and each critical or error finding of the Celmis review with its file,
line and fix, at most the policy's `max_attempts` times; then the PR waits
for a person, its reason saying what still fails
(docs/factory-complex-tasks.md). At `L0` a person decides. A job that failed
without running (no step of it ran: the account's CI minutes or payments, no
runner; on GitLab a quota or runner failure) is the CI's failure, not the
change's: it is not reworked and spends no attempt. The PR waits, its reason
"the PR's CI did not start: <jobs>: <what the host says>" (at `L2` the
merge's hold says "CI did not start on the PR's commit"), and goes on once
the jobs run again. A job whose log cannot be read is described to the agent
by its annotations. An agent that
could not check something the PR's CI checks (code for another OS) says so
with `(CI: <jobs>)` at the end of its `Unverified:` line: the diff goes on and
the CI decides. A check only a person can make by hand in a live environment
(a key pressed in an editor on one OS, a window reloaded) goes on a
`Manual check:` line: it holds nothing, an evidence row (`manual_check`)
keeps it, and the PR body carries it. Of each kind of line the last that
says something is the agent's word; `none` says nothing.

An empty file the agent made outside the plan's files (scratch for a check)
is left out of its series by the runner, and the run's summary names it; the
agent is told to make such files under `$TMPDIR` or delete them. A file with
content outside the plan still holds the diff.

## Quick start (server mode)

On the api, in `.env`, all of these (each is explained in §2):

```bash
CELMIS_FACTORY_ENABLED=true
COMPOSE_PROFILES=gateway,factory
CELMIS_FACTORY_FORWARDER_URL=http://factory-forwarder:4100
# LiteLLM's own Postgres password. ./scripts/init-env.sh fills it.
LITELLM_DB_PASSWORD=<generated>
# The group that owns the Docker socket: stat -c %g /var/run/docker.sock
CELMIS_DOCKER_GID=<gid>
# The server engines the runner offers (claude-code is the default engine).
CELMIS_FACTORY_RUNNER_ENGINES=claude-code,opencode
```

Then, in this order: a licence that grants `factory`; the gateway, with
a password for LiteLLM's own Postgres role, which `litellm-init` makes (§4
step 3); the workspace's own provider key on Connections; the two local images
(§4 step 6); a server runner token **for the workspace the tasks are in**
(§4 step 7); `docker compose up -d`; grant people access. Each missing piece
answers with a sentence that names it.

## 1. The switches

All of them must be on for a task to run:

| Switch | Where | What it controls |
|---|---|---|
| `CELMIS_FACTORY_ENABLED=true` | server `.env`, passed to the api | whether the factory **exists on this server at all**. Default `false` |
| A licence that grants `factory` | `CELMIS_LICENSE_KEY` / `CELMIS_LICENSE_FILE`, or the licence page | whether the factory's licensed routes are **mounted** |
| A factory grant per person | Admin → Workspaces → Members, the Software Factory column, or `PUT /api/factory/access/{user_id}` | **who** may create tasks, start runs and register runners |
| `COMPOSE_PROFILES=gateway,factory` | server `.env` | whether the server-mode **containers exist** |
| The workspace's own switch | "Switch off here" on `/factory`, or `PUT /api/factory/switch` | whether anything **runs in that workspace** (§7) |

With `CELMIS_FACTORY_ENABLED` unset or `false`:
- nothing under `/api/factory` is mounted, neither the reads (`/status`
  included) nor the licensed routes, the runner API or the run data plane,
  and neither is `/webhook/factory/*`: each answers 404;
- the capability `software_factory` reads off: Factory shows Sessions only,
  without its Tasks tab, and `/factory` says the factory is not enabled;
- the lease sweeper, the pipeline, the wind-down and the tracker workers do
  not start;
- at start-up the api ends every run still held, `stale`, with "the Software
  Factory is off on this server (CELMIS_FACTORY_ENABLED)", revokes its MCP
  token and deletes the run keys left on LiteLLM (unless
  `CELMIS_DISABLE_FACTORY_SWEEPER=1`);
- a server runner stops at its first claim (exit code 3), and
  `add-server-runner` still makes the runner but warns on stderr.

Setting the flag to `true` turns nothing on by itself: the licence and the
grants still apply. The tasks and runs stay in the database either way.

**Without a licence** that grants `factory`:
- `GET /api/factory/status` answers `licensed: false`, and the reads
  (`GET /api/factory/tasks`, `/overview`, `/tasks/{id}`, `/runs/{id}`) still
  answer;
- `POST /api/factory/tasks` answers 405;
- `/api/factory/access` (including its GET), the gates
  (`/tasks/{id}/plan|spec|answers|edit|patches|diff|request-changes|retry|placement|accept`),
  `/tasks/{id}/complex`, `/switch`, `/engine`, `/policy`, `/trackers`,
  `/tracker-links`, every `/api/factory/runner/*` route (the device login
  included) and `/webhook/factory/{source}/{workspace_id}` answer 404.

A key that **expires while the api runs** answers 403 ("… has expired") on
those routes instead, until a valid licence is applied.

A licence set in the environment stays in force until the api restarts, even
after you remove it from `.env`. `CELMIS_LICENSE_FILE` is a path **inside the
api container**, and compose does not mount one: mount the file, or use the key.

**Trial keys** are accepted (trial issuer key `trial-2027-1`). A trial grants
`factory` only, for at most 14 days. Its limits (at most 2 tasks and 1
repository) are the ones the key states. It is bound to this installation's
id, which `/factory` shows on a server without a licence (and
`GET /api/factory/status` as `installation_id`); a key minted for another
installation is refused, and so is a second trial on an installation that
already used one.

**When a licence ends** (a trial after its days): from 15 minutes before the
end, every run is asked to stop and hand its work back, and no run starts
("the Software Factory licence ends at …"). Once it has ended, what is still
live is cancelled with "the Software Factory licence ended". History stays
readable.

**Who may use it, and who may grant it:**
- The workspace **owner** and the **superadmin** use the factory without a
  grant.
- They are also the **only** people who can give or take access, the owner
  in their own workspace and the superadmin in any. The Software Factory
  column on Admin → Workspaces → Members shows only to them.
- A workspace admin, editor, member or viewer needs a grant to use it. With
  or without one, they can never grant access.
- Each grant and each revocation is audited with who made it
  (`factory.access_granted`, `factory.access_revoked`).

Approving or rejecting a plan, a patch series or a diff takes factory access
**and** `review` or `admin` on every repository of the task. A task the person
may not read answers 404; one they may read but not review answers 403.

Two variables stop background work and nothing else:

| Variable | Effect |
|---|---|
| `CELMIS_DISABLE_FACTORY_SWEEPER=1` | the lease sweeper does not start: a run whose runner went silent stays `active` instead of going `stale`. It also stops the sweep of left-over per-run model keys, and the wind-down at start-up while the factory is off |
| `CELMIS_DISABLE_FACTORY_PIPELINE=1` | the pipeline does not start, so tasks stop moving between stages. The wind-down and the tracker workers still run |

## 2. Variables

The api service in `docker-compose.yml` has no `env_file`. A variable reaches
the api only if the api's `environment:` block names it. A line you add to
`.env` that compose does not pass on is ignored, silently.

### On the api

```bash
# The operator's switch. false, the default: no factory at all.
CELMIS_FACTORY_ENABLED=true

# The licence. The key wins over the file; the file is a path inside the container.
CELMIS_LICENSE_KEY=...

# Seconds without a heartbeat before a held run goes stale (minimum 60).
CELMIS_FACTORY_LEASE_SECONDS=120

# How often the factory reads its open pull requests, in minutes.
CELMIS_FACTORY_PR_POLL_MINUTES=5
```

Each run gets an MCP token that reads code and the graph (`read:code`,
`read:graph`) on the run's own repositories only. Its lifetime is the run's
deadline, clamped to 60 seconds to 24 hours, and it is revoked when the run
ends. It is signed with `MCP_JWT_SECRET`, or `CELMIS_JWT_SECRET` when that is
unset. Compose requires `CELMIS_JWT_SECRET`, so under compose a claim always
has a key to sign with.

The model forwarder, model hosts, and LiteLLM's database password:

```bash
# The only way a server engine reaches a model: http(s)://host[:port], no path,
# no credentials, no query.
CELMIS_FACTORY_FORWARDER_URL=http://factory-forwarder:4100

# Optional: private or plain-http model hosts (Ollama, vLLM, LM Studio) a
# server run on an OpenAI-compatible agent profile may reach, comma-separated,
# exact host or a subdomain of one. Empty: public https servers only.
CELMIS_FACTORY_MODEL_HOSTS=

# The password of LiteLLM's own Postgres role, which litellm-init makes: at
# least 16 characters, and not POSTGRES_PASSWORD. ./scripts/init-env.sh fills
# it when it is empty (or: openssl rand -hex 24).
LITELLM_DB_PASSWORD=<generated>
```

The api does not read `LITELLM_DB_PASSWORD`. It reads `LITELLM_DATABASE_URL`,
which compose sets to the very value of the `litellm` service's
`DATABASE_URL` (one YAML anchor): the role `litellm` with that password. A
server run is refused unless that URL's user is neither `POSTGRES_USER` nor
`postgres`, and its password is at least 16 characters and not
`POSTGRES_PASSWORD`. So with `LITELLM_DB_PASSWORD` empty, when the role falls
back to `POSTGRES_PASSWORD`, every server run is refused.

### For the server runner

```bash
# The host path of the runner's token file (§4, step 7). A path, not a secret.
CELMIS_FACTORY_RUNNER_TOKEN_FILE=./secrets/factory-runner.token
# The server engines the runner offers. It must include the engine the
# workspace's policy uses, which is claude-code by default.
CELMIS_FACTORY_RUNNER_ENGINES=claude-code,opencode
```

A runner refuses to start with an engine it cannot start (it starts
claude-code and opencode). A pending server run on an engine that no live
server runner of the workspace offers is cancelled with the reason (§8).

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
Compose also gives the runner engine-host's address, the path of engine-host's
shared secret (`/workspace/engine-host/secret`, mounted read-only) and
`HOME=/tmp`. The runner refuses to start when it cannot read that secret or
engine-host does not answer its health check.

The runner refuses to start if its environment holds anything secret-shaped:
- `DATABASE_URL`, `CREDENTIAL_MASTER_KEY` or `POSTGRES_PASSWORD`;
- a git token (`GITHUB_TOKEN`, `GH_TOKEN`, `GITLAB_TOKEN`, `BITBUCKET_TOKEN`,
  `BITBUCKET_APP_PASSWORD`, Celmis's own git password variable);
- `LITELLM_MASTER_KEY`, `LITELLM_DB` or a provider API key
  (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`);
- `CELMIS_JWT_SECRET`, `MCP_JWT_SECRET`, `CELMIS_MASTER_KEY`,
  `CELMIS_OPS_TOKEN` or `SANDBOX_TOKEN`;
- any name shaped like a secret (`*_KEY`, `*_TOKEN`, `*SECRET*`,
  `*_PASSWORD`, …), except the path of engine-host's secret and `GPG_KEY`;
- a URL with a password in it;
- a readable project `.env`.

### For the engine host

| Variable | Default | Meaning |
|---|---|---|
| `CELMIS_ENGINE_IMAGE` | `celmis-engine:local` | the image every run container is made from (§4, step 6) |
| `CELMIS_DOCKER_GID` | `0` | the group that owns `/var/run/docker.sock` (`stat -c %g /var/run/docker.sock`, often the `docker` group). Wrong, engine-host says so and exits, and the runner, which starts only once engine-host is healthy, never starts |
| `CELMIS_EGRESS_PROXY_IMAGE` | `celmis-egress-proxy:local` | the egress proxy's image (§4, step 6) |
| `CELMIS_ENGINE_MAX_RUNS` | `3` | run containers at once (an implementation takes two, a verify one) |
| `CELMIS_ENGINE_MAX_RUN_SECONDS` | `14400` | a run container is removed after this long, whatever it is doing |
| `CELMIS_ENGINE_MEMORY_MB` / `_CPUS` / `_PIDS` | `2048` / `1.0` / `512` | limits of each run container |
| `CELMIS_ENGINE_MAX_TREE_MB` | `1024` | the largest working tree a run may carry |
| `CELMIS_ENGINE_VOLUME_MB` | `4096` | the run's tmpfs; at least `MAX_TREE_MB` |
| `CELMIS_ENGINE_NETWORK_HOST_ADDRESS` | `off` | `off`: the run network's bridge has no address on the host |

The rest of engine-host's settings have defaults that suit compose, and
`.env.example` lists the ones an operator may change: the group engine-host
gives its shared secret to (default 10020; compose puts both engine-host and
the runner in it), its port (8910), its id (`default`; two installations on
one Docker need two), and the checks image (`celmis-sandbox` of the same
release) and its uid and gid (30001).

### For the forwarder

The forwarder listens on port 4100, fixed in compose. It forwards to
`http://litellm:4000`. Two settings are optional:
- `FACTORY_FORWARDER_MAX_BODY_BYTES` (default 33554432);
- `FACTORY_FORWARDER_READ_TIMEOUT` (default 600 seconds).

## 3. The `factory` compose profile

The services below sit behind `profiles: ["factory"]`. `docker compose up -d`
does not create any of them unless the profile is active.

| Service | Runs | Network | Holds |
|---|---|---|---|
| `factory-runner-init` | once, before the runner: makes `/state` the runner's (uid 10010, mode 0700) | none | nothing. It runs as root with only CHOWN and FOWNER |
| `factory-runner` | `python -m src.cli factory runner`: claims server runs and drives them through the engine host | `factory_net`, `factory_engine_host_net` (both internal) | its runner token and engine-host's shared secret, both read-only. No database, no credentials, no git token |
| `engine-host` | one short-lived container per server run | `factory_engine_host_net` (internal) | the Docker socket and its own shared secret |
| `factory-forwarder` | passes model calls from run containers to the gateway | `factory_llm_net` (internal); engine-host joins it to each run's own network | nothing. It accepts per-run virtual keys only |
| `egress-proxy` | Squid with an allowlist of package registries, for an install command (§5) | `factory_egress_net`, the only factory network with a way out; engine-host joins it to a sandbox's or checks run's network while an install runs | nothing |

The forwarder needs the gateway to have anything to forward to, so server
mode is `COMPOSE_PROFILES=gateway,factory`.

Hardening:
- `factory-runner`, `factory-forwarder` and `egress-proxy` run with a
  read-only root, `cap_drop: ALL`, `no-new-privileges`, and pids and memory
  limits. The runner's limit is 7g, since its `/work` is a 6g tmpfs that
  counts against it.
- `engine-host` runs with a read-only root, `cap_drop: ALL` and
  `no-new-privileges`, but with no pids or memory limit.
- No factory service publishes a port.
- `factory-runner` restarts `on-failure:5`: after five failed starts it stays
  down until you start it again (`docker compose up -d factory-runner`). It
  exits 2 when it refuses to start (its log says why) and 3 when the instance
  refuses it (a revoked token, or no runner API: §1).

## 4. Turning it on — order matters

0. **The switch.** Set `CELMIS_FACTORY_ENABLED=true` and recreate the api:
   `docker compose up -d api`.
1. **Licence.** Apply a key that grants `factory`. Check that
   `GET /api/factory/status` answers `licensed: true`.
2. **Gateway.** Turn on the LiteLLM gateway first (docs/LITELLM_GATEWAY.md).
   Server runs reach models only through it.
3. **LiteLLM's own Postgres role.** There is nothing to do by hand. On each
   start of the gateway, `litellm-init` makes the role `litellm` (it can
   sign in, and nothing more), gives it LiteLLM's database (`LITELLM_DB`,
   default `litellm`), and hands it everything in that database that another
   role still owns. It does this on a new install and on one where LiteLLM
   has already run as the main role. Starting it again changes nothing.

   The role's password is `LITELLM_DB_PASSWORD`. If `.env` has no value for
   it, run `./scripts/init-env.sh`, which fills only empty values, then
   `docker compose up -d litellm-init litellm api`. Until then the role's
   password is `POSTGRES_PASSWORD`, and every server run is refused with the
   LiteLLM role reason (§8).

   If you run LiteLLM outside this compose file, give it a role of its own
   (neither `POSTGRES_USER` nor `postgres`, with a password of 16 or more
   characters that is not `POSTGRES_PASSWORD`). Then set the api's
   `LITELLM_DATABASE_URL` to the exact URL the proxy signs in with.
4. **The workspace's own provider key.** Add it on the Connections page. A
   server run never spends the operator's environment key. Without the
   workspace's own key, the run is cancelled (§8).
5. **The forwarder's URL.** Set `CELMIS_FACTORY_FORWARDER_URL` (§2).
6. **The local images, and the Docker socket's group.** Neither image is
   published. Build both on the host:

   ```bash
   docker build -f Dockerfile.engine -t celmis-engine:local .
   docker build -f deploy/egress-proxy/Dockerfile -t celmis-egress-proxy:local .
   ```

   engine-host starts only once the egress proxy runs. Set
   `CELMIS_DOCKER_GID` to `stat -c %g /var/run/docker.sock`.
7. **The server runner's token.** One runner serves one workspace. The token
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
   `factory.runner_registered`, and its stderr names the runner's id
   (`# runner=<id>`): keep it, since a server runner is in no runner list.

   `--token-file <path>` writes a new file (0600) itself and never overwrites
   one. That path is inside the container, though, so under compose use the
   redirect above.

   The token file must exist before step 8. Compose does not create it, and
   `up` fails without it.

   **Runs at once.** The instance holds one run per runner, so the runner
   process takes one run per token it is given. A checks slot
   (`CELMIS_RUNNER_CHECKS_TOKEN_FILE`) takes verify runs only, so the checks
   never wait behind an implementation; more general slots are more token
   files in `CELMIS_RUNNER_TOKEN_FILE`, comma-separated. Each token is a
   runner of its own (one more `add-server-runner` each, same workspace).
   An implementation takes two engine-host containers (the agent and its
   sandbox) and a verify one, so set `CELMIS_ENGINE_MAX_RUNS` to at least
   twice the general slots plus the checks slot (the default, `3`, fits one
   of each). The checks slot, as an override file:

   ```yaml
   # docker-compose.override.yml
   services:
     factory-runner:
       environment:
         CELMIS_RUNNER_CHECKS_TOKEN_FILE: /run/celmis/runner-checks-token
       volumes:
         - type: bind
           source: ./secrets/factory-runner-checks.token
           target: /run/celmis/runner-checks-token
           read_only: true
   ```
8. **Profiles.** Set `COMPOSE_PROFILES=gateway,factory` in `.env`, then run
   `docker compose up -d`. Check that `docker compose ps factory-runner`
   shows it running.
9. **People.** As the workspace owner, grant the people who may use it, on
   Admin → Workspaces → Members (the Software Factory column) or with
   `PUT /api/factory/access/{user_id}`.
10. **Engine and policy (optional).** Factory → Settings on `/factory`, or
    `PUT /api/factory/engine` and `PUT /api/factory/policy`, as the owner or
    the superadmin. The engine of server runs is Claude Code on the API key
    (the default), OpenCode on the API key, or OpenCode on a local model. The
    policy holds the autonomy (`L0`, `L1`, `L2`), the run budget, attempts,
    deadline, protected paths, checks, clarify and language. Each change is
    audited (`factory.engine_set`, `factory.policy_set`).

## 5. The engine host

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
  `CELMIS_ENGINE_VOLUME_MB`, besides small tmpfs mounts for `/tmp` and its
  `HOME`;
- sits on a network of its own, internal, whose only other member is the
  forwarder;
- gets the working tree as a tar with no git directory. A symlink that points
  out of the tree is refused, and hard links become copies.

A checks run (VERIFY) and a sandbox (below) are made the same way, from the
checks image and as uid 30001, on a network of their own without the
forwarder and with no model key.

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
Commands run one at a time, each for at most 15 minutes. A command still
running at its limit is killed, and the next one runs as usual; a command
the kill does not stop within 30 seconds takes the sandbox with it, and the
next command gets a new one (installs run again). Up to 8 commands may run
at once; one that ended holds no place. A sandbox whose
proxy cannot leave runs nothing more.

The agent's commands, the install step and the checks all run with
`CI=true` (no tool prompts or watches) and `CELMIS_RUN=1`. A repository
tells a Celmis run from its own CI by `CELMIS_RUN`: a test that needs what
only the repository's CI has (a tool such as `bwrap`, a service, a secret)
skips when `CELMIS_RUN` is `1`, and the PR's CI still runs it. A step's
checks are its plan's `## Verify` commands, then those of the steps already
merged, then the policy's, all in that one environment. OpenCode does not take the tool: its
shell and web tools are denied in its config, so it runs no command. The sandbox takes one of `CELMIS_ENGINE_MAX_RUNS` while it
lives.

Run containers, networks and volumes are made outside compose and labelled
`io.celmis.engine-host`. The engine host removes them when the run ends, at
its deadline, and again when the engine host starts. `scripts/engine_nightcheck.py`
checks, from a run network, that the host and the internal services cannot be
reached.

## 6. The forwarder

For every server run, the api creates two things on the gateway:
- a deployment carrying the workspace's own provider key;
- a virtual key that may reach only that deployment, with a budget equal to
  the run's budget and a lifetime equal to its deadline.

The engine sees only the virtual key; the real one stays in the gateway. The
key is deleted when the run ends, and keys left by a crash are swept about
every 10 minutes. A run that spends its budget ends with "the run reached its
budget of N USD".

The forwarder passes only three routes: `POST /v1/messages`,
`/v1/messages/count_tokens` and `/v1/chat/completions`. It answers 404 on
every other path and 405 on any other method. It refuses:
- server-side tools, MCP and search tools;
- media referenced by URL or by file id.

It serves claude-code, opencode and grok-build only.

## 7. Turning it off

- **For one person:** take their access away on Admin → Workspaces → Members,
  or with `DELETE /api/factory/access/{user_id}`. Their own runners are
  revoked and the runs those held are cancelled. A run of a task they answer
  for that a server runner holds is asked to stop and hand back what the
  agent wrote, which is pushed to `refs/celmis/<task-key>-a<N>`. Both end with
  "factory access ended". A run not handed back within 600 seconds is
  cancelled with "the runner did not hand the stopped run back in time".
- **For one runner:** call `POST /api/factory/runner/runners/{id}/revoke`. Its
  owner, the workspace owner or the superadmin may call it; anyone else gets
  404. The run it held is cancelled with "the runner was revoked". A person's
  own runners are listed on "My runners" (`/factory/runners`, `GET
  /api/factory/runner/runners`); a server runner has no owner and is in no
  list, so use the id `add-server-runner` printed (§4 step 7).
- **For one workspace (the kill switch):** "Switch off here" on `/factory`, or
  `PUT /api/factory/switch` `{"on": false}`, as the owner or the superadmin.
  Every run in the workspace is asked to stop and hand back what it did, a
  run not yet claimed is cancelled, and no task or run starts there ("the
  Software Factory is switched off in this workspace") until it is switched
  on again (`{"on": true}`). `GET /api/factory/status` shows it as
  `switched_off`. Audited as `factory.switched_off` and
  `factory.switched_on`.
- **Server mode:** stop and remove the factory services first, then drop the
  profile. Compose does not treat services of an inactive profile as orphans,
  so dropping the profile alone leaves them running:

  ```bash
  docker compose --profile factory rm -sf factory-runner engine-host factory-forwarder egress-proxy factory-runner-init
  # then remove `factory` from COMPOSE_PROFILES in .env
  docker ps -a --filter label=io.celmis.engine-host        # run containers left behind
  docker network ls --filter label=io.celmis.engine-host
  ```

  Stop the runner before the engine host, so its runs end cleanly. Remove any
  leftovers the two `--filter` commands show.
- **The whole factory:** set `CELMIS_FACTORY_ENABLED=false` and recreate the
  api. Every factory route answers 404 and the background work stops (§1).
  The tasks and runs stay in the database. Removing the licence instead keeps
  the task and run pages readable.

What does not exist: a route that stops one run on its own, and a stop sent
by the api when a run's spending reaches its budget. A run's spending is
bounded by its model key's own budget on the gateway, and the runner stops
the engine when the cost the engine reports passes it, or when one more step
as dear as its last would ("the run reached its budget of 2 USD: it spent
1.60 USD, and a step like its last (0.50 USD) would pass it"). The gateway
counts a key's spend after each call, so one large call can still go past
the budget; the runner's guess stops the run a step before that.

What a run spent, as its page, its task's limit and the spending totals show
it, is what the gateway counted against the run's key: the amount charged.
The engine's own figure comes from the engine's price table and can be
higher. It counts only for a run the gateway has not counted yet.

## 8. Why a run was cancelled

A run is checked when a runner of its workspace, of the same placement
(server or local), asks for work. A run that can never start is then
cancelled with its reason, shown on the run page. It is not left waiting.

| Reason on the run | What to do |
|---|---|
| nobody is accountable for the run's task | the task has no accountable person; create it again |
| the person accountable for the task is not a member of this workspace | they left the workspace; create the task again under someone who is a member |
| the person accountable for the task has no Software Factory access here | grant them access |
| the person accountable for the task may not read every repository of the run | give them read access to those repositories |
| a run with no repository | the task names no repository |
| nobody started this run on their own machine | a local run without the person who chose it; start it on the server, or "Start on my machine" again |
| the person who started the run on their machine has no Software Factory access here | grant them access, or move the task to the server |
| the person who started the run on their machine may not read every repository of the run | the same, for their read access |
| the person the run works for no longer has Software Factory access | the grant was revoked during the run |
| factory access ended | the same, seen by a run that was held at the time (§7) |
| the runner did not hand the stopped run back in time | a run asked to stop was not handed back within 600 seconds |
| the Software Factory is switched off in this workspace | the workspace's kill switch (§7) |
| the Software Factory licence ends at … / the Software Factory licence ended | apply a licence that grants `factory` (§1) |
| the Software Factory is off on this server (CELMIS_FACTORY_ENABLED) | a run held when the api started with the factory off; it ends `stale` |
| the runner was revoked | register a new runner |
| no heartbeat from the runner | the runner was silent for `CELMIS_FACTORY_LEASE_SECONDS`; the run ends `stale` |
| the runner restarted and lost the run | the runner restarted during the run; the run ends `stale` and is made again |
| a person chose where the task runs; the run is made again there | a pending run moved between server and local |
| A subscription is used only on your own machine, in the vendor's own program signed in by you. A server runner uses an API key or a local model. | a subscription never runs on the server. Use an API key |
| the run's work does not satisfy the runner contract: … | the run's settings break the contract between API and runner. For example, a local run may load the developer's user settings only, never the repository's, and a server run loads no settings files |
| no server runner of this workspace offers the {engine} engine (CELMIS_FACTORY_RUNNER_ENGINES on the runner): add it there, or set the factory policy's engine to one a runner offers | a live server runner (one heard from in the last 300 seconds) lacks the engine; add it to `CELMIS_FACTORY_RUNNER_ENGINES`, or change the engine in Factory → Settings |
| the instance has no LiteLLM gateway (LITELLM_PROXY_URL, LITELLM_MASTER_KEY): … | turn the gateway on |
| the instance has no model forwarder for server runs (CELMIS_FACTORY_FORWARDER_URL, the factory-forwarder service) | set the forwarder's URL |
| CELMIS_FACTORY_FORWARDER_URL is not the model forwarder's root: http(s)://host[:port], no path (no /v1), no credentials, query or fragment | fix the URL |
| LiteLLM does not sign in to Postgres as a role of its own (LITELLM_DATABASE_URL, the proxy's DATABASE_URL, names neither POSTGRES_USER nor postgres and has a password of its own, LITELLM_DB_PASSWORD, not POSTGRES_PASSWORD): … | set `LITELLM_DB_PASSWORD` (`./scripts/init-env.sh`), then §4 step 3 |
| the workspace has no {provider} key of its own: … | add the workspace's provider key on the Connections page |
| the run has no budget, so its model key could spend nothing | the run's budget is 0. A server run's budget is the policy's run budget, default 5 USD; set it in Factory → Settings or with `PUT /api/factory/policy` `{"run_budget_usd": 5}`, which refuses 0 |
| … on the server needs an API the model forwarder does not pass … | use claude-code, opencode or grok-build on the server |
| the run is set to a local model, but the workspace's agent profile is on {provider}; … | give the agent profile an OpenAI-compatible server (its base URL) on the LLM settings page, or set the engine to an API key |
| the workspace's agent profile is an OpenAI-compatible server with no base URL; … | set the base URL on the LLM settings page |
| the agent profile's server {host} is not one a server run may reach: … | list a private or plain-http model host in `CELMIS_FACTORY_MODEL_HOSTS` |
| the workspace's LiteLLM proxy has no address and key stored; … / the workspace's LiteLLM proxy is not an address a server run may use: … | connect the workspace's own LiteLLM proxy on the LLM settings page |
| the workspace's agent profile names no model | name the model on the LLM settings page |

A run that ends in error with "the run reached its budget of N USD" spent its
budget (§6).

**A server run that stays `pending`.** With no server runner of the
workspace up, nothing claims the run and nothing cancels it: it waits, and
runs once a runner is up. After 120 seconds, while no server runner of the
workspace has been heard from in 300 seconds, `GET /api/factory/overview`
lists it under `blocked` (`what: "no_server_runner"`), and the overview page
counts it as blocked. Check `docker compose ps factory-runner` and the
runner's log; after five failed starts it stays down (§3). A run that waits
with "your companion needs an update to take this run" needs a newer
companion (local mode) and runs once one asks for work.

**Why a task failed.** A task that fails says why on its page, and can be
tried again (`POST /api/factory/tasks/{id}/retry`). Among the reasons:
- "N of M attempts failed: implement attempt 3: …; verify attempt 4: checks
  failed: pytest": the policy's `max_attempts` were used, and the last three
  failures say what each failed on. An implementation stopped at its run
  budget that handed back new work is not one of them: the next run goes on
  from that work (the overview shows it as budget step N), bounded by the
  task's cost limit only. Each step is handed all the work before it, up to
  400 KB of series, even past a run that was lost or handed back nothing (the
  next is handed what that run was). A step that started from nothing while
  earlier work is known is weighed against it, and the one that changes more
  lines goes on;
- "implement attempt N went on from the work so far and reached its budget
  without adding to it: …" or "implement attempt N left N KB of work, more
  than the next attempt can be handed (400 KB): …": a next
  budget step would get no further, so the task stops instead. Split it, or
  raise the run budget, and try it again;
- "the runner stopped answering on N runs; the last (…): …": three runs went
  stale;
- "the model provider could not be reached on N runs in a row, over M
  minutes; the last (…): …": eight runs in a row ended because the model's API
  could not be reached or was down (a failed connection, a 5xx, 429 or 529).
  Such a run is not one of the task's attempts: the next one waits 1, 2, 4 …
  minutes (at most 30) and the task goes on once the provider answers. Only
  an outage of about two hours fails it;
- "the task has spent $X of its $Y limit, and another run's budget would pass
  it" (or "the complex task has spent …"): the task's cost limit, the run
  budget times `task_cost_multiple`;
- "implement attempt N was applied, yet the task is still implementing: there
  is no next step to take": the task lost its way after its implementation
  was applied; try it again.
