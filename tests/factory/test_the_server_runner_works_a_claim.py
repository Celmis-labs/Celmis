"""How a server runner turns a bundle into a working tree and the agent's work
into a patch series (src/factory/runner_work.py, design §15.2, §17.2).

Real git through the test SafeGit with only the product's transports (no
``file://``: a bundle is unpacked, not fetched). The git directory is never in
the tree the agent gets; the series is what src/factory/patches.py reads; the
subcommands and options the runner passes are exactly the ones gitops lists
for it; a run's directory goes without following what the agent left in it;
and a bundle is fetched from the instance's one route for it, or not at all.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest

from src.factory import gitops
from src.factory.gitops import RUNNER_OPTIONS
from src.factory.patches import inspect, split_series
from src.factory.protocol import Claim, ModelSource, Placement, Stage
from src.factory.runner_client import RunnerClient
from src.factory.runner_work import (
    CheckoutFailed,
    WorkConfig,
    remove_run_dir,
    run_dir,
    series,
    unpack,
    work_claim,
)
from tests.factory._run_launcher_for_tests import copying_launcher
from tests.factory._safe_git_for_tests import HardenedSafeGit, SubprocessSafeGit

_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.test",
        "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.test"}
RUN = "0b0e5f9c-1d1e-4c1f-9a43-5d1f6c1e2a3b"


def sh(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                          capture_output=True, env=_ENV, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return proc.stdout.decode()


@pytest.fixture
def repo(tmp_path) -> tuple[Path, str, Path]:
    src = tmp_path / "src"
    src.mkdir()
    sh(src, "init", "-q", "-b", "main")
    (src / "README.md").write_text("# app\n")
    (src / "bin").mkdir()
    (src / "bin" / "blob").write_bytes(b"\x00\x01\x02")
    sh(src, "add", "-A")
    sh(src, "commit", "-q", "-m", "base")
    sh(src, "bundle", "create", str(tmp_path / "r.bundle"), "main")
    return src, sh(src, "rev-parse", "HEAD").strip(), tmp_path / "r.bundle"


def _used(git: SubprocessSafeGit) -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for call in git.calls:
        args = call.argv[next(i for i, a in enumerate(call.argv)
                              if a.startswith("--git-dir=")) + 1:]
        if args[0].startswith("--work-tree="):
            args = args[1:]
        sub, rest = args[0], iter(args[1:])
        options = RUNNER_OPTIONS[sub]
        seen = used.setdefault(sub, set())
        for arg in rest:
            if arg.startswith("-"):
                seen.add(arg)
            if arg in options.valued:
                next(rest)
            if arg in options.separators:
                break
    return used


def _runner_flow(tmp_path: Path, repo, git: SubprocessSafeGit, api_git=None) -> None:
    """Unpack, change, series, and the pipeline's own reading of it (with
    the API's git: the runner's does not apply a series)."""
    _src, base, bundle = repo
    git_dir, tree = tmp_path / "run" / "git" / "app", tmp_path / "run" / "tree" / "app"
    unpack(git, bundle, git_dir, tree, base)
    (tree / "README.md").write_text("# app\nmore\n")
    (tree / "bin" / "blob").write_bytes(b"\x00\x09")
    data, commits = series(git, git_dir, tree, base, "the agent's words")
    assert commits == 1
    api_git = api_git or SubprocessSafeGit(extra_protocols=(), role="api")
    changed = {c.path: c.change for c in inspect(data, bare_repo=git_dir, git=api_git)}
    assert changed == {"README.md": "modify", "bin/blob": "modify"}


def test_the_runner_s_git_works_under_the_product_safe_git_s_rules(tmp_path, repo):
    """Every key the product's SafeGit adds (safe.bareRepository=explicit
    among them), no HOME, no file transport, run from the git directory."""
    _runner_flow(tmp_path, repo, HardenedSafeGit())


def test_the_runner_s_git_works_under_the_product_safe_git(tmp_path, repo):
    """The product's own SafeGit, where this build carries it."""
    safe_git = pytest.importorskip("src.repos.safe_git")
    if not hasattr(safe_git, "FactoryGit"):
        pytest.skip("this build's src.repos.safe_git has no FactoryGit")
    _runner_flow(tmp_path, repo, safe_git.FactoryGit("runner"), safe_git.FactoryGit("api"))


