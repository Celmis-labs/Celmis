# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The factory-runner process works server runs with no database (design §17.4 item 6).

The real runner (src/factory/runner.py ``serve``, its client and its work)
against the in-process API of ``runner_world``, over the app's ASGI transport.
The runner's environment has no DATABASE_URL, no CREDENTIAL_MASTER_KEY and no
git token, and the process's own environment loses the first two before the
runner starts. The engine is a fake ACP agent
(tests/fixtures/acp/fake_runner_agent.py); git is real, through the test
SafeGit with only the product's transports (no ``file://``).

A PLAN claim ends as a complete run whose stored result is the agent's plan.
An IMPLEMENT claim on a real bundle ends in a patch series the pipeline's
src/factory/patches.py reads (``inspect``) and turns into bot commits
(``build_commits``). And the run's data plane opens only to the runner holding
the run's lease.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.factory import gitops, run_files
from src.factory.acp_engine import AcpEngine
from src.factory.engine_registry import ModelEndpoint
from src.factory.engines import EngineSpec, Launch
from src.factory.patches import build_commits, inspect
from src.factory.protocol import (
    LEASE_HEADER,
    Event,
    EventType,
    PatchFile,
    Placement,
    plan_sha256,
)
from src.factory.runner import RunnerSettings, refuse_secrets, serve, settings_from_env
from src.factory.runner_client import HttpSessionStore, RunnerClient
from src.factory.runner_work import WorkConfig, server_permissions
from tests.api.rbac_world import A_REPO
from tests.ee.factory_runner_support import (
    BASE,
    add_run,
    bearer,
    claim,
    register,
    run_row,
    runner_world,
    server_runner,
)
from tests.factory._run_launcher_for_tests import copying_launcher
from tests.factory._safe_git_for_tests import SubprocessSafeGit

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_runner_agent.py"
PLAN = "1. Change README.md to say hello to the world.\n2. Add src/new.py."
_GIT_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.test",
            "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.test"}


def sh(cwd: Path, *args: str) -> str:
    """Test-side git, to make the repository the API would bundle."""
    proc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                          capture_output=True, env=_GIT_ENV, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return proc.stdout.decode()


@pytest.fixture
def git():
    safe = SubprocessSafeGit(extra_protocols=(), role="runner")
    previous = gitops.set_safe_git(safe)
    yield safe
    gitops.set_safe_git(previous)


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    run_files.set_root(tmp_path / "api-data" / "factory-runs")
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w
    run_files.set_root(None)


