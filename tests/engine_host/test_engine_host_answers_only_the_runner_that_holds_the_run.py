"""engine-host's routes: the secret on every one, the lease on every run route,
and the run's whole life in Docker calls (create, copy in, remove, reap, sweep).

How each fails on code without the rule: the route walk sends every route
without the secret, and a route added without the dependency answers
something else than 401; the lease walk does the same with a wrong lease; the
lifecycle tests compare the Docker calls in order and what is left after.
"""

from __future__ import annotations

import io
import re
import tarfile

import pytest
from fastapi.routing import APIRoute

from src.engine_host.app import RunRegistry
from src.engine_host.config import EngineHostConfig
from src.engine_host.docker import DockerApi
from tests.engine_host.conftest import IMAGE, SECRET, auth
from tests.engine_host.fake_docker import FakeDocker

RUN = "run-0001"
LEASE = "L" * 22


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda m: RUN if "run" in m.group(0) else "abc", path)


def _routes(app) -> list[tuple[str, str]]:
    out = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods):
                out.append((method, _concrete(route.path)))
    return out


async def _create(http, run: str = RUN, lease: str = LEASE):
    r = await http.post("/v1/runs", headers=auth(),
                        json={"run_id": run, "lease": lease, "deadline_seconds": 600})
    assert r.status_code == 201, r.text
    return r


def _tar(files: dict[str, bytes], *, extra: list[tarfile.TarInfo] = ()) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.uid = len(data), 0o4755, 0
            tar.addfile(info, io.BytesIO(data))
        for info in extra:
            tar.addfile(info)
    return buf.getvalue()


async def test_the_walk_finds_the_routes(app):
    paths = {p for _, p in _routes(app)}
    assert {"/v1/health", "/v1/runs", f"/v1/runs/{RUN}", f"/v1/runs/{RUN}/tree",
            f"/v1/runs/{RUN}/execs/abc/output"} <= paths


@pytest.mark.parametrize("secret", [None, "", "s" * 39, "S" * 40, SECRET + "x"])
async def test_every_route_wants_the_secret(app, http, docker, secret):
    await _create(http)
    calls = len(docker.calls)
    headers = {"x-celmis-run-lease": LEASE}
    if secret is not None:
        headers["authorization"] = f"Bearer {secret}"
    for method, path in _routes(app) + [("GET", "/v1/nowhere"), ("POST", "/")]:
        r = await http.request(method, path, headers=headers, content=b"{}")
        assert r.status_code == 401, (method, path, r.status_code)
    assert len(docker.calls) == calls, "an unauthenticated request reached Docker"


@pytest.mark.parametrize("lease", [None, "", "L" * 21, "M" * 22])
async def test_every_run_route_wants_the_run_s_own_lease(app, http, docker, lease):
    await _create(http)
    calls = len(docker.calls)
    headers = auth()
    if lease is not None:
        headers["x-celmis-run-lease"] = lease
    for method, path in _routes(app):
        if not path.startswith(f"/v1/runs/{RUN}"):
            continue
        r = await http.request(method, path, headers=headers, content=b"{}")
        assert r.status_code == 404, (method, path, r.status_code)
    assert len(docker.calls) == calls


async def test_another_run_s_lease_opens_nothing_of_this_one(http, docker):
    await _create(http, run="run-a", lease="A" * 22)
    await _create(http, run="run-b", lease="B" * 22)
    r = await http.get("/v1/runs/run-a/tree", headers={**auth(), "x-celmis-run-lease": "B" * 22})
    assert r.status_code == 404
    r = await http.delete("/v1/runs/run-a", headers={**auth(), "x-celmis-run-lease": "B" * 22})
    assert r.status_code == 404
    assert len(docker.containers) == 2


async def test_a_run_lives_and_goes_with_everything_it_made(http, docker: FakeDocker):
    await _create(http)
    made = [c for c in docker.calls]
    name = "celmis-engine-default-run-0001"
    assert made == [
        # Whatever an earlier attempt of this run id left goes first.
        ("POST", f"/containers/{name}/kill"), ("DELETE", f"/containers/{name}"),
        ("GET", f"/networks/{name}"), ("DELETE", f"/volumes/{name}"),
        ("POST", "/volumes/create"), ("POST", "/networks/create"),
        ("POST", "/networks/celmis-engine-default-run-0001/connect"),
        ("POST", "/containers/create"),
        ("POST", f"/containers/{next(iter(docker.containers))}/start"),
    ]
    headers = {**auth(), "x-celmis-run-lease": LEASE}
    r = await http.delete(f"/v1/runs/{RUN}", headers=headers)
    assert r.status_code == 204
    assert not docker.containers and not docker.networks and not docker.volumes
    assert (await http.delete(f"/v1/runs/{RUN}", headers=headers)).status_code == 404