@pytest.mark.parametrize("args", [
    ["bundle", "create", "/tmp/anywhere.bundle", "HEAD"],
    ["bundle", "list-heads", "/tmp/x.bundle"],
    ["bundle", "verify", "/tmp/x.bundle", "/tmp/y"],
    ["init", "/tmp/elsewhere"],
    ["init", "--quiet", "--end-of-options", "/tmp/elsewhere"],
    ["init", "--bare", "--quiet"],
    ["fetch", "--quiet", "--", "https://h.test/r", "main"],
    ["ls-remote", "--", "https://h.test/r"],
    ["push", "--porcelain", "--", "https://h.test/r", "a:b"],
])
def test_bundle_and_init_take_only_what_the_runner_passes(args):
    with pytest.raises(ValueError):
        gitops.check_args(args, role="runner")


def test_a_bundle_becomes_a_tree_without_git_in_it_and_a_change_a_series(tmp_path, repo):
    _src, base, bundle = repo
    git = SubprocessSafeGit(extra_protocols=(), role="runner")
    api_git = SubprocessSafeGit(extra_protocols=(), role="api")
    git_dir, tree = tmp_path / "run" / "git" / "app", tmp_path / "run" / "tree" / "app"
    unpack(git, bundle, git_dir, tree, base)
    assert (tree / "README.md").read_text() == "# app\n"
    assert not (tree / ".git").exists()
    assert not any(p.name == ".git" for p in tree.rglob("*"))

    assert series(git, git_dir, tree, base, "nothing") == (b"", 0)
    (tree / "README.md").write_text("# app\nmore\n")
    (tree / "bin" / "blob").write_bytes(b"\x00\x09")
    (tree / "new.txt").write_text("new\n")
    data, commits = series(git, git_dir, tree, base, "the agent's words")
    assert commits == 1 and len(split_series(data)) == 1
    changed = {c.path: (c.change, c.binary)
               for c in inspect(data, bare_repo=git_dir, git=api_git)}
    assert changed == {"README.md": ("modify", False), "bin/blob": ("modify", True),
                       "new.txt": ("create", False)}
    # The options the runner passes are exactly the ones its own table lists
    # (gitops.RUNNER_OPTIONS): nothing listed goes unused, nothing used goes
    # unlisted.
    used = _used(git)
    listed = {sub: {*o.flags, *o.valued, *o.separators} for sub, o in RUNNER_OPTIONS.items()}
    assert used == listed


def test_a_bundle_without_the_base_commit_is_refused(tmp_path, repo):
    _src, _base, bundle = repo
    with pytest.raises(CheckoutFailed, match="base commit"):
        unpack(SubprocessSafeGit(extra_protocols=(), role="runner"), bundle, tmp_path / "g",
               tmp_path / "t",
               "f" * 40)
    with pytest.raises(CheckoutFailed):
        (tmp_path / "junk").write_bytes(b"not a bundle")
        unpack(SubprocessSafeGit(extra_protocols=(), role="runner"), tmp_path / "junk",
               tmp_path / "g2",
               tmp_path / "t2", "f" * 40)


