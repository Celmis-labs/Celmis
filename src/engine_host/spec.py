"""What engine-host asks Docker for, as data: one place, fixed by configuration.

Nothing here takes a value from a request except the run id (checked against
:data:`~src.factory.engine_wire.RUN_ID`, and only ever used in names and
labels), whether the run is a checks run, and, for an exec, the command line,
environment and working directory (:func:`exec_spec`). The image, the mounts,
the user, the capabilities, the network and the limits are the configuration's.

Two kinds of run (design §9.3, D9):

* an agent's run: the engine image, the engine's uid, and a run network whose
  only other member is the model forwarder;
* a checks run (VERIFY): the checks image, a uid that is not the engine's, and a
  run network with no other member at all, offline, except while its install
  step runs: then the egress proxy (and only it) is connected
  (:func:`proxy_connect_spec`), and it lets through the package registries of
  its allowlist (deploy/egress-proxy/squid.conf) and nothing else. Once the
  install step is over the proxy leaves the network, and the checks run offline.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from src.engine_host.config import ENGINE_HOME, EngineHostConfig
from src.factory.engine_wire import ENGINE_WORKDIR, RUN_ID

#: Marks every object engine-host creates; its value is the host id.
LABEL_HOST = "io.celmis.engine-host"
LABEL_RUN = "io.celmis.engine-host.run"

#: The container's own process: it does nothing but keep the container (and
#: its run volume) there while the agent and its commands come and go as execs.
IDLE_CMD = ("sleep", "infinity")

#: Where an exec writes its process group id, so a signal reaches the group.
PIDS_DIR = "/tmp/.celmis-exec"  # noqa: S108 — the container's own /tmp tmpfs

#: Environment names the image owns; a request cannot set them.
IMAGE_OWNED_ENV = frozenset({
    "HOME", "PATH", "TMPDIR", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "NODE_OPTIONS",
})
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
MAX_ENV_VARS = 200
MAX_ENV_BYTES = 256 * 1024
MAX_ARGV = 4096
MAX_ARGV_BYTES = 256 * 1024
SIGNALS = frozenset({"TERM", "KILL", "INT"})
EXEC_TAG = re.compile(r"^[a-f0-9]{8,64}$")


class SpecError(ValueError):
    """A request engine-host will not turn into a Docker call."""


@dataclass(frozen=True)
class RunNames:
    container: str
    network: str
    volume: str


def check_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise SpecError("not a run id")
    return run_id


def names(cfg: EngineHostConfig, run_id: str) -> RunNames:
    base = f"{cfg.name_prefix}-{cfg.host_id}-{check_run_id(run_id)}"
    return RunNames(container=base, network=base, volume=base)


def labels(cfg: EngineHostConfig, run_id: str) -> dict[str, str]:
    return {LABEL_HOST: cfg.host_id, LABEL_RUN: run_id}


def label_filter(cfg: EngineHostConfig) -> dict[str, list[str]]:
    return {"label": [f"{LABEL_HOST}={cfg.host_id}"]}


#: The bridge driver's option for a bridge with no address of the host's.
INHIBIT_IPV4 = "com.docker.network.bridge.inhibit_ipv4"


def user_of(cfg: EngineHostConfig, checks: bool) -> tuple[int, int]:
    """The uid and gid a run's container, volume and execs have."""
    return (cfg.checks_uid, cfg.checks_gid) if checks else (cfg.engine_uid, cfg.engine_gid)


def volume_spec(cfg: EngineHostConfig, run_id: str, *, checks: bool = False) -> dict[str, Any]:
    """The run volume: a tmpfs of ``volume_mb``, owned by the run's user. Not the
    host's Docker disk: an agent that fills /work fills its own volume and
    stops there, and what it fills is memory the run gives back when it ends."""
    uid, gid = user_of(cfg, checks)
    opts = f"size={cfg.volume_mb}m,uid={uid},gid={gid},mode=0700,nosuid,nodev"
    return {"Name": names(cfg, run_id).volume, "Driver": "local",
            "DriverOpts": {"type": "tmpfs", "device": "tmpfs", "o": opts},
            "Labels": labels(cfg, run_id)}