async def test_the_tree_goes_in_owned_by_the_engine_and_without_set_id_bits(http, docker):
    await _create(http)
    headers = {**auth(), "x-celmis-run-lease": LEASE, "content-type": "application/x-tar"}
    git = tarfile.TarInfo(".git/config")
    r = await http.put(f"/v1/runs/{RUN}/tree", headers=headers,
                       content=_tar({"README.md": b"hi", "src/a.py": b"x", ".git/HEAD": b"r"}))
    assert r.status_code == 200, r.text
    [(_, path, members)] = docker.archives_in
    assert path == "/work"
    names = sorted(m.name for m in members)
    assert names == ["README.md", "src/a.py"]
    assert {(m.uid, m.gid) for m in members} == {(30000, 30000)}
    assert all(m.mode & 0o7000 == 0 for m in members)
    del git


@pytest.mark.parametrize("bad", ["/etc/passwd", "../x", "a/../../x"])
async def test_a_tree_member_that_leaves_the_volume_is_refused(http, docker, bad):
    await _create(http)
    headers = {**auth(), "x-celmis-run-lease": LEASE}
    r = await http.put(f"/v1/runs/{RUN}/tree", headers=headers, content=_tar({bad: b"x"}))
    assert r.status_code == 422
    assert not docker.archives_in


async def test_a_symlink_out_of_the_tree_is_refused_on_the_way_in(http, docker):
    await _create(http)
    link = tarfile.TarInfo("link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    r = await http.put(f"/v1/runs/{RUN}/tree", headers={**auth(), "x-celmis-run-lease": LEASE},
                       content=_tar({}, extra=[link]))
    assert r.status_code == 422
    assert not docker.archives_in


async def test_without_the_forwarder_no_run_starts_and_nothing_is_left(http, docker):
    docker.forwarder_exists = False
    r = await http.post("/v1/runs", headers=auth(),
                        json={"run_id": RUN, "lease": LEASE, "deadline_seconds": 60})
    assert r.status_code == 503
    assert "forwarder" in r.json()["detail"]
    assert not docker.containers and not docker.networks and not docker.volumes


async def test_engine_host_holds_at_most_its_configured_runs(http, docker):
    for i in range(3):
        await _create(http, run=f"run-{i}")
    r = await http.post("/v1/runs", headers=auth(),
                        json={"run_id": "run-9", "lease": LEASE, "deadline_seconds": 60})
    assert r.status_code == 429
    assert len(docker.containers) == 3
    r = await http.post("/v1/runs", headers=auth(),
                        json={"run_id": "run-0", "lease": LEASE, "deadline_seconds": 60})
    assert r.status_code in (409, 429)


async def test_leftovers_with_this_hosts_label_are_reaped_and_no_others(tmp_path):
    docker = FakeDocker(root=tmp_path)
    cfg = EngineHostConfig(image=IMAGE)
    api = DockerApi(cfg, transport=docker.transport(), hijacker=docker.hijack)
    first = RunRegistry(cfg, api)
    from src.engine_host.app import RunCreate
    await first.create(RunCreate(run_id="old-run", lease=LEASE, deadline_seconds=60))
    other = EngineHostConfig(image=IMAGE, host_id="other")
    await RunRegistry(other, DockerApi(other, transport=docker.transport(),
                                       hijacker=docker.hijack)).create(
        RunCreate(run_id="theirs", lease=LEASE, deadline_seconds=60))
    assert len(docker.containers) == 2

    # A new engine-host (the first one's state is gone with it) starts by reaping.
    fresh = RunRegistry(cfg, api)
    removed = await fresh.reap_leftovers()
    assert removed == 3
    assert [c.name for c in docker.containers.values()] == ["celmis-engine-other-theirs"]
    assert list(docker.networks) == ["celmis-engine-other-theirs"]
    assert list(docker.volumes) == ["celmis-engine-other-theirs"]


async def test_a_run_past_its_deadline_is_removed(tmp_path):
    docker = FakeDocker(root=tmp_path)
    cfg = EngineHostConfig(image=IMAGE, max_run_seconds=1000)
    now = [0.0]
    registry = RunRegistry(cfg, DockerApi(cfg, transport=docker.transport(),
                                          hijacker=docker.hijack), clock=lambda: now[0])
    from src.engine_host.app import RunCreate
    await registry.create(RunCreate(run_id="short", lease=LEASE, deadline_seconds=60))
    await registry.create(RunCreate(run_id="long", lease=LEASE, deadline_seconds=100_000))
    now[0] = 60 + 300 - 1
    assert await registry.sweep() == 0
    now[0] = 60 + 300
    assert await registry.sweep() == 1
    assert list(registry.runs) == ["long"]
    # The configured ceiling holds whatever the runner asked for.
    now[0] = 1000
    assert await registry.sweep() == 1
    assert not docker.containers and not docker.volumes and not docker.networks


async def test_engine_host_reaps_when_it_starts_and_clears_up_when_it_stops(served, docker):
    # `served` ran the lifespan: nothing was there to reap. A run made now is
    # removed when the server stops (the fixture's teardown).
    await served.client.create_run(RUN, LEASE, 60)
    assert len(docker.containers) == 1


async def test_health_says_docker_answers(http):
    r = await http.get("/v1/health", headers=auth())
    assert r.status_code == 200 and r.json() == {"ok": True, "runs": 0}