def test_the_run_directory_goes_without_following_what_the_agent_left(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    path = run_dir(work, RUN)
    (path / "tree" / "locked").mkdir(parents=True)
    (path / "tree" / "locked" / "f").write_text("x")
    (path / "tree" / "link").symlink_to(outside)
    (path / "tree" / "locked").chmod(0o000)
    remove_run_dir(work, path)
    assert not path.exists()
    assert (outside / "keep.txt").read_text() == "keep"
    # Only a run's own directory, a direct child of the work directory.
    remove_run_dir(work, outside)
    assert outside.exists()
    with pytest.raises(ValueError):
        run_dir(work, "../outside")


async def test_a_bundle_is_fetched_from_the_instance_s_route_only(tmp_path, repo):
    _src, base, _bundle = repo
    requests: list[tuple[str, str]] = []
    reported: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path.endswith("/result"):
            reported.update(json.loads(request.content))
            return httpx.Response(200, json={"run_id": RUN, "status": "error"})
        if request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json={"action": "continue", "message": ""})
        if request.url.path.endswith("/events"):
            body = json.loads(request.content)
            return httpx.Response(200, json={"stored_through": body["events"][-1]["seq"]})
        return httpx.Response(200, json={"sha256": "0" * 64, "bytes": 0})

    claim = Claim(run_id=RUN, lease="L" * 32, task_id="t", placement=Placement.SERVER,
                  stage=Stage.PLAN, engine="opencode", model_source=ModelSource.API_KEY,
                  repos=[{"slug": "app", "base_sha": base,
                          "bundle_url": "https://elsewhere.example/bundle"}],
                  title="t", budget_usd=0, deadline_seconds=60)
    state = tmp_path / "state"
    state.mkdir()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api")
    client = RunnerClient("http://api", "cfr_x", state_dir=state, http=http)
    previous = gitops.set_safe_git(SubprocessSafeGit(extra_protocols=(), role="runner"))
    try:
        work = tmp_path / "work"
        work.mkdir()
        status = await work_claim(client, claim, WorkConfig(work_dir=work, heartbeat_seconds=60,
                                                            launcher=copying_launcher()))
    finally:
        gitops.set_safe_git(previous)
    assert status == "error"
    assert reported["outcome"] == "error" and "served from" in reported["summary"]
    assert not any("elsewhere" in path or "/bundles/" in path for _m, path in requests)
    assert list(work.iterdir()) == []


# ─── a run the API or the instance gets in the way of ────────────────

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_runner_agent.py"


def _fake_engine(scenario: str):
    import sys

    from src.factory.acp_engine import AcpEngine
    from src.factory.engines import EngineSpec, Launch
    from src.factory.runner_work import server_permissions

    spec = EngineSpec(name="opencode", title="Fake agent",
                      launch={Placement.LOCAL: Launch.ACP, Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE), scenario))
    return lambda _claim, launcher: AcpEngine(spec, permissions=server_permissions(),
                                              launcher=launcher)


class _Api:
    """A scripted runner API for one claim: the bundle, heartbeats, events,
    uploads and the result, each answer replaceable."""

    def __init__(self, bundle_bytes: bytes, **answers) -> None:  # noqa: ANN003
        self.bundle = bundle_bytes
        self.answers = answers
        self.calls: list[str] = []
        self.result: dict | None = None
        self.puts = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        kind = ("bundle" if "/bundles/" in path else "patch" if "/patches/" in path
                else path.rsplit("/", 1)[-1])
        self.calls.append(kind)
        if kind in self.answers:
            answer = self.answers[kind]
            answer = answer(request) if callable(answer) else answer
            if answer is not None:
                return answer
        if kind == "bundle":
            return httpx.Response(200, content=self.bundle)
        if kind == "heartbeat":
            return httpx.Response(200, json={"action": "continue", "message": ""})
        if kind == "events":
            body = json.loads(request.content)
            return httpx.Response(200, json={"stored_through": body["events"][-1]["seq"]})
        if kind in ("patch", "transcript"):
            import hashlib

            return httpx.Response(200, json={"sha256": hashlib.sha256(request.content)
                                             .hexdigest(), "bytes": len(request.content)})
        if kind == "result":
            self.result = json.loads(request.content)
            return httpx.Response(200, json={"run_id": RUN, "status": self.result["outcome"]})
        return httpx.Response(404)


