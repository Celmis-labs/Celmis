"""A whole run through the container launcher: runner → engine-host → (fake) Docker.

The design's test (§17.3 item 6) instead of "the agent asks for a file outside
the worktree": a fake ACP agent writes ``../outside`` DIRECTLY, asking nobody.
The file must appear neither in the tree the runner gets back nor in another
run's volume. With the fake Docker the agent is a local process whose working
directory is the volume's data directory, so what this holds is the TAR
boundary: the runner gets back the run volume's worktree and nothing beside
it, and a member that would leave the tree (a symlink included) is refused
when it is unpacked. The container's own walls (a read-only root, no route
out) are the real Docker's: scripts/engine_nightcheck.py.

How it fails on code without the rule: a launcher that serves fs/* or
terminals in the runner finds the README unchanged in the volume and the
command's cwd outside it; a copy-out that archived more than /work, or
unpacked without checking, shows ``outside`` or follows ``escape-link``.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from src.factory.acp_engine import AcpEngine, AcpSession, allow_commands
from src.factory.engine_container import ContainerLauncher, EngineHostError
from src.factory.engine_image import CLAUDE_CODE_SESSION_META
from src.factory.engines import EngineSpec, EngineStart, Launch
from src.factory.protocol import Claim, Event, EventType, ModelSource, Placement, Stage, plan_sha256
from src.factory.worktree_tar import UnsafeArchive
from tests.engine_host.fake_docker import FakeDocker

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_agent.py"
LEASE = "L" * 22
RUN_ENV = {"ANTHROPIC_BASE_URL": "http://factory-forwarder:4000",
           "ANTHROPIC_API_KEY": "sk-run-key", "HOME": "/runner/home", "PATH": "/runner/bin"}


def _spec(*args: str) -> EngineSpec:
    return EngineSpec(name="opencode", title="Fake agent",
                      launch={Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE), *args))


def _claim(run_id: str, stage: Stage = Stage.IMPLEMENT) -> Claim:
    plan = "1. change the readme"
    return Claim(
        run_id=run_id, lease=LEASE, task_id="task-1", placement=Placement.SERVER,
        stage=stage, engine="opencode", model_source=ModelSource.API_KEY,
        repos=[{"slug": "acme/app", "base_sha": "a" * 40, "bundle_url": "/bundle"}],
        title="Change the readme", plan=plan, plan_sha256=plan_sha256(plan),
        allowed_paths=["README.md"], snapshot_hash="b" * 64, branch=f"celmis/{run_id}",
        budget_usd=1.0, deadline_seconds=120)


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    """The runner's own copy, with a git directory that must never cross."""
    wt = tmp_path / "runner-tree"
    (wt / "src").mkdir(parents=True)
    (wt / "README.md").write_text("the original readme\n")
    (wt / "src" / "app.py").write_text("print('hi')\n")
    (wt / "link-inside").symlink_to("src/app.py")
    (wt / ".git").mkdir()
    (wt / ".git" / "config").write_text("[core]\n\tsecret = runner-only\n")
    return wt


async def _drain(session: AcpSession) -> list[Event]:
    return [e async for e in session.events()]


def _report(events: list[Event]) -> dict:
    for event in events:
        if event.type is EventType.MESSAGE and "REPORT " in event.text:
            return json.loads(event.text.split("REPORT ", 1)[1])
    raise AssertionError("no report: " + repr([e.text for e in events]))


async def _run(served, worktree: Path, run_id: str, *args: str, **options
               ) -> tuple[ContainerLauncher, list[Event]]:
    launcher = await ContainerLauncher.open(served.client, run_id=run_id, lease=LEASE,
                                            worktree=worktree, deadline_seconds=120)
    engine = AcpEngine(_spec("escape", *args), launcher=launcher,
                       commands=allow_commands([(sys.executable, "-c")]), **options)
    session = await engine.start(EngineStart(claim=_claim(run_id), workdir=worktree,
                                             env=dict(RUN_ENV)))
    events = await asyncio.wait_for(_drain(session), 30)
    await session.stop()
    return launcher, events