def network_spec(cfg: EngineHostConfig, run_id: str) -> dict[str, Any]:
    """The run's own network. ``Internal``: no route out of it; its only
    other member will be the forwarder. Unless configured otherwise, the
    bridge has no address on the host either: an internal network's gateway
    address is the host's own, where a service bound to every address (an
    sshd, a local model server) would answer."""
    spec: dict[str, Any] = {
        "Name": names(cfg, run_id).network,
        "Driver": "bridge",
        "Internal": True,
        "Attachable": False,
        "EnableIPv6": False,
        "CheckDuplicate": True,
        "Labels": labels(cfg, run_id),
    }
    if not cfg.network_host_address:
        spec["Options"] = {INHIBIT_IPV4: "true"}
    return spec


def forwarder_connect_spec(cfg: EngineHostConfig) -> dict[str, Any]:
    return {"Container": cfg.forwarder_container,
            "EndpointConfig": {"Aliases": [cfg.forwarder_alias]}}


def proxy_connect_spec(cfg: EngineHostConfig) -> dict[str, Any]:
    """The egress proxy into a checks run's network, for its install step only."""
    return {"Container": cfg.proxy_container,
            "EndpointConfig": {"Aliases": [cfg.proxy_alias]}}


def container_spec(cfg: EngineHostConfig, run_id: str, *, checks: bool = False) -> dict[str, Any]:
    """The run's container. Every field is the configuration's."""
    n = names(cfg, run_id)
    uid, gid = user_of(cfg, checks)
    user = f"{uid}:{gid}"
    return {
        "Image": cfg.checks_image if checks else cfg.image,
        "Cmd": list(IDLE_CMD),
        "Entrypoint": [],
        "User": user,
        "WorkingDir": ENGINE_WORKDIR,
        # No secret in the container's own configuration: the run's model key
        # and MCP token come with the agent's exec, and live only in it. The
        # checks image sets no HOME of its own: its user's is the HOME tmpfs.
        "Env": [f"HOME={ENGINE_HOME}", "TMPDIR=/tmp"] if checks else [],
        "Labels": labels(cfg, run_id),
        "AttachStdin": False, "AttachStdout": False, "AttachStderr": False,
        "OpenStdin": False, "Tty": False,
        "NetworkDisabled": False,
        "StopSignal": "SIGKILL",
        "HostConfig": {
            "Init": True,
            "Privileged": False,
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "CapAdd": [],
            "SecurityOpt": ["no-new-privileges:true"],
            "Mounts": [{
                "Type": "volume", "Source": n.volume, "Target": ENGINE_WORKDIR,
                "ReadOnly": False,
            }],
            "Binds": [],
            "Tmpfs": {
                # exec: Docker mounts a tmpfs noexec unless told, and tests
                # write programs into a temporary directory and run them. The
                # run volume (/work) is exec already, so this widens nothing.
                "/tmp": f"rw,exec,nosuid,nodev,size={cfg.tmp_mb}m,mode=1777",
                ENGINE_HOME: (f"rw,nosuid,nodev,size={cfg.home_mb}m,mode=0700,"
                              f"uid={uid},gid={gid}"),
            },
            "NetworkMode": n.network,
            "Memory": cfg.memory_bytes,
            "MemorySwap": cfg.memory_bytes,
            "NanoCpus": cfg.nano_cpus,
            "PidsLimit": cfg.pids,
            "Ulimits": [{"Name": "nofile", "Soft": 4096, "Hard": 4096}],
            "IpcMode": "private",
            "PidMode": "",
            "UsernsMode": "",
            "Devices": [],
            "RestartPolicy": {"Name": "no"},
            "AutoRemove": False,
            "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m", "max-file": "1"}},
        },
        "NetworkingConfig": {"EndpointsConfig": {n.network: {}}},
    }


