"""engine-host: the one component with the Docker Engine API (design §17.3).

In server mode the factory runs each ACP engine in a short-lived container of
its own. The runner (``factory-runner``) never gets the Docker socket; it asks
this service, over an internal network, with a shared secret and the run's
lease, to:

* create the run's container from ONE configured engine image, with ONE
  volume (the run's worktree), its own internal network whose only other
  member is the forwarder, no secrets in its configuration, a non-root uid,
  every capability dropped, no new privileges, a read-only root, fixed
  resource limits (:mod:`src.engine_host.spec`);
* copy the worktree in and out as a tar (the runner keeps its git directory;
  the engine never sees it);
* start the agent and the commands it asks for inside the container, and
  carry their stdio (:mod:`src.engine_host.app`);
* remove the container, the network and the volume when the run ends, when
  it passes its deadline, and at start for anything a previous engine-host
  left behind (found by label).

What a request can name is a run id, a lease, a command line, an environment
and paths inside the run volume. It cannot name an image, a mount, a
capability, a network or a user: those fields do not exist.

AGPL, like the sandbox it sits next to (src/sandbox): it is isolation
infrastructure with no licence-gated feature in it; who may start a server
run is decided by the API (src/ee/factory). It runs no git: it never sees a
git directory.
"""
