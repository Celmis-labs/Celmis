# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory end to end: a fake engine and a fake git host around
the real runner API.

Not a test module (no ``test_`` prefix). The scenarios are those of section 4
of the release test plan (docs/release-test-plan.md in the workspace repo);
each test names its item (L1…, A1…, S1…, LM1…, E1).

What is real: the app with its licensed factory routes (``runner_world``:
SQLite, the real routers behind ``mount_enterprise``), the AGPL factory reads,
the runner protocol over HTTP (an ASGI transport, nothing on a socket), the
ACP engine (``AcpEngine``) with its working-tree and permission rules, and git
through the factory's SafeGit (``patches.build_commits`` / ``push_commits``).

What is fake:

* the engine: ``tests/fixtures/acp/fake_e2e_agent.py``, a stdlib ACP agent
  started by the real ``AcpEngine`` under the name ``opencode``;
* the git host: ``FakeGitHost``, bare repositories under ``tmp_path``. A claim
  names the host's https URL (the contract refuses ``file://`` in a claim);
  the host maps it back to the bare repository on disk;
* the runner: ``FakeRunner`` is the loop a runner runs (claim → working tree →
  engine → events in batches → heartbeat → result), written here because main
  has no runner process; the integration branch's runner (src/factory/runner.py)
  starts its engine in a container, which no test here has;
* the git host's API (integration): ``FakeHosting`` of
  tests/ee/factory_pipeline_support.py over the same bare repository.

One harness, two branches. What a branch has is detected (``HAS_*`` below),
never assumed:

* main has no pipeline: no product code creates a run (``seed_run`` puts one
  in the queue), the API takes no patch upload (``land_patches`` does the API's
  part with the product's own library), and a runner checks the host out
  directly;
* the factory's integration branch has the pipeline (``tick`` moves a task:
  runs, gates, the series applied to ``refs/celmis``), a server run's data
  plane (``FakeRunner`` fetches the run's bundle through the runner API and
  uploads its series before it reports), stops that keep the work
  (heartbeat ``stop``, the series handed back and pushed), the workspace's
  switch and the operator's ``CELMIS_FACTORY_ENABLED``. ``e2e_world`` wires
  what the pipeline needs there (a fake hosting over the same bare host, the
  factory's clones and run files under ``tmp_path``, the wind-down's hook).

The tests marked ``needs_integration`` run only where the pipeline is; an
item a branch lacks is a strict xfail there (``gap``, or ``gap_unless`` for
one the integration branch has).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import inspect
import os
import subprocess
import sys
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from tests.ee.factory_runner_support import (
    BASE,
    WS_A,
    bearer,
    runner_world,
)

# ─── what this branch has ────────────────────────────────────────────


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def _module_has(module: str, name: str) -> bool:
    return _has(module) and hasattr(importlib.import_module(module), name)


def _settings_field(name: str) -> bool:
    from src.config import Settings

    return name in Settings.model_fields


def _runner_api_has(route: str) -> bool:
    from src.ee.factory.runner_api import router

    return any(getattr(r, "path", "") == f"{BASE}{route}" for r in router.routes)


#: The pipeline (tasks move by themselves, gates, pull requests) is on the
#: integration branch, not on main.
HAS_PIPELINE = _has("src.ee.factory.pipeline")
#: A server run's data plane: its bundle fetched and its series uploaded
#: through the runner API, under the run's lease (integration).
HAS_DATA_PLANE = (_runner_api_has("/runs/{run_id}/bundles/{slug}")
                  and _runner_api_has("/runs/{run_id}/patches/{slug}"))
#: A held run asked to stop keeps its work: heartbeat ``stop``, the runner
#: hands back its series, the instance pushes it (src/factory/stops.py).
HAS_STOPS = _has("src.factory.stops")
#: The workspace's own switch (``PUT /api/factory/switch``), which stops
#: every run there; and the wind-down at the licence's end.
HAS_WIND_DOWN = _has("src.ee.factory.winddown")
#: The clarify stage: questions before the plan, a person's answers in the
#: next plan claim.
HAS_CLARIFY = _has("src.ee.factory.clarify")
#: Tracker deliveries over HTTP into the factory's decision.
HAS_TRACKER_WEBHOOKS = _has("src.ee.factory.tracker_webhooks")
#: A trial paused, at once and everywhere, by a clock set back.
HAS_TRIAL_PAUSE = _module_has("src.ee.factory.entitlement", "trial_problem")
#: The operator's switch, ``CELMIS_FACTORY_ENABLED`` (src/config.py).
HAS_FACTORY_SWITCH = _settings_field("factory_enabled")

needs_integration = pytest.mark.skipif(
    not HAS_PIPELINE, reason="needs the factory pipeline of the integration branch")


