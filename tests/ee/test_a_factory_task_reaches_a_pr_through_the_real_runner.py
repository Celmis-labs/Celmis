# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A factory task reaches a merged PR through the real runner (design §4, §17).

Every part that runs in production runs here, with only what lies outside
the process faked:

* the API: the real routes over ASGI (``pipeline_world``: a factory licence,
  the switch on, the pipeline's result hook registered as its worker does);
* the pipeline: ``tick`` and ``poll`` as the worker calls them, with the
  API's factory git (SafeGit, role "api") and a local bare origin;
* the runner: ``serve(once=True)`` of src/factory/runner.py, its client, its
  work, with the runner's factory git (role "runner") and no database URL or
  credential key in its environment;
* engine-host: src/engine_host on a loopback port in this process, against
  the fake Docker of tests/engine_host (an exec is a local process in the
  run volume's directory), reached through ContainerLauncher as the runner
  reaches it in compose;
* the engine: claude-code's server set-up (the env the forwarder and the run
  key go into) around a fake ACP agent (tests/fixtures/acp/fake_runner_agent.py);
* LiteLLM and the git host: the fakes of tests/llm/litellm_fake.py and
  tests/ee/factory_pipeline_support.py.

The path: a task typed in by hand → its plan run claimed by the runner, the
plan asked for in the plan format and written with its ``## Files`` → the
plan approved by its sha → the implementation run, the agent's change copied
out of its container and uploaded as a series → bot commits on the Celmis
ref → the diff approved → a draft PR and the Celmis review → merged.

All along, the run key the API minted reaches the engine's exec environment
and nothing else: not the container's own configuration, not an event, a
result, a transcript or a log line. And with the factory switched off the
same runner is told there is no runner API, and stops.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ee.factory import pipeline
from src.engine_host.app import create_app
from src.engine_host.config import EngineHostConfig
from src.engine_host.docker import DockerApi
from src.factory import run_files
from src.factory.acp_engine import AcpEngine
from src.factory.engine_container import EngineHostClient
from src.factory.engine_image import CLAUDE_CODE_SESSION_META
from src.factory.engines import EngineSpec, Launch
from src.factory.protocol import PLAN_FORMAT, PatchFile, Placement
from src.factory.runner import container_launcher, serve, settings_from_env
from src.factory.runner_client import NO_RUNNER_API, RunnerRefused
from src.factory.runner_work import WorkConfig, server_permissions
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    PLAN,
    artifact,
    decide,
    new_task,
    pipeline_world,
    poll,
    remote_refs,
    runs,
    set_policy,
    sh,
    task,
    tick,
)
from tests.ee.factory_runner_support import FORWARDER, runner_world, server_runner
from tests.engine_host.fake_docker import FakeDocker
from tests.factory._safe_git_for_tests import SubprocessSafeGit

FAKE_AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_runner_agent.py"
SECRET = "e" * 40
IMAGE = "celmis-engine:test"


@dataclasses.dataclass
class EngineHost:
    docker: FakeDocker
    app: object
    client: EngineHostClient
    #: Every container spec engine-host asked Docker for (the fake forgets a
    #: container when it is removed).
    created: list[dict]


@contextlib.asynccontextmanager
async def engine_host(tmp_path: Path) -> AsyncIterator[EngineHost]:
    """engine-host on a loopback port, as the runner reaches it in compose
    (the exec streams need a real connection, not ASGI)."""
    root = tmp_path / "docker"
    root.mkdir()
    docker = FakeDocker(root=root)
    created: list[dict] = []
    handle = docker._handle

    def recording(request):  # noqa: ANN001, ANN202
        if request.method == "POST" and request.url.path.endswith("/containers/create"):
            created.append(json.loads(request.content))
        return handle(request)

    docker._handle = recording
    cfg = EngineHostConfig(image=IMAGE, max_runs=3)
    app = create_app(cfg, DockerApi(cfg, transport=docker.transport(), hijacker=docker.hijack),
                     SECRET, sweep_every=3600)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                                           lifespan="on", access_log=False))
    serving = asyncio.create_task(server.serve())
    for _ in range(500):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started, "engine-host did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    client = EngineHostClient(f"http://127.0.0.1:{port}", SECRET)
    try:
        yield EngineHost(docker, app, client, created)
    finally:
        await client.aclose()
        server.should_exit = True
        await asyncio.wait_for(serving, 30)


