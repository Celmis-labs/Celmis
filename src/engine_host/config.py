"""engine-host's configuration, read once from its environment.

Every limit an engine container gets comes from here, never from a request.

``CELMIS_ENGINE_IMAGE``              the engine image (required), e.g. ``celmis-engine:local``
``CELMIS_ENGINE_HOST_SECRET_FILE``   the shared secret (created if missing: 0600, or 0640
                                     with the group below)
``CELMIS_ENGINE_HOST_SHARED_GID``    the group that may read the secret: the factory
                                     runner's (compose gives both services this group);
                                     unset, the file is engine-host's alone
``CELMIS_ENGINE_HOST_BIND``          address to listen on (default 0.0.0.0)
``CELMIS_ENGINE_HOST_PORT``          port (default 8910)
``CELMIS_ENGINE_HOST_ID``            label value that marks this engine-host's objects
                                     (default ``default``; two installs on one Docker need two)
``CELMIS_ENGINE_NAME_PREFIX``        what their names start with (default ``celmis-engine``)
``CELMIS_ENGINE_DOCKER_SOCKET``      default ``/var/run/docker.sock``
``CELMIS_ENGINE_DOCKER_API``         Docker Engine API version (default ``v1.44``, Docker 25+)
``CELMIS_ENGINE_FORWARDER_CONTAINER`` the forwarder's container (default ``celmis-factory-forwarder``)
``CELMIS_ENGINE_FORWARDER_ALIAS``    its name inside a run network (default ``factory-forwarder``)
``CELMIS_ENGINE_UID`` / ``_GID``     the engine's user (default 30000; never 0, the
                                     api's 1000, the runner's 10010 or the sandbox's
                                     20000-20063)
``CELMIS_ENGINE_MEMORY_MB``          memory per container (default 2048, no swap)
``CELMIS_ENGINE_CPUS``               CPUs per container (default 1.0)
``CELMIS_ENGINE_PIDS``               processes per container (default 512)
``CELMIS_ENGINE_TMP_MB``             the /tmp tmpfs (default 512)
``CELMIS_ENGINE_HOME_MB``            the engine's HOME tmpfs (default 256)
``CELMIS_ENGINE_MAX_RUN_SECONDS``    no run lives longer (default 14400)
``CELMIS_ENGINE_MAX_RUNS``           runs at once (default 4)
``CELMIS_ENGINE_MAX_TREE_MB``        largest worktree either way (default 2048)
``CELMIS_ENGINE_VOLUME_MB``          the run volume, a tmpfs: what the agent can
                                     write in /work (default 4096, at least MAX_TREE_MB)
``CELMIS_CHECKS_IMAGE``              the image a checks run (VERIFY) gets: the commands
                                     a plan names need its tools (default: the engine
                                     image; compose gives the sandbox image)
``CELMIS_CHECKS_UID`` / ``_GID``     a checks run's user (default 30001): never the
                                     engine's, nor any uid the engine may not share
``CELMIS_ENGINE_PROXY_CONTAINER``    the egress proxy's container (default
                                     ``celmis-factory-egress-proxy``): a checks run's
                                     install step reaches the package registries
                                     through it, and nothing else
``CELMIS_ENGINE_PROXY_ALIAS``        its name inside a run network (default
                                     ``factory-egress-proxy``)
``CELMIS_ENGINE_NETWORK_HOST_ADDRESS`` ``off`` (default): a run network's bridge gets no
                                     address on the host, so the engine cannot reach a
                                     service listening on the host's own addresses;
                                     ``on`` gives it one (Docker's usual gateway)
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

#: uids the engine must not share: root, the api's (the Celmis image's
#: ``celmis``), the factory runner's (docker-compose.yml ``factory-runner``),
#: and the sandbox's pool (Dockerfile.sandbox).
API_UID = 1000
RUNNER_UID = 10010
SANDBOX_UIDS = range(20000, 20064)
#: Where the engine's HOME is, a tmpfs (the image sets it; requests cannot).
ENGINE_HOME = "/home/engine"


class ConfigError(ValueError):
    """engine-host is not configured well enough to start."""


@dataclass(frozen=True)
class EngineHostConfig:
    image: str
    secret_file: str = "/workspace/engine-host/secret"
    secret_gid: int | None = None
    bind: str = "0.0.0.0"  # noqa: S104 — an internal network only (compose)
    port: int = 8910
    host_id: str = "default"
    name_prefix: str = "celmis-engine"
    docker_socket: str = "/var/run/docker.sock"
    docker_api: str = "v1.44"
    forwarder_container: str = "celmis-factory-forwarder"
    forwarder_alias: str = "factory-forwarder"
    engine_uid: int = 30000
    engine_gid: int = 30000
    memory_mb: int = 2048
    cpus: float = 1.0
    pids: int = 512
    tmp_mb: int = 512
    home_mb: int = 256
    max_run_seconds: int = 4 * 3600
    max_runs: int = 4
    max_tree_mb: int = 2048
    volume_mb: int = 4096
    network_host_address: bool = False
    checks_image: str = ""
    checks_uid: int = 30001
    checks_gid: int = 30001
    proxy_container: str = "celmis-factory-egress-proxy"
    proxy_alias: str = "factory-egress-proxy"

    def __post_init__(self) -> None:
        if not self.image or any(c.isspace() for c in self.image):
            raise ConfigError("CELMIS_ENGINE_IMAGE names no image")
        if not self.checks_image:
            object.__setattr__(self, "checks_image", self.image)
        if any(c.isspace() for c in self.checks_image):
            raise ConfigError("CELMIS_CHECKS_IMAGE names no image")
        if self.engine_uid in (self.checks_uid, self.checks_gid) or self.engine_gid in (
                self.checks_uid, self.checks_gid):
            raise ConfigError("a checks run's uid/gid is not the engine's")
        for uid in (self.engine_uid, self.engine_gid, self.checks_uid, self.checks_gid):
            if uid <= 0 or uid in (API_UID, RUNNER_UID) or uid in SANDBOX_UIDS:
                raise ConfigError(
                    f"the engine's uid/gid {uid} is root, the api's ({API_UID}), the "
                    f"runner's ({RUNNER_UID}) or the sandbox's "
                    f"({SANDBOX_UIDS.start}-{SANDBOX_UIDS.stop - 1})")
        if self.secret_gid is not None and self.secret_gid <= 0:
            raise ConfigError("CELMIS_ENGINE_HOST_SHARED_GID is a group id above 0")
        if self.secret_gid is not None and self.secret_gid in (self.engine_gid, self.checks_gid,
                                                              *SANDBOX_UIDS):
            raise ConfigError("CELMIS_ENGINE_HOST_SHARED_GID is the runner's group, not the "
                              "engine's or the sandbox's")
        if not self.host_id.replace("-", "").replace("_", "").isalnum() or len(self.host_id) > 32:
            raise ConfigError("CELMIS_ENGINE_HOST_ID is letters, digits, - and _ (32 at most)")
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", self.name_prefix):
            raise ConfigError("CELMIS_ENGINE_NAME_PREFIX is lower-case letters, digits and -")
        if not self.docker_api.startswith("v"):
            raise ConfigError("CELMIS_ENGINE_DOCKER_API is like v1.44")
        for name in ("memory_mb", "pids", "tmp_mb", "home_mb", "max_run_seconds", "max_runs",
                     "max_tree_mb", "volume_mb", "port"):
            if getattr(self, name) <= 0:
                raise ConfigError(f"{name} must be positive")
        if self.volume_mb < self.max_tree_mb:
            raise ConfigError("CELMIS_ENGINE_VOLUME_MB is smaller than CELMIS_ENGINE_MAX_TREE_MB: "
                              "the tree would not fit in the run volume")
        if not 0 < self.cpus <= 64:
            raise ConfigError("CELMIS_ENGINE_CPUS is between 0 and 64")

    @property
    def memory_bytes(self) -> int:
        return self.memory_mb * 1024 * 1024

    @property
    def nano_cpus(self) -> int:
        return int(self.cpus * 1_000_000_000)

    @property
    def max_tree_bytes(self) -> int:
        return self.max_tree_mb * 1024 * 1024

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> EngineHostConfig:
        env = os.environ if environ is None else environ

        def text(name: str, default: str) -> str:
            return (env.get(name) or default).strip()

        def number(name: str, default: int) -> int:
            raw = env.get(name)
            try:
                return int(raw) if raw else default
            except ValueError:
                raise ConfigError(f"{name} is not a number: {raw!r}") from None

        def switch(name: str) -> bool:
            raw = (env.get(name) or "off").strip().lower()
            if raw not in ("on", "off"):
                raise ConfigError(f"{name} is on or off: {raw[:20]!r}")
            return raw == "on"

        try:
            cpus = float(env.get("CELMIS_ENGINE_CPUS") or 1.0)
        except ValueError:
            raise ConfigError("CELMIS_ENGINE_CPUS is not a number") from None
        return cls(
            image=text("CELMIS_ENGINE_IMAGE", ""),
            secret_file=text("CELMIS_ENGINE_HOST_SECRET_FILE", cls.secret_file),
            secret_gid=number("CELMIS_ENGINE_HOST_SHARED_GID", 0) or None,
            bind=text("CELMIS_ENGINE_HOST_BIND", cls.bind),
            port=number("CELMIS_ENGINE_HOST_PORT", cls.port),
            host_id=text("CELMIS_ENGINE_HOST_ID", cls.host_id),
            name_prefix=text("CELMIS_ENGINE_NAME_PREFIX", cls.name_prefix),
            docker_socket=text("CELMIS_ENGINE_DOCKER_SOCKET", cls.docker_socket),
            docker_api=text("CELMIS_ENGINE_DOCKER_API", cls.docker_api),
            forwarder_container=text("CELMIS_ENGINE_FORWARDER_CONTAINER",
                                     cls.forwarder_container),
            forwarder_alias=text("CELMIS_ENGINE_FORWARDER_ALIAS", cls.forwarder_alias),
            engine_uid=number("CELMIS_ENGINE_UID", cls.engine_uid),
            engine_gid=number("CELMIS_ENGINE_GID", cls.engine_gid),
            memory_mb=number("CELMIS_ENGINE_MEMORY_MB", cls.memory_mb),
            cpus=cpus,
            pids=number("CELMIS_ENGINE_PIDS", cls.pids),
            tmp_mb=number("CELMIS_ENGINE_TMP_MB", cls.tmp_mb),
            home_mb=number("CELMIS_ENGINE_HOME_MB", cls.home_mb),
            max_run_seconds=number("CELMIS_ENGINE_MAX_RUN_SECONDS", cls.max_run_seconds),
            max_runs=number("CELMIS_ENGINE_MAX_RUNS", cls.max_runs),
            max_tree_mb=number("CELMIS_ENGINE_MAX_TREE_MB", cls.max_tree_mb),
            volume_mb=number("CELMIS_ENGINE_VOLUME_MB", cls.volume_mb),
            network_host_address=switch("CELMIS_ENGINE_NETWORK_HOST_ADDRESS"),
            checks_image=text("CELMIS_CHECKS_IMAGE", ""),
            checks_uid=number("CELMIS_CHECKS_UID", cls.checks_uid),
            checks_gid=number("CELMIS_CHECKS_GID", cls.checks_gid),
            proxy_container=text("CELMIS_ENGINE_PROXY_CONTAINER", cls.proxy_container),
            proxy_alias=text("CELMIS_ENGINE_PROXY_ALIAS", cls.proxy_alias),
        )


def load_or_create_secret(path: str, gid: int | None = None) -> str:
    """The shared secret in ``path``; created (256 bits) when the file does
    not exist yet, so a first start needs no operator step.

    With ``gid`` the file is ``0640`` and that group's (the factory runner
    reads it through the group: it runs as another uid), set again on every
    start, so a file an earlier start made ``0600`` is fixed; without, ``0600``.
    The group is changed as the file's owner, which needs this process to be
    in that group (compose's ``group_add``), not CAP_CHOWN."""
    import secrets

    mode = 0o600 if gid is None else 0o640
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_urlsafe(32) + "\n")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), encoding="utf-8") as fh:
        try:
            if gid is not None:
                os.fchown(fh.fileno(), -1, gid)
            os.fchmod(fh.fileno(), mode)
        except PermissionError as exc:
            raise ConfigError(
                f"the shared secret in {path} cannot be given to group {gid} with mode "
                f"{mode:o}: engine-host must own it and be in that group (group_add)") from exc
        secret = fh.read().strip()
    if len(secret) < 32:
        raise ConfigError(f"the shared secret in {path} is shorter than 32 characters")
    return secret


__all__ = [
    "API_UID",
    "ENGINE_HOME",
    "RUNNER_UID",
    "SANDBOX_UIDS",
    "ConfigError",
    "EngineHostConfig",
    "load_or_create_secret",
]
