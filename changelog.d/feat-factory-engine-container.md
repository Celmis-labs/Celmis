### Added

- **On the server, a factory run's coding agent runs in a short-lived container of its own.**
  A new service, `engine-host` (compose profile `factory`, off by default), is the only one with
  the Docker socket. For each server run it creates a container from one configured engine image
  (`Dockerfile.engine`: the ACP adapter for Claude Code, `@agentclientprotocol/claude-agent-acp`
  0.119.0, installed from a lockfile), with the run's worktree as its only volume (a tmpfs of a
  configured size, so an agent that fills it fills nothing else), uid 30000 (not the
  runner's, not the sandbox's), every capability dropped, no new privileges, a read-only root and
  fixed memory, CPU and process limits, on an internal network of its own whose only other member
  is the forwarder and whose bridge has no address on the host. The runner never gets the socket:
  it asks engine-host with a shared secret and the run's lease, copies the worktree in as a tar
  (its git directory stays behind), and gets the tree back as a tar, read no further than a tree
  within the limit can take, that is unpacked into a new directory, refusing anything that would
  leave it, symlinks included, also those that leave only through each other; a FIFO is skipped
  and a hard link becomes a copy. The agent's `fs/*` requests and the commands it is allowed are
  carried out in that container, never in the runner. Containers, networks and volumes go when
  the run ends, at its deadline, and, for any a previous engine-host left, when it starts; a
  removal Docker fails is tried again until it succeeds, and nothing a run left is reused by the
  next attempt of the same run.
  The adapter loads no setting source from the repository and offers no web tool; the image's
  managed settings deny them too. The local launcher, for a runner on a developer's machine (no
  client for that is part of this release), is unchanged.