def _runner_env(tmp_path: Path, token: str) -> dict[str, str]:
    secrets = tmp_path / "runner-secrets"
    secrets.mkdir(mode=0o700, parents=True, exist_ok=True)
    token_file = secrets / "token"
    token_file.write_text(token + "\n")
    token_file.chmod(0o600)
    return {"CELMIS_RUNNER_URL": "http://t", "CELMIS_RUNNER_TOKEN_FILE": str(token_file),
            "CELMIS_RUNNER_STATE_DIR": str(tmp_path / "runner-state"),
            "CELMIS_RUNNER_WORK_DIR": str(tmp_path / "runner-work"),
            "CELMIS_RUNNER_ENGINES": "claude-code", "PATH": os.environ.get("PATH", "")}


def _claude_code(scenario: str):
    """Claude Code as the server starts it (ACP, its session meta, the
    server's permissions), its adapter replaced by the fake agent."""
    spec = EngineSpec(name="claude-code", title="Claude Code (fake adapter)",
                      launch={Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE_AGENT), scenario, PLAN_FORMAT))
    return lambda _claim, launcher: AcpEngine(spec, launcher=launcher,
                                              permissions=server_permissions(),
                                              session_meta=CLAUDE_CODE_SESSION_META)


async def _serve(w, tmp_path: Path, monkeypatch, host: EngineHost | None, token: str,
                 scenario: str) -> None:
    """One claim of the real runner, through engine-host, in an environment
    with no database URL and no credential key: the runner's own, and this
    process's while the runner works (the API in this process gets them back
    afterwards)."""
    env = _runner_env(tmp_path, token)
    settings = dataclasses.replace(settings_from_env(env), claim_wait=0)
    launcher = container_launcher(host.client) if host is not None else _no_engine_host
    work = WorkConfig(work_dir=settings.work_dir, launcher=launcher, engine=_claude_code(scenario),
                      env_source=env, git=SubprocessSafeGit(extra_protocols=(), role="runner"),
                      heartbeat_seconds=0.2)
    with monkeypatch.context() as mp:
        mp.delenv("DATABASE_URL", raising=False)
        mp.delenv("CREDENTIAL_MASTER_KEY", raising=False)
        async with AsyncClient(transport=ASGITransport(app=w.app), base_url="http://t") as http:
            await asyncio.wait_for(serve(settings, cfg=work, http=http, once=True), 120)


async def _no_engine_host(*_args):  # noqa: ANN002, ANN202
    raise AssertionError("a run was worked although the instance serves no runner API")


def _minted(w) -> list[str]:
    return [c.body["key"] for c in w.litellm.calls("/key/generate")]


def _exec_env(docker: FakeDocker) -> list[dict[str, str]]:
    """The environment of every exec engine-host asked Docker for."""
    return [dict(item.split("=", 1) for item in ex.spec.get("Env") or [])
            for ex in docker.execs.values()]


def _agent_exec_env(docker: FakeDocker) -> dict[str, str]:
    [env] = [e for e in _exec_env(docker) if "ANTHROPIC_BASE_URL" in e]
    return env


async def _gone(w) -> None:
    """The run's LiteLLM key is deleted once its result is in."""
    for _ in range(100):
        if not w.litellm.live_aliases():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"run keys still live: {w.litellm.live_aliases()}")


def _transcripts(w) -> str:
    from src.db.models import AgentSessionEvent, FactoryRun

    with Session(w.engine) as s:
        events = [r.data for r in s.scalars(select(AgentSessionEvent))]
        results = [r.result for r in s.scalars(select(FactoryRun))]
    return json.dumps(events) + json.dumps(results)


