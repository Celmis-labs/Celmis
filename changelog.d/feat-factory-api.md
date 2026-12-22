### Added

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
