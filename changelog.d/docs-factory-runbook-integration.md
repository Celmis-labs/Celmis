### Changed

- **The Software Factory runbook describes this release as it ships.**
  docs/FACTORY.md no longer marks parts as waiting for a merge. It covers
  local mode, run through the separate desktop companion (`celmis runner
  login`). It says LiteLLM's own Postgres role needs only its password
  (`./scripts/init-env.sh`), since `litellm-init` makes the role itself;
  without it every server run is refused. It also covers
  the egress proxy and its image, the Docker socket's group, the access
  column on the Members page, and the workspace's kill switch. It gives the
  full list of reasons a run is cancelled or a task fails. A server run
  waiting while no server runner is up is shown as blocked.