async def _work(tmp_path: Path, repo, api: _Api, scenario: str, *, stage: Stage = Stage.PLAN,
                stopping: bool = False, deadline: int = 60, launcher=None, made=None,  # noqa: ANN001
                engine: str = "opencode"):
    from src.factory.engine_registry import ModelEndpoint
    from src.factory.run_files import bundle_route

    _src, base, _bundle = repo
    claim = Claim(run_id=RUN, lease="L" * 32, task_id="t", placement=Placement.SERVER,
                  stage=stage, engine=engine, model_source=ModelSource.API_KEY,
                  repos=[{"slug": "app", "base_sha": base, "bundle_url": bundle_route(RUN, "app")}],
                  title="t", budget_usd=0, deadline_seconds=deadline,
                  **({"plan": "p", "plan_sha256": __import__("hashlib").sha256(b"p").hexdigest(),
                      "allowed_paths": ["**"], "snapshot_hash": "c" * 64,
                      "branch": "celmis/KEY-1-a1"}
                     if stage is Stage.IMPLEMENT else {}))
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    http = httpx.AsyncClient(transport=httpx.MockTransport(api), base_url="http://api")
    client = RunnerClient("http://api", "cfr_x", state_dir=state, http=http, retry=(0, 0))
    cfg = WorkConfig(work_dir=work, heartbeat_seconds=0.1, engine=_fake_engine(scenario),
                     launcher=launcher or copying_launcher(made),
                     model_endpoint=lambda _c: ModelEndpoint("http://127.0.0.1:9", "sk-run", "m-1"),
                     env_source={"PATH": os.environ.get("PATH", "")},
                     git=SubprocessSafeGit(extra_protocols=(), role="runner"))
    if stopping:
        cfg.stopping.set()
    return await work_claim(client, claim, cfg), work


async def test_a_series_the_api_will_not_take_ends_the_run_as_an_error(tmp_path, repo):
    api = _Api(repo[2].read_bytes(),
               patch=httpx.Response(413, json={"detail": "request body too large"}))
    status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, "implement", stage=Stage.IMPLEMENT), 30)
    assert status == "error"
    assert api.result["outcome"] == "error"
    assert "did not reach the instance" in api.result["summary"]
    assert api.calls.count("patch") == 1          # a 413 is not sent again
    assert list(work.iterdir()) == []


async def test_a_series_upload_whose_answer_was_lost_is_sent_again(tmp_path, repo):
    lost = {"n": 0}

    def patch(_request: httpx.Request) -> httpx.Response | None:
        lost["n"] += 1
        if lost["n"] == 1:
            raise httpx.ReadError("the answer was lost on the way")
        return None

    api = _Api(repo[2].read_bytes(), patch=patch)
    status, _work_dir = await asyncio.wait_for(
        _work(tmp_path, repo, api, "implement", stage=Stage.IMPLEMENT), 30)
    assert status == "complete", api.result
    assert api.calls.count("patch") == 2 and len(api.result["patches"]) == 1


async def test_a_bundle_the_api_cannot_send_ends_the_run_as_an_error(tmp_path, repo):
    def bundle(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the instance is gone")

    api = _Api(repo[2].read_bytes(), bundle=bundle)
    status, work = await asyncio.wait_for(_work(tmp_path, repo, api, "plan"), 30)
    assert status == "error" and "no bundle" in api.result["summary"]
    assert list(work.iterdir()) == []


async def test_a_runner_revoked_mid_run_stops_the_engine_and_cleans_up(tmp_path, repo):
    from src.factory.runner_client import RunnerRefused

    api = _Api(repo[2].read_bytes(),
               heartbeat=httpx.Response(401, json={"detail": "the runner was revoked"}))
    with pytest.raises(RunnerRefused):
        # The agent waits for ever: only the stop the heartbeat makes ends it.
        await asyncio.wait_for(_work(tmp_path, repo, api, "hang"), 20)
    assert list((tmp_path / "work").iterdir()) == []
    assert api.result is None


async def test_a_stopped_runner_reports_within_its_budget(tmp_path, repo, monkeypatch):
    from src.factory import runner_work

    monkeypatch.setattr(runner_work, "STOP_REPORT_SECONDS", 1.0)
    api = _Api(repo[2].read_bytes(), events=httpx.Response(503),
               transcript=httpx.Response(503), result=httpx.Response(503))
    loop = asyncio.get_running_loop()
    started = loop.time()
    status, work = await asyncio.wait_for(_work(tmp_path, repo, api, "hang", stopping=True), 15)
    assert status is None
    assert loop.time() - started < 8
    assert list(work.iterdir()) == []


async def test_an_implementation_the_instance_stops_hands_back_its_work_so_far(tmp_path, repo):
    """The instance asks the run to stop (a person's access ended, the factory
    was switched off): the series of what the agent wrote goes back with the
    cancelled result, to be pushed (src/ee/factory/winddown.py)."""
    from tests.factory._run_launcher_for_tests import CopyingLauncher

    made: list[CopyingLauncher] = []
    bodies: list[bytes] = []

    def written() -> bool:
        readme = made[0].volume / "README.md" if made else None
        return readme is not None and readme.exists() and "half done" in readme.read_text()

    def patch(request: httpx.Request) -> None:
        bodies.append(request.content)

    api = _Api(repo[2].read_bytes(), patch=patch, heartbeat=lambda _r: (
        httpx.Response(200, json={"action": "stop", "message": "factory access ended"})
        if written() else None))
    status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, "write-then-hang", stage=Stage.IMPLEMENT, made=made), 30)
    assert status == "cancelled"
    assert api.result["outcome"] == "cancelled"
    assert api.result["summary"] == "factory access ended"
    [patch_file] = api.result["patches"]
    assert patch_file["repo_slug"] == "app" and patch_file["commits"] == 1
    [body] = bodies
    assert b"half done" in body
    assert list(work.iterdir()) == []


