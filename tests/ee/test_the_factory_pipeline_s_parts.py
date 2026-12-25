# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The pieces the pipeline is made of: its policy and its defaults, the plan's
file boundary, the result hook, the series upload route, and the worker that
a new task wakes."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

from src.ee.factory import pipeline, policy, runner_service
from src.factory import run_files
from src.factory.protocol import LEASE_HEADER, PROTOCOL_HEADER, PROTOCOL_VERSION
from src.factory.states import RunStatus
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    new_task,
    pipeline_world,
    runs,
    take,
    task,
    tick,
)
from tests.ee.factory_runner_support import BASE, bearer

# ─── the policy ──────────────────────────────────────────────────────


def test_the_recommended_answers_are_the_defaults():
    """Q17.2: the diff gate is on; Q17.9: two attempts a task, five run budgets
    a task; the runs are the server's, on an API key."""
    p = policy.from_document(None)
    assert p.diff_gate is True and p.push_before_diff_review is False
    assert p.max_attempts == 2
    assert p.run_budget_usd == 5.0 and p.task_cost_limit_usd == 25.0
    assert (p.engine, p.model_source) == ("claude-code", "api_key")
    assert policy.DEFAULTS["max_attempts"] == 2


def test_a_stored_answer_changes_the_value_and_a_bad_one_is_ignored():
    p = policy.from_document({"push_before_diff_review": True, "max_attempts": 3,
                              "task_cost_multiple": 2, "protected_paths": ["infra/**"]})
    assert p.diff_gate is False and p.max_attempts == 3 and p.task_cost_limit_usd == 10.0
    assert p.protected_paths == ("infra/**",)
    bad = policy.from_document({"push_before_diff_review": "yes", "max_attempts": 0,
                                "run_budget_usd": float("nan"), "protected_paths": "x"})
    assert bad == policy.from_document(None)


# ─── the plan's boundary ─────────────────────────────────────────────


def test_the_plan_names_its_files_under_its_files_heading():
    plan = ("Do it.\n\n- not/a/boundary.py\n\n## Files\n\n- `src/app.py`\n* docs/**\n"
            "- tests/test_app.py (new)\n- ../escape.py\n- /etc/passwd\n\n## Checks\n\n- pytest\n")
    assert pipeline.plan_paths(plan) == ["src/app.py", "docs/**", "tests/test_app.py"]
    assert pipeline.plan_paths("No heading at all.\n- app.py\n") == []


@pytest.mark.parametrize("path", ["../x", "/abs", "a/../b", "a//b", "a b", ""])
def test_a_boundary_stays_inside_the_repository(path):
    assert pipeline.check_path(path) is False


# ─── the result hook ─────────────────────────────────────────────────


def test_a_result_hook_runs_once_however_often_it_is_registered_and_cannot_break_a_result(
        monkeypatch):
    seen: list[tuple[str, RunStatus]] = []

    def hook(run_id: str, status: RunStatus) -> None:
        seen.append((run_id, status))

    def broken(run_id: str, status: RunStatus) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(runner_service, "_RESULT_HOOKS", [])
    runner_service.on_result(hook)
    runner_service.on_result(hook)
    runner_service.on_result(broken)
    runner_service._after_result("run-1", RunStatus.COMPLETE)
    assert seen == [("run-1", RunStatus.COMPLETE)]


async def test_the_pipeline_s_worker_registers_its_result_hook(tmp_path, monkeypatch):
    """Not an import: the worker, when it starts, and only then."""
    monkeypatch.setattr(pipeline, "TICK_SECONDS", 3600.0)
    async with pipeline_world(tmp_path, monkeypatch) as w:
        monkeypatch.setattr(runner_service, "_RESULT_HOOKS", [])
        monkeypatch.setenv("CELMIS_DISABLE_FACTORY_PIPELINE", "1")
        pipeline.start_worker(w.app)
        assert runner_service._RESULT_HOOKS == []        # the worker is kept off
        monkeypatch.delenv("CELMIS_DISABLE_FACTORY_PIPELINE")
        pipeline.start_worker(w.app)
        try:
            assert [pipeline.on_run_finished] == runner_service._RESULT_HOOKS
        finally:
            pipeline.stop_worker()


# ─── the series upload ───────────────────────────────────────────────


