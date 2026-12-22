"""What a run can take, and that it is cleared up even when Docker fails.

* The run volume has a size: a tmpfs, owned by the engine. On the host's
  Docker disk, ``dd if=/dev/zero of=/work/x`` would fill the disk Postgres
  shares.
* What comes back out is read no further than a tree within the limits can
  take as a tar, on engine-host and on the runner: a sparse file in the
  volume takes no disk there and streams all its zeros here.
* A run whose removal fails stays held, marked as being removed: DELETE can
  be sent again, the sweeper tries again, and a launcher's second close asks
  again. Without that, a failed ``kill`` leaves the agent (and the run's key)
  running with no deadline until engine-host restarts.
* What a failed create could not clear, a sweep clears: it belongs to no run.
* What an earlier attempt of the same run id left is cleared before a new
  run is made: Docker hands back a volume of the same name, files and all.
* One tree at a time is spooled in engine-host's /tmp, which compose sizes
  for it; a full /tmp is a 507, not a 500.
* A refused body is never echoed: a lease of the wrong length came back in
  FastAPI's 422, and from there into the runner's error message.
"""

from __future__ import annotations

import asyncio
import errno
import io
import tarfile
from pathlib import Path

import httpx
import pytest

import src.engine_host.app as app_module
from src.engine_host import spec as S
from src.engine_host.app import RunCreate, RunRegistry
from src.engine_host.config import ConfigError, EngineHostConfig
from src.engine_host.docker import DockerApi
from src.factory.engine_container import ContainerLauncher, EngineHostError, _detail
from src.factory.worktree_tar import UnsafeArchive
from tests.engine_host.conftest import IMAGE, auth
from tests.engine_host.fake_docker import FakeDocker

RUN = "run-0001"
LEASE = "L" * 22
NAME = f"celmis-engine-default-{RUN}"


def _registry(docker: FakeDocker, cfg: EngineHostConfig | None = None, clock=None
              ) -> RunRegistry:
    cfg = cfg or EngineHostConfig(image=IMAGE)
    api = DockerApi(cfg, transport=docker.transport(), hijacker=docker.hijack)
    return RunRegistry(cfg, api, **({"clock": clock} if clock else {}))


def _lease_headers() -> dict[str, str]:
    return {**auth(), "x-celmis-run-lease": LEASE}


async def _create(http, run: str = RUN, lease: str = LEASE):
    return await http.post("/v1/runs", headers=auth(),
                           json={"run_id": run, "lease": lease, "deadline_seconds": 600})


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


# ─── sizes ───────────────────────────────────────────────────────────


def test_the_run_volume_is_a_tmpfs_of_the_configured_size_owned_by_the_engine():
    cfg = EngineHostConfig(image=IMAGE, volume_mb=3000, max_tree_mb=1024)
    assert S.volume_spec(cfg, RUN) == {
        "Name": NAME, "Driver": "local",
        "DriverOpts": {"type": "tmpfs", "device": "tmpfs",
                       "o": "size=3000m,uid=30000,gid=30000,mode=0700,nosuid,nodev"},
        "Labels": {"io.celmis.engine-host": "default", "io.celmis.engine-host.run": RUN},
    }
    with pytest.raises(ConfigError, match="VOLUME_MB"):
        EngineHostConfig(image=IMAGE, volume_mb=512, max_tree_mb=1024)
    assert EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": "i",
                                      "CELMIS_ENGINE_VOLUME_MB": "8192"}).volume_mb == 8192


async def test_the_volume_engine_host_creates_is_that_one(http, docker: FakeDocker):
    assert (await _create(http)).status_code == 201
    assert docker.volumes[NAME]["DriverOpts"]["type"] == "tmpfs"


def test_a_run_network_gives_the_host_no_address_unless_configured_to():
    off = S.network_spec(EngineHostConfig(image=IMAGE), RUN)
    assert off["Options"] == {"com.docker.network.bridge.inhibit_ipv4": "true"}
    assert off["Internal"] is True
    on = S.network_spec(EngineHostConfig.from_env(
        {"CELMIS_ENGINE_IMAGE": "i", "CELMIS_ENGINE_NETWORK_HOST_ADDRESS": "on"}), RUN)
    assert "Options" not in on and on["Internal"] is True
    with pytest.raises(ConfigError):
        EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": "i",
                                   "CELMIS_ENGINE_NETWORK_HOST_ADDRESS": "maybe"})


