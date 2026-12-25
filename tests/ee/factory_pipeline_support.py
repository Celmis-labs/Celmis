# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The pipeline's world: the runner world (tests/ee/factory_runner_support.py),
a local bare remote standing in for GitHub, a fake provider for the PR, and
real git through the test SafeGit.

Not a test module. ``origin`` is a bare repository with ``main`` at
``base_sha``; the pipeline fetches it over ``file://``, which only the test
SafeGit and the fake hosting allow. A server runner of workspace A is
provisioned; :func:`work_on` plays it: it fetches the run's bundle the way a
runner would, commits what the agent "wrote" and reports the series through
the real runner routes.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ee.factory import pipeline
from src.ee.factory.hosting import PullRef, PullState, RemoteRepo, SecretsCheck, set_hosting
from src.factory import clones, gitops, run_files
from src.factory.protocol import LEASE_HEADER
from tests.api.rbac_world import A_REPO
from tests.ee.factory_runner_support import BASE, bearer, claim, runner_world, server_runner
from tests.factory._safe_git_for_tests import SubprocessSafeGit

API = "/api/factory"
_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Agent", "GIT_AUTHOR_EMAIL": "agent@example.test",
        "GIT_COMMITTER_NAME": "Agent", "GIT_COMMITTER_EMAIL": "agent@example.test"}

PLAN = ("1. Make the fetch retry twice.\n\n## Files\n\n- `app.py`\n- tests/test_app.py\n")


def sh(cwd: Path, *args: str) -> str:
    """Test-side git, for the remote and the agent's checkout (not the code under test)."""
    proc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                          capture_output=True, env=_ENV, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return proc.stdout.decode()


@dataclass
class FakeHosting:
    origin: Path
    pulls: list[dict] = field(default_factory=list)
    states: dict[int, str] = field(default_factory=dict)
    reviews: list[int] = field(default_factory=list)
    refuse_pulls: bool = False
    #: What the secrets check answers (§17.9 item 2).
    secrets: SecretsCheck = SecretsCheck(True, "no repository or organisation secret")
    secrets_asked: int = 0
    #: Called inside open_pull, before it returns (a test's own interleaving).
    while_opening: object = None
    #: What a local run's claim names as the remote (the protocol takes
    #: https and ssh only; the pipeline itself fetches ``origin`` over file://).
    public_url: str = "https://git.example.test/aco/app.git"
    #: What the commit's CI says (checks_state), the deployments of each
    #: merge commit, the PRs merged and the reverts opened.
    ci: str = "success"
    deploys: dict[str, list] = field(default_factory=dict)
    merged: list[tuple[int, str]] = field(default_factory=list)
    reverts: list[dict] = field(default_factory=list)
    #: A PR's head now, when something outside Celmis pushed to it, and the
    #: files the host says it changes; the PRs that conflict with their base;
    #: the PRs Celmis closed; what a check of the token's permissions answers.
    heads: dict[int, str] = field(default_factory=dict)
    files: dict[int, list[str]] = field(default_factory=dict)
    conflicts: set[int] = field(default_factory=set)
    closed: list[int] = field(default_factory=list)
    checks_unreadable: str = ""
    #: The jobs that failed (failed_checks), or None while one still runs.
    failed: list | None = field(default_factory=list)

    def remote(self, workspace_id: str, slug: str) -> RemoteRepo:
        return RemoteRepo(workspace_id=workspace_id, slug=slug, provider="github",
                          full_name="aco/app", url=f"file://{self.origin}", token=None,
                          schemes=frozenset({"https", "ssh", "file"}),
                          public_url=self.public_url)

    def find_pull(self, repo: RemoteRepo, *, head: str) -> PullRef | None:
        for pull in self.pulls:
            if pull["head"] == head and self.states[pull["number"]] == "open":
                return PullRef(pull["number"],
                               f"https://git.example.test/aco/app/pull/{pull['number']}")
        return None

    def secrets_check(self, repo: RemoteRepo) -> SecretsCheck:
        self.secrets_asked += 1
        return self.secrets

    def open_pull(self, repo: RemoteRepo, *, head: str, base: str, title: str,
                  body: str) -> PullRef:
        if self.refuse_pulls:
            from src.ee.factory.hosting import HostingError

            raise HostingError("github refused to open the pull request (HTTP 422)")
        number = len(self.pulls) + 1
        self.pulls.append({"number": number, "head": head, "base": base, "title": title,
                           "body": body})
        self.states[number] = "open"
        if callable(self.while_opening):
            hook, self.while_opening = self.while_opening, None
            hook()
        return PullRef(number, f"https://git.example.test/aco/app/pull/{number}")

    def pull_state(self, repo: RemoteRepo, number: int) -> PullState:
        state = self.states[number]
        return PullState(state, self.heads.get(number, ""),  # type: ignore[arg-type]
                         merge_sha=f"{number:040x}" if state == "merged" else "",
                         conflicts=state == "open" and number in self.conflicts)

    def checks_state(self, repo: RemoteRepo, sha: str) -> str:
        if self.checks_unreadable:
            from src.ee.factory.hosting import ChecksUnreadable

            raise ChecksUnreadable(self.checks_unreadable)
        return self.ci

    def checks_readable(self, repo: RemoteRepo) -> str:
        return self.checks_unreadable

    def failed_checks(self, repo: RemoteRepo, sha: str, *, logs: bool = True) -> list | None:
        if self.failed is None:
            return None
        # Without logs a job says no log; one that never ran still says why.
        return [f if logs else type(f)(f.name, f.url, "" if f.started else f.excerpt,
                                       started=f.started) for f in self.failed]

    def pull_files(self, repo: RemoteRepo, number: int) -> list[str]:
        return list(self.files.get(number, []))

    def close_pull(self, repo: RemoteRepo, number: int) -> None:
        self.closed.append(number)
        self.states[number] = "closed"

    def merge_pull(self, repo: RemoteRepo, number: int, *, sha: str) -> str:
        self.merged.append((number, sha))
        self.states[number] = "merged"
        return f"{number:040x}"

    def deployments(self, repo: RemoteRepo, sha: str) -> list:
        return list(self.deploys.get(sha, []))

    def revert_pull(self, repo: RemoteRepo, number: int, *, merge_sha: str, base: str,
                    title: str, body: str) -> PullRef:
        self.reverts.append({"number": number, "merge_sha": merge_sha, "base": base,
                             "title": title, "body": body})
        return PullRef(100 + number, f"https://git.example.test/aco/app/pull/{100 + number}")

    def request_review(self, repo: RemoteRepo, number: int, *, workspace_id: str,
                       user_id: str) -> str | None:
        self.reviews.append(number)
        return f"review-{number}"