async def test_what_the_agent_writes_outside_the_tree_comes_back_nowhere(
        served, docker: FakeDocker, worktree: Path, tmp_path: Path):
    # A second run, alive at the same time, with a volume of its own.
    other = await ContainerLauncher.open(served.client, run_id="run-other", lease=LEASE,
                                         worktree=worktree, deadline_seconds=120)
    launcher, events = await _run(served, worktree, "run-main")
    report = _report(events)

    # The agent's direct write went somewhere, and that somewhere is not the tree.
    assert report["outside"] == "written"
    back = tmp_path / "back"
    result = await launcher.copy_out(back)
    names = sorted(str(p.relative_to(back)) for p in back.rglob("*"))
    assert names == ["README.md", "inside.txt", "link-inside", "src", "src/app.py"]
    assert not list(back.rglob("outside"))
    assert (back / "inside.txt").read_text() == "made by the agent"
    assert result.skipped == []
    # Nor in the other run's volume.
    other_data = docker.data_dir("celmis-engine-default-run-other")
    assert sorted(p.name for p in other_data.rglob("*")) == ["README.md", "app.py",
                                                            "link-inside", "src"]
    other_back = tmp_path / "other-back"
    await other.copy_out(other_back)
    assert not list(other_back.rglob("outside")) and not (other_back / "inside.txt").exists()

    await launcher.close()
    await other.close()
    assert not docker.containers and not docker.networks and not docker.volumes
    assert docker.running_processes() == []


