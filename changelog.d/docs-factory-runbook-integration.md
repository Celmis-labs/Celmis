### Changed

- **The Software Factory runbook describes this release as it ships.**
  docs/FACTORY.md no longer marks parts as waiting for a merge. It covers
  local mode, run through the separate desktop companion (`celmis runner
  login`). It adds a temporary manual step that gives LiteLLM its own
  Postgres role, without which every server run is refused. It also covers
  the egress proxy and its image, the Docker socket's group, the access
  column on the Members page, and the workspace's kill switch. It gives the
  full list of reasons a run is cancelled or a task fails. A server run
  waiting while no server runner is up is shown as blocked.
