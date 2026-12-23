"""The run container's spec is engine-host's configuration, field by field.

What a request may name is a run id, a lease, a command line, an environment
and paths in the run volume. The image, the mounts, the user, the network,
the capabilities and the limits have no field to be named in: a body that
tries is refused before anything reaches Docker. How these fail on code that
let a request in: the exact-spec test sees any extra or changed key; the
model tests see a field that would carry it.
"""

from __future__ import annotations

import pytest

from src.engine_host import spec as S
from src.engine_host.app import ExecCreate, RunCreate, SignalRequest
from src.engine_host.config import ConfigError, EngineHostConfig
from tests.engine_host.conftest import IMAGE, auth
from tests.engine_host.fake_docker import FakeDocker

RUN = "run-0001"
LEASE = "L" * 22


async def _create(http, run: str = RUN, lease: str = LEASE, **extra):
    return await http.post("/v1/runs", headers=auth(),
                           json={"run_id": run, "lease": lease, "deadline_seconds": 600,
                                 **extra})


async def test_the_container_spec_is_exactly_the_configured_one(http, docker: FakeDocker):
    r = await _create(http)
    assert r.status_code == 201, r.text
    [c] = docker.containers.values()
    name = "celmis-engine-default-run-0001"
    assert c.name == name
    assert c.spec == {
        "Image": IMAGE,
        "Cmd": ["sleep", "infinity"],
        "Entrypoint": [],
        "User": "30000:30000",
        "WorkingDir": "/work",
        "Env": [],
        "Labels": {"io.celmis.engine-host": "default", "io.celmis.engine-host.run": RUN},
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
            "Mounts": [{"Type": "volume", "Source": name, "Target": "/work",
                        "ReadOnly": False}],
            "Binds": [],
            "Tmpfs": {"/tmp": "rw,exec,nosuid,nodev,size=512m,mode=1777",
                      "/home/engine": "rw,nosuid,nodev,size=256m,mode=0700,uid=30000,gid=30000"},
            "NetworkMode": name,
            "Memory": 2048 * 1024 * 1024,
            "MemorySwap": 2048 * 1024 * 1024,
            "NanoCpus": 1_000_000_000,
            "PidsLimit": 512,
            "Ulimits": [{"Name": "nofile", "Soft": 4096, "Hard": 4096}],
            "IpcMode": "private",
            "PidMode": "",
            "UsernsMode": "",
            "Devices": [],
            "RestartPolicy": {"Name": "no"},
            "AutoRemove": False,
            "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m", "max-file": "1"}},
        },
        "NetworkingConfig": {"EndpointsConfig": {name: {}}},
    }
    assert c.running


async def test_the_run_network_is_internal_and_holds_only_the_forwarder(http, docker):
    await _create(http)
    [(name, net)] = docker.networks.items()
    assert net["Internal"] is True and net["Driver"] == "bridge"
    assert net["EnableIPv6"] is False and net["Attachable"] is False
    [cid] = docker.containers
    assert net["Containers"] == {
        cid: {}, "celmis-factory-forwarder": {"Aliases": ["factory-forwarder"]}}
    # Another run gets a network of its own: the two containers share none.
    await _create(http, run="run-0002")
    nets = {n: set(v["Containers"]) for n, v in docker.networks.items()}
    assert len(nets) == 2
    a, b = nets.values()
    assert a & b == {"celmis-factory-forwarder"}


async def test_one_volume_per_run_and_it_is_the_only_mount(http, docker):
    await _create(http)
    await _create(http, run="run-0002")
    assert sorted(docker.volumes) == ["celmis-engine-default-run-0001",
                                      "celmis-engine-default-run-0002"]
    for c in docker.containers.values():
        mounts = c.spec["HostConfig"]["Mounts"]
        assert [m["Source"] for m in mounts] == [c.name]
        assert c.spec["HostConfig"]["Binds"] == []


@pytest.mark.parametrize("field", ["image", "Image", "mounts", "binds", "volumes", "user",
                                   "privileged", "cap_add", "network", "env"])
async def test_a_run_request_cannot_name_what_the_configuration_fixes(http, docker, field):
    r = await _create(http, **{field: "x"})
    assert r.status_code == 422
    assert not docker.calls, "nothing may reach Docker from a refused request"


def test_the_request_models_have_no_such_fields():
    # ``checks`` picks one of two configured kinds of run, and ``sandbox`` lets a
    # checks run's egress open again; neither names anything itself.
    assert set(RunCreate.model_fields) == {"run_id", "lease", "deadline_seconds", "checks",
                                           "sandbox"}
    assert RunCreate.model_fields["checks"].annotation is bool
    assert RunCreate.model_fields["sandbox"].annotation is bool
    assert set(ExecCreate.model_fields) == {"argv", "env", "cwd", "stdin"}
    assert set(SignalRequest.model_fields) == {"signal"}
    for model in (RunCreate, ExecCreate, SignalRequest):
        assert model.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("run_id", ["../x", "a/b", "", "-x", "x" * 65, "a b", "a\x00"])