async def test_files_and_commands_are_served_in_the_container_not_in_the_runner(
        served, docker: FakeDocker, worktree: Path, tmp_path: Path):
    launcher, events = await _run(served, worktree, "run-fs",
                                  session_meta=CLAUDE_CODE_SESSION_META)
    report = _report(events)

    # The agent saw the container's path, never the runner's.
    assert report["cwd_seen"] == "/work"
    # fs/write_text_file changed the volume; the runner's own copy is untouched.
    assert report["write"] == ["ok", {}]
    assert report["read"] == ["ok", {"content": "changed in the container\n"}]
    assert (worktree / "README.md").read_text() == "the original readme\n"
    data = docker.data_dir("celmis-engine-default-run-fs")
    assert (data / "README.md").read_text() == "changed in the container\n"
    assert report["read_outside"][0] == "error"
    assert report["write_git"][0] == "error"
    # terminal/create ran in the container, in the volume.
    assert report["terminal"][0] == "ok"
    assert report["terminal_exit"] == ["ok", {"exitCode": 0, "signal": None}]
    assert report["terminal_output"][1]["output"].strip() == str(data.resolve())
    # The agent's environment: the run's key and endpoint, the image's HOME and
    # PATH (the runner's were dropped), nothing else.
    assert set(report["env"]) - {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"} == {
        "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "PATH"}
    agent_exec = next(e for e in docker.execs.values() if e.spec["AttachStdin"])
    assert "HOME=/runner/home" not in agent_exec.spec["Env"]
    assert agent_exec.spec["User"] == "30000:30000"

    back = tmp_path / "back"
    await launcher.copy_out(back)
    assert (back / "README.md").read_text() == "changed in the container\n"
    await launcher.close()


async def test_the_runner_s_git_directory_never_reaches_the_container(
        served, docker: FakeDocker, worktree: Path):
    launcher = await ContainerLauncher.open(served.client, run_id="run-git", lease=LEASE,
                                            worktree=worktree, deadline_seconds=60)
    [(_, _, members)] = docker.archives_in
    assert not [m for m in members if ".git" in Path(m.name).parts]
    data = docker.data_dir("celmis-engine-default-run-git")
    assert not (data / ".git").exists()
    assert (data / "link-inside").is_symlink()
    await launcher.close()


async def test_a_symlink_the_agent_left_pointing_out_is_refused_on_the_way_back(
        served, docker: FakeDocker, worktree: Path, tmp_path: Path):
    launcher, events = await _run(served, worktree, "run-link", "symlink")
    assert _report(events)["outside"] == "written"
    back = tmp_path / "back"
    with pytest.raises(UnsafeArchive, match="escape-link"):
        await launcher.copy_out(back)
    assert not (back / "escape-link").exists()
    await launcher.close()


async def test_symlinks_that_leave_the_tree_only_through_each_other_are_refused_too(
        served, docker: FakeDocker, worktree: Path, tmp_path: Path):
    launcher, events = await _run(served, worktree, "run-chain", "chain")
    assert _report(events)["outside"] == "written"
    back = tmp_path / "back"
    with pytest.raises(UnsafeArchive, match="escape-chain"):
        await launcher.copy_out(back)
    assert not (back / "escape-chain").is_symlink()
    await launcher.close()


async def test_stopping_the_engine_stops_its_programs_in_the_container(
        served, docker: FakeDocker, worktree: Path):
    import src.factory.acp as acp
    import src.factory.acp_engine as acp_engine

    acp.TERMINATE_GRACE = 0.5
    acp_engine.CANCEL_GRACE = 0.5
    try:
        launcher = await ContainerLauncher.open(served.client, run_id="run-hang", lease=LEASE,
                                                worktree=worktree, deadline_seconds=60)
        engine = AcpEngine(_spec("hang", "stubborn"), launcher=launcher)
        session = await engine.start(EngineStart(claim=_claim("run-hang"), workdir=worktree,
                                                 env=dict(RUN_ENV)))
        await asyncio.sleep(0.5)
        assert docker.running_processes(), "the agent is running in the fake container"
        await asyncio.wait_for(session.stop(), 20)
        for _ in range(50):
            if not docker.running_processes():
                break
            await asyncio.sleep(0.1)
        assert docker.running_processes() == []
        await launcher.close()
    finally:
        acp.TERMINATE_GRACE = 3.0
        acp_engine.CANCEL_GRACE = 3.0


async def test_a_closed_run_starts_nothing_more(served, docker: FakeDocker, worktree: Path):
    launcher = await ContainerLauncher.open(served.client, run_id="run-closed", lease=LEASE,
                                            worktree=worktree, deadline_seconds=60)
    await launcher.close()
    await launcher.close()
    with pytest.raises(EngineHostError):
        await launcher.start_terminal(["true"], env={}, cwd=Path("/work"))
    assert not docker.containers


# ─── what the server runner relies on ────────────────────────────────


async def test_engine_host_answers_its_health_check_only_to_its_secret(served):
    from src.factory.engine_container import EngineHostClient

    assert (await served.client.health())["ok"] is True
    stranger = EngineHostClient(served.url, "not-the-secret-" + "x" * 20)
    try:
        with pytest.raises(EngineHostError) as exc:
            await stranger.health()
        assert exc.value.status == 401
    finally:
        await stranger.aclose()


async def test_a_run_handed_out_again_gets_a_new_container_under_the_same_lease(
        served, docker: FakeDocker, worktree: Path):
    """After a runner restart the same run comes back while engine-host still
    holds its first container (409): that one is removed with the run's lease
    and the container made again, once."""
    first = await ContainerLauncher.open(served.client, run_id="run-again", lease=LEASE,
                                         worktree=worktree, deadline_seconds=60)
    again = await ContainerLauncher.open(served.client, run_id="run-again", lease=LEASE,
                                         worktree=worktree, deadline_seconds=60)
    assert len(docker.containers) == 1
    await again.close()
    await first.close()
    assert not docker.containers


async def test_a_container_held_under_another_lease_is_not_taken_over(
        served, docker: FakeDocker, worktree: Path):
    held = await ContainerLauncher.open(served.client, run_id="run-held", lease=LEASE,
                                        worktree=worktree, deadline_seconds=60)
    with pytest.raises(EngineHostError) as exc:
        await ContainerLauncher.open(served.client, run_id="run-held", lease="M" * 22,
                                     worktree=worktree, deadline_seconds=60)
    assert exc.value.status == 409
    assert len(docker.containers) == 1
    await held.close()


async def test_a_tree_is_spooled_where_the_runner_says(served, worktree: Path, tmp_path: Path,
                                                      monkeypatch):
    from src.factory import engine_container

    spooled: list[object] = []
    real = engine_container.tempfile.TemporaryDirectory

    def recording(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        spooled.append(kwargs.get("dir"))
        return real(*args, **kwargs)

    monkeypatch.setattr(engine_container.tempfile, "TemporaryDirectory", recording)
    spool = tmp_path / "run" / "spool"
    launcher = await ContainerLauncher.open(served.client, run_id="run-spool", lease=LEASE,
                                            worktree=worktree, deadline_seconds=60,
                                            spool_dir=spool)
    try:
        await launcher.copy_out(tmp_path / "out")
    finally:
        await launcher.close()
    assert spooled == [spool, spool]
    assert list(spool.iterdir()) == []
    assert (tmp_path / "out" / "README.md").read_text() == "the original readme\n"
