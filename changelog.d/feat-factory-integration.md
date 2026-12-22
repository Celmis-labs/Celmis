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