async def test_only_the_lease_holder_uploads_a_series_and_only_for_an_implementation(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        await new_task(w)
        tick(w)
        claimed = await take(w)          # a plan run
        url = f"{BASE}/runs/{claimed['run_id']}/patches/{A_REPO}"
        lease = {LEASE_HEADER: claimed["lease"]}
        r = await w.client.put(url, content=b"x", headers={**bearer(w.runner_token), **lease})
        assert r.status_code == 409      # not an implementation
        r = await w.client.put(url, content=b"x", headers={
            **bearer(w.runner_token), LEASE_HEADER: "z" * 32})
        assert r.status_code == 404      # not this run's lease
        r = await w.client.put(url, content=b"x", headers={
            **lease, PROTOCOL_HEADER: str(PROTOCOL_VERSION)})
        assert r.status_code == 401      # no runner token
        assert run_files.read(claimed["run_id"], f"patch/{A_REPO}") is None


def test_a_series_is_kept_by_its_fixed_name():
    run_id = "a0000000-0000-4000-8000-000000000001"
    assert run_files.patch_route(run_id, A_REPO) == (
        f"/api/factory/runner/runs/{run_id}/patches/{A_REPO}")
    with pytest.raises(run_files.RunFileError):
        run_files.path(run_id, "patch/../x")


async def test_a_series_upload_is_stored_whole(tmp_path, monkeypatch):
    from tests.ee.factory_pipeline_support import PLAN, artifact, decide, report

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PLAN)
        sha = artifact(w, task_id, "plan").sha256
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        claimed = await take(w)
        body = b"From " + b"0" * 40 + b" Mon Sep 17 00:00:00 2001\n"
        r = await w.client.put(f"{BASE}/runs/{claimed['run_id']}/patches/{A_REPO}",
                               content=body, headers={**bearer(w.runner_token),
                                                      LEASE_HEADER: claimed["lease"]})
        assert r.status_code == 200 and r.json() == {
            "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
        assert run_files.sha256(claimed["run_id"], f"patch/{A_REPO}") == hashlib.sha256(
            body).hexdigest()


# ─── the worker ──────────────────────────────────────────────────────


async def test_a_new_task_wakes_the_worker_which_makes_its_plan_run(tmp_path, monkeypatch):
    monkeypatch.delenv("CELMIS_DISABLE_FACTORY_PIPELINE", raising=False)
    monkeypatch.setattr(pipeline, "TICK_SECONDS", 3600.0)
    async with pipeline_world(tmp_path, monkeypatch) as w:
        pipeline.start_worker(w.app)
        try:
            await asyncio.sleep(0.2)     # the first pass, over nothing
            task_id = await new_task(w)
            for _ in range(100):
                if task(w, task_id).status == "planning" and runs(w, task_id):
                    break
                await asyncio.sleep(0.1)
            assert task(w, task_id).status == "planning"
            assert [r.stage for r in runs(w, task_id)] == ["plan"]
        finally:
            pipeline.stop_worker()


async def test_the_worker_does_nothing_without_a_factory_licence(tmp_path, monkeypatch):
    from src.ee import license as lic
    from src.ee import mount_enterprise

    monkeypatch.setattr(pipeline, "TICK_SECONDS", 3600.0)
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        mount_enterprise(w.app, env={lic.ENV_KEY: ""})
        pipeline.start_worker(w.app)
        try:
            pipeline.kick()
            await asyncio.sleep(0.5)
            assert task(w, task_id).status == "new"
        finally:
            pipeline.stop_worker()


# ─── what the review of the pipeline asked for ───────────────────────


def test_a_policy_the_claim_would_refuse_is_ignored_value_by_value():
    """At most 50 verify commands of at most 500 characters, and an engine and
    a model source a server runner may use, as a pair: else the default, so
    a mistyped policy cannot fail every task of the workspace."""
    from src.factory.protocol import MAX_SHORT

    assert policy.from_document({"verify_commands": ["pytest"] * 51}).verify_commands == ()
    assert policy.from_document({"verify_commands": ["x" * (MAX_SHORT + 1)]}).verify_commands == ()
    assert policy.from_document({"verify_commands": ["pytest"] * 50}).verify_commands == (
        "pytest",) * 50
    for doc in ({"engine": "no-such-engine"}, {"model_source": "subscription"},
                {"model_source": "nonsense"}):
        p = policy.from_document(doc)
        assert (p.engine, p.model_source) == ("claude-code", "api_key"), doc


async def test_a_policy_with_too_many_verify_commands_still_plans(tmp_path, monkeypatch):
    from tests.ee.factory_pipeline_support import set_policy

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, verify_commands=["pytest -q"] * 51, engine="no-such-engine")
        task_id = await new_task(w)
        tick(w)
        assert task(w, task_id).status == "planning"
        [run] = runs(w, task_id)
        assert run.engine == "claude-code" and "verify_commands" not in run.claim_spec


