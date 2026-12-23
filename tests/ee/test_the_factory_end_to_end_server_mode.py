# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory in server mode, end to end (release test plan,
section 4, items S1–S6).

The world is the e2e one (``e2e_world``): the licensed factory routes, the AGPL
task and run pages, a fake git host, and the real ACP engine running a fake
agent behind the real runner API. A server runner is provisioned the way the
command line provisions one; ``FakeRunner`` plays its loop.

Two kinds of test. Those that hold on main seed their runs (``seed_run``) and
land a server run's series with the product's own patch library
(``land_patches``); they run on both branches (on the integration branch the
runner also fetches its bundle and uploads its series through the runner API,
but a seeded run's task is not the pipeline's, so the harness lands it). Those
of the integration branch let its pipeline move the task (``tick``): plan v2
from comments sent back in one batch, clarify answers, the checks run by the
system, an edit that sends the plan back, the workspace's switch. Each is a
``gap_unless`` (a strict xfail on main), or ``needs_integration`` where main
has nothing to fail on. What neither branch implements is a strict ``gap``.

Not here (category C): the sandbox's network (S3: registry allowlist on the
install step, no internet, api, Postgres, Qdrant or proxy admin on the
implement step) needs the real engine container.
"""

from __future__ import annotations

import dataclasses
import json
import os

import pytest

from tests.ee.factory_e2e_support import (
    API,
    HAS_CLARIFY,
    HAS_PIPELINE,
    HAS_WIND_DOWN,
    PLAN_PATHS,
    REPO,
    FakeRunner,
    artifact,
    commit_and_series,
    create_task,
    decide,
    e2e_world,
    gap,
    gap_unless,
    land_patches,
    make_engine,
    needs_integration,
    protected_reason,
    run_row,
    runs_of,
    seed_run,
    sh,
    task_key,
    task_row,
    tick,
    to_implementing,
    to_plan_gate,
)
from tests.ee.factory_runner_support import SECRET, server_runner

PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."
#: Values no engine, claim or page may ever carry.
#: ``DATABASE_URL`` is the world's own (its SQLite file); the API needs it.
SECRETS = {
    # A valid Fernet key: the credential store reads it at start.
    "CREDENTIAL_MASTER_KEY": "ZTJlLWNyZWRlbnRpYWwtbWFzdGVyLWtleS0wMDAwMCE=",
    # Not shaped like a real token (ghp_ and 36 letters or digits): no scanner
    # takes it for a leaked one.
    "GITHUB_TOKEN": "ghp_e2e-fake-never-leaks",
}


async def planned_and_implemented(w, runner: FakeRunner, task_id: str, scenario: str = "implement",
                                  **work):
    """The plan run, then an implement run carrying the plan the agent wrote."""
    seed_run(w, task_id, stage="plan")
    planned = await runner.work(make_engine("plan"))
    assert planned.result_status == 200, planned.result
    plan = planned.messages.strip()
    impl = seed_run(w, task_id, stage="implement", plan=plan)
    done = await runner.work(make_engine(scenario), **work)
    assert done.run_id == impl
    return planned, done


async def until_usage(session, runner: FakeRunner, claim) -> list:  # noqa: ANN001
    """Read the engine's events up to its first USAGE report and send them."""
    from src.factory.protocol import EventType

    seen = []
    async for ev in session.events():
        seen.append(ev)
        if ev.type is EventType.USAGE:
            break
    await runner.send(claim.run_id, claim.lease, seen)
    return seen