def gap(reason: str, *, raises=None):  # noqa: ANN001, ANN201
    """An item of the plan nothing implements yet, on this branch or the
    integration one. Strict: the day it passes, the marker must go.
    ``raises`` narrows the expected failure to the exception that says what is
    missing, so a test that breaks for another reason fails outright."""
    return pytest.mark.xfail(strict=True, reason=f"not implemented: {reason}", raises=raises)


def gap_unless(implemented: bool, reason: str, *, raises=None):  # noqa: ANN001, ANN201
    """:func:`gap` where ``implemented`` (a feature detected on this branch)
    is False; an ordinary test where it is True. The test is written against
    the branch that has the item, and must fail with ``raises`` where it is
    missing."""
    if implemented:
        return lambda test: test
    return gap(reason, raises=raises)


API = "/api/factory"
#: The operator's switch: off (the default) mounts no factory route at all.
#: Read on the integration branch (``HAS_FACTORY_SWITCH``); main has none.
FACTORY_SWITCH = "CELMIS_FACTORY_ENABLED"
RUNNER = BASE
FAKE_AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_e2e_agent.py"
#: The engine the harness runs: a real ACP engine name, started as the fake.
ENGINE = "opencode"
#: The repository the cast of ``rbac_world`` can read in workspace A.
REPO = "github_aco-app"
HOST_URL = "https://git.fake.test/aco/app.git"
AT = "2026-12-22T10:00:00Z"

# ─── the fake git host ───────────────────────────────────────────────

_GIT_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.test",
            "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.test"}


def sh(cwd: Path, *args: str) -> str:
    """Test-side git (setting repositories up, playing the runner's checkout);
    never the code under test, which goes through SafeGit."""
    proc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null",
                           "-c", "protocol.file.allow=always", *args],
                          cwd=cwd, capture_output=True, env=_GIT_ENV, check=False)
    assert proc.returncode == 0, f"git {' '.join(args)}: {proc.stderr.decode()}"
    return proc.stdout.decode()