def check_env(env: Mapping[str, str]) -> list[str]:
    """``KEY=value`` for Docker; the names the image owns are dropped."""
    if len(env) > MAX_ENV_VARS:
        raise SpecError(f"more than {MAX_ENV_VARS} environment variables")
    out, size = [], 0
    for key, value in env.items():
        if not isinstance(key, str) or not ENV_NAME.match(key):
            raise SpecError(f"not an environment variable name: {str(key)[:80]!r}")
        if not isinstance(value, str) or "\x00" in value:
            raise SpecError(f"{key}: not a string value")
        if key in IMAGE_OWNED_ENV:
            continue
        size += len(key) + len(value) + 2
        out.append(f"{key}={value}")
    if size > MAX_ENV_BYTES:
        raise SpecError("the environment is too large")
    return out


def check_cwd(cwd: str) -> str:
    """A directory inside the run volume, lexically."""
    if not isinstance(cwd, str) or not cwd or "\x00" in cwd:
        raise SpecError("not a working directory")
    path = PurePosixPath(cwd)
    if ".." in path.parts:
        raise SpecError("a working directory with '..'")
    root = PurePosixPath(ENGINE_WORKDIR)
    if not path.is_absolute():
        path = root / path
    if path != root and not path.is_relative_to(root):
        raise SpecError(f"a working directory outside {ENGINE_WORKDIR}")
    return str(path)


def check_rel(raw: str) -> PurePosixPath:
    """A file path inside the run volume, relative to it."""
    if not isinstance(raw, str) or not raw or "\x00" in raw or raw.startswith("/"):
        raise SpecError("not a relative path")
    path = PurePosixPath(raw)
    if ".." in path.parts or not path.parts or path.parts == (".",):
        raise SpecError("not a file path inside the tree")
    return path


def exec_argv(tag: str, argv: Sequence[str]) -> list[str]:
    """``argv`` in a group of its own whose id is written to :data:`PIDS_DIR`,
    so :func:`signal_argv` reaches what it started. ``setsid --wait`` keeps the
    exec's exit status the command's."""
    if not EXEC_TAG.match(tag):
        raise SpecError("not an exec tag")
    if not argv or len(argv) > MAX_ARGV:
        raise SpecError("no command, or too long a one")
    if any(not isinstance(a, str) or "\x00" in a for a in argv):
        raise SpecError("an argument that is not a string")
    if sum(len(a) + 1 for a in argv) > MAX_ARGV_BYTES:
        raise SpecError("the command line is too long")
    script = (f'mkdir -p {PIDS_DIR} && echo "$$" > "{PIDS_DIR}/$0" && exec "$@"')
    return ["setsid", "--wait", "/bin/sh", "-c", script, tag, *argv]


def signal_argv(tag: str, signal: str) -> list[str]:
    if not EXEC_TAG.match(tag):
        raise SpecError("not an exec tag")
    if signal not in SIGNALS:
        raise SpecError("not a signal engine-host sends")
    script = (f'p=$(cat "{PIDS_DIR}/$0" 2>/dev/null) && [ -n "$p" ] && '
              f'kill -s "$1" -- "-$p" 2>/dev/null; exit 0')
    return ["/bin/sh", "-c", script, tag, signal]


def exec_spec(cfg: EngineHostConfig, argv: list[str], env: list[str], cwd: str, *,
              stdin: bool, checks: bool = False) -> dict[str, Any]:
    uid, gid = user_of(cfg, checks)
    return {
        "Cmd": argv,
        "Env": env,
        "WorkingDir": cwd,
        "User": f"{uid}:{gid}",
        "Privileged": False,
        "Tty": False,
        "AttachStdin": stdin,
        "AttachStdout": True,
        "AttachStderr": True,
    }


__all__ = [
    "IDLE_CMD",
    "INHIBIT_IPV4",
    "IMAGE_OWNED_ENV",
    "LABEL_HOST",
    "LABEL_RUN",
    "PIDS_DIR",
    "RunNames",
    "SpecError",
    "check_cwd",
    "check_env",
    "check_rel",
    "check_run_id",
    "container_spec",
    "exec_argv",
    "exec_spec",
    "forwarder_connect_spec",
    "label_filter",
    "labels",
    "names",
    "network_spec",
    "proxy_connect_spec",
    "signal_argv",
    "user_of",
    "volume_spec",
]