async def test_a_run_id_that_is_not_a_name_is_refused(http, docker, run_id):
    r = await _create(http, run=run_id)
    assert r.status_code == 422
    assert not docker.calls


@pytest.mark.parametrize("uid", [0, 1000, 10010, 20000, 20063, -1])
def test_the_engine_never_shares_a_uid_with_root_the_runner_or_the_sandbox(uid):
    with pytest.raises(ConfigError):
        EngineHostConfig(image=IMAGE, engine_uid=uid)
    with pytest.raises(ConfigError):
        EngineHostConfig(image=IMAGE, engine_gid=uid)


def test_an_engine_host_without_an_image_does_not_start():
    with pytest.raises(ConfigError):
        EngineHostConfig.from_env({})
    cfg = EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": "img:1", "CELMIS_ENGINE_UID": "31000",
                                     "CELMIS_ENGINE_GID": "31000",
                                     "CELMIS_ENGINE_MEMORY_MB": "1024"})
    assert (cfg.image, cfg.engine_uid, cfg.memory_bytes) == ("img:1", 31000, 1024 * 1024 * 1024)


def test_the_environment_the_image_owns_cannot_be_set():
    env = S.check_env({"HOME": "/work", "PATH": "/work/bin", "CLAUDE_CONFIG_DIR": "/work/.c",
                       "XDG_CONFIG_HOME": "/work", "ANTHROPIC_API_KEY": "sk-run",
                       "ANTHROPIC_BASE_URL": "http://factory-forwarder:4000"})
    assert sorted(env) == ["ANTHROPIC_API_KEY=sk-run",
                           "ANTHROPIC_BASE_URL=http://factory-forwarder:4000"]
    for bad in ({"A=B": "x"}, {"1A": "x"}, {"A": "x\x00y"}):
        with pytest.raises(S.SpecError):
            S.check_env(bad)


@pytest.mark.parametrize("cwd,ok", [("/work", True), ("/work/src", True), ("src", True),
                                    ("/", False), ("/workx", False), ("/work/../etc", False),
                                    ("/etc", False), ("", False)])
def test_a_command_runs_only_inside_the_run_volume(cwd, ok):
    if ok:
        assert S.check_cwd(cwd).startswith("/work")
    else:
        with pytest.raises(S.SpecError):
            S.check_cwd(cwd)


def test_a_command_runs_in_a_group_of_its_own_as_the_engine_user():
    cfg = EngineHostConfig(image=IMAGE)
    argv = S.exec_argv("a" * 16, ["python", "-c", "print(1)"])
    assert argv[:4] == ["setsid", "--wait", "/bin/sh", "-c"]
    assert argv[5:] == ["a" * 16, "python", "-c", "print(1)"]
    spec = S.exec_spec(cfg, argv, [], "/work", stdin=False)
    assert spec["User"] == "30000:30000" and spec["Privileged"] is False and spec["Tty"] is False
    with pytest.raises(S.SpecError):
        S.signal_argv("a" * 16, "HUP; rm -rf /")
    with pytest.raises(S.SpecError):
        S.exec_argv("not-hex!", ["true"])


def test_the_shared_secret_is_the_runner_s_group_s_to_read_and_nobody_else_s(tmp_path):
    """The runner reads it as a uid of its own (10010), through the group
    compose gives both services; a file an earlier start made 0600 is fixed."""
    import os
    import stat

    from src.engine_host.config import load_or_create_secret

    gid = os.getgid()
    path = tmp_path / "secret"
    secret = load_or_create_secret(str(path), gid)
    info = path.stat()
    assert len(secret) >= 32
    assert stat.S_IMODE(info.st_mode) == 0o640 and info.st_gid == gid
    path.chmod(0o600)
    assert load_or_create_secret(str(path), gid) == secret
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    alone = tmp_path / "alone"
    load_or_create_secret(str(alone))
    assert stat.S_IMODE(alone.stat().st_mode) == 0o600


def test_the_secret_s_group_is_read_from_the_environment_and_not_the_engine_s():
    cfg = EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": IMAGE,
                                     "CELMIS_ENGINE_HOST_SHARED_GID": "10020"})
    assert cfg.secret_gid == 10020
    assert EngineHostConfig.from_env({"CELMIS_ENGINE_IMAGE": IMAGE}).secret_gid is None
    with pytest.raises(ConfigError):
        EngineHostConfig(image=IMAGE, secret_gid=30000)       # the engine's own group