def test_the_plan_prompt_asks_for_the_format_the_boundary_is_read_from():
    from src.factory import protocol

    assert pipeline.PLAN_FORMAT is protocol.PLAN_FORMAT
    example = "1. change it\n\n## Files\n- src/app.py\n"
    assert "`## Files`" in pipeline.PLAN_FORMAT and pipeline.plan_paths(example) == ["src/app.py"]


def test_only_the_files_heading_names_the_boundary_and_never_the_whole_repository():
    plan = ("## Files I will not touch\n\n- secrets.py\n\n## Files\n\n- src/app.py\n- **\n"
            "- *\n- **/*.py\n- *.cfg\n- docs/**\n")
    assert pipeline.plan_paths(plan) == ["src/app.py", "docs/**"]
    assert pipeline.plan_paths("### files\n- a.py\n") == ["a.py"]
    assert pipeline.broad("**") and pipeline.broad("*.py") and not pipeline.broad("docs/**")


def test_a_git_that_is_not_installed_is_known():
    from src.factory import gitops
    from tests.factory._safe_git_for_tests import SubprocessSafeGit

    previous = gitops.set_safe_git(None)
    try:
        assert gitops.is_wired() is False
        gitops.set_safe_git(SubprocessSafeGit())
        assert gitops.is_wired() is True
    finally:
        gitops.set_safe_git(previous)


def test_a_run_file_is_written_by_a_writer_and_goes_one_by_one(tmp_path):
    run_files.set_root(tmp_path)
    try:
        run_id = "a0000000-0000-4000-8000-000000000002"
        digest = run_files.put_with(run_id, f"bundle/{A_REPO}",
                                    lambda dest: dest.write_bytes(b"PACK"))
        assert digest == hashlib.sha256(b"PACK").hexdigest()
        run_files.put(run_id, "transcript", b"t")
        assert run_files.names(run_id) == [f"bundle/{A_REPO}", "transcript"]
        assert run_files.run_ids() == [run_id]

        def broken(dest):  # noqa: ANN001,ANN202
            dest.write_bytes(b"half")
            raise OSError("disk full")

        with pytest.raises(OSError):
            run_files.put_with(run_id, f"bundle/{A_REPO}", broken)
        assert run_files.read(run_id, f"bundle/{A_REPO}") == b"PACK"
        assert run_files.names(run_id) == [f"bundle/{A_REPO}", "transcript"]  # no part left
        run_files.discard(run_id, f"bundle/{A_REPO}")
        assert run_files.names(run_id) == ["transcript"]
    finally:
        run_files.set_root(None)


def test_a_diff_is_cut_per_file_and_names_what_it_cuts():
    from src.factory import clones

    sections = [("big.json", "diff --git a/big.json b/big.json\n" + "+x\n" * 500),
                ("app.py", "diff --git a/app.py b/app.py\n+evil\n")]
    text, cut = clones.cut_sections(sections, per_file=100, total=1000)
    assert "+evil" in text and cut == ("big.json",)
    text, cut = clones.cut_sections(sections, per_file=100, total=100)
    assert cut == ("big.json", "app.py") and "+evil" not in text
    assert clones.section_path("diff --git a/a b/c.py b/a b/c.py") == "a b/c.py"
    assert clones.section_path('diff --git "a/\\303\\251" "b/\\303\\251"') is None


# ─── the provider: a draft PR, one per branch, and the secrets check ─


def _product(monkeypatch, handler):  # noqa: ANN001,ANN202
    import httpx

    from src.ee.factory import hosting

    monkeypatch.setattr("src.http.build_client",
                        lambda **kw: httpx.Client(transport=httpx.MockTransport(handler)))
    return hosting.ProductHosting()


def _repo(provider: str, full_name: str = "aco/app"):  # noqa: ANN202
    from src.ee.factory.hosting import RemoteRepo

    base = "https://api.github.com" if provider == "github" else "https://gitlab.com/api/v4"
    return RemoteRepo(workspace_id="wsid-a", slug=A_REPO, provider=provider, full_name=full_name,
                      url="https://git.example.test/aco/app.git", token="t", api_base=base,
                      api_token="t")