async def test_a_run_the_runner_itself_stops_hands_back_nothing(tmp_path, repo):
    """Its own stops (the process told to stop, the deadline, the budget) are
    not the instance's: no series is made for them."""
    api = _Api(repo[2].read_bytes())
    await asyncio.wait_for(_work(tmp_path, repo, api, "write-then-hang", stage=Stage.IMPLEMENT,
                                 stopping=True), 30)
    assert api.result["outcome"] == "cancelled" and api.result["patches"] == []
    assert "patch" not in api.calls


async def test_an_agent_asking_to_run_a_command_is_refused_without_waiting(tmp_path, repo):
    api = _Api(repo[2].read_bytes())
    status, _work_dir = await asyncio.wait_for(_work(tmp_path, repo, api, "ask"), 20)
    assert status == "complete"
    assert api.result["summary"] == "answer: no"


async def test_the_result_is_the_agent_s_last_words_not_what_it_said_before_a_tool(
        tmp_path, repo):
    api = _Api(repo[2].read_bytes())
    status, _work_dir = await asyncio.wait_for(_work(tmp_path, repo, api, "preamble"), 20)
    assert status == "complete"
    assert api.result["summary"] == "# Plan\n\nRetry the fetch twice."


@pytest.mark.parametrize("read_only", [False, True])
def test_the_server_policy_never_leaves_a_request_for_a_person(read_only):
    from src.factory.acp_engine import PermissionAsk
    from src.factory.engine_launch import LocalLauncher
    from src.factory.runner_work import _default_engine, server_permissions

    policy = server_permissions()
    kinds = ("read", "edit", "delete", "move", "search", "execute", "think", "fetch",
             "switch_mode", "other", "")
    for kind in kinds:
        for inside, paths in ((True, ()), (True, ("a.py",)), (False, ("/etc/passwd",))):
            ask = PermissionAsk(tool_call_id="t", title=kind, kind=kind, paths=paths,
                                inside=inside, read_only=read_only, options=())
            decision = policy(ask)
            assert decision in ("allow", "deny"), (kind, inside)
            if kind in ("execute", "fetch", "other", "switch_mode", "") or not inside:
                assert decision == "deny", kind
    claim = Claim(run_id=RUN, lease="L" * 32, task_id="t", placement=Placement.SERVER,
                  stage=Stage.PLAN, engine="opencode", model_source=ModelSource.API_KEY,
                  repos=[{"slug": "app", "base_sha": "a" * 40, "bundle_url": "/x"}],
                  title="t", budget_usd=0, deadline_seconds=60)
    ask = PermissionAsk(tool_call_id="t", title="x", kind="execute", paths=(), inside=True,
                        read_only=False, options=())
    engine = _default_engine(claim, LocalLauncher())
    assert engine.permissions(ask) == "deny"


