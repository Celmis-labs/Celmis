### Added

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