def test_the_pr_is_opened_as_a_draft_on_github_and_on_gitlab(monkeypatch):
    import json as _json

    import httpx

    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(_json.loads(request.content))
        if "merge_requests" in request.url.path:
            return httpx.Response(201, json={"iid": 4, "web_url": "https://gl/mr/4"})
        return httpx.Response(201, json={"number": 7, "html_url": "https://gh/pull/7"})

    product = _product(monkeypatch, handler)
    pull = product.open_pull(_repo("github"), head="celmis/K-a1", base="main", title="K: t",
                             body="b")
    assert pull.number == 7 and sent[-1]["draft"] is True
    pull = product.open_pull(_repo("gitlab"), head="celmis/K-a1", base="main", title="K: t",
                             body="b")
    assert pull.number == 4 and sent[-1]["title"] == "Draft: K: t"


def test_an_open_pr_of_the_branch_is_found_before_one_is_opened(monkeypatch):
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("head") == "aco:celmis/K-a1":
            return httpx.Response(200, json=[{"number": 3, "html_url": "https://gh/pull/3",
                                              "head": {"ref": "celmis/K-a1"}}])
        if request.url.params.get("source_branch") == "celmis/K-a1":
            return httpx.Response(200, json=[{"iid": 5, "web_url": "https://gl/mr/5",
                                              "source_branch": "celmis/K-a1"}])
        return httpx.Response(200, json=[])

    product = _product(monkeypatch, handler)
    assert product.find_pull(_repo("github"), head="celmis/K-a1").number == 3
    assert product.find_pull(_repo("github"), head="celmis/K-a2") is None
    assert product.find_pull(_repo("gitlab"), head="celmis/K-a1").number == 5


def test_the_secrets_check_passes_only_on_what_the_provider_answers(monkeypatch):
    import httpx

    answers: dict[str, httpx.Response] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        for tail, response in answers.items():
            if request.url.raw_path.decode().split("?")[0].endswith(tail):
                return response
        return httpx.Response(404)

    product = _product(monkeypatch, handler)
    answers.update({"/actions/secrets": httpx.Response(200, json={"total_count": 0}),
                    "/actions/organization-secrets": httpx.Response(200, json={"total_count": 0})})
    assert product.secrets_check(_repo("github")).passed is True
    answers["/actions/organization-secrets"] = httpx.Response(200, json={"total_count": 2})
    check = product.secrets_check(_repo("github"))
    assert check.passed is False and "2 organisation secrets" in check.detail
    answers["/actions/secrets"] = httpx.Response(403)
    assert product.secrets_check(_repo("github")).passed is False

    answers.clear()
    answers.update({"/projects/grp%2Fsub%2Fapp/variables": httpx.Response(
                        200, json=[{"key": "K", "protected": True}]),
                    "/groups/grp%2Fsub/variables": httpx.Response(200, json=[]),
                    "/groups/grp/variables": httpx.Response(200, json=[])})
    gl = _repo("gitlab", "grp/sub/app")
    assert product.secrets_check(gl).passed is True
    answers["/groups/grp/variables"] = httpx.Response(200, json=[{"key": "T", "protected": False}])
    assert product.secrets_check(gl).passed is False


def _github_ci(monkeypatch, *, check_runs: int = 200, actions: int = 200, status: int = 200,
               workflow_runs: list | None = None, statuses: list | None = None):  # noqa: ANN202
    import httpx

    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        asked.append(path)
        if path.endswith("/check-runs"):
            return httpx.Response(check_runs, json={"check_runs": []})
        if path.endswith("/actions/runs"):
            assert request.url.params["head_sha"] == "a" * 40 or "main" in str(request.url)
            return httpx.Response(actions, json={"workflow_runs": workflow_runs or []})
        if path.endswith("/status"):
            return httpx.Response(status, json={"state": "pending", "statuses": statuses or []})
        return httpx.Response(200, json={"default_branch": "main"})

    return _product(monkeypatch, handler), asked