@contextlib.asynccontextmanager
async def pipeline_world(tmp_path: Path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        origin = tmp_path / "origin.git"
        seed = tmp_path / "seed"
        seed.mkdir()
        sh(seed, "init", "-q", "-b", "main")
        (seed / "app.py").write_text("def fetch():\n    return 1\n")
        (seed / "README.md").write_text("hello\n")
        sh(seed, "add", "-A")
        sh(seed, "commit", "-q", "-m", "base")
        sh(tmp_path, "init", "-q", "--bare", str(origin))
        sh(seed, "push", "-q", str(origin), "main")
        sh(origin, "symbolic-ref", "HEAD", "refs/heads/main")
        w.base_sha = sh(seed, "rev-parse", "HEAD").strip()
        w.origin = origin
        w.git = SubprocessSafeGit()
        w.hosting = FakeHosting(origin)
        previous_git = gitops.set_safe_git(w.git)
        previous_hosting = set_hosting(w.hosting)
        run_files.set_root(tmp_path / "factory-runs")
        clones.set_root(tmp_path / "factory-git")
        _runner_id, w.runner_token = server_runner(w)
        set_policy(w)
        try:
            yield w
        finally:
            set_hosting(previous_hosting)
            gitops.set_safe_git(previous_git)
            run_files.set_root(None)
            clones.set_root(None)


# ─── what the tests do ───────────────────────────────────────────────


def tick(w) -> None:
    with Session(w.engine) as s:
        pipeline.tick(s)


def poll(w) -> list[str]:
    with Session(w.engine) as s:
        return pipeline.poll_factory_prs(s)


def set_policy(w, **values) -> None:
    """The workspace's policy is ``values``; the clarify stage is off unless
    they name it, so a test of the plan's path starts at the plan."""
    from src.db.models import FactoryPolicy

    values.setdefault("clarify", "off")
    with Session(w.engine) as s:
        s.merge(FactoryPolicy(workspace_id="wsid-a", policy=values))
        s.commit()


async def new_task(w, title: str = "Retry the fetch") -> str:
    r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
        "title": title, "description": "Retry the fetch twice.", "repo_slugs": [A_REPO]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def task(w, task_id: str):  # noqa: ANN201
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        row = s.get(FactoryTask, task_id)
        s.expunge(row)
        return row


def runs(w, task_id: str) -> list:
    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryRun).where(FactoryRun.task_id == task_id)
                              .order_by(FactoryRun.stage, FactoryRun.attempt)))
        for row in rows:
            s.expunge(row)
        return rows