async def test_a_task_reaches_a_merged_pr_through_the_runner_and_engine_host(
        tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    async with pipeline_world(tmp_path, monkeypatch) as w, engine_host(tmp_path) as host:
        # 1. The task, and its plan run.
        task_id = await new_task(w)
        tick(w)
        [plan_run] = runs(w, task_id)
        assert (plan_run.stage, plan_run.placement, plan_run.status, plan_run.engine) == (
            "plan", "server", "pending", "claude-code")
        assert plan_run.budget_usd == 5.0

        # 2. The runner works the plan in a container engine-host made for it.
        await _serve(w, tmp_path / "plan", monkeypatch, host, w.runner_token, "pipeline-plan")
        [key] = _minted(w)
        assert key.startswith("sk-celmis-run-")
        [container] = host.created
        assert container["Env"] == []               # nothing secret in its configuration
        assert host.docker.containers == {}          # and it went with the run
        agent_env = _agent_exec_env(host.docker)
        model = agent_env["ANTHROPIC_MODEL"]
        assert agent_env["ANTHROPIC_BASE_URL"] == FORWARDER
        assert agent_env["ANTHROPIC_API_KEY"] == key
        assert model.endswith(f"--celmis-run-{plan_run.id}")
        assert "MCP_JWT_SECRET" not in agent_env and "HOME" not in agent_env
        assert not [v for v in agent_env.values() if "cfr_" in v]
        assert "DATABASE_URL" not in agent_env and "CREDENTIAL_MASTER_KEY" not in agent_env
        # Only the agent's exec carries the key.
        assert [e for e in _exec_env(host.docker) if key in e.values()] == [agent_env]
        assert host.app.state.registry.runs == {}   # the container went with the run
        await _gone(w)

        assert task(w, task_id).status == "awaiting_plan_approval"   # the result hook ran
        plan = artifact(w, task_id, "plan")
        assert plan.content.strip() == PLAN.strip()    # asked for in the plan format
        assert plan.structured["allowed_paths"] == ["app.py", "tests/test_app.py"]

        # 3. The plan is approved: the implementation run, with a key of its own.
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "implementing"
        [impl] = [x for x in runs(w, task_id) if x.stage == "implement"]
        assert impl.status == "pending"
        assert impl.claim_spec["allowed_paths"] == ["app.py", "tests/test_app.py"]

        # 4. The runner works it: the change comes back out of the container
        # and goes up as a series.
        await _serve(w, tmp_path / "implement", monkeypatch, host, w.runner_token,
                     "pipeline-implement")
        first, second = _minted(w)
        assert first == key and second != key and second.startswith("sk-celmis-run-")
        [impl] = [x for x in runs(w, task_id) if x.stage == "implement"]
        assert impl.status == "complete", impl.status_reason
        [reported] = impl.result["patches"]
        patch = PatchFile.model_validate(reported)
        assert (patch.repo_slug, patch.commits) == (A_REPO, 1)
        assert run_files.sha256(impl.id, f"patch/{A_REPO}") == patch.sha256
        assert host.app.state.registry.runs == {}
        await _gone(w)

        # 5. The pipeline turns the series into bot commits on the Celmis ref.
        tick(w)
        assert task(w, task_id).status == "awaiting_diff_review"
        task_key = pipeline.task_key(task(w, task_id))
        refs = remote_refs(w)
        head = refs[f"refs/celmis/{task_key}-a1"]
        assert refs["refs/heads/main"] == w.base_sha
        author = sh(w.origin, "log", "-1", "--format=%an <%ae>%n%B", head)
        assert "Celmis" in author and "Agent-Run: " in author
        assert sh(w.origin, "show", f"{head}:app.py") == "def fetch():\n    return 2\n"
        changed = sh(w.origin, "diff", "--name-only", w.base_sha, head).split()
        assert changed == ["app.py"]
        diff = artifact(w, task_id, "diff")
        assert "+    return 2" in diff.content
        assert w.hosting.pulls == []

        # 6. The diff is approved: a draft PR and the Celmis review.
        r = await decide(w, task_id, "diff", "approve", sha256=diff.sha256)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pr_open"
        [pull] = w.hosting.pulls
        assert (pull["head"], pull["base"]) == (f"celmis/{task_key}-a1", "main")
        assert w.hosting.reviews == [1]
        [impl] = [x for x in runs(w, task_id) if x.stage == "implement"]
        assert impl.pr_url.endswith("/pull/1")
        assert artifact(w, task_id, "pr") is not None

        # 7. The PR merges.
        w.hosting.states[1] = "merged"
        assert poll(w) == [task_id]
        assert task(w, task_id).status == "merged"

        # The run keys reached the agent's exec environment and nowhere else.
        stored = _transcripts(w)
        for minted in (first, second):
            assert minted not in stored
            assert minted not in caplog.text
            for run_id in (plan_run.id, impl.id):
                transcript = run_files.read(run_id, "transcript") or b""
                assert minted.encode() not in transcript


async def test_a_change_to_ci_and_gitattributes_waits_for_a_person_before_any_push(
        tmp_path, monkeypatch):
    """The same real runner and engine-host, with an agent that also writes
    .github/workflows/ci.yml and .gitattributes: nothing reaches the git host
    until a person approves those paths by the held artifact's sha256."""
    async with pipeline_world(tmp_path, monkeypatch) as w, engine_host(tmp_path) as host:
        task_id = await new_task(w)
        tick(w)
        await _serve(w, tmp_path / "plan", monkeypatch, host, w.runner_token, "pipeline-plan")
        plan = artifact(w, task_id, "plan")
        assert (await decide(w, task_id, "plan", "approve",
                             sha256=plan.sha256)).status_code == 200
        await _serve(w, tmp_path / "implement", monkeypatch, host, w.runner_token, "protected")
        [impl] = [x for x in runs(w, task_id) if x.stage == "implement"]
        assert impl.status == "complete", impl.status_reason

        tick(w)
        assert task(w, task_id).status == "awaiting_patch_approval"
        assert not [r for r in remote_refs(w) if r.startswith("refs/celmis/")]
        held = artifact(w, task_id, "protected")
        assert ".github/workflows/ci.yml" in held.content
        assert ".gitattributes" in held.content
        assert w.hosting.pulls == []

        r = await decide(w, task_id, "patches", "approve", sha256=held.sha256)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "awaiting_diff_review"
        task_key = pipeline.task_key(task(w, task_id))
        head = remote_refs(w)[f"refs/celmis/{task_key}-a1"]
        changed = sorted(sh(w.origin, "diff", "--name-only", w.base_sha, head).split())
        assert changed == [".gitattributes", ".github/workflows/ci.yml", "app.py"]

        diff = artifact(w, task_id, "diff")
        r = await decide(w, task_id, "diff", "approve", sha256=diff.sha256)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pr_open"
        [pull] = w.hosting.pulls
        assert pull["head"] == f"celmis/{task_key}-a1"


async def test_with_the_factory_off_the_runner_is_told_there_is_no_runner_api(
        tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch, factory=False) as w:
        _runner_id, token = server_runner(w)
        r = await w.client.post("/api/factory/runner/claim?wait=0", json={
            "engines": ["claude-code"], "nonce": "n" * 16})
        assert r.status_code == 404
        with pytest.raises(RunnerRefused, match="CELMIS_FACTORY_ENABLED") as refused:
            await _serve(w, tmp_path, monkeypatch, None, token, "pipeline-plan")
        assert str(refused.value) == NO_RUNNER_API
        assert _minted(w) == []
        from src.ee.factory import runner_service

        assert runner_service._RESULT_HOOKS == []


async def test_the_checks_run_on_the_applied_commit_in_a_checks_container(tmp_path, monkeypatch):
    """The policy's verify commands, after the series became bot commits:
    a VERIFY run the real runner works through engine-host, in a container of
    the checks uid with no forwarder and no model key, on the applied commit;
    its commands are evidence, and the draft PR names them as passed."""
    async with pipeline_world(tmp_path, monkeypatch) as w, engine_host(tmp_path) as host:
        set_policy(w, verify_commands=["grep -q 'return 2' app.py", "test ! -e .git"])
        task_id = await new_task(w)
        tick(w)
        await _serve(w, tmp_path / "plan", monkeypatch, host, w.runner_token, "pipeline-plan")
        plan = artifact(w, task_id, "plan")
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200, r.text
        await _serve(w, tmp_path / "implement", monkeypatch, host, w.runner_token,
                     "pipeline-implement")
        tick(w)
        assert task(w, task_id).status == "verifying"
        assert w.hosting.pulls == [] and artifact(w, task_id, "diff") is not None
        minted = len(_minted(w))

        await _serve(w, tmp_path / "verify", monkeypatch, host, w.runner_token, "never-started")
        [verify] = [x for x in runs(w, task_id) if x.stage == "verify"]
        assert verify.status == "complete", verify.status_reason
        assert [(c["command"], c["outcome"]) for c in verify.result["checks"]] == [
            ("grep -q 'return 2' app.py", "passed"), ("test ! -e .git", "passed")]
        checks = host.created[-1]
        assert checks["User"] == "30001:30001" and checks["Env"] == ["HOME=/home/engine",
                                                                    "TMPDIR=/tmp"]
        assert {ex.spec["User"] for ex in list(host.docker.execs.values())[-2:]} == {
            "30001:30001"}
        assert len(_minted(w)) == minted            # no model key for a run with no agent
        assert host.app.state.registry.runs == {}

        tick(w)
        assert task(w, task_id).status == "awaiting_diff_review"
        diff = artifact(w, task_id, "diff")
        r = await decide(w, task_id, "diff", "approve", sha256=diff.sha256)
        assert r.status_code == 200, r.text
        [pull] = w.hosting.pulls
        assert "each passed" in pull["body"] and "grep -q 'return 2' app.py" in pull["body"]