def test_a_token_that_may_not_read_check_runs_reads_the_commit_s_actions_runs(monkeypatch):
    """A fine-grained GitHub token has no Checks permission: the latest run of
    each workflow is read instead, with the commit's own statuses."""
    runs = [{"id": 1, "workflow_id": 7, "run_attempt": 1, "status": "completed",
             "conclusion": "failure"},
            {"id": 1, "workflow_id": 7, "run_attempt": 2, "status": "completed",
             "conclusion": "success"},
            {"id": 2, "workflow_id": 8, "run_attempt": 1, "status": "in_progress",
             "conclusion": None}]
    product, asked = _github_ci(monkeypatch, check_runs=403, workflow_runs=runs)
    assert product.checks_state(_repo("github"), "a" * 40) == "pending"
    assert any(p.endswith("/actions/runs") for p in asked)
    runs[2].update(status="completed", conclusion="success")
    product, _ = _github_ci(monkeypatch, check_runs=403, workflow_runs=runs)
    assert product.checks_state(_repo("github"), "a" * 40) == "success"
    product, _ = _github_ci(monkeypatch, check_runs=403, workflow_runs=runs,
                            statuses=[{"state": "failure"}])
    assert product.checks_state(_repo("github"), "a" * 40) == "failure"


def test_a_combined_pending_status_with_no_status_is_no_ci(monkeypatch):
    product, _ = _github_ci(monkeypatch)
    assert product.checks_state(_repo("github"), "a" * 40) == "none"


def test_ci_the_token_may_read_neither_way_is_a_permission_to_grant(monkeypatch):
    import pytest

    from src.ee.factory.hosting import ChecksUnreadable

    product, _ = _github_ci(monkeypatch, check_runs=403, actions=403)
    with pytest.raises(ChecksUnreadable, match="403"):
        product.checks_state(_repo("github"), "a" * 40)
    product, _ = _github_ci(monkeypatch, status=403)
    with pytest.raises(ChecksUnreadable):
        product.checks_state(_repo("github"), "a" * 40)
    product, _ = _github_ci(monkeypatch, check_runs=403, actions=403)
    assert "403" in product.checks_readable(_repo("github"))
    product, _ = _github_ci(monkeypatch, check_runs=403)
    assert product.checks_readable(_repo("github")) == ""


def test_the_factory_asks_for_a_review_of_the_whole_pr(monkeypatch):
    """An incremental review skips a push of merge commits only; a merge that
    resolved a conflict changes code, so the factory's review is never one."""
    from types import SimpleNamespace

    from src.ee.factory import hosting

    asked: list = []

    def enqueue(provider, repo, number, **kw):  # noqa: ANN001,ANN202
        asked.append(kw["request"])
        return SimpleNamespace(status="queued", run_id="r-1", payload={})

    monkeypatch.setattr("src.review.dispatch.enqueue_review_run", enqueue)
    assert hosting.ProductHosting().request_review(_repo("github"), 7, workspace_id="wsid-a",
                                                   user_id="u") == "r-1"
    [request] = asked
    assert request.scope == "full"


