"""docker-compose.yml: engine-host exists only under the `factory` profile, it is
the only service with the Docker socket, and it sits on an internal network.

Fails on a compose file that starts engine-host by default (no profile), gives
the socket to another service (the runner above all), or puts engine-host on
a network with a way out. The sandbox keeps its own network and its own uids.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from src.engine_host.config import EngineHostConfig
from src.factory.worktree_tar import max_archive_bytes

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
SOCKET = "/var/run/docker.sock"


def _mounts(svc: dict) -> list[str]:
    return [v if isinstance(v, str) else f"{v.get('source')}:{v.get('target')}"
            for v in svc.get("volumes", [])]


def test_engine_host_is_off_unless_the_factory_profile_is_on():
    assert SERVICES["engine-host"]["profiles"] == ["factory"]
    for name, svc in SERVICES.items():
        if "factory" in svc.get("profiles", []):
            continue
        deps = svc.get("depends_on", {})
        assert "engine-host" not in deps, f"{name} would start engine-host by default"


def test_only_engine_host_has_the_docker_socket():
    holders = [name for name, svc in SERVICES.items()
               if any(m.split(":")[0] == SOCKET for m in _mounts(svc))]
    assert holders == ["engine-host"]


def test_engine_host_is_on_one_internal_network_and_publishes_nothing():
    svc = SERVICES["engine-host"]
    assert svc["networks"] == ["factory_engine_host_net"]
    assert COMPOSE["networks"]["factory_engine_host_net"]["internal"] is True
    assert "ports" not in svc
    assert svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert "privileged" not in svc


def test_engine_host_runs_the_published_image_and_names_the_engine_image():
    svc = SERVICES["engine-host"]
    assert svc["image"] == SERVICES["api"]["image"]
    assert svc["command"] == ["python", "-m", "src.engine_host"]
    assert "CELMIS_ENGINE_IMAGE" in svc["environment"]
    # The secret is in a volume of its own, never in an environment variable.
    assert not [k for k in svc["environment"] if k.endswith(("_SECRET", "_TOKEN", "_KEY"))]
    assert "factory_engine_host_secret:/workspace/engine-host" in _mounts(svc)


def test_the_runner_if_present_reaches_engine_host_and_never_the_socket():
    runner = SERVICES.get("factory-runner")
    if runner is None:
        # Shown as skipped, not passed: the runner's service comes with its
        # own change, and from then on this holds it off the socket.
        pytest.skip("no factory-runner service in docker-compose.yml yet")
    assert not any(m.split(":")[0] == SOCKET for m in _mounts(runner))
    assert "factory_engine_host_net" in runner.get("networks", [])


def test_the_runner_reads_engine_host_s_secret_through_their_shared_group():
    runner, host = SERVICES["factory-runner"], SERVICES["engine-host"]
    assert "factory_engine_host_secret:/workspace/engine-host:ro" in _mounts(runner)
    gid = "${CELMIS_ENGINE_HOST_SHARED_GID:-10020}"
    assert gid in runner["group_add"] and gid in host["group_add"]
    assert host["environment"]["CELMIS_ENGINE_HOST_SHARED_GID"] == gid
    env = runner["environment"]
    assert env["CELMIS_ENGINE_HOST_SECRET_FILE"] == host["environment"][
        "CELMIS_ENGINE_HOST_SECRET_FILE"]
    assert env["CELMIS_ENGINE_HOST_URL"].startswith("http://engine-host:")
    assert runner["depends_on"]["engine-host"]["condition"] == "service_healthy"
    assert env["CELMIS_RUNNER_ENGINES"].endswith(":-claude-code,opencode}")


def test_the_sandbox_is_untouched_and_on_other_uids():
    sandbox = SERVICES["sandbox"]
    assert sandbox["networks"] == ["sandbox_net"]
    assert "profiles" not in sandbox
    text = (ROOT / "Dockerfile.sandbox").read_text(encoding="utf-8")
    base = int(re.search(r"--uid \$\(\((\d+) \+ i\)\)", text).group(1))
    pool = range(base, base + 64)
    assert EngineHostConfig(image="x").engine_uid not in pool


def _env_default(value: str) -> str:
    """``${NAME:-default}`` → ``default``; a plain value is itself."""
    m = re.fullmatch(r"\$\{[A-Z_]+:-([^}]*)\}", str(value))
    return m.group(1) if m else str(value)


def test_engine_host_s_tmp_holds_the_tree_it_spools():
    # One tree at a time, twice over (as sent, then re-owned), each up to
    # what a tree within MAX_TREE_MB takes as a tar.
    svc = SERVICES["engine-host"]
    tree_mb = int(_env_default(svc["environment"]["CELMIS_ENGINE_MAX_TREE_MB"]))
    [tmp] = [t for t in svc["tmpfs"] if t.startswith("/tmp:")]
    size_mb = int(re.search(r"size=(\d+)m", tmp).group(1))
    assert size_mb * 1024 * 1024 >= 2 * max_archive_bytes(tree_mb * 1024 * 1024)
    volume_mb = int(_env_default(svc["environment"]["CELMIS_ENGINE_VOLUME_MB"]))
    assert volume_mb >= tree_mb


def test_engine_host_s_healthcheck_asks_the_configured_port_and_secret():
    svc = SERVICES["engine-host"]
    probe = " ".join(svc["healthcheck"]["test"])
    assert "CELMIS_ENGINE_HOST_PORT" in probe and "8910/" not in probe
    assert "CELMIS_ENGINE_HOST_SECRET_FILE" in probe
    assert _env_default(svc["environment"]["CELMIS_ENGINE_NETWORK_HOST_ADDRESS"]) == "off"