class FakeGitHost:
    """One hosted repository: a bare ``origin.git`` whose HEAD is ``main``,
    seeded with a README and a module. ``url`` is what a claim names;
    ``path`` is where it really is."""

    def __init__(self, root: Path, *, url: str = HOST_URL) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.url = url
        self.path = root / "origin.git"
        seed = root / "seed"
        seed.mkdir()
        sh(seed, "init", "-q", "-b", "main")
        (seed / "README.md").write_text("hello\n")
        (seed / "src").mkdir()
        (seed / "src" / "app.py").write_text("x = 1\n")
        sh(seed, "add", "-A")
        sh(seed, "commit", "-q", "-m", "base")
        self.base_sha = sh(seed, "rev-parse", "HEAD").strip()
        sh(root, "clone", "-q", "--bare", str(seed), str(self.path))
        sh(self.path, "symbolic-ref", "HEAD", "refs/heads/main")

    @property
    def file_url(self) -> str:
        return f"file://{self.path}"

    def resolve(self, url: str) -> Path:
        """The bare repository behind a URL a claim names."""
        assert url == self.url, f"the fake host has no {url!r}"
        return self.path

    def refs(self) -> dict[str, str]:
        out = sh(self.path, "for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split(" ", 1) for line in out.splitlines() if line)

    def celmis_refs(self) -> dict[str, str]:
        return {r: s for r, s in self.refs().items()
                if r.startswith(("refs/celmis/", "refs/heads/celmis/"))}

    def show(self, ref: str, path: str) -> str:
        return sh(self.path, "show", f"{ref}:{path}")

    def checkout(self, dest: Path, sha: str) -> Path:
        """A working tree at ``sha``, as a runner makes one for a claim."""
        sh(self.root, "clone", "-q", "--no-checkout", str(self.path), str(dest))
        sh(dest, "checkout", "-q", "--detach", sha)
        return dest

# ─── the world ───────────────────────────────────────────────────────


#: What turns the operator's switch off (it is off when unset, too).
_SWITCH_OFF = frozenset({"0", "false", "no", "off", ""})


@contextlib.asynccontextmanager
async def e2e_world(tmp_path: Path, monkeypatch, features=("factory",),
                    switch: str | None = "1"):
    """``runner_world`` plus what an e2e run needs: the AGPL factory reads (task
    and run pages, as production mounts them), a fake git host, and the test
    SafeGit (real git under the factory's rules, ``file`` allowed for the host).

    ``switch`` is the operator's ``CELMIS_FACTORY_ENABLED`` (None: unset). On
    the integration branch the world itself sets it from its ``factory``
    argument, so it is passed on there, and with it off the AGPL reads are
    not mounted either, as production mounts them; main reads no switch.

    Where the pipeline is, the world is also the pipeline's: a fake hosting
    whose remote is the same bare host (``w.hosting``: pull requests,
    reviews), the factory's clones and run files under ``tmp_path``, the
    workspace's policy (the clarify stage off, the harness's engine on the
    workspace's key), and the wind-down's result hook (production registers
    it when its worker starts)."""
    from src.api.routers import factory as reads
    from src.factory import gitops
    from tests.factory._safe_git_for_tests import SubprocessSafeGit

    on = (switch or "").strip().lower() not in _SWITCH_OFF
    if switch is None:
        monkeypatch.delenv(FACTORY_SWITCH, raising=False)
    else:
        monkeypatch.setenv(FACTORY_SWITCH, switch)
    kwargs = {"factory": on} if "factory" in inspect.signature(runner_world).parameters else {}
    async with runner_world(tmp_path, monkeypatch, features=features, **kwargs) as w:
        if on or not HAS_FACTORY_SWITCH:
            w.app.include_router(reads.router)
        w.host = FakeGitHost(tmp_path / "host")
        w.git = SubprocessSafeGit(extra_protocols=("file",))
        w.tmp = tmp_path
        previous = gitops.set_safe_git(w.git) if hasattr(gitops, "set_safe_git") else None
        undo = _pipeline_parts(w, monkeypatch) if HAS_PIPELINE and on else None
        try:
            yield w
        finally:
            if undo is not None:
                undo()
            if hasattr(gitops, "set_safe_git"):
                gitops.set_safe_git(previous)


def _pipeline_parts(w, monkeypatch) -> Callable[[], None]:  # noqa: ANN001
    """The integration branch's pipeline around the e2e world (see
    :func:`e2e_world`); returns what puts it back."""
    from src.ee.factory import hosting, winddown
    from src.factory import clones, run_files
    from tests.ee.factory_pipeline_support import FakeHosting, set_policy

    monkeypatch.setattr(winddown, "_ENDING", None)
    winddown.register_hooks()
    w.hosting = FakeHosting(w.host.path, public_url=w.host.url)
    previous = hosting.set_hosting(w.hosting)
    run_files.set_root(w.tmp / "factory-runs")
    clones.set_root(w.tmp / "factory-git")
    # The harness's engine, on the workspace's key: one of the server's choices
    # (``PUT /api/factory/engine``).
    set_policy(w, engine=ENGINE, model_source="api_key")

    def undo() -> None:
        hosting.set_hosting(previous)
        run_files.set_root(None)
        clones.set_root(None)

    return undo

# ─── tasks and runs ──────────────────────────────────────────────────


async def create_task(w, who: str = "owner_a", ws: str = "ws-a", *, title: str = "Say hello",
                      description: str = "Make the README say hello to the world.",
                      repos=(REPO,)):
    """``POST /api/factory/tasks``, the way the UI creates a manual task."""
    return await w.client.post(f"{API}/tasks", headers=w.h(who, ws), json={
        "title": title, "description": description, "repo_slugs": list(repos)})


def claim_spec(w, placement: str, *, plan: str | None = None, allowed_paths=("**",),
               repos=(REPO,), run_id: str | None = None, **over) -> dict[str, Any]:
    """What a run's claim says about its code: the fake host's base commit, by
    bundle for a server runner, by the host's own remote for a local one.

    With the data plane (integration) and ``run_id``, the bundle is really
    there: written to the run's files as the pipeline writes it, and named by
    the runner API's route for it; otherwise the URL is only a name."""
    from src.factory.protocol import plan_sha256

    def where(slug: str) -> dict[str, str]:
        if placement != "server":
            return {"remote_url": w.host.url}
        if HAS_DATA_PLANE and run_id is not None:
            return {"bundle_url": write_bundle(w, run_id, slug)}
        return {"bundle_url": f"{RUNNER}/runs/bundle"}

    out: dict[str, Any] = {"repos": [{"slug": r, "base_sha": w.host.base_sha, **where(r)}
                                     for r in repos],
                           # The engine's prompt timeout: a stuck agent fails
                           # the test in two minutes, not ten.
                           "deadline_seconds": 120}
    if plan is not None:
        out.update(plan=plan, plan_sha256=plan_sha256(plan), allowed_paths=list(allowed_paths),
                   snapshot_hash="c" * 64)
    out.update(over)
    return out


def write_bundle(w, run_id: str, slug: str) -> str:
    """The host's ``main`` as a `git bundle` among the run's files, where the
    pipeline writes a server run's (integration); returns its route."""
    from src.factory import run_files

    def write(dest: Path) -> None:
        sh(w.host.path, "bundle", "create", str(dest), "refs/heads/main")

    run_files.put_with(run_id, f"bundle/{slug}", write)
    return run_files.bundle_route(run_id, slug)


def task_key(task_id: str) -> str:
    """The key a task's refs are named by when it has no tracker key, as the
    integration branch's pipeline makes it: ``T-<first 8 of the id>``."""
    return f"T-{task_id[:8]}"


def seed_run(w, task_id: str, *, stage: str = "plan", placement: str = "server",
             engine: str = ENGINE, model_source: str = "api_key", plan: str | None = None,
             budget_usd: float = 2.0, attempt: int = 1, ws: str = WS_A,
             spec: dict | None = None, repos=(REPO,), started_by: str | None = "accountable",
             ) -> str:
    """A pending run of ``task_id``, put in the queue directly: on main nothing
    else makes one; on the integration branch it is a run of a task the
    pipeline never started (its task stays ``new``), so nothing but the test
    moves it. A server run's bundle is written as the pipeline writes it.

    A local run is "started on my machine" by a person, and a local runner
    takes only the runs its owner started. Where the model records who
    (``started_by_user_id``, the integration branch), the starter is the
    task's accountable person unless ``started_by`` names another
    (a ``rbac_world`` cast name) or is None."""
    from src.db.models import FactoryRun, FactoryTask
    from src.factory.patches import attempt_ref

    run_id = str(uuid.uuid4())
    with Session(w.engine) as s:
        task = s.get(FactoryTask, task_id)
        assert task is not None, task_id
        run = FactoryRun(
            id=run_id, workspace_id=ws, task_id=task_id, stage=stage,
            attempt=attempt, placement=placement, engine=engine, model_source=model_source,
            status="pending", repo_slugs=list(repos), budget_usd=budget_usd,
            branch=(attempt_ref(task_key(task_id), attempt, as_branch=True)
                    if stage == "implement" else ""),
            # With microseconds: the database's default counts seconds, and the
            # task page orders runs by it.
            created_at=datetime.now(UTC),
            claim_spec=spec if spec is not None else claim_spec(
                w, placement, plan=plan, repos=repos, run_id=run_id))
        if placement == "local" and hasattr(FactoryRun, "started_by_user_id") and started_by:
            run.started_by_user_id = (task.accountable_user_id if started_by == "accountable"
                                      else w.uid(started_by))
        s.add(run)
        s.commit()
        return run.id


def row(w, model, id_: str):  # noqa: ANN201
    with Session(w.engine) as s:
        obj = s.get(model, id_)
        if obj is not None:
            s.expunge(obj)
        return obj


def run_row(w, run_id: str):  # noqa: ANN201
    from src.db.models import FactoryRun

    return row(w, FactoryRun, run_id)


def stored_events(w, run_id: str) -> list[dict]:
    """The events the API stored for a run, in order: what the run page shows."""
    import sqlalchemy as sa

    from src.db.models import AgentSessionEvent

    with Session(w.engine) as s:
        rows = s.scalars(sa.select(AgentSessionEvent).where(
            AgentSessionEvent.session_id == run_id).order_by(AgentSessionEvent.id))
        return [{"event": r.event, **dict(r.data or {})} for r in rows]

# ─── the fake engine ─────────────────────────────────────────────────


def make_engine(scenario: str, **kw) -> Callable[[Any], Any]:
    """A factory of engines for a claim: the real ``AcpEngine`` running the
    fake agent's ``scenario``. The same shape as ``WorkConfig.engine`` on the
    runner branch, so the tests do not change when the runner process lands."""
    from src.factory.acp_engine import AcpEngine, standard_permissions
    from src.factory.engines import EngineSpec, Launch
    from src.factory.protocol import Placement

    def engine_for(claim) -> AcpEngine:  # noqa: ANN001
        spec = EngineSpec(name=claim.engine, title="Fake e2e agent",
                          launch={Placement.LOCAL: Launch.ACP, Placement.SERVER: Launch.ACP},
                          acp_command=(sys.executable, "-I", str(FAKE_AGENT), scenario))
        kw.setdefault("permissions", standard_permissions())
        kw.setdefault("request_timeout", 20.0)
        return AcpEngine(spec, **kw)

    return engine_for

# ─── the fake runner ─────────────────────────────────────────────────

#: What a person says when the agent asks: called with the run id and the
#: PERMISSION/QUESTION event, after it reached the API; returns the answer.
Answerer = Callable[[str, Any], Awaitable[str]]


@dataclass
class Worked:
    """What one claim came to, as the runner saw it."""

    run_id: str
    claim: Any
    outcome: str
    summary: str
    messages: str
    events: list[Any]
    result: dict[str, Any]
    result_status: int
    workdir: Path | None = None
    patch: tuple[Any, bytes] | None = None
    #: What the heartbeat that stopped the engine said (``{"action": "stop",
    #: "message": …}``), if one did.
    told: dict[str, Any] | None = None
    #: The engine's whole environment, as the runner started it.
    env: dict[str, str] | None = None


class FakeRunner:
    """A runner over HTTP: what ``analyzer runner`` (local) or the server
    runner does with a claim, in-process. ``token`` is a ``cfr_`` runner token.

    Its code comes from where the branch serves it: with the data plane
    (integration) a server run's bundle is fetched through the runner API
    and its series uploaded there before the result names it; on main the
    host is checked out directly and the series only named."""

    def __init__(self, w, token: str, *, engines=(ENGINE,), batch: int = 5) -> None:
        self.w = w
        self.token = token
        self.engines = list(engines)
        self.batch = batch
        #: The next event number of each run, so a run's events count on
        #: across batches and claims.
        self.seq: dict[str, int] = {}
        #: Runs the server ended (404 or 409 on events or heartbeat).
        self.ended: set[str] = set()
        #: Runs whose code came from their bundle through the runner API.
        self.fetched: list[str] = []
        #: Runs whose series was uploaded through the runner API.
        self.uploaded: list[str] = []

    @property
    def headers(self) -> dict[str, str]:
        return bearer(self.token)

    def leased(self, lease: str) -> dict[str, str]:
        """The headers of a call on a run's data plane (integration)."""
        from src.factory.protocol import LEASE_HEADER

        return {**self.headers, LEASE_HEADER: lease}

    async def claim(self, nonce: str | None = None):
        return await self.w.client.post(
            f"{RUNNER}/claim?wait=0", headers=self.headers,
            json={"engines": self.engines, "nonce": nonce or uuid.uuid4().hex})

    async def post(self, run_id: str, what: str, body: dict):
        return await self.w.client.post(f"{RUNNER}/runs/{run_id}/{what}", headers=self.headers,
                                        json=body)

    async def heartbeat(self, run_id: str, lease: str):
        r = await self.post(run_id, "heartbeat", {"lease": lease})
        if r.status_code in _ENDED:
            self.ended.add(run_id)
        return r

    async def send(self, run_id: str, lease: str, events: list) -> Any:
        """One batch, numbered on from what this runner sent of the run before.
        Returns the response: 200, or 404/409 when the server has ended the run
        (which is then in ``ended``)."""
        seq = self.seq.get(run_id, 0)
        body = {"lease": lease, "events": []}
        for ev in events:
            body["events"].append({**_event_json(ev), "seq": seq})
            seq += 1
        self.seq[run_id] = seq
        r = await self.post(run_id, "events", body)
        if r.status_code in _ENDED:
            self.ended.add(run_id)
        else:
            assert r.status_code == 200, r.text
        return r

    async def checkout(self, claim, workdir: Path) -> Path:  # noqa: ANN001
        """The claim's first repository at its base: from the run's bundle
        through the runner API where the branch serves one, else from the
        host directly (a local runner always: it has its own remote)."""
        repo = claim.repos[0]
        served = f"{RUNNER}/runs/{claim.run_id}/bundles/"
        if HAS_DATA_PLANE and (repo.bundle_url or "").startswith(served):
            r = await self.w.client.get(repo.bundle_url, headers=self.leased(claim.lease))
            assert r.status_code == 200, (r.status_code, r.text)
            bundle = self.w.tmp / f"bundle-{claim.run_id}"
            bundle.write_bytes(r.content)
            workdir.mkdir()
            sh(workdir, "init", "-q", "-b", "work")
            sh(workdir, "fetch", "-q", str(bundle), "+refs/*:refs/bundle/*")
            sh(workdir, "checkout", "-q", "--detach", repo.base_sha)
            self.fetched.append(claim.run_id)
            return workdir
        return self.w.host.checkout(workdir, repo.base_sha)

    async def upload(self, claim, patch) -> None:  # noqa: ANN001
        """A server run's series, sent where the result's PatchFile names it
        (integration: ``PUT …/patches/{slug}`` under the lease)."""
        from src.factory import run_files

        meta, data = patch
        r = await self.w.client.put(run_files.patch_route(claim.run_id, meta.repo_slug),
                                    content=data, headers=self.leased(claim.lease))
        assert r.status_code == 200, (r.status_code, r.text)
        assert r.json()["sha256"] == meta.sha256
        self.uploaded.append(claim.run_id)

    async def work(self, engine_for: Callable[[Any], Any], *, answer: Answerer | None = None,
                   finish: bool = True,
                   env_for: Callable[[Any, Path], dict[str, str]] | None = None) -> Worked:
        """Claim one run and work it to its result. ``env_for(claim, home)``
        builds the engine's whole environment (default: PATH, HOME, LC_ALL).

        A heartbeat that says ``stop``, or any refused one, stops the engine
        and the run is reported ``cancelled``; where held runs are stopped so
        that their work is kept (integration), a stopped implementation hands
        back the series of what the agent wrote so far. When the server has
        ended the run itself (404/409 on events or heartbeat) there is nothing
        to report to: no result is posted and ``result_status`` is 0."""
        from src.factory.engines import EngineStart
        from src.factory.protocol import Claim, EventType

        r = await self.claim()
        assert r.status_code == 200, f"no run to claim: {r.status_code} {r.text}"
        claim = Claim.model_validate(r.json())
        run_id = claim.run_id
        repo = claim.repos[0]
        workdir = await self.checkout(claim, self.w.tmp / f"work-{claim.run_id}")
        home = self.w.tmp / f"home-{claim.run_id}"
        home.mkdir()
        env = (env_for(claim, home) if env_for is not None
               else {"PATH": "/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C"})
        session = await engine_for(claim).start(EngineStart(claim=claim, workdir=workdir, env=env))
        seen: list[Any] = []
        pending: list[Any] = []
        stopped = False
        told: dict[str, Any] | None = None

        async def halt() -> None:
            nonlocal stopped
            if not stopped:
                stopped = True
                await session.stop()

        async def flush() -> None:
            nonlocal told
            if run_id in self.ended:
                pending.clear()
                return
            if pending:
                await self.send(run_id, claim.lease, pending)
                pending.clear()
                if run_id in self.ended:
                    await halt()
                    return
            hb = await self.heartbeat(run_id, claim.lease)
            if hb.status_code != 200 or hb.json().get("action", "continue") == "stop":
                told = hb.json() if hb.status_code == 200 else None
                await halt()

        try:
            async for ev in session.events():
                seen.append(ev)
                pending.append(ev)
                if ev.type in (EventType.PERMISSION, EventType.QUESTION):
                    await flush()
                    if stopped:
                        continue  # the engine was stopped: nothing waits for an answer
                    reply = await answer(run_id, ev) if answer else "deny"
                    pending.append(_resolved(reply))
                    await flush()
                    if not stopped:
                        await session.answer(reply)
                elif len(pending) >= self.batch:
                    await flush()
            await flush()
        finally:
            await session.stop()
        messages = "".join(e.text for e in seen if e.type is EventType.MESSAGE)
        cost = sum(float(e.data.get("cost") or 0) for e in seen if e.type is EventType.USAGE)
        ended = run_id in self.ended
        outcome = "cancelled" if stopped or ended else "complete"
        summary = messages.strip()[-2000:] or "the engine said nothing"
        if ended:
            return Worked(run_id, claim, outcome, summary, messages, seen, {}, 0, workdir,
                          told=told, env=env)
        patch = None
        hand_back = told is not None and HAS_STOPS
        if claim.stage == "implement" and (outcome == "complete" or hand_back):
            patch = commit_and_series(workdir, repo.base_sha, repo.slug)
        if patch is not None and str(claim.placement) == "server" and HAS_DATA_PLANE:
            await self.upload(claim, patch)
        body = _result_body(claim, outcome, summary, cost, patch, self.w)
        if not finish:
            return Worked(run_id, claim, outcome, summary, messages, seen, body, 0,
                          workdir, patch, told=told, env=env)
        res = await self.post(run_id, "result", body)
        return Worked(run_id, claim, outcome, summary, messages, seen, body,
                      res.status_code, workdir, patch, told=told, env=env)

    async def check(self) -> Worked:
        """Claim a VERIFY run and run its commands itself, in order, on the
        commit its bundle holds (the system's checks, no agent), then report
        each as the contract says (integration)."""
        from src.factory.protocol import Claim

        r = await self.claim()
        assert r.status_code == 200, f"no run to claim: {r.status_code} {r.text}"
        claim = Claim.model_validate(r.json())
        assert claim.stage == "verify", claim.stage
        tree = await self.checkout(claim, self.w.tmp / f"check-{claim.run_id}")
        checks = []
        for command in claim.verify_commands:
            proc = subprocess.run(["/bin/sh", "-c", command], cwd=tree, capture_output=True,
                                  env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False,
                                  timeout=60)
            checks.append({"kind": "check", "command": command,
                           "outcome": "passed" if proc.returncode == 0 else "failed",
                           "exit_code": proc.returncode,
                           "output": (proc.stdout + proc.stderr).decode()[-2000:]})
        passed = sum(c["outcome"] == "passed" for c in checks)
        body = {"placement": "server", "lease": claim.lease, "outcome": "complete",
                "summary": f"{passed} of {len(checks)} passed", "checks": checks,
                "usage": {"tokens_in": 0, "tokens_out": 0, "cost_usd": 0}}
        res = await self.post(claim.run_id, "result", body)
        return Worked(claim.run_id, claim, "complete", body["summary"], "", [], body,
                      res.status_code, tree)


#: What the runner API answers for a run that is not this runner's any more
#: (404) or is over (409).
_ENDED = frozenset({404, 409})


def _event_json(ev) -> dict:  # noqa: ANN001
    if isinstance(ev, dict):
        return {"at": AT, **ev}
    out = ev.model_dump(mode="json")
    out.pop("seq", None)
    return out


def _resolved(reply: str) -> dict:
    return {"type": "resolved", "at": AT, "text": reply}


def commit_and_series(workdir: Path, base_sha: str, slug: str):  # noqa: ANN201
    """What a server runner hands back: the agent's changes as one commit, then
    ``git format-patch`` of base..HEAD, identified by its hash."""
    from src.factory.protocol import PatchFile

    sh(workdir, "add", "-A")
    if not sh(workdir, "status", "--porcelain").strip():
        return None
    sh(workdir, "commit", "-q", "-m", "Agent changes")
    data = sh(workdir, "format-patch", "--stdout", f"{base_sha}..HEAD").encode()
    count = int(sh(workdir, "rev-list", "--count", f"{base_sha}..HEAD"))
    return PatchFile(repo_slug=slug, sha256=hashlib.sha256(data).hexdigest(),
                     commits=count), data


def _result_body(claim, outcome: str, summary: str, cost: float, patch, w) -> dict:  # noqa: ANN001
    body: dict[str, Any] = {"placement": str(claim.placement), "lease": claim.lease,
                            "outcome": outcome, "summary": summary,
                            "usage": {"tokens_in": 100, "tokens_out": 50,
                                      "cost_usd": round(cost, 6)}}
    if str(claim.placement) == "server":
        body["patches"] = [patch[0].model_dump(mode="json")] if patch else []
    elif claim.branch and outcome == "complete":
        workdir = w.tmp / f"work-{claim.run_id}"
        sh(workdir, "add", "-A")
        if sh(workdir, "status", "--porcelain").strip():
            sh(workdir, "commit", "-q", "-m", "Agent changes")
        head = sh(workdir, "rev-parse", "HEAD").strip()
        sh(workdir, "push", "-q", str(w.host.resolve(claim.repos[0].remote_url)),
           f"HEAD:refs/heads/{claim.branch}")
        body["pushed"] = [{"repo_slug": claim.repos[0].slug, "branch": claim.branch,
                           "head_sha": head}]
    return body

# ─── the API's part of a server run's patches (main) ─────────────────


def land_patches(w, worked: Worked, *, key: str | None = None, attempt: int = 1,
                 approval=None) -> list[str]:
    """What the API does with a server run's patch series: bot commits in its
    own bare clone, pushed to ``refs/celmis/<key>-a<N>`` on the host, verified
    there. ``key`` defaults to the task's (:func:`task_key`). On main the API
    takes no upload, so nothing does this after a result; on the integration
    branch the series is uploaded, but only the pipeline applies one, and a
    seeded run's task is not the pipeline's. So for a seeded run the harness
    calls the product's library itself, on both. Raises ``ProtectedChange``
    for paths a person must approve first."""
    from src.factory.patches import attempt_ref, build_commits, push_commits

    assert worked.patch is not None, "the run produced no patch"
    patch, data = worked.patch
    key = key if key is not None else task_key(worked.claim.task_id)
    bare = w.tmp / f"api-clone-{worked.run_id}.git"
    if not bare.exists():
        sh(w.tmp, "clone", "-q", "--bare", str(w.host.path), str(bare))
    shas = build_commits(bare, worked.claim.repos[0].base_sha, patch, data,
                         run_id=worked.run_id, task_key=key,
                         agent_summary=worked.summary, approval=approval, git=w.git)
    ref = attempt_ref(key, attempt)
    push_commits(bare, w.host.file_url, ref, shas[-1], None,
                 schemes=frozenset({"https", "ssh", "file"}), git=w.git)
    return shas

def protected_reason(path: str) -> str:
    """The first reason the product gives for holding a change to ``path``
    (``patches.protected``): each branch words it its own way."""
    from src.factory.patches import FileChange, protected

    [item] = protected([FileChange(path=path)])
    return item.reasons[0]

# ─── the pipeline (integration) ──────────────────────────────────────


def tick(w) -> None:
    """One step of the pipeline's worker over every task (integration): what
    makes the next run, applies a series, opens the pull request. Nothing on
    main, where no product code moves a task (so a test that waits on it
    finds nothing to claim)."""
    if not HAS_PIPELINE:
        return
    from src.ee.factory import pipeline

    with Session(w.engine) as s:
        pipeline.tick(s)


def artifact(w, task_id: str, kind: str):  # noqa: ANN201
    """The task's latest artifact of ``kind`` (a plan, a diff, a
    clarification), or None."""
    import sqlalchemy as sa

    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        found = s.scalars(sa.select(FactoryArtifact).where(
            FactoryArtifact.task_id == task_id, FactoryArtifact.kind == kind)
            .order_by(FactoryArtifact.version.desc())).first()
        if found is not None:
            s.expunge(found)
        return found


def task_row(w, task_id: str):  # noqa: ANN201
    from src.db.models import FactoryTask

    return row(w, FactoryTask, task_id)


def runs_of(w, task_id: str) -> list:
    """The task's runs, oldest first.

    created_at is the database's now(), whole seconds on SQLite, so runs made
    in one second tie; rowid (the world is always SQLite) keeps them in the
    order they were inserted, where the random id would not."""
    import sqlalchemy as sa

    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        rows = list(s.scalars(sa.select(FactoryRun).where(FactoryRun.task_id == task_id)
                              .order_by(FactoryRun.created_at, sa.text("rowid"))))
        for r in rows:
            s.expunge(r)
        return rows


async def decide(w, task_id: str, gate: str, verb: str, who: str = "owner_a", **body):  # noqa: ANN201
    """A person at a gate: ``POST /api/factory/tasks/{id}/{gate}/{verb}``."""
    return await w.client.post(f"{API}/tasks/{task_id}/{gate}/{verb}", json=body,
                               headers=w.h(who, "ws-a"))


#: The files the e2e plan changes: what a person approves it with (the fake
#: agent's plan names no ``## Files`` section of its own).
PLAN_PATHS = ["README.md", "src/feature.py"]


async def to_plan_gate(w, runner: FakeRunner, task_id: str, scenario: str = "plan") -> str:
    """The pipeline makes the task's plan run, ``runner`` works it with the
    fake agent, and the plan waits for a person; returns its sha256. On main
    no run is made, so the claim finds nothing (AssertionError)."""
    tick(w)
    planned = await runner.work(make_engine(scenario))
    assert planned.result_status == 200, planned.result
    plan = artifact(w, task_id, "plan")
    assert plan is not None, "no plan was kept"
    assert task_row(w, task_id).status == "awaiting_plan_approval", task_row(w, task_id).status
    return plan.sha256


async def to_implementing(w, runner: FakeRunner, task_id: str) -> str:
    """The plan approved with :data:`PLAN_PATHS`; returns the plan's sha256."""
    sha = await to_plan_gate(w, runner, task_id)
    r = await decide(w, task_id, "plan", "approve", sha256=sha, allowed_paths=PLAN_PATHS)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "implementing", r.json()
    return sha

# ─── people, licence and clock ───────────────────────────────────────


async def grant_access(w, who: str, *, by: str = "owner_a", ws: str = "ws-a"):
    return await w.client.put(f"{API}/access/{w.uid(who)}", headers=w.h(by, ws))


async def revoke_access(w, who: str, *, by: str = "owner_a", ws: str = "ws-a"):
    return await w.client.delete(f"{API}/access/{w.uid(who)}", headers=w.h(by, ws))


async def register_local(w, who: str, ws: str = "ws-a", repos=(REPO,)) -> tuple[str, str]:
    """``analyzer runner login``'s registration, without the browser."""
    from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_VERSION

    r = await w.client.post(f"{RUNNER}/register", headers={
        **w.h(who, ws), PROTOCOL_HEADER: str(PROTOCOL_VERSION)}, json={
        "name": f"{who}-laptop", "placement": "local", "engines": [{"name": ENGINE}],
        "os": "darwin", "repo_slugs": list(repos)})
    assert r.status_code == 201, r.text
    return r.json()["runner_id"], r.json()["token"]


def lapse(w, *, paid: bool = True, trial: bool = True) -> None:
    """Let keys run out while the process runs (a copy of the helper in
    test_the_factory_writes_are_enterprise.py: a test module is not imported)."""
    import dataclasses
    from datetime import timedelta

    from src.ee import runtime

    rt = runtime(w.app)
    past = datetime.now(UTC) - timedelta(days=1)
    keys = tuple(dataclasses.replace(k, expires_at=past) if (trial if k.trial else paid) else k
                 for k in rt.license.all_keys)
    # Each feature lapses with the last key that grants it, as ``combine`` reckons
    # it: a trial that runs out beside a paid key for another module takes
    # ``factory`` with it and leaves the paid key's features.
    changes: dict = {"all_keys": keys, "feature_expiry": tuple(sorted(
        (f, max(k.expires_at for k in keys if f in k.features))
        for f in rt.license.features))}
    if all(k.expires_at == past for k in keys):
        changes.update(expires_at=past)
    rt.license = dataclasses.replace(rt.license, **changes)


def no_tasks(w) -> None:
    """A trial counts the installation's tasks and repositories: start from none."""
    from sqlalchemy import delete

    from src.db import models as m

    with Session(w.engine) as s:
        for model in (m.FactoryEvidence, m.FactoryRun, m.FactoryApproval, m.FactoryArtifact,
                      m.FactoryTask):
            s.execute(delete(model))
        s.commit()
