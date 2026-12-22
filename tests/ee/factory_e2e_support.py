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
  has no runner process yet.

What main does not have yet is driven by the harness and says so: no product
code creates a run (``seed_run`` puts one in the queue), and the API does not
take a server run's patch upload, so ``land_patches`` does the API's part with
the product's own library. When the integration branch lands its pipeline,
``HAS_PIPELINE`` turns on and the tests marked ``needs_integration`` run.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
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

#: The pipeline (tasks move by themselves, gates, pull requests) is on the
#: integration branch, not on main.
HAS_PIPELINE = importlib.util.find_spec("src.ee.factory.pipeline") is not None

needs_integration = pytest.mark.skipif(
    not HAS_PIPELINE, reason="needs the factory pipeline of the integration branch")


def gap(reason: str, *, raises=None):  # noqa: ANN001, ANN201
    """An item of the plan nothing implements yet, on this branch or the
    integration one. Strict: the day it passes, the marker must go.
    ``raises`` narrows the expected failure to the exception that says what is
    missing, so a test that breaks for another reason fails outright."""
    return pytest.mark.xfail(strict=True, reason=f"not implemented: {reason}", raises=raises)


API = "/api/factory"
#: The operator's switch, planned: ``0`` (the default) will mount no factory
#: route at all. The switch is on no branch yet.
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


@contextlib.asynccontextmanager
async def e2e_world(tmp_path: Path, monkeypatch, features=("factory",),
                    switch: str | None = "1"):
    """``runner_world`` plus what an e2e run needs: the AGPL factory reads (task
    and run pages, as production mounts them), a fake git host, and the test
    SafeGit (real git under the factory's rules, ``file`` allowed for the host)."""
    from src.api.routers import factory as reads
    from src.factory import gitops
    from tests.factory._safe_git_for_tests import SubprocessSafeGit

    # The operator's switch, planned: the switch is on no branch yet, so no
    # code reads this variable and setting it changes nothing today.
    if switch is None:
        monkeypatch.delenv(FACTORY_SWITCH, raising=False)
    else:
        monkeypatch.setenv(FACTORY_SWITCH, switch)
    async with runner_world(tmp_path, monkeypatch, features=features) as w:
        w.app.include_router(reads.router)
        w.host = FakeGitHost(tmp_path / "host")
        w.git = SubprocessSafeGit(extra_protocols=("file",))
        w.tmp = tmp_path
        previous = gitops.set_safe_git(w.git) if hasattr(gitops, "set_safe_git") else None
        try:
            yield w
        finally:
            if hasattr(gitops, "set_safe_git"):
                gitops.set_safe_git(previous)

# ─── tasks and runs ──────────────────────────────────────────────────


async def create_task(w, who: str = "owner_a", ws: str = "ws-a", *, title: str = "Say hello",
                      description: str = "Make the README say hello to the world.",
                      repos=(REPO,)):
    """``POST /api/factory/tasks``, the way the UI creates a manual task."""
    return await w.client.post(f"{API}/tasks", headers=w.h(who, ws), json={
        "title": title, "description": description, "repo_slugs": list(repos)})


def claim_spec(w, placement: str, *, plan: str | None = None, allowed_paths=("**",),
               repos=(REPO,), **over) -> dict[str, Any]:
    """What a run's claim says about its code: the fake host's base commit, by
    bundle for a server runner, by the host's own remote for a local one."""
    from src.factory.protocol import plan_sha256

    where = ({"bundle_url": f"{RUNNER}/runs/bundle"} if placement == "server"
             else {"remote_url": w.host.url})
    out: dict[str, Any] = {"repos": [{"slug": r, "base_sha": w.host.base_sha, **where}
                                     for r in repos],
                           # The engine's prompt timeout: a stuck agent fails
                           # the test in two minutes, not ten.
                           "deadline_seconds": 120}
    if plan is not None:
        out.update(plan=plan, plan_sha256=plan_sha256(plan), allowed_paths=list(allowed_paths),
                   snapshot_hash="c" * 64)
    out.update(over)
    return out