async def test_a_person_s_message_is_not_taken_as_an_answer_on_the_server(tmp_path):
    from src.factory.runner_work import _Run

    class Session:
        async def answer(self, _text: str) -> None:
            raise AssertionError("a steer reached the engine")

    claim = Claim(run_id=RUN, lease="L" * 32, task_id="t", placement=Placement.SERVER,
                  stage=Stage.PLAN, engine="opencode", model_source=ModelSource.API_KEY,
                  repos=[{"slug": "app", "base_sha": "a" * 40, "bundle_url": "/x"}],
                  title="t", budget_usd=0, deadline_seconds=60)
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(500)),
                             base_url="http://api")
    run = _Run(RunnerClient("http://api", "cfr_x", state_dir=tmp_path, http=http), claim,
               WorkConfig(work_dir=tmp_path, git=SubprocessSafeGit(role="runner"),
                          launcher=copying_launcher()))
    run.session = Session()
    await run.steer("yes")


# ─── the engine runs where its launcher puts it ──────────────────────


async def test_the_series_is_built_from_the_tree_copied_out_of_the_engine(tmp_path, repo):
    """The agent writes in its launcher's copy (the engine container's
    volume), never in the runner's tree: what the series holds is what
    ``copy_out`` handed back, and the launcher is closed at the end."""
    from tests.factory._run_launcher_for_tests import CopyingLauncher

    made: list[CopyingLauncher] = []
    inner = copying_launcher(made)

    async def launcher(claim, tree, spool):  # noqa: ANN001, ANN202
        opened = await inner(claim, tree, spool)
        # Only the container's side: the runner's own tree never sees it.
        (opened.volume / "from-the-container.txt").write_text("only in the volume\n")
        return opened

    api = _Api(repo[2].read_bytes())
    status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, "implement", stage=Stage.IMPLEMENT, launcher=launcher), 30)
    assert status == "complete", api.result
    [launched] = made
    assert launched.given == work / RUN / "tree" / "app"
    assert launched.spool == work / RUN / "spool"
    assert launched.copied_out == [work / RUN / "out"]
    assert launched.closed == 1
    [patch] = api.result["patches"]
    assert patch["repo_slug"] == "app"
    assert list(work.iterdir()) == []


async def test_a_series_carries_what_only_the_engine_s_copy_holds(tmp_path, repo):
    from tests.factory._run_launcher_for_tests import CopyingLauncher

    made: list[CopyingLauncher] = []
    inner = copying_launcher(made)
    bodies: list[bytes] = []

    async def launcher(claim, tree, spool):  # noqa: ANN001, ANN202
        opened = await inner(claim, tree, spool)
        (opened.volume / "from-the-container.txt").write_text("only in the volume\n")
        return opened

    def patch(request: httpx.Request) -> None:
        bodies.append(request.content)

    api = _Api(repo[2].read_bytes(), patch=patch)
    status, _work_dir = await asyncio.wait_for(
        _work(tmp_path, repo, api, "implement", stage=Stage.IMPLEMENT, launcher=launcher), 30)
    assert status == "complete", api.result
    [body] = bodies
    assert b"from-the-container.txt" in body and b"hello, world" in body
    assert b"outside.txt" not in body


@pytest.mark.parametrize("ending", ["stopped by the instance", "past its deadline", "done"])
async def test_the_launcher_is_closed_however_the_run_ends(tmp_path, repo, monkeypatch, ending):
    from src.factory import runner_work
    from tests.factory._run_launcher_for_tests import CopyingLauncher

    made: list[CopyingLauncher] = []
    answers = {}
    scenario = "hang"
    if ending == "stopped by the instance":
        # Once the engine runs in its container (a stop before that never makes one).
        answers["heartbeat"] = lambda _r: (
            httpx.Response(200, json={"action": "stop", "message": "x"}) if made else None)
    elif ending == "past its deadline":
        real_timeout = asyncio.timeout
        monkeypatch.setattr(runner_work.asyncio, "timeout",
                            lambda s: real_timeout(1.5 if s == 60 else s))
    else:
        scenario = "plan"
    api = _Api(repo[2].read_bytes(), **answers)
    _status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, scenario, made=made), 30)
    [launched] = made
    assert launched.closed == 1
    assert list(work.iterdir()) == []


async def test_a_launcher_that_cannot_be_made_ends_the_run_as_an_error(tmp_path, repo):
    from src.factory.engine_container import EngineHostError

    async def launcher(claim, tree, spool):  # noqa: ANN001, ANN202
        raise EngineHostError("engine-host answered 429: engine-host holds as many runs", 429)

    api = _Api(repo[2].read_bytes())
    status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, "plan", launcher=launcher), 30)
    assert status == "error"
    assert "EngineHostError" in api.result["summary"]
    assert list(work.iterdir()) == []


