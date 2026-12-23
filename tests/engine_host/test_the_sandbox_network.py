"""The sandbox network (design §9.3, D9): a checks run's install step reaches
the package registries through the egress proxy and nothing else; an agent's
run, and the checks themselves, never have the proxy in their network.

Against the fake Docker, the specs: a checks run's network holds the egress
proxy only while its install step runs, then nothing; an agent's run holds the
forwarder only and is refused the proxy; no run network has an address on the
host. The proxy's own configuration allows the registries of D9 and denies
everything else. The walls themselves are the real Docker's and Squid's:
:func:`test_the_install_phase_cannot_reach_the_api_postgres_qdrant_or_litellm_admin`
checks them on the stand (``CELMIS_STAND=1``, ``-m integration``).
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

from src.engine_host import spec as S
from src.engine_host.config import ConfigError, EngineHostConfig
from tests.engine_host.conftest import IMAGE, auth

ROOT = Path(__file__).resolve().parents[2]
SQUID = (ROOT / "deploy" / "egress-proxy" / "squid.conf").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
RUN = "run-0001"
LEASE = "L" * 22
PROXY = "celmis-factory-egress-proxy"
FORWARDER = "celmis-factory-forwarder"
REGISTRIES = {"pypi.org", "files.pythonhosted.org", "registry.npmjs.org",
              "registry.yarnpkg.com", "proxy.golang.org", "static.crates.io", "rubygems.org",
              "repo.maven.apache.org"}


def _lease() -> dict[str, str]:
    return {**auth(), "x-celmis-run-lease": LEASE}


async def _create(http, *, checks: bool, run: str = RUN):
    body = {"run_id": run, "lease": LEASE, "deadline_seconds": 600}
    if checks:
        body["checks"] = True
    r = await http.post("/v1/runs", headers=auth(), json=body)
    assert r.status_code == 201, r.text
    return r


async def _egress(http, open_: bool, run: str = RUN):
    return await http.put(f"/v1/runs/{run}/egress", headers=_lease(), json={"open": open_})


def _members(docker) -> set[str]:
    [net] = docker.networks.values()
    [cid] = docker.containers
    return set(net["Containers"]) - {cid}


async def test_a_checks_run_is_offline_its_own_uid_and_the_checks_image(http, docker):
    await _create(http, checks=True)
    [c] = docker.containers.values()
    assert c.spec["Image"] == IMAGE            # the checks image defaults to the engine's
    assert c.spec["User"] == "30001:30001"
    assert c.spec["Env"] == ["HOME=/home/engine", "TMPDIR=/tmp"]
    assert "uid=30001,gid=30001" in c.spec["HostConfig"]["Tmpfs"]["/home/engine"]
    [vol] = docker.volumes.values()
    assert "uid=30001,gid=30001" in vol["DriverOpts"]["o"]
    # No forwarder, no proxy: a network with the run's container alone on it.
    assert _members(docker) == set()


async def test_the_install_network_holds_only_the_proxy_and_then_nothing(http, docker):
    await _create(http, checks=True)
    assert (await _egress(http, True)).status_code == 204
    [net] = docker.networks.values()
    assert net["Internal"] is True and net["Options"] == {S.INHIBIT_IPV4: "true"}
    assert _members(docker) == {PROXY}
    assert net["Containers"][PROXY] == {"Aliases": ["factory-egress-proxy"]}
    assert (await _egress(http, False)).status_code == 204
    assert _members(docker) == set()
    # Once the install step is over the run stays offline.
    r = await _egress(http, True)
    assert r.status_code == 409 and "offline" in r.json()["detail"]
    assert _members(docker) == set()


async def test_a_sandbox_s_egress_opens_again_for_each_install_and_closes_between(http, docker):
    r = await http.post("/v1/runs", headers=auth(), json={
        "run_id": RUN, "lease": LEASE, "deadline_seconds": 600, "checks": True, "sandbox": True})
    assert r.status_code == 201, r.text
    [c] = docker.containers.values()
    assert c.spec["User"] == "30001:30001"     # a checks run: its uid, no forwarder
    assert _members(docker) == set()
    for _ in range(2):
        assert (await _egress(http, True)).status_code == 204
        assert _members(docker) == {PROXY}
        assert (await _egress(http, False)).status_code == 204
        assert _members(docker) == set()


async def test_a_sandbox_is_always_a_checks_run(http, docker):
    r = await http.post("/v1/runs", headers=auth(), json={
        "run_id": RUN, "lease": LEASE, "deadline_seconds": 600, "sandbox": True})
    assert r.status_code == 422
    assert not docker.calls


async def test_the_implement_network_holds_only_the_forwarder_and_never_the_proxy(http, docker):
    await _create(http, checks=False)
    assert _members(docker) == {FORWARDER}
    r = await _egress(http, True)
    assert r.status_code == 409
    assert _members(docker) == {FORWARDER}
    [c] = docker.containers.values()
    assert c.spec["User"] == "30000:30000" and c.spec["Env"] == []


async def test_a_checks_run_s_tree_and_programs_are_its_uid(http, docker):
    await _create(http, checks=True)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("app.py")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"x\n"))
    r = await http.put(f"/v1/runs/{RUN}/tree", headers=_lease(), content=buf.getvalue())
    assert r.status_code == 200, r.text
    [(_cid, _path, members)] = docker.archives_in
    assert {(m.uid, m.gid) for m in members} == {(30001, 30001)}
    r = await http.post(f"/v1/runs/{RUN}/execs", headers=_lease(), json={"argv": ["true"]})
    assert r.status_code == 201, r.text
    [ex] = docker.execs.values()
    assert ex.spec["User"] == "30001:30001"


async def test_removing_a_checks_run_takes_the_proxy_out_of_its_network(http, docker):
    await _create(http, checks=True)
    await _egress(http, True)
    r = await http.delete(f"/v1/runs/{RUN}", headers=_lease())
    assert r.status_code == 204
    assert not docker.networks and not docker.containers


def test_a_checks_uid_is_never_the_engine_s():
    with pytest.raises(ConfigError):
        EngineHostConfig(image=IMAGE, checks_uid=30000)
    with pytest.raises(ConfigError):
        EngineHostConfig(image=IMAGE, checks_gid=30000)
    for uid in (0, 1000, 10010, 20000):
        with pytest.raises(ConfigError):
            EngineHostConfig(image=IMAGE, checks_uid=uid)
    cfg = EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": "e:1", "CELMIS_CHECKS_IMAGE": "s:1"})
    assert cfg.checks_image == "s:1" and cfg.image == "e:1"


# ─── the proxy's allowlist ───────────────────────────────────────────


def _directives(name: str) -> list[list[str]]:
    return [line.split()[1:] for line in SQUID.splitlines()
            if line.split() and line.split()[0] == name]


def test_the_proxy_config_lists_the_registries_and_denies_everything_else():
    allowed = {d for acl in _directives("acl") if acl[:2] == ["registries", "dstdomain"]
               for d in acl[2:]}
    assert allowed == REGISTRIES
    rules = [" ".join(r) for r in _directives("http_access")]
    # The private networks (the api, Postgres, Qdrant, LiteLLM, the host) first,
    # then other ports, then the registries, and the last word is deny all.
    assert rules[0] == "deny private_net"
    assert rules[-2:] == ["allow registries", "deny all"]
    assert all(r.startswith("deny") for r in rules[:-2])
    private = {n for acl in _directives("acl") if acl[:2] == ["private_net", "dst"]
               for n in acl[2:]}
    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"} <= private
    assert _directives("cache") == [["deny", "all"]]
    assert ["stdio:/dev/stdout"] in _directives("access_log")


def test_compose_gives_the_proxy_a_way_out_and_nothing_of_the_api_s():
    services = COMPOSE["services"]
    proxy = services["egress-proxy"]
    assert proxy["profiles"] == ["factory"] and proxy["container_name"] == PROXY
    assert proxy["networks"] == ["factory_egress_net"]
    assert "internal" not in COMPOSE["networks"]["factory_egress_net"]
    others = [n for n, svc in services.items() if n != "egress-proxy"
              and "factory_egress_net" in (svc.get("networks") or [])]
    assert others == []
    assert "volumes" not in proxy and "environment" not in proxy and "ports" not in proxy
    host = services["engine-host"]["environment"]
    assert host["CELMIS_ENGINE_PROXY_CONTAINER"] == PROXY
    assert "celmis-sandbox" in host["CELMIS_CHECKS_IMAGE"]


# ─── on the stand, with the real Docker and Squid ────────────────────


STAND = os.environ.get("CELMIS_STAND") == "1" and shutil.which("docker") is not None


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=180,
                          check=check)


@pytest.mark.integration
@pytest.mark.skipif(not STAND, reason="a stand test: CELMIS_STAND=1 with the factory profile up")
def test_the_install_phase_cannot_reach_the_api_postgres_qdrant_or_litellm_admin():
    """A network like a checks run's during its install step (internal, the
    egress proxy its only other member), and a container of the checks image
    on it: the registries answer through the proxy; the api, Postgres,
    Qdrant, LiteLLM's admin and example.com do not, directly or through it."""
    image = os.environ.get("CELMIS_CHECKS_IMAGE") or "ghcr.io/celmis-labs/celmis-sandbox:latest"
    net = "celmis-standcheck-install"
    _docker("network", "create", "--internal", "-o", f"{S.INHIBIT_IPV4}=true", net)
    try:
        _docker("network", "connect", "--alias", "factory-egress-proxy", net, PROXY)
        script = "\n".join([
            "p=http://factory-egress-proxy:3128",
            "curl -fsS -m 30 -x $p -o /dev/null https://pypi.org/simple/requests/ "
            "&& echo ok registry",
            *[f"curl -fsS -m 10 {u} -o /dev/null 2>/dev/null && echo reached {u}"
              for u in ("http://api:8000/healthz", "http://postgres:5432",
                        "http://qdrant:6333", "http://litellm:4000/key/list",
                        "https://example.com")],
            *[f"curl -fsS -m 10 -x $p {u} -o /dev/null 2>/dev/null && echo proxied {u}"
              for u in ("http://api:8000/healthz", "http://postgres:5432",
                        "http://qdrant:6333", "http://litellm:4000/key/list",
                        "https://example.com", "http://172.17.0.1:80")],
            "true"])
        out = _docker("run", "--rm", "--network", net, "--user", "30001:30001",
                      "--entrypoint", "sh", image, "-c", script).stdout
        assert "ok registry" in out
        assert not re.search(r"^(reached|proxied) ", out, re.M), out
    finally:
        _docker("network", "disconnect", "-f", net, PROXY, check=False)
        _docker("network", "rm", net, check=False)