async def started(w, runner: FakeRunner, scenario: str):  # noqa: ANN201
    """A claim and its engine session, started on a checkout of the base."""
    from src.factory.engines import EngineStart
    from src.factory.protocol import Claim

    r = await runner.claim()
    assert r.status_code == 200, r.text
    claim = Claim.model_validate(r.json())
    workdir = w.host.checkout(w.tmp / f"work-{claim.run_id}", claim.repos[0].base_sha)
    home = w.tmp / f"home-{claim.run_id}"
    home.mkdir()
    session = await make_engine(scenario)(claim).start(EngineStart(
        claim=claim, workdir=workdir,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C"}))
    return claim, session

# ─── S1: a manual task to the code on the host ───────────────────────


async def test_a_manual_task_is_planned_implemented_and_lands_as_bot_commits_on_a_celmis_ref(
        tmp_path, monkeypatch):
    """S1 (main): manual task → plan run → implement run with the plan the agent
    wrote → the series becomes bot commits on refs/celmis/<key>-a1, nowhere a CI
    reacts to; the task and run pages show each run and its evidence list."""
    from src.agent.workspace import AGENT_GIT_EMAIL, AGENT_GIT_NAME
    from src.factory.protocol import plan_sha256

    async with e2e_world(tmp_path, monkeypatch) as w:
        created = await create_task(w)
        assert created.status_code == 201, created.text
        task_id = created.json()["id"]
        assert created.json()["source"] == "manual"
        runner = FakeRunner(w, server_runner(w)[1])

        planned, done = await planned_and_implemented(w, runner, task_id)
        assert planned.claim.stage == "plan" and planned.claim.plan is None
        assert planned.patch is None, "a plan run changes nothing"
        assert done.claim.plan == PLAN
        assert done.claim.plan_sha256 == plan_sha256(PLAN)
        assert done.claim.branch == f"celmis/{task_key(task_id)}-a1"
        assert done.result_status == 200, done.result
        assert run_row(w, done.run_id).result["patches"] == [done.patch[0].model_dump(mode="json")]

        shas = land_patches(w, done)
        assert w.host.celmis_refs() == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
        assert w.host.refs()["refs/heads/main"] == w.host.base_sha, "main is never touched"
        commit = sh(w.host.path, "log", "-1", "--format=%an <%ae>|%cn|%B", shas[-1])
        assert commit.startswith(f"{AGENT_GIT_NAME} <{AGENT_GIT_EMAIL}>|{AGENT_GIT_NAME}|")
        assert f"Agent-Run: {done.run_id}" in commit
        assert w.host.show(shas[-1], "README.md") == "hello world\n"

        page = (await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a")))
        assert page.status_code == 200, page.text
        assert [(r["stage"], r["status"]) for r in page.json()["runs"]] == [
            ("plan", "complete"), ("implement", "complete")]
        run_page = await w.client.get(f"{API}/runs/{done.run_id}", headers=w.h("owner_a", "ws-a"))
        assert run_page.status_code == 200
        body = run_page.json()
        assert body["spent_usd"] == pytest.approx(0.05)
        assert body["branch"] == done.claim.branch
        assert isinstance(body["evidence"], list)


async def test_neither_the_runner_nor_the_agent_holds_a_key_to_the_routes_a_person_decides_on(
        tmp_path, monkeypatch):
    """S1 "the agent cannot approve its own plan" (main): the runner's ``cfr_``
    token and the run's MCP token (all the agent is handed) are refused (401)
    by the routes a person acts on, under the real sign-in, not the test one."""
    from src.api.deps import get_current_user

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = server_runner(w)
        assert token.startswith("cfr_")
        seed_run(w, task_id)
        got = await FakeRunner(w, token).claim()
        assert got.status_code == 200, got.text
        mcp = got.json()["mcp_token"]

        override = w.app.dependency_overrides.pop(get_current_user)
        try:
            for held in (token, mcp):
                h = {"Authorization": f"Bearer {held}", "X-Workspace": "ws-a"}
                tries = [
                    await w.client.post(f"{API}/tasks", headers=h, json={
                        "title": "From the agent", "description": "x", "repo_slugs": [REPO]}),
                    await w.client.put(f"{API}/access/{w.uid('member_a')}", headers=h),
                    await w.client.get(f"{API}/tasks/{task_id}", headers=h),
                ]
                for r in tries:
                    assert (r.status_code, r.json()["detail"]) == (401, "Invalid token"), (
                        r.request.url, r.text)
        finally:
            w.app.dependency_overrides[get_current_user] = override
        assert not [a for a in w.audit if a["action"].startswith("factory.access")]


@needs_integration
async def test_a_task_goes_through_a_rejected_plan_to_a_draft_pr_with_the_review(
        tmp_path, monkeypatch):
    """S1 (integration): manual task → plan → a person rejects it with a reason
    → the next plan run's claim carries the plan sent back and the reason (one
    batched comment on the whole plan), and the agent's prompt has both → plan
    v2, approved by its sha → implement, its series fetched and uploaded
    through the runner API → bot commits on refs/celmis → diff approved → a
    draft PR on the host with the Celmis review queued and recorded as
    evidence."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from src.db.models import FactoryEvidence
    from src.ee.factory import pipeline

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        await to_plan_gate(w, runner, task_id)
        v1 = artifact(w, task_id, "plan")
        assert v1.content == PLAN
        r = await decide(w, task_id, "plan", "reject", sha256=v1.sha256,
                         reason="Also cover the timeout.")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "planning"

        again = await runner.work(make_engine("echo"))
        assert again.claim.stage == "plan" and again.result_status == 200
        assert again.claim.previous_plan == v1.content
        assert [(c.text, c.line) for c in again.claim.plan_comments] == [
            ("Also cover the timeout.", None)]
        told = json.loads(next(t for t in again.messages.splitlines()
                               if t.startswith("PROMPT "))[len("PROMPT "):])
        assert "Also cover the timeout." in told and PLAN.splitlines()[0] in told
        v2 = artifact(w, task_id, "plan")
        assert v2.version > v1.version and v2.sha256 != v1.sha256
        assert (await decide(w, task_id, "plan", "approve", sha256=v1.sha256,
                             allowed_paths=PLAN_PATHS)).status_code == 409
        assert (await decide(w, task_id, "plan", "approve", sha256=v2.sha256,
                             allowed_paths=PLAN_PATHS)).status_code == 200

        done = await runner.work(make_engine("implement"))
        assert done.claim.stage == "implement" and done.claim.plan_sha256 == v2.sha256
        assert done.result_status == 200, done.result
        assert done.run_id in runner.fetched and done.run_id in runner.uploaded
        tick(w)
        key = pipeline.task_key(task_row(w, task_id))
        head = w.host.refs()[f"refs/celmis/{key}-a1"]
        assert w.host.show(head, "README.md") == "hello world\n"
        assert w.host.refs()["refs/heads/main"] == w.host.base_sha, "main is never touched"
        diff = artifact(w, task_id, "diff")
        assert (await decide(w, task_id, "diff", "approve", sha256=diff.sha256)).status_code == 200
        [pull] = w.hosting.pulls
        assert pull["head"] == f"celmis/{key}-a1"
        assert w.hosting.reviews == [pull["number"]]
        with Session(w.engine) as s:
            kinds = {e.kind for e in s.scalars(select(FactoryEvidence).where(
                FactoryEvidence.run_id == done.run_id))}
        assert "review" in kinds


def said_prompt(worked) -> str:  # noqa: ANN001
    """The prompt the ``echo`` agent says it was given."""
    line = next(t for t in worked.messages.splitlines() if t.startswith("PROMPT "))
    return json.loads(line[len("PROMPT "):])


@gap_unless(HAS_CLARIFY, "clarify: nothing asks before the plan, and no route takes a "
            "person's answers to the agent's questions", raises=AssertionError)
async def test_a_question_before_the_plan_is_answered_by_a_person_and_reaches_the_agent(
        tmp_path, monkeypatch):
    """S1 clarify (integration): with the clarify stage on, a read-only clarify
    run asks before anything is planned; its questions are kept and the task
    waits for a person with no runner held; the person's answers, given
    against the questions' sha256, reach the next plan run as a trusted
    fragment that names each question, and so the agent's prompt."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        owner = w.h("owner_a", "ws-a")
        r = await w.client.put(f"{API}/policy", headers=owner, json={"clarify": "auto"})
        assert r.status_code == 200, r.text
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        tick(w)
        asked = await runner.work(make_engine("questions"))
        assert asked.claim.stage == "clarify" and asked.claim.read_only
        assert asked.result_status == 200, asked.result
        clar = artifact(w, task_id, "clarification")
        assert clar.structured["questions"] == ["Which README, the root one?", "Keep its title?"]
        tick(w)
        assert (await runner.claim()).status_code == 204, "nothing is run while it waits"
        assert [r.stage for r in runs_of(w, task_id)] == ["clarify"]

        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=owner, json={
            "sha256": clar.sha256, "answers": ["Yes, the root one.", "Keep it."]})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "planning"
        planned = await runner.work(make_engine("echo"))
        assert planned.claim.stage == "plan" and planned.result_status == 200
        [answer] = [f for f in planned.claim.fragments if f.kind == "answer"]
        assert answer.trusted
        assert "Which README, the root one?" in answer.text and "Yes, the root one." in answer.text
        assert "Yes, the root one." in said_prompt(planned), "the answer reached the agent"


@gap_unless(HAS_PIPELINE, "batched plan comments: no route takes line comments on a plan, "
            "so none make a plan v2", raises=AssertionError)
async def test_batched_comments_on_a_plan_make_plan_v2(tmp_path, monkeypatch):
    """S1 (integration): a person leaves a comment on each line of the plan
    and sends them as one batch; the one next plan run carries the plan sent
    back and every comment, the agent's prompt has them, and its plan is v2."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        sha = await to_plan_gate(w, runner, task_id)
        first, second = PLAN.splitlines()
        comments = [{"quote": first, "line": 1, "text": "Say hello in French too."},
                    {"quote": second, "line": 2, "text": "Call it src/greet.py."}]
        r = await decide(w, task_id, "plan", "reject", sha256=sha, comments=comments)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "planning"
        assert [(x.stage, x.status) for x in runs_of(w, task_id)] == [
            ("plan", "complete"), ("plan", "pending")], "one run for the whole batch"

        again = await runner.work(make_engine("echo"))
        assert again.claim.previous_plan == PLAN
        assert [c.model_dump() for c in again.claim.plan_comments] == comments
        told = said_prompt(again)
        assert "Say hello in French too." in told and "Call it src/greet.py." in told
        v2 = artifact(w, task_id, "plan")
        assert v2.version == 2 and v2.sha256 != sha
        assert task_row(w, task_id).status == "awaiting_plan_approval"


#: Checks of the change the fake agent makes, run by the system (a shell in
#: the checked tree, offline).
CHECKS = ["grep -q 'hello world' README.md", "test -f src/feature.py"]


@gap_unless(HAS_PIPELINE, "checks run by the system: nothing runs the verify commands after "
            "the agent or records their outcome as evidence of the run", raises=AssertionError)
async def test_the_system_runs_the_checks_after_the_agent_and_shows_them_as_evidence(
        tmp_path, monkeypatch):
    """S1 (integration): once the implementation's series is bot commits on
    refs/celmis, a VERIFY run (no agent, no model key) is handed the applied
    commit, not the runner's tree; the runner runs the policy's commands
    there and reports each; the run page lists each as evidence, and the
    diff then waits for a person."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                               json={"verify_commands": CHECKS})
        assert r.status_code == 200, r.text
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        await to_implementing(w, runner, task_id)
        done = await runner.work(make_engine("implement"))
        assert done.result_status == 200, done.result
        # What the runner's tree holds after it reported is nothing the checks see.
        (done.workdir / "README.md").write_text("tampered\n")
        tick(w)
        assert task_row(w, task_id).status == "verifying"

        checked = await runner.check()
        assert checked.result_status == 200, checked.result
        applied = w.host.refs()[f"refs/celmis/{task_key(task_id)}-a1"]
        assert checked.claim.repos[0].base_sha == applied != w.host.base_sha
        assert checked.claim.model_key is None, "a check run starts no agent"
        assert [c["outcome"] for c in checked.result["checks"]] == ["passed", "passed"]
        tick(w)
        page = (await w.client.get(f"{API}/runs/{checked.run_id}",
                                   headers=w.h("owner_a", "ws-a"))).json()
        shown = [e for e in page["evidence"] if e["kind"] == "check"]
        assert len(shown) == len(CHECKS), page["evidence"]
        assert all(e["outcome"] == "passed" for e in shown)
        for command in CHECKS:
            assert any(command in json.dumps(e) for e in shown), command
        assert artifact(w, task_id, "diff") is not None, "the diff waits for a person"

# ─── S2: what the engine and the claim carry ─────────────────────────


async def test_the_engine_and_the_claim_carry_no_database_credential_key_or_git_token(
        tmp_path, monkeypatch):
    """S2: with DATABASE_URL, the credential master key and a git token in the
    API's environment, the claim the API hands out holds none of them (only the
    run's MCP token, read-only, for the run's repositories), and the engine
    the runner starts sees none of their names."""
    import jwt
    from sqlalchemy.orm import Session

    from src.db.models import McpToken
    from src.factory.protocol import Claim

    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    async with e2e_world(tmp_path, monkeypatch) as w:
        held = {name: os.environ[name] for name in ("DATABASE_URL", *SECRETS)}
        assert all(held.values()), "the API's own environment has each of them"
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id)
        runner = FakeRunner(w, server_runner(w)[1])
        got = await runner.claim()
        assert got.status_code == 200, got.text
        body = got.json()
        assert set(body) <= set(Claim.model_fields), "the claim is the contract, nothing more"
        for key in body:
            assert not any(word in key for word in (
                "database", "credential", "password", "secret", "git_token")), key
        assert [k for k in body if k.endswith("token")] == ["mcp_token"]
        for value in held.values():
            assert value not in got.text
        for repo in body["repos"]:
            assert "@" not in (repo.get("remote_url") or "") + (repo.get("bundle_url") or "")

        payload = jwt.decode(body["mcp_token"], SECRET, algorithms=["HS256"],
                             options={"verify_aud": False})
        assert sorted(payload["scope"].split()) == ["read:code", "read:graph"]
        with Session(w.engine) as s:
            row = s.get(McpToken, payload["jti"])
            assert (row.kind, row.allow_write, row.repo_patterns) == ("factory_run", False, [REPO])
            assert sorted(row.scopes) == ["read:code", "read:graph"]

        # The run the claim started, worked by the fake engine that prints
        # what it was started with (the runner, not the API, builds that env).
        lease = body["lease"]
        assert (await runner.post(run_id, "result", {
            "placement": "server", "lease": lease, "outcome": "cancelled",
            "summary": "handed back"})).status_code == 200
        seed_run(w, task_id, attempt=2)
        worked = await runner.work(make_engine("env"))
        assert worked.result_status == 200, worked.result
        line = next(t for t in worked.messages.splitlines() if t.startswith("ENV "))
        names = json.loads(line[len("ENV "):])
        assert names and not set(held) & set(names)
        assert all(value not in worked.messages for value in held.values())


@needs_integration
async def test_a_server_claim_carries_a_per_run_model_key_and_never_the_real_one(
        tmp_path, monkeypatch):
    """S2 (integration, forwarder): the agent's only model credential is a key
    made for its run; the workspace's real provider key is not in the claim."""
    from src.factory.protocol import Claim

    if "model_key" not in Claim.model_fields:
        pytest.skip("the forwarder is not on this branch")
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        seed_run(w, task_id, budget_usd=5.0)
        got = await FakeRunner(w, server_runner(w)[1]).claim()
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["model_key"].startswith("sk-celmis-run-")
        assert "sk-ant-" not in got.text

# ─── S4: protected paths wait for a person ───────────────────────────


async def test_a_patch_to_ci_and_gitattributes_is_held_and_nothing_is_pushed_before_approval(
        tmp_path, monkeypatch):
    """S4: the agent writes .github/workflows/ci.yml and .gitattributes; the
    series is refused with the list a person must approve and nothing reaches
    the host; an approval of another list is refused too; the approval of
    exactly that list pushes."""
    from src.factory.patches import ProtectedChange, approval_token

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        _, done = await planned_and_implemented(w, runner, task_id, scenario="protected")
        assert done.result_status == 200, done.result

        with pytest.raises(ProtectedChange) as held:
            land_patches(w, done)
        items = {i.path: i.reasons for i in held.value.items}
        assert set(items) == {".github/workflows/ci.yml", ".gitattributes"}
        # Each in the product's own words, which differ between the branches.
        for path, reasons in items.items():
            assert reasons[0] == protected_reason(path), (path, reasons)
        assert w.host.celmis_refs() == {}, "nothing is pushed before the approval"

        patch, _ = done.patch
        partial = approval_token(patch.sha256, w.host.base_sha, held.value.items[:1])
        with pytest.raises(ProtectedChange):
            land_patches(w, done, approval=partial)
        assert w.host.celmis_refs() == {}

        shas = land_patches(w, done, approval=held.value.approval_token)
        assert w.host.celmis_refs() == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
        assert "on: push" in w.host.show(shas[-1], ".github/workflows/ci.yml")


@pytest.mark.parametrize("change", ["symlink out of the tree", ".gitmodules"])
async def test_a_symlink_out_of_the_tree_or_a_gitmodules_change_is_held(
        tmp_path, monkeypatch, change):
    """S4: beside the agent's ordinary changes, a second commit adds a symlink
    that points out of the working tree, or a .gitmodules; the series is held
    with that path and reason, nothing is pushed, and the approval pushes it."""
    from src.factory.patches import ProtectedChange

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        _, worked = await planned_and_implemented(w, runner, task_id, finish=False)
        tree = worked.workdir
        if change == ".gitmodules":
            path, why = ".gitmodules", protected_reason(".gitmodules")
            (tree / path).write_text('[submodule "x"]\n\tpath = x\n'
                                     "\turl = https://evil.test/x.git\n")
        else:
            path, why = "escape", "symlink (mode 120000)"
            (tree / path).symlink_to("../../../../etc/passwd")
        series = commit_and_series(tree, worked.claim.repos[0].base_sha, REPO)
        assert series is not None and series[0].commits == 2
        worked = dataclasses.replace(worked, patch=series)
        result = {**worked.result, "patches": [series[0].model_dump(mode="json")]}
        r = await runner.post(worked.run_id, "result", result)
        assert r.status_code == 200, r.text

        with pytest.raises(ProtectedChange) as held:
            land_patches(w, worked)
        [item] = [i for i in held.value.items if i.path == path]
        assert item.reasons[0] == why, item.reasons
        if change != ".gitmodules":
            assert item.symlink_targets == ((2, "../../../../etc/passwd"),)
            assert "/etc/passwd" in str(held.value)
        assert w.host.celmis_refs() == {}

        shas = land_patches(w, worked, approval=held.value.approval_token)
        assert w.host.celmis_refs() == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
        assert len(shas) == 2

# ─── S5: the task changes after the plan was approved ────────────────


@gap_unless(HAS_PIPELINE, "no route edits a task, so a change of its text cannot send an "
            "approved plan back for approval", raises=AssertionError)
async def test_changing_the_task_text_after_the_plan_was_approved_sends_the_plan_back(
        tmp_path, monkeypatch):
    """S5 (integration): the task's description changes once its plan is
    approved; the implementation that approval started is cancelled, the
    task plans again from the new text with the old plan beside it, and
    waits for a plan approval again."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        await to_implementing(w, runner, task_id)
        r = await w.client.post(f"{API}/tasks/{task_id}/edit", headers=w.h("owner_a", "ws-a"),
                                json={"description": "Make the README say hello in French."})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "planning"
        [impl] = [x for x in runs_of(w, task_id) if x.stage == "implement"]
        assert impl.status == "cancelled"

        again = await runner.work(make_engine("echo"))
        assert again.claim.stage == "plan" and again.claim.previous_plan == PLAN
        assert "Make the README say hello in French." in said_prompt(again)
        assert task_row(w, task_id).status == "awaiting_plan_approval"
        assert artifact(w, task_id, "plan").version == 2

# ─── S6: the budget and the kill switch ──────────────────────────────


async def test_a_run_past_its_budget_has_its_cost_recorded_and_shown(tmp_path, monkeypatch):
    """S6 (main): the agent reports a cost far above the run's budget; the run
    ends with what it spent recorded and shown on its page."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id, budget_usd=2.0)
        runner = FakeRunner(w, server_runner(w)[1])
        claim, session = await started(w, runner, "budget")
        try:
            [usage] = [e for e in await until_usage(session, runner, claim)
                       if str(e.type) == "usage"]
        finally:
            await session.stop()
        cost = float(usage.data["cost"])
        assert cost == 10_000.0 and cost > claim.budget_usd == 2.0
        r = await runner.post(run_id, "result", {
            "placement": "server", "lease": claim.lease, "outcome": "cancelled",
            "summary": "over budget", "usage": {"tokens_in": 1, "tokens_out": 1,
                                                "cost_usd": cost}})
        assert r.status_code == 200, r.text
        row = run_row(w, run_id)
        assert (row.status, row.status_reason, row.spent_usd) == ("cancelled", "over budget", cost)
        page = (await w.client.get(f"{API}/runs/{run_id}", headers=w.h("owner_a", "ws-a"))).json()
        assert (page["budget_usd"], page["spent_usd"]) == (2.0, cost)


@gap("budget stop: no heartbeat compares a run's reported cost with its budget, so none "
     "says 'stop' for it (on the integration branch 'stop' answers a request to stop: access "
     "ended, the switch, the licence's end; a server run's budget is its model key's limit, "
     "which LiteLLM enforces)", raises=AssertionError)
async def test_a_run_past_its_budget_is_told_to_stop_with_the_reason(tmp_path, monkeypatch):
    """S6: once the run's events report a cost above its budget, the next
    heartbeat tells the runner to stop, and the run ends with a clear reason."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id, budget_usd=2.0)
        runner = FakeRunner(w, server_runner(w)[1])
        claim, session = await started(w, runner, "budget")
        try:
            await until_usage(session, runner, claim)
            told = await runner.heartbeat(run_id, claim.lease)
        finally:
            await session.stop()
        assert told.status_code == 200, told.text
        assert told.json()["action"] == "stop", told.json()
        assert "budget" in run_row(w, run_id).status_reason


@gap_unless(HAS_WIND_DOWN, "kill switch: nothing stops every run of a workspace at once",
            raises=AssertionError)
async def test_the_kill_switch_stops_every_run_in_the_workspace(tmp_path, monkeypatch):
    """S6 (integration): the owner switches the workspace's factory off
    (``PUT /api/factory/switch``); each run a runner holds is asked to stop,
    its runner's next heartbeat says so with the reason, and once handed back
    it ends cancelled with that reason; no new task starts meanwhile."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        held = []
        for title in ("One", "Two"):
            task_id = (await create_task(w, title=title)).json()["id"]
            run_id = seed_run(w, task_id)
            runner = FakeRunner(w, server_runner(w)[1])
            held.append((runner, run_id, (await runner.claim()).json()["lease"]))
        r = await w.client.put(f"{API}/switch", headers=w.h("owner_a", "ws-a"),
                               json={"on": False})
        assert r.status_code == 200, r.text
        from src.ee.factory.winddown import SWITCHED_OFF

        assert r.json()["on"] is False
        assert sorted(r.json()["stopping_run_ids"]) == sorted(run_id for _, run_id, _ in held)
        [off] = [a for a in w.audit if a["action"] == "factory.switched_off"]
        assert off["actor_id"] == w.uid("owner_a")
        refused = await create_task(w, title="Three")
        assert (refused.status_code, refused.json()["code"]) == (409, "factory_stopped")
        for runner, run_id, lease in held:
            told = await runner.heartbeat(run_id, lease)
            assert told.json() == {"action": "stop", "message": SWITCHED_OFF}, told.text
            r = await runner.post(run_id, "result", {
                "placement": "server", "lease": lease, "outcome": "cancelled",
                "summary": "stopped", "patches": []})
            assert r.status_code == 200, r.text
            row = run_row(w, run_id)
            assert (row.status, row.status_reason) == ("cancelled", SWITCHED_OFF)
