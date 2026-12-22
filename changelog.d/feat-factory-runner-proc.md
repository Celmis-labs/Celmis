### Added

- **A `factory-runner` process works server runs with no database (enterprise).** `analyzer
  factory runner` claims SERVER runs over the runner protocol and works them holding no database
  URL, no credential key and no git token: it refuses to start with any of them, or another of
  the instance's secrets, in its environment. Its token comes from a file only its user may
  read; `analyzer factory add-server-runner --token-file PATH` writes one (0600, never over an
  existing file). One task claims at a time, and the claim nonce stays in a 0600 file of the
  runner's own state directory until a 200 or a 204, so a claim whose answer was lost, or that a
  restart cut short, is handed the same run again. Each repository's `git bundle` is fetched from
  the runner API's one route for it, unpacked through SafeGit into a git directory outside the
  tree the engine works in, and checked for the base commit. The runner numbers the run's events
  itself and one uploader sends them in order, resending from what the API holds, in batches
  under the API's 1 MiB body limit (a batch refused as too large is halved, a single refused event
  is replaced by an error event at its seq); a heartbeat that says the run is over stops it, and a
  refused runner stops the engine and cleans up before the process stops; the deadline and the
  budget stop the engine. Bundle downloads and series and transcript uploads are retried after a
  lost or transient answer, and a series that still does not land ends the run as an error the
  API is told about. Nobody answers an agent on the server: every permission request outside
  reading and writing inside the tree is refused at once, and a person's message is never taken
  as an answer. The runner's request class lets a series of up to 20 MiB through the API's
  middleware. The process refuses any variable named like a secret, a URL with a password in it,
  and a readable project `.env`; it holds an flock on its state directory; told to stop, it
  reports within 15 seconds. A plan run answers
  with the plan; an implement run with one `git format-patch` series per repository the agent
  changed, which `src/factory/patches.py` reads and turns into bot commits; a verify claim is
  refused with the reason (the verify commands run in the sandbox on the applied commit). The
  runner API serves a server run's bundles and keeps its patch series and transcript only for
  the runner holding the run's lease (`Celmis-Run-Lease`), with `no-store` and size limits, and
  stores a server result only when every series it names is the one uploaded. A
  `factory-runner` compose service (profile `factory`) runs it under its own uid on an internal
  network that reaches only the api (no internet, no host). It needs the product SafeGit
  (`src.repos.safe_git.install_factory_git`), which `analyzer factory runner` installs; a build
  without it refuses to start and says so. Not yet there: an engine container per run (the engine shares the
  runner's uid), and a per-run model key with its forwarder, without which a server engine is
  not started.

### Fixed

- **`analyzer factory add-server-runner` no longer fails after making the runner**: it read the
  workspace's id from a row the commit had expired. With `--token-file` the token is written
  (and synced) into the new file before the runner is committed, so a failed write leaves no
  runner whose token nobody holds.