def artifact(w, task_id: str, kind: str):  # noqa: ANN201
    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryArtifact).where(
            FactoryArtifact.task_id == task_id, FactoryArtifact.kind == kind)
            .order_by(FactoryArtifact.version)))
        for row in rows:
            s.expunge(row)
        return rows[-1] if rows else None


def remote_refs(w) -> dict[str, str]:
    out = sh(w.origin, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ", 1) for line in out.splitlines())


async def take(w) -> dict:
    r = await claim(w, w.runner_token)
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()


async def report(w, claimed: dict, **body) -> dict:
    payload = {"placement": "server", "lease": claimed["lease"], "outcome": "complete",
               "summary": "done", "usage": {"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.25}}
    payload.update(body)
    r = await w.client.post(f"{BASE}/runs/{claimed['run_id']}/result", json=payload,
                            headers=bearer(w.runner_token))
    assert r.status_code == 200, r.text
    return r.json()


async def work_on(w, claimed: dict, tmp: Path, files: dict[str, str], *,
                  message: str = "Retry the fetch\n\nFixes #3", upload: bool = True,
                  symlinks: dict[str, str] | None = None, **result) -> dict:
    """Play the server runner: fetch the bundle, commit ``files``, upload the
    series and report it. Returns the result body."""
    repo = claimed["repos"][0]
    bundle = run_files.path(claimed["run_id"], f"bundle/{repo['slug']}")
    work = tmp / f"work-{claimed['run_id'][:8]}"
    work.mkdir()
    sh(work, "init", "-q", "-b", "work")
    sh(work, "fetch", "-q", str(bundle), "+refs/*:refs/bundle/*")
    sh(work, "checkout", "-q", "-B", "work", repo["base_sha"])
    for rel, content in files.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(content)
    for rel, target in (symlinks or {}).items():
        (work / rel).symlink_to(target)
    sh(work, "add", "-A")
    sh(work, "commit", "-q", "-m", message)
    series = sh(work, "format-patch", "--stdout", f"{repo['base_sha']}..HEAD").encode()
    if upload:
        r = await w.client.put(
            f"{BASE}/runs/{claimed['run_id']}/patches/{repo['slug']}", content=series,
            headers={**bearer(w.runner_token), LEASE_HEADER: claimed["lease"]})
        assert r.status_code == 200, r.text
        assert r.json()["sha256"] == hashlib.sha256(series).hexdigest()
    return await report(w, claimed, **{
        "summary": "Made the fetch retry twice. Closes #3",
        "patches": [{"repo_slug": repo["slug"], "sha256": hashlib.sha256(series).hexdigest(),
                     "commits": 1}], **result})


async def decide(w, task_id: str, gate: str, verb: str, who: str = "owner_a", **body):  # noqa: ANN201
    return await w.client.post(f"{API}/tasks/{task_id}/{gate}/{verb}", json=body,
                               headers=w.h(who, "ws-a"))


async def to_plan_gate(w, task_id: str) -> str:
    """The plan run made, claimed and answered; returns the plan's sha256."""
    tick(w)
    await report(w, await take(w), summary=PLAN)
    plan = artifact(w, task_id, "plan")
    assert task(w, task_id).status == "awaiting_plan_approval"
    return plan.sha256


#: A check that runs the code's tests: what lets a change through at L2.
TESTS = "python -m pytest -q"


async def pass_checks(w, task_id: str) -> None:
    """The task's VERIFY run, if one waits: every check passed."""
    if task(w, task_id).status != "verifying":
        return
    verify = await take(w)
    assert verify["stage"] == "verify", verify["stage"]
    checks = [{"kind": "check", "command": c, "outcome": "passed", "exit_code": 0,
               "output": f"output of {c}"} for c in verify["verify_commands"]]
    await report(w, verify, summary=f"{len(checks)} of {len(checks)} passed", checks=checks,
                 usage={"tokens_in": 0, "tokens_out": 0, "cost_usd": 0})
    tick(w)


async def to_diff_gate(w, task_id: str, tmp: Path, files=None) -> dict:
    sha = await to_plan_gate(w, task_id)
    r = await decide(w, task_id, "plan", "approve", sha256=sha)
    assert r.status_code == 200, r.text
    claimed = await take(w)
    await work_on(w, claimed, tmp, files or {"app.py": "def fetch():\n    return 2\n"})
    tick(w)
    return claimed
