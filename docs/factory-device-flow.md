# Software Factory: `runner login` device flow (API contract)

For the companion (`celmis runner login` in the celmis-desktop repository).
Server side: `src/ee/factory/device_flow.py`. The routes exist only while the
instance runs the factory (`CELMIS_FACTORY_ENABLED=1`) and a licence grants
`factory`; otherwise every path below answers 404.

Every request from the companion carries `Celmis-Runner-Protocol: 3` (the
server's own runner speaks 4). If it is missing or unsupported, the answer
is 426 with `{"detail": {"message": …, "supported": {"min": 1, "max": 4}}}`.
An older companion still works: a claim leaves out the fields its version
lacks (version 2 added `context`, `spec`, `decompose`, `changes_requested`,
`reviewed`; version 3 lets `spec`, `plan` and `previous_plan`, and a
result's `summary`, run to 100 000 characters; version 4 adds
`previous_work`, which only a server run is given), and a run that needs one (a
complex task's spec or steps, a rework, a spec past 16 000 characters) waits
for an updated companion, its reason "your companion needs an update to take
this run". Every answer
here says `Cache-Control: no-store`. Errors are FastAPI's
`{"detail": "…sentence…"}`.

## 1. Start (no session)

`POST /api/factory/runner/device/start`

```json
{
  "name": "kostia-mbp",
  "os": "darwin",
  "engines": [{"name": "claude-code", "version": "2.1.0"}],
  "repo_slugs": ["acme/app"]
}
```

The body is the runner protocol's `RegisterIn` (src/factory/protocol.py).
`placement` may be left out; it can only be `"local"`. An empty
`repo_slugs` asks for every repository of the workspace the person may read.

200:

```json
{
  "device_code": "cfd_…",
  "user_code": "BCDF-GHJK",
  "verification_path": "/factory/device",
  "verification_path_complete": "/factory/device?code=BCDF-GHJK",
  "verification_uri": "https://celmis.example.com/factory/device",
  "expires_in": 600,
  "interval": 5
}
```

`verification_uri` is `null` when the operator has not set
`PUBLIC_BASE_URL`. The companion opens **its own pinned instance address**
plus `verification_path_complete`, shows `user_code` in the terminal, and
keeps `device_code` to itself. 429 means too many logins are in flight on
the instance, or this address has started or confirmed more than
`CELMIS_RL_AUTH` (10) logins and sign-ins in the last minute.

## 2. The person confirms (browser, signed in)

The page `/factory/device?code=…` (16 languages) asks the signed-in person to
confirm the code in their active workspace. It calls
`POST /api/factory/runner/device/confirm` with `{"user_code": "BCDF-GHJK"}`
(case, spaces and dashes do not matter). 403 means no Software Factory access
in that workspace. 404 means the code is unknown, expired or already
confirmed. 422 means none of the asked repositories is one the person may
read. 200 is `{"name", "os", "repo_slugs"}`, with the repositories cut down
to those the person may read.

## 3. Poll (no session)

`POST /api/factory/runner/device/token` with `{"device_code": "cfd_…"}`,
every `interval` seconds:

| Status | Body | Meaning |
|---|---|---|
| 202 | `{"status": "pending"}` | not confirmed yet; poll again |
| 201 | `{"runner_id": "…", "token": "cfr_…", "protocol": 1}` | the runner is registered; **the token is in this answer only** |
| 410 | `{"detail": "…"}` | expired, already handed out, or never issued; start again |
| 403 | `{"detail": "…"}` | the person who confirmed has lost factory access or was disabled; the code is spent |
| 409 | `{"detail": "…"}` | the person already has 20 live runners here |

The token goes straight into the OS key store. Afterwards it is sent as
`Authorization: Bearer cfr_…` on `/api/factory/runner/claim` and the rest of
the runner protocol. A claim with a revoked token is 401.

## 4. My runners (browser, signed in)

`GET /api/factory/runner/runners` lists the person's live runners in the
active workspace: `{"runners": [{"id", "name", "placement", "os", "engines",
"repo_slugs", "created_at", "last_seen_at"}]}`. The Runners page
(`/factory/runners`) shows them. Revoke is the existing
`POST /api/factory/runner/runners/{id}/revoke` (204). After it, the
companion's next call with that token is 401.

## Which runs a companion takes

A local runner is handed only runs of tasks its owner is accountable for, that
is, runs its owner started. A run started by someone else is never handed to
it (`runner_service.unfit`: "another person's task").

## 5. Who am I (no change)

`GET /api/factory/runner/whoami` with `Authorization: Bearer cfr_…`: 200
`{"runner_id", "workspace_id", "placement", "repo_slugs", "repo_names",
"protocol": {"spoken", "min", "max"}}`; 401 for a token no live runner holds;
426 for an unsupported protocol. It changes nothing (no heartbeat).
`repo_slugs` are Celmis's repository ids, the ones claims carry
(`github_<owner>-<name>`); `repo_names` the same repositories, in the same
order, as people know them (`owner/name`, the id where none is known): show
these.

`GET /api/factory/runner/tasks`, the same headers and answers: 200
`{"tasks": [{"id", "title", "status", "attention", "status_reason",
"placement", "spent_usd", "url"}]}`, the tasks of the repositories the runner
serves that need a person (`attention` `needs_you`: a gate, a failure, a PR
held with why) or that this runner ran (`running`, `waiting`, `done`), newest
first, at most 50 (`celmis runner tasks`). `placement` is where the task
works as chosen (`local` after "Start on my machine"), not its last run's
(the server's checks of a local run). `url` is the task's page;
`spent_usd` leaves out runs on a person's own subscription. Nothing else of a
task (no spec, diff or transcript), and it changes nothing. An instance
without it answers 404.

## 6. Logout: the runner revokes itself

`POST /api/factory/runner/revoke`, no body, with `Authorization: Bearer cfr_…`
and `Celmis-Runner-Protocol: 3`. 204: the runner can claim nothing more and
the runs it holds are cancelled (audited as `factory.runner_revoked`, by the
runner itself). 401: the token was already revoked or is no runner token.
`celmis runner logout` calls it, then deletes the token from the key store;
when the instance cannot be reached it still deletes the token and says to
revoke the runner on `/factory/runners`.