async def test_engine_host_cuts_the_tree_off_past_its_limit(served, docker: FakeDocker):
    await served.client.create_run(RUN, LEASE, 600)
    (docker.data_dir(NAME) / "big").write_bytes(b"\0" * (3 * 1024 * 1024))
    served.app.state.registry.tree_archive_limit = 1024 * 1024
    out = io.BytesIO()
    # The runner's own cap is far above: engine-host's is the one that holds.
    with pytest.raises(EngineHostError):
        await served.client.get_tree(RUN, LEASE, out)
    assert out.tell() <= 1024 * 1024
    await served.client.destroy_run(RUN, LEASE)


async def test_the_runner_reads_no_further_than_its_limit(served, docker: FakeDocker):
    await served.client.create_run(RUN, LEASE, 600)
    (docker.data_dir(NAME) / "big").write_bytes(b"\0" * (3 * 1024 * 1024))
    out = io.BytesIO()
    with pytest.raises(UnsafeArchive, match="larger"):
        await served.client.get_tree(RUN, LEASE, out, max_bytes=1024 * 1024)
    assert out.tell() <= 1024 * 1024
    await served.client.destroy_run(RUN, LEASE)


async def test_copy_out_refuses_a_tree_over_its_limit(served, docker: FakeDocker,
                                                      tmp_path: Path):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "a.txt").write_text("a")
    launcher = await ContainerLauncher.open(served.client, run_id=RUN, lease=LEASE,
                                            worktree=tree, deadline_seconds=60)
    (docker.data_dir(NAME) / "big").write_bytes(b"x" * 4096)
    with pytest.raises(UnsafeArchive, match="larger"):
        await launcher.copy_out(tmp_path / "back", max_tree_bytes=1024)
    await launcher.close()


# ─── removal that fails ──────────────────────────────────────────────


async def test_a_run_whose_removal_fails_stays_held_until_it_is_gone(app, http,
                                                                    docker: FakeDocker):
    await _create(http)
    registry: RunRegistry = app.state.registry
    docker.fail.add(("POST", "containers/kill"))
    r = await http.delete(f"/v1/runs/{RUN}", headers=_lease_headers())
    assert r.status_code == 502
    assert RUN in registry.runs and registry.runs[RUN].removing
    # It opens nothing else now, and still counts against the runs it may hold.
    r = await http.get(f"/v1/runs/{RUN}/tree", headers=_lease_headers())
    assert r.status_code == 409
    # DELETE can be sent again; once Docker answers, everything goes.
    assert (await http.delete(f"/v1/runs/{RUN}", headers=_lease_headers())).status_code == 502
    docker.fail.clear()
    assert (await http.delete(f"/v1/runs/{RUN}", headers=_lease_headers())).status_code == 204
    assert not registry.runs
    assert not docker.containers and not docker.networks and not docker.volumes


async def test_the_sweeper_tries_again_for_a_removal_that_failed(tmp_path: Path):
    docker = FakeDocker(root=tmp_path)
    now = [0.0]
    registry = _registry(docker, clock=lambda: now[0])
    await registry.create(RunCreate(run_id=RUN, lease=LEASE, deadline_seconds=60))
    docker.fail.add(("DELETE", "containers/"))
    now[0] = 10_000
    await registry.sweep()
    assert registry.runs[RUN].removing and docker.containers
    await registry.sweep()                      # Docker still fails: still held
    assert RUN in registry.runs
    docker.fail.clear()
    await registry.sweep()
    assert not registry.runs
    assert not docker.containers and not docker.networks and not docker.volumes


async def test_what_a_failed_create_could_not_clear_a_sweep_clears(tmp_path: Path):
    docker = FakeDocker(root=tmp_path)
    registry = _registry(docker)
    await registry.create(RunCreate(run_id="run-held", lease=LEASE, deadline_seconds=600))
    # The container cannot be made, and clearing up then fails at the network.
    docker.fail |= {("POST", "containers/create"), ("DELETE", "networks/")}
    with pytest.raises(Exception):  # noqa: B017 — Docker's 500, whatever it becomes
        await registry.create(RunCreate(run_id=RUN, lease=LEASE, deadline_seconds=600))
    assert NAME in docker.volumes and NAME in docker.networks and RUN not in registry.runs
    docker.fail.clear()
    await registry.sweep()
    assert NAME not in docker.volumes and NAME not in docker.networks
    # The run it holds is untouched.
    assert set(docker.volumes) == set(docker.networks) == {"celmis-engine-default-run-held"}
    assert len(docker.containers) == 1 and "run-held" in registry.runs