def task_key(task_id: str) -> str:
    """The key a task's refs are named by when it has no tracker key, as the
    integration branch's pipeline makes it: ``T-<first 8 of the id>``."""
    return f"T-{task_id[:8]}"


def seed_run(w, task_id: str, *, stage: str = "plan", placement: str = "server",
             engine: str = ENGINE, model_source: str = "api_key", plan: str | None = None,
             budget_usd: float = 2.0, attempt: int = 1, ws: str = WS_A,
             spec: dict | None = None, repos=(REPO,)) -> str:
    """A pending run of ``task_id``: what the pipeline makes on the integration
    branch, put in the queue directly on main."""
    from src.db.models import FactoryRun, FactoryTask
    from src.factory.patches import attempt_ref

    with Session(w.engine) as s:
        task = s.get(FactoryTask, task_id)
        assert task is not None, task_id
        run = FactoryRun(
            id=str(uuid.uuid4()), workspace_id=ws, task_id=task_id, stage=stage,
            attempt=attempt, placement=placement, engine=engine, model_source=model_source,
            status="pending", repo_slugs=list(repos), budget_usd=budget_usd,
            branch=(attempt_ref(task_key(task_id), attempt, as_branch=True)
                    if stage == "implement" else ""),
            # With microseconds: the database's default counts seconds, and the
            # task page orders runs by it.
            created_at=datetime.now(UTC),
            claim_spec=spec if spec is not None else claim_spec(
                w, placement, plan=plan, repos=repos))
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


class FakeRunner:
    """A runner over HTTP: what ``analyzer runner`` (local) or the server
    runner does with a claim, in-process. ``token`` is a ``cfr_`` runner token."""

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

    @property
    def headers(self) -> dict[str, str]:
        return bearer(self.token)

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

    async def work(self, engine_for: Callable[[Any], Any], *, answer: Answerer | None = None,
                   finish: bool = True,
                   env_for: Callable[[Any, Path], dict[str, str]] | None = None) -> Worked:
        """Claim one run and work it to its result. ``env_for(claim, home)``
        builds the engine's whole environment (default: PATH, HOME, LC_ALL).

        A heartbeat that says ``stop``, or any refused one, stops the engine
        and the run is reported ``cancelled``. When the server has ended the
        run itself (404/409 on events or heartbeat) there is nothing to report
        to: no result is posted and ``result_status`` is 0."""
        from src.factory.engines import EngineStart
        from src.factory.protocol import Claim, EventType

        r = await self.claim()
        assert r.status_code == 200, f"no run to claim: {r.status_code} {r.text}"
        claim = Claim.model_validate(r.json())
        run_id = claim.run_id
        workdir = self.w.tmp / f"work-{claim.run_id}"
        repo = claim.repos[0]
        self.w.host.checkout(workdir, repo.base_sha)
        home = self.w.tmp / f"home-{claim.run_id}"
        home.mkdir()
        env = (env_for(claim, home) if env_for is not None
               else {"PATH": "/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C"})
        session = await engine_for(claim).start(EngineStart(claim=claim, workdir=workdir, env=env))
        seen: list[Any] = []
        pending: list[Any] = []
        stopped = False

        async def halt() -> None:
            nonlocal stopped
            if not stopped:
                stopped = True
                await session.stop()

        async def flush() -> None:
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
            return Worked(run_id, claim, outcome, summary, messages, seen, {}, 0, workdir)
        patch = None
        if claim.stage == "implement" and outcome == "complete":
            patch = commit_and_series(workdir, repo.base_sha, repo.slug)
        body = _result_body(claim, outcome, summary, cost, patch, self.w)
        if not finish:
            return Worked(run_id, claim, outcome, summary, messages, seen, body, 0,
                          workdir, patch)
        res = await self.post(run_id, "result", body)
        return Worked(run_id, claim, outcome, summary, messages, seen, body,
                      res.status_code, workdir, patch)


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
    there. ``key`` defaults to the task's (:func:`task_key`). On main nothing calls this after a result (no upload route); the
    harness calls the product's library itself. Raises ``ProtectedChange``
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