async def test_a_tree_that_cannot_be_copied_out_ends_the_run_as_an_error(tmp_path, repo):
    from src.factory.worktree_tar import UnsafeArchive
    from tests.factory._run_launcher_for_tests import CopyingLauncher

    made: list[CopyingLauncher] = []
    inner = copying_launcher(made)

    async def launcher(claim, tree, spool):  # noqa: ANN001, ANN202
        opened = await inner(claim, tree, spool)

        async def refused(dest: Path):  # noqa: ANN202
            raise UnsafeArchive("a member outside work/: '../x'")

        opened.copy_out = refused
        return opened

    api = _Api(repo[2].read_bytes())
    status, _work_dir = await asyncio.wait_for(
        _work(tmp_path, repo, api, "implement", stage=Stage.IMPLEMENT, launcher=launcher), 30)
    assert status == "error" and "outside work/" in api.result["summary"]
    assert "patch" not in api.calls
    assert made[0].closed == 1


async def test_an_engine_set_up_with_files_in_its_home_is_not_started_on_the_server(
        tmp_path, repo):
    """Only the environment crosses into the engine's container: a file under
    the runner's HOME would never reach it (and would put the key on disk)."""
    made: list = []
    api = _Api(repo[2].read_bytes())
    status, work = await asyncio.wait_for(
        _work(tmp_path, repo, api, "plan", engine="codex", made=made), 30)
    assert status == "error"
    assert "files in its HOME" in api.result["summary"]
    assert made == []
    assert list(work.iterdir()) == []


def test_the_model_endpoint_is_the_one_the_claim_carries():
    from src.factory.runner_work import endpoint_from_claim

    common = dict(run_id=RUN, lease="L" * 32, task_id="t", placement=Placement.SERVER,
                  stage=Stage.PLAN, engine="claude-code", model_source=ModelSource.API_KEY,
                  repos=[{"slug": "app", "base_sha": "a" * 40, "bundle_url": "/x"}],
                  title="t", budget_usd=1, deadline_seconds=60)
    key = "sk-celmis-run-" + "k" * 43
    claim = Claim(**common, model_base_url="http://factory-forwarder:4100", model_key=key,
                  model="claude-sonnet-5--celmis-run-x")
    endpoint = endpoint_from_claim(claim)
    assert (endpoint.root, endpoint.key, endpoint.model) == (
        "http://factory-forwarder:4100", key, "claude-sonnet-5--celmis-run-x")
    assert endpoint_from_claim(Claim(**common)) is None


def test_an_empty_file_the_agent_left_outside_the_plan_is_left_out(tmp_path, repo):
    """Scratch the agent made to run a check, empty and outside the plan's
    boundary, is not part of its change; an empty file inside it is."""
    _src, base, bundle = repo
    git = SubprocessSafeGit(extra_protocols=(), role="runner")
    api_git = SubprocessSafeGit(extra_protocols=(), role="api")
    git_dir, tree = tmp_path / "run" / "git" / "app", tmp_path / "run" / "tree" / "app"
    unpack(git, bundle, git_dir, tree, base)
    (tree / "README.md").write_text("# app\nmore\n")
    (tree / "companion").mkdir()
    (tree / "companion" / "_check_scripts.py").write_bytes(b"")
    (tree / "pkg").mkdir()
    (tree / "pkg" / "__init__.py").write_bytes(b"")
    left_out: list[str] = []
    data, commits = series(git, git_dir, tree, base, "words", ["README.md", "pkg/*"], left_out)
    assert commits == 1 and left_out == ["companion/_check_scripts.py"]
    changed = {c.path for c in inspect(data, bare_repo=git_dir, git=api_git)}
    assert changed == {"README.md", "pkg/__init__.py"}
    # Without a plan's boundary nothing is left out.
    (tree / "companion" / "_check_scripts.py").write_bytes(b"")
    data, _ = series(git, git_dir, tree, base, "words")
    assert "companion/_check_scripts.py" in {
        c.path for c in inspect(data, bare_repo=git_dir, git=api_git)}