async def test_a_launcher_closed_again_after_a_failed_removal_asks_again(
        served, docker: FakeDocker, tmp_path: Path):
    tree = tmp_path / "tree"
    tree.mkdir()
    launcher = await ContainerLauncher.open(served.client, run_id=RUN, lease=LEASE,
                                            worktree=tree, deadline_seconds=60)
    docker.fail.add(("POST", "containers/kill"))
    with pytest.raises(EngineHostError):
        await launcher.close()
    with pytest.raises(EngineHostError):        # closed: nothing new starts
        await launcher.start_terminal(["true"], env={}, cwd=Path("/work"))
    docker.fail.clear()
    await launcher.close()
    assert not docker.containers and not docker.volumes and not docker.networks


# ─── what an earlier attempt left ───────────────────────────────────


async def test_an_earlier_attempt_s_volume_is_not_reused(http, docker: FakeDocker):
    # A volume of this run's name, left with the old agent's files in it.
    docker.volumes[NAME] = {"Name": NAME, "Labels": S.labels(EngineHostConfig(image=IMAGE), RUN)}
    docker.data_dir(NAME).mkdir(parents=True)
    (docker.data_dir(NAME) / "stale.txt").write_text("from the attempt before")
    assert (await _create(http)).status_code == 201
    assert not (docker.data_dir(NAME) / "stale.txt").exists()


async def test_no_run_starts_on_top_of_a_leftover_that_cannot_be_removed(app, http, docker):
    docker.volumes[NAME] = {"Name": NAME, "Labels": {}}
    docker.data_dir(NAME).mkdir(parents=True)
    docker.fail.add(("DELETE", "volumes/"))
    r = await _create(http)
    assert r.status_code == 503 and "earlier" in r.json()["detail"]
    assert not docker.containers
    registry: RunRegistry = app.state.registry
    assert not registry.runs and not registry._creating


# ─── engine-host's own /tmp ──────────────────────────────────────────


async def test_one_tree_at_a_time_is_spooled(tmp_path: Path):
    docker = FakeDocker(root=tmp_path)
    registry = _registry(docker)
    a = await registry.create(RunCreate(run_id="run-a", lease=LEASE, deadline_seconds=600))
    b = await registry.create(RunCreate(run_id="run-b", lease=LEASE, deadline_seconds=600))
    release = asyncio.Event()
    b_read = asyncio.Event()
    body = _tar({"a.txt": b"a"})

    async def slow():
        yield body[:512]
        await release.wait()
        yield body[512:]

    async def other():
        b_read.set()
        yield body

    first = asyncio.create_task(registry.put_tree(a, slow()))
    await asyncio.sleep(0.05)
    second = asyncio.create_task(registry.put_tree(b, other()))
    await asyncio.sleep(0.1)
    assert not b_read.is_set(), "a second tree was spooled while the first one was"
    release.set()
    await asyncio.wait_for(asyncio.gather(first, second), 10)
    assert b_read.is_set()


async def test_a_full_tmp_is_a_507_not_a_500(http, docker, monkeypatch):
    await _create(http)

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(app_module, "repack", full)
    r = await http.put(f"/v1/runs/{RUN}/tree", headers=_lease_headers(),
                       content=_tar({"a": b"a"}))
    assert r.status_code == 507


# ─── what an error says ──────────────────────────────────────────────


async def test_a_refused_body_is_not_echoed(http, docker):
    lease = "short-but-secret"[:15]
    r = await _create(http, lease=lease)
    assert r.status_code == 422
    assert lease not in r.text
    assert r.json()["detail"][0]["loc"] == ["body", "lease"]
    await _create(http)
    r = await http.post(f"/v1/runs/{RUN}/execs", headers=_lease_headers(),
                        json={"argv": "not-a-list-sk-secret"})
    assert r.status_code == 422 and "sk-secret" not in r.text


def test_the_runner_repeats_no_input_whatever_engine_host_answers():
    response = httpx.Response(422, json={"detail": [
        {"type": "string_too_short", "loc": ["body", "lease"], "msg": "too short",
         "input": "the-lease-itself", "ctx": {"min_length": 16}}]})
    message = _detail(response)
    assert "the-lease-itself" not in message
    assert "body.lease: too short" in message
