### Added

- **A Software Factory task can run on your own machine.** "Start on my machine" on the task page (`POST /api/factory/tasks/{id}/placement`, `{"placement": "local"}`) makes the task's next clarify, plan and implementation runs local. Only your own runner (`celmis runner login`) takes them, on your own subscription. The claim carries the repository's remote without credentials, the branch to push, user settings only and the run's own MCP token. It carries no model key and no git token. "Run on the server" moves the task back. A pending run that no runner has taken yet is made again in the new place.
- **The server checks the branch a local run pushed before using it.** The API's own git fetches the branch. It must sit at exactly the reported commit: one commit whose only parent is the base. Anything else is a failed attempt. Then the diff, the checks run by the system on that commit (on the server, never on the laptop) and the diff gate follow, as for a server run. The draft pull request opens from the pushed branch, which is read again first and never pushed by Celmis. The pushed branch is already on the remote, so protected paths in it wait at the diff gate whatever the policy says.

### Changed

- **One person holds at most one run on their own subscription at a time.** Choosing a second task for your machine is refused while a run of another task of yours is live. The database also allows only one such active run per person. A local runner now takes only the runs its owner started (`factory_runs.started_by_user_id`, migration `e2b7c4d9a153`), and no longer takes every run of a task its owner is accountable for.

### Tests

- A local task reaches a draft pull request from the branch its owner pushed. A reported head that the remote does not have is a failed attempt. A pushed protected path waits at the diff gate. A run cancelled on the laptop cancels the task. The checks run on the pushed head on the server. A second subscription run of the same person is refused, both by the route and on claim. The migration arrives and leaves.