@pytest.fixture
def source(tmp_path) -> tuple[Path, str, bytes]:
    """A repository, its base commit and the bundle of it."""
    repo = tmp_path / "source"
    repo.mkdir()
    sh(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# app\n")
    (repo / "app.py").write_text("x = 1\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "base")
    base = sh(repo, "rev-parse", "HEAD").strip()
    sh(repo, "bundle", "create", str(tmp_path / "base.bundle"), "main")
    return repo, base, (tmp_path / "base.bundle").read_bytes()


def _engine(scenario: str):
    spec = EngineSpec(name="opencode", title="Fake agent",
                      launch={Placement.LOCAL: Launch.ACP, Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE), scenario))
    return lambda _claim, launcher: AcpEngine(spec, permissions=server_permissions(),
                                              launcher=launcher)


def _server_run(fw, base: str, bundle: bytes, *, stage: str = "plan",
                verify: tuple[str, ...] = ("pytest -q",)) -> str:
    """A pending server run of A_REPO whose bundle the pipeline has made."""
    from src.db.models import FactoryRun

    run_id = add_run(fw, placement="server", engine="opencode", stage=stage)
    spec = {"repos": [{"slug": A_REPO, "base_sha": base,
                       "bundle_url": run_files.bundle_route(run_id, A_REPO)}],
            "deadline_seconds": 600}
    branch = ""
    if stage in ("implement", "verify"):
        spec.update(plan=PLAN, plan_sha256=plan_sha256(PLAN), allowed_paths=["**"],
                    snapshot_hash="c" * 64, verify_commands=list(verify))
        branch = "celmis/KEY-1-a1" if stage == "implement" else ""
    with Session(fw.engine) as s:
        row = s.get(FactoryRun, run_id)
        row.claim_spec, row.branch = spec, branch
        s.commit()
    run_files.put(run_id, f"bundle/{A_REPO}", bundle)
    return run_id


def _runner_env(tmp_path: Path, token: str) -> dict[str, str]:
    token_file = tmp_path / "runner-secrets" / "token"
    token_file.parent.mkdir(mode=0o700)
    token_file.write_text(token + "\n")
    token_file.chmod(0o600)
    return {"CELMIS_RUNNER_URL": "http://t", "CELMIS_RUNNER_TOKEN_FILE": str(token_file),
            "CELMIS_RUNNER_STATE_DIR": str(tmp_path / "runner-state"),
            "CELMIS_RUNNER_WORK_DIR": str(tmp_path / "runner-work"),
            "CELMIS_RUNNER_ENGINES": "opencode", "PATH": os.environ.get("PATH", "")}


async def _serve(fw, tmp_path, monkeypatch, token: str, scenario: str, **cfg) -> RunnerSettings:
    """One claim of the real runner, in an environment without the database's
    URL or the credential key: the runner's own, and this process's."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CREDENTIAL_MASTER_KEY", raising=False)
    env = _runner_env(tmp_path, token)
    refuse_secrets(env)
    settings = dataclasses.replace(settings_from_env(env), claim_wait=0)
    # The model endpoint is the claim's own: the forwarder and the key the
    # API minted for the run (WorkConfig's default).
    cfg.setdefault("launcher", copying_launcher())
    work = WorkConfig(work_dir=settings.work_dir, engine=_engine(scenario), env_source=env,
                      heartbeat_seconds=0.2, **cfg)
    async with AsyncClient(transport=ASGITransport(app=fw.app), base_url="http://t") as http:
        await serve(settings, cfg=work, http=http, once=True)
    return settings


def _events(fw, run_id: str) -> list[dict]:
    from src.db.models import AgentSessionEvent

    with Session(fw.engine) as s:
        rows = s.scalars(select(AgentSessionEvent).order_by(AgentSessionEvent.id)).all()
        return [r.data for r in rows if r.data.get("run_id") == run_id]


# ─── whole runs ──────────────────────────────────────────────────────


async def test_a_plan_claim_ends_in_a_stored_result_with_the_plan(fw, tmp_path, monkeypatch,
                                                                   git, source):
    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    settings = await _serve(fw, tmp_path, monkeypatch, token, "plan")

    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    assert row.result["outcome"] == "complete" and row.result["summary"] == PLAN
    assert row.result["placement"] == "server" and row.result["patches"] == []
    assert "lease" not in row.result
    # Every event, numbered by the runner from 0 without a gap.
    events = _events(fw, run_id)
    assert [e["seq"] for e in events] == list(range(len(events))) and events
    assert row.last_seq == len(events) - 1
    # The agent started with an allowlisted environment and the run's model
    # endpoint only: no database, no credential key, no token of the runner.
    shown = next(e for e in events if e["text"] == "env")
    names = set(json.loads(shown["data"]["input"]))
    assert {"OPENCODE_CONFIG_CONTENT", "HOME"} <= names
    assert not names & {"DATABASE_URL", "CREDENTIAL_MASTER_KEY", "MCP_JWT_SECRET",
                        "CELMIS_RUNNER_TOKEN_FILE", "GITHUB_TOKEN", "CELMIS_ENGINE_HOST_SECRET_FILE"}
    # The run's own key reached the engine's environment and nothing that is kept.
    [minted] = [c.body["key"] for c in fw.litellm.calls("/key/generate")]
    assert minted.startswith("sk-celmis-run-")
    assert minted not in json.dumps(events) and minted not in json.dumps(row.result)

    # The transcript went to the API's store; the run's directory is gone;
    # the claim was answered, so no nonce is left to retry with.
    transcript = run_files.read(run_id, "transcript")
    assert transcript and len(transcript.decode().splitlines()) == len(events)
    assert minted not in transcript.decode()
    assert list(settings.work_dir.iterdir()) == []
    assert not (settings.state_dir / "claim-nonce").exists()


async def test_an_implement_claim_ends_in_a_series_the_pipeline_turns_into_commits(
        fw, tmp_path, monkeypatch, git, source):
    repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle, stage="implement")
    settings = await _serve(fw, tmp_path, monkeypatch, token, "implement")

    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    assert row.spent_usd == pytest.approx(0.05)
    [reported] = row.result["patches"]
    patch = PatchFile.model_validate(reported)
    data = run_files.read(run_id, f"patch/{A_REPO}")
    assert patch.repo_slug == A_REPO and patch.commits == 1
    assert hashlib.sha256(data).hexdigest() == patch.sha256

    # The pipeline's side: its own bare clone, the series as untrusted data,
    # through the API's factory git.
    api_git = SubprocessSafeGit(extra_protocols=(), role="api")
    bare = tmp_path / "api-clone.git"
    sh(tmp_path, "clone", "-q", "--bare", str(repo), str(bare))
    changed = {c.path: c.change for c in inspect(data, bare_repo=bare, git=api_git)}
    assert changed == {"README.md": "modify", "src/new.py": "create"}
    shas = build_commits(bare, base, patch, data, run_id=run_id, task_key="KEY-1",
                         agent_summary=row.result["summary"], git=api_git)
    assert len(shas) == 1
    assert sh(bare, "show", f"{shas[0]}:README.md") == "# app\nhello, world\n"
    assert sh(bare, "show", f"{shas[0]}:src/new.py") == "X = 1\n"
    # The agent's write outside the tree went nowhere, and no git directory
    # was ever inside the tree it worked on.
    assert not (settings.work_dir / "outside.txt").exists()
    assert not any(p.name == "outside.txt" for p in tmp_path.rglob("outside.txt"))
    assert list(settings.work_dir.iterdir()) == []


async def test_a_series_of_more_than_two_megabytes_passes_the_api_s_middleware(
        fw, tmp_path, monkeypatch, git, source):
    """The API's request-size limits stand in front of the runner routes as in
    production: a series past the 1 MiB of an ordinary request still lands."""
    from src.api.middleware import RateLimitMiddleware

    monkeypatch.setenv("CELMIS_RATE_LIMIT_ENABLED", "1")
    monkeypatch.delenv("CELMIS_REDIS_URL", raising=False)
    fw.app.add_middleware(RateLimitMiddleware)
    repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle, stage="implement")
    await _serve(fw, tmp_path, monkeypatch, token, "big")

    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    [reported] = row.result["patches"]
    data = run_files.read(run_id, f"patch/{A_REPO}")
    assert len(data) > 2 * 1024 * 1024
    assert hashlib.sha256(data).hexdigest() == reported["sha256"]
    bare = tmp_path / "api-clone.git"
    sh(tmp_path, "clone", "-q", "--bare", str(repo), str(bare))
    api_git = SubprocessSafeGit(extra_protocols=(), role="api")
    changed = {c.path: c.change for c in inspect(data, bare_repo=bare, git=api_git)}
    assert changed == {"big1.txt": "create", "big2.txt": "create"}


async def test_an_agent_asking_to_run_a_command_is_refused_and_the_run_ends(
        fw, tmp_path, monkeypatch, git, source):
    """Nobody answers on the server: the request is refused at once, never
    left waiting until the deadline."""
    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    await asyncio.wait_for(_serve(fw, tmp_path, monkeypatch, token, "ask"), 30)
    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    assert row.result["summary"] == "answer: no"
    refused = [e for e in _events(fw, run_id) if e["data"].get("kind") == "permission"]
    assert [e["data"]["decision"] for e in refused] == ["deny"]


async def test_a_verify_claim_runs_its_commands_on_the_bundle_s_commit(
        fw, tmp_path, monkeypatch, git, source):
    """No agent starts; each command runs in the run's launcher (the checks
    container), in the tree of the bundle's commit, and comes back with its
    exit code and output."""
    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle, stage="verify",
                         verify=("test -f app.py && echo found app.py", "exit 3"))
    made: list = []
    await _serve(fw, tmp_path, monkeypatch, token, "agent-must-not-start",
                 launcher=copying_launcher(made))
    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    assert row.result["summary"] == "1 of 2 passed"
    assert [(c["kind"], c["command"], c["outcome"], c["exit_code"])
            for c in row.result["checks"]] == [
        ("check", "test -f app.py && echo found app.py", "passed", 0),
        ("check", "exit 3", "failed", 3)]
    assert "found app.py" in row.result["checks"][0]["output"]
    [launcher] = made
    assert launcher.claim.stage == "verify" and launcher.closed == 1
    assert not [e for e in _events(fw, run_id) if e["type"] == "message"]


async def test_a_run_past_its_budget_is_stopped_and_ends_in_an_error(fw, tmp_path, monkeypatch,
                                                                      git, source):
    from src.db.models import FactoryRun

    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    with Session(fw.engine) as s:
        s.get(FactoryRun, run_id).budget_usd = 1.0
        s.commit()
    await _serve(fw, tmp_path, monkeypatch, token, "budget")
    row = run_row(fw, run_id)
    assert row.status == "error"
    assert "budget" in row.result["summary"]


async def test_a_run_is_stopped_before_a_step_like_its_last_would_pass_its_budget(
        fw, tmp_path, monkeypatch, git, source):
    """At 0.8 of a 1 USD budget, after a step of 0.4, the next step would pass
    the budget: the run stops there instead of finding out a step too late."""
    from src.db.models import FactoryRun

    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    with Session(fw.engine) as s:
        s.get(FactoryRun, run_id).budget_usd = 1.0
        s.commit()
    await _serve(fw, tmp_path, monkeypatch, token, "steps")
    row = run_row(fw, run_id)
    assert row.status == "error"
    assert "reached its budget of 1 USD: it spent 0.80 USD, and a step like its last " \
           "(0.40 USD) would pass it" in row.result["summary"]


async def test_an_implementation_stopped_at_its_budget_hands_back_its_work(
        fw, tmp_path, monkeypatch, git, source):
    """What the agent wrote before the budget stopped it is the run's series,
    so the next attempt finishes it instead of starting again."""
    from src.db.models import FactoryRun

    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle, stage="implement")
    with Session(fw.engine) as s:
        s.get(FactoryRun, run_id).budget_usd = 1.0
        s.commit()
    await _serve(fw, tmp_path, monkeypatch, token, "write-then-budget")
    row = run_row(fw, run_id)
    assert row.status == "error" and "reached its budget" in row.result["summary"]
    [patch] = row.result["patches"]
    assert patch["repo_slug"] == A_REPO and patch["commits"] == 1
    assert b"half done" in run_files.read(run_id, f"patch/{A_REPO}")


async def test_a_server_engine_with_no_model_endpoint_is_not_started(fw, tmp_path, monkeypatch,
                                                                      git, source):
    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    env = _runner_env(tmp_path, token)
    settings = dataclasses.replace(settings_from_env(env), claim_wait=0)
    # A claim with no model key (none minted for it): the engine is not started.
    work = WorkConfig(work_dir=settings.work_dir, engine=_engine("plan"), env_source=env,
                      launcher=copying_launcher(), model_endpoint=lambda _c: None)
    async with AsyncClient(transport=ASGITransport(app=fw.app), base_url="http://t") as http:
        await serve(settings, cfg=work, http=http, once=True)
    row = run_row(fw, run_id)
    assert row.status == "error"
    assert "proxy" in row.result["summary"]


class _LosesTheFirstClaimAnswer(ASGITransport):
    """The API takes the run, and the answer never reaches the runner."""

    def __init__(self, app, then_stop: asyncio.Event) -> None:  # noqa: ANN001
        super().__init__(app=app)
        self.lost = 0
        self.then_stop = then_stop

    async def handle_async_request(self, request):  # noqa: ANN001, ANN201
        response = await super().handle_async_request(request)
        if request.url.path.endswith("/claim") and not self.lost:
            self.lost += 1
            self.then_stop.set()            # and the process is stopped before it retries
            raise httpx.ReadError("the connection dropped while the answer travelled")
        return response


async def test_a_claim_whose_answer_was_lost_gets_the_run_after_a_restart(
        fw, tmp_path, monkeypatch, git, source):
    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    env = _runner_env(tmp_path, token)
    settings = dataclasses.replace(settings_from_env(env), claim_wait=0)
    stopping = asyncio.Event()
    lossy = _LosesTheFirstClaimAnswer(fw.app, stopping)
    work = WorkConfig(stopping=stopping, work_dir=settings.work_dir, engine=_engine("plan"),
                      env_source=env, launcher=copying_launcher(),
                      model_endpoint=lambda _c: ModelEndpoint("http://127.0.0.1:9", "sk-x", "m"),
                      heartbeat_seconds=0.2)
    async with AsyncClient(transport=lossy, base_url="http://t") as http:
        await serve(settings, cfg=work, http=http, once=True)
    assert lossy.lost == 1
    assert run_row(fw, run_id).status == "active"      # taken, and the runner never heard
    assert (settings.state_dir / "claim-nonce").exists()

    # A new process over the same state directory: the same nonce, the same run.
    restarted = dataclasses.replace(settings_from_env(env), claim_wait=0)
    async with AsyncClient(transport=ASGITransport(app=fw.app), base_url="http://t") as http:
        await serve(restarted, cfg=dataclasses.replace(work, stopping=asyncio.Event()),
                    http=http, once=True)
    row = run_row(fw, run_id)
    assert row.status == "complete", row.status_reason
    assert row.result["summary"] == PLAN


# ─── the data plane ──────────────────────────────────────────────────


async def _held(fw, base: str, bundle: bytes, stage: str = "plan") -> tuple[str, str, str]:
    """(run id, runner token, lease) of a server run claimed by its runner."""
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle, stage=stage)
    r = await claim(fw, token, engines=("opencode",))
    assert r.status_code == 200, r.text
    return run_id, token, r.json()["lease"]


async def test_the_bundle_goes_only_to_the_runner_holding_the_lease(fw, source):
    _repo, base, bundle = source
    run_id, token, lease = await _held(fw, base, bundle)
    url = run_files.bundle_route(run_id, A_REPO)

    r = await fw.client.get(url, headers={**bearer(token), LEASE_HEADER: lease})
    assert r.status_code == 200 and r.content == bundle
    assert r.headers["cache-control"] == "no-store"
    # No lease, another lease, another runner's token with this lease.
    _other_rid, other = server_runner(fw)
    for headers in (bearer(token), {**bearer(token), LEASE_HEADER: "x" * 32},
                    {**bearer(other), LEASE_HEADER: lease}):
        r = await fw.client.get(url, headers=headers)
        assert r.status_code == 404, r.text
    # A repository that is not the run's, a run that does not exist.
    r = await fw.client.get(run_files.bundle_route(run_id, "github_bco-b_secret"),
                            headers={**bearer(token), LEASE_HEADER: lease})
    assert r.status_code == 404
    r = await fw.client.get(run_files.bundle_route("00000000-0000-4000-8000-000000000000",
                                                   A_REPO),
                            headers={**bearer(token), LEASE_HEADER: lease})
    assert r.status_code == 404
    # Like every runner route: the protocol version first, then the token.
    no_protocol = {"Authorization": f"Bearer {token}", LEASE_HEADER: lease}
    assert (await fw.client.get(url, headers=no_protocol)).status_code == 426
    r = await fw.client.get(url, headers={**bearer("cfr_nope"), LEASE_HEADER: lease})
    assert r.status_code == 401


async def test_a_local_runner_gets_no_bundle_route(fw, source):
    _repo, base, bundle = source
    r = await register(fw)
    token = r.json()["token"]
    run_id = add_run(fw)          # a local run of owner_a
    lease = (await claim(fw, token)).json()["lease"]
    r = await fw.client.get(run_files.bundle_route(run_id, A_REPO),
                            headers={**bearer(token), LEASE_HEADER: lease})
    assert r.status_code == 404


async def test_the_transcript_is_kept_per_run_within_its_limit(fw, source, monkeypatch,
                                                                tmp_path):
    from src.ee.factory import runner_service

    _repo, base, bundle = source
    run_id, token, lease = await _held(fw, base, bundle)
    url = f"{BASE}/runs/{run_id}/transcript"
    headers = {**bearer(token), LEASE_HEADER: lease}
    assert (await fw.client.get(url, headers=headers)).status_code == 404
    r = await fw.client.put(url, content=b'{"seq": 0}\n', headers=headers)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["sha256"] == hashlib.sha256(b'{"seq": 0}\n').hexdigest()
    r = await fw.client.get(url, headers=headers)
    assert r.status_code == 200 and r.content == b'{"seq": 0}\n'
    assert r.headers["cache-control"] == "no-store"

    monkeypatch.setattr(runner_service, "MAX_TRANSCRIPT_BYTES", 16)
    r = await fw.client.put(url, content=b"x" * 17, headers=headers)
    assert r.status_code == 413
    assert run_files.read(run_id, "transcript") == b'{"seq": 0}\n'
    # Another lease reads and writes nothing.
    other = {**bearer(token), LEASE_HEADER: "y" * 32}
    assert (await fw.client.get(url, headers=other)).status_code == 404
    assert (await fw.client.put(url, content=b"z", headers=other)).status_code == 404

    # The runner's SessionStore over HTTP: what it saves, it loads back.
    monkeypatch.setattr(runner_service, "MAX_TRANSCRIPT_BYTES", 1 << 20)
    events = [Event(seq=i, type=EventType.MESSAGE, at="2026-12-21T10:00:00Z", text=f"e{i}")
              for i in range(3)]
    async with AsyncClient(transport=ASGITransport(app=fw.app), base_url="http://t") as http:
        store = HttpSessionStore(RunnerClient("http://t", token, state_dir=tmp_path, http=http),
                                 run_id, lease)
        await store.save(events)
        assert await store.load() == events


async def test_a_series_goes_up_for_a_repository_of_the_run_and_its_result_names_it(
        fw, source):
    _repo, base, bundle = source
    run_id, token, lease = await _held(fw, base, bundle, stage="implement")
    headers = {**bearer(token), LEASE_HEADER: lease}
    series = b"From " + b"0" * 40 + b" Mon Sep 17 00:00:00 2001\n"
    r = await fw.client.put(f"{BASE}/runs/{run_id}/patches/{A_REPO}", content=series,
                            headers=headers)
    assert r.status_code == 200
    digest = r.json()["sha256"]
    # A series of a repository that is not the run's is refused.
    r = await fw.client.put(f"{BASE}/runs/{run_id}/patches/github_bco-b_secret",
                            content=series, headers=headers)
    assert r.status_code == 404

    def result(sha: str) -> dict:
        return {"placement": "server", "lease": lease, "outcome": "complete",
                "summary": "done", "patches": [{"repo_slug": A_REPO, "sha256": sha,
                                                "commits": 1}]}

    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", json=result(digest),
                             headers=bearer(token))
    assert r.status_code == 200 and r.json()["status"] == "complete"
    assert run_files.sha256(run_id, f"patch/{A_REPO}") == digest
    # The run is over: its data plane is closed to the lease that held it.
    r = await fw.client.put(f"{BASE}/runs/{run_id}/patches/{A_REPO}", content=series,
                            headers=headers)
    assert r.status_code == 409


async def test_a_result_naming_a_series_that_did_not_arrive_still_ends_the_run(fw, source):
    """The pipeline judges the series (a failed attempt, tests/ee/
    test_the_factory_pipeline_takes_a_task_to_a_merged_pr.py); refusing the
    result would only keep the run, its MCP token and its model key alive
    until its lease ran out."""
    _repo, base, bundle = source
    run_id, token, lease = await _held(fw, base, bundle, stage="implement")
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", headers=bearer(token), json={
        "placement": "server", "lease": lease, "outcome": "complete", "summary": "done",
        "patches": [{"repo_slug": A_REPO, "sha256": "f" * 64, "commits": 1}]})
    assert r.status_code == 200 and r.json()["status"] == "complete"
    assert run_files.sha256(run_id, f"patch/{A_REPO}") is None


async def test_a_plan_run_takes_no_patch_series(fw, source):
    _repo, base, bundle = source
    run_id, token, lease = await _held(fw, base, bundle)
    r = await fw.client.put(f"{BASE}/runs/{run_id}/patches/{A_REPO}", content=b"x",
                            headers={**bearer(token), LEASE_HEADER: lease})
    assert r.status_code == 409


# ─── the process's entry ─────────────────────────────────────────────


async def test_the_process_entry_reaches_a_claim_through_the_installed_git(
        fw, tmp_path, monkeypatch, source):
    """``main()``, as ``analyzer factory runner`` calls it once the product's
    SafeGit is installed: settings from the environment, engine-host's health
    check, the claim, the checkout through that git, the engine in the run's
    launcher, the result. engine-host is a stand-in answering its health
    check; the launcher copies the tree as engine-host's volume would."""
    import functools

    import httpx

    from src.factory import runner
    from src.factory.engine_container import EngineHostClient
    from tests.factory._run_launcher_for_tests import CopyingLauncher
    from tests.factory._safe_git_for_tests import HardenedSafeGit

    _repo, base, bundle = source
    _rid, token = server_runner(fw)
    run_id = _server_run(fw, base, bundle)
    env = _runner_env(tmp_path, token)
    installed = HardenedSafeGit()
    previous = gitops.set_safe_git(installed)
    asked: list[str] = []

    def engine_host(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "runs": 0})

    made: list[CopyingLauncher] = []
    monkeypatch.setattr(runner, "engine_host_client", lambda _env: EngineHostClient(
        "http://engine-host:8910", "s" * 40, transport=httpx.MockTransport(engine_host)))
    monkeypatch.setattr(runner, "container_launcher", lambda _client: copying_launcher(made))
    monkeypatch.setattr(runner, "WorkConfig", functools.partial(
        WorkConfig, engine=_engine("plan"), heartbeat_seconds=0.2))
    monkeypatch.setattr(runner, "PROJECT_ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(runner, "serve", functools.partial(runner.serve, once=True))
    # runner_client imports it from src.http when it builds its client.
    monkeypatch.setattr("src.http.build_async_client",
                        lambda **kw: AsyncClient(transport=ASGITransport(app=fw.app),
                                                 base_url=kw["base_url"]))
    try:
        status = await asyncio.wait_for(asyncio.to_thread(runner.main, env), 60)
    finally:
        gitops.set_safe_git(previous)
    assert status == 0
    row = run_row(fw, run_id)
    assert row.status == "complete", row.result
    assert asked == ["/v1/health"]
    [launched] = made
    assert launched.closed == 1
    assert any("bundle" in c.argv and "unbundle" in c.argv for c in installed.calls)
    assert list(Path(env["CELMIS_RUNNER_WORK_DIR"]).iterdir()) == []


def test_the_process_entry_refuses_without_the_product_git(tmp_path, monkeypatch):
    from src.factory import runner

    monkeypatch.setattr(runner, "PROJECT_ENV_FILE", tmp_path / "no.env")
    previous = gitops.set_safe_git(None)
    try:
        assert runner.main(_runner_env(tmp_path, "cfr_" + "t" * 40)) == 2
    finally:
        gitops.set_safe_git(previous)


@pytest.mark.parametrize("install", [
    lambda: gitops.set_safe_git(_RoleOf("api")),
    lambda: gitops.set_safe_git(_RoleOf(None)),
    lambda: gitops.set_safe_git(_RoleOf("runner"), role="api"),
], ids=["the-api-s", "no-role", "installed-for-the-api"])
def test_the_process_entry_refuses_a_git_that_is_not_the_runner_s(tmp_path, monkeypatch,
                                                                   install):
    """The API's factory git fetches and writes bundles; the runner starts
    only on the runner's, which has no transport. A SafeGit that says no
    role is not the runner's either."""
    from src.factory import runner

    monkeypatch.setattr(runner, "PROJECT_ENV_FILE", tmp_path / "no.env")
    previous = gitops.get_safe_git()
    try:
        install()
        assert gitops.installed_role() != "runner"
        assert runner.main(_runner_env(tmp_path, "cfr_" + "t" * 40)) == 2
    finally:
        gitops.set_safe_git(previous)


class _RoleOf:
    """A SafeGit that is never run: only its role is read."""

    def __init__(self, role: str | None) -> None:
        if role is not None:
            self.role = role

    def run(self, *_a, **_k):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("the runner ran git before it refused to start")


def test_the_process_entry_refuses_when_engine_host_does_not_answer(tmp_path, monkeypatch):
    """No engine-host, no runner: there is nowhere else an engine may run."""
    import httpx

    from src.factory import runner
    from src.factory.engine_container import EngineHostClient
    from tests.factory._safe_git_for_tests import HardenedSafeGit

    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to engine-host")

    monkeypatch.setattr(runner, "PROJECT_ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(runner, "engine_host_client", lambda _env: EngineHostClient(
        "http://engine-host:8910", "s" * 40, transport=httpx.MockTransport(down)))
    previous = gitops.set_safe_git(HardenedSafeGit())
    try:
        assert runner.main(_runner_env(tmp_path, "cfr_" + "t" * 40)) == 2
    finally:
        gitops.set_safe_git(previous)


def test_the_process_entry_refuses_without_engine_host_s_secret(tmp_path, monkeypatch):
    from src.factory import runner
    from tests.factory._safe_git_for_tests import HardenedSafeGit

    monkeypatch.setattr(runner, "PROJECT_ENV_FILE", tmp_path / "no.env")
    env = {**_runner_env(tmp_path, "cfr_" + "t" * 40),
           "CELMIS_ENGINE_HOST_SECRET_FILE": str(tmp_path / "no-secret")}
    previous = gitops.set_safe_git(HardenedSafeGit())
    try:
        assert runner.main(env) == 2
    finally:
        gitops.set_safe_git(previous)