def test_a_ci_job_that_never_ran_says_so_with_what_github_says_of_it(monkeypatch):
    """A job with no step that ran (the account's minutes or payments, no
    runner) is not started: its log is not read, its annotations say why. A
    job whose log cannot be read says its annotations, when they can be read.
    On GitLab a quota or runner failure is a job that never ran."""
    import httpx

    runs = [{"id": 1, "workflow_id": 7, "name": "CI", "status": "completed",
             "conclusion": "failure"}]
    jobs = [{"id": 21, "name": "test (ubuntu-latest)", "conclusion": "failure", "steps": []},
            {"id": 22, "name": "lint", "conclusion": "failure",
             "steps": [{"name": "ruff", "conclusion": "failure"}]}]
    billing = ("The job was not started because recent account payments have failed or your "
               "spending limit needs to be increased.")
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        asked.append(path)
        if path.endswith("/actions/runs"):
            return httpx.Response(200, json={"workflow_runs": runs})
        if path.endswith("/actions/runs/1/jobs"):
            return httpx.Response(200, json={"jobs": jobs})
        if path.endswith("/check-runs/21/annotations"):
            return httpx.Response(200, json=[{"annotation_level": "failure", "message": billing},
                                             {"annotation_level": "failure", "message": billing}])
        if path.endswith("/check-runs/22/annotations"):
            return httpx.Response(200, json=[{"message": "Process completed with exit code 1."}])
        if path.endswith("/jobs/22/logs"):
            return httpx.Response(404)
        if path.endswith("/status"):
            return httpx.Response(200, json={"statuses": []})
        raise AssertionError(f"unexpected {request.url}")

    product = _product(monkeypatch, handler)
    failed = product.failed_checks(_repo("github"), "a" * 40)
    assert [(f.name, f.started, f.excerpt) for f in failed] == [
        ("CI / test (ubuntu-latest)", False, billing),
        ("CI / lint", True, "Process completed with exit code 1.")]
    assert not any(p.endswith("/jobs/21/logs") for p in asked)
    asked.clear()
    quiet = product.failed_checks(_repo("github"), "a" * 40, logs=False)
    assert [(f.started, f.excerpt) for f in quiet] == [(False, billing),
                                                       (True, "failed at: ruff")]
    assert not any(p.endswith("/check-runs/22/annotations") for p in asked)

    def gitlab(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/pipelines"):
            return httpx.Response(200, json=[{"id": 5, "status": "failed"}])
        if path.endswith("/pipelines/5/jobs"):
            return httpx.Response(200, json=[
                {"id": 51, "name": "test", "failure_reason": "ci_quota_exceeded"},
                {"id": 52, "name": "lint", "failure_reason": "script_failure"}])
        if path.endswith("/trace"):
            return httpx.Response(200, text="")
        raise AssertionError(f"unexpected {request.url}")

    product = _product(monkeypatch, gitlab)
    assert [(f.name, f.started) for f in product.failed_checks(_repo("gitlab"), "a" * 40)] == [
        ("test", False), ("lint", True)]


def test_failed_ci_jobs_are_named_with_their_logs_read_only_from_github_s_storage(monkeypatch):
    """A failed commit's jobs: the latest run of each workflow, its failed
    jobs (a matrix job names its platform) with the lines of the log that say
    why. The log is followed to GitHub's own storage only, and a job whose
    log cannot be read says the steps it failed at; a job still running is
    waited for (None)."""
    import httpx

    runs = [{"id": 1, "workflow_id": 7, "name": "CI", "status": "completed",
             "conclusion": "failure"}]
    jobs = [{"id": 11, "name": "test (windows-latest)", "conclusion": "failure",
             "html_url": "https://github.com/aco/app/actions/runs/1/job/11",
             "steps": [{"name": "npm test", "conclusion": "failure"}]},
            {"id": 12, "name": "test (ubuntu-latest)", "conclusion": "success"},
            {"id": 13, "name": "test (macos-latest)", "conclusion": "failure",
             "steps": [{"name": "npm ci", "conclusion": "failure"}]}]
    log = "2026-12-23T12:00:00.0Z ok 12\n2026-12-23T12:00:00.0Z not ok 13 - dispose\n"
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        path = request.url.path
        if path.endswith("/actions/runs"):
            return httpx.Response(200, json={"workflow_runs": runs})
        if path.endswith("/actions/runs/1/jobs"):
            return httpx.Response(200, json={"jobs": jobs})
        if path.endswith("/jobs/11/logs"):
            return httpx.Response(302, headers={
                "location": "https://results.blob.core.windows.net/logs/11?sig=x"})
        if path.endswith("/jobs/13/logs"):
            return httpx.Response(302, headers={"location": "https://evil.example/logs/13"})
        if request.url.host == "results.blob.core.windows.net":
            assert "authorization" not in request.headers     # a signed URL, no token
            return httpx.Response(200, text=log)
        if path.endswith("/annotations"):
            return httpx.Response(403, json={"message": "Resource not accessible"})
        if path.endswith("/status"):
            return httpx.Response(200, json={"statuses": [
                {"state": "error", "context": "netlify", "description": "build failed",
                 "target_url": "https://app.netlify.test/1"}]})
        raise AssertionError(f"unexpected {request.url}")

    product = _product(monkeypatch, handler)
    failed = product.failed_checks(_repo("github"), "a" * 40)
    assert [(f.name, f.excerpt) for f in failed] == [
        ("CI / test (windows-latest)", "not ok 13 - dispose"),
        ("CI / test (macos-latest)", "failed at: npm ci"),
        ("netlify", "build failed")]
    assert not any("evil.example" in url for url in asked)
    assert failed[0].url.endswith("/job/11")
    assert [f.excerpt for f in product.failed_checks(_repo("github"), "a" * 40,
                                                     logs=False)][:2] == [
        "failed at: npm test", "failed at: npm ci"]
    runs[0].update(status="in_progress", conclusion=None)
    assert product.failed_checks(_repo("github"), "a" * 40) is None
