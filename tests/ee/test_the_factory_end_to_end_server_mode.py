# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory in server mode, end to end (release test plan,
section 4, items S1–S6).

The world is the e2e one (``e2e_world``): the licensed factory routes, the AGPL
task and run pages, a fake git host, and the real ACP engine running a fake
agent behind the real runner API. A server runner is provisioned the way the
command line provisions one; ``FakeRunner`` plays its loop.

On main nothing moves a task by itself and the API takes no patch upload: the
runs are seeded (``seed_run``) and a server run's series is landed with the
product's own patch library (``land_patches``). What the integration branch's
pipeline adds (gates, plan v2, the draft PR) is driven through its own API in
the tests marked ``needs_integration``; what nothing implements yet is a strict
``gap``.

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
    FACTORY_SWITCH,
    REPO,
    FakeRunner,
    commit_and_series,
    create_task,
    e2e_world,
    gap,
    land_patches,
    make_engine,
    needs_integration,
    run_row,
    seed_run,
    sh,
    task_key,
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
    → plan v2 carries the reason → approved by its sha → implement → series on
    refs/celmis → diff approved → a draft PR on the host with the Celmis review
    queued and recorded as evidence."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from src.db.models import FactoryEvidence
    from src.ee.factory import pipeline
    from tests.ee.factory_pipeline_support import (
        PLAN as PIPELINE_PLAN,
    )
    from tests.ee.factory_pipeline_support import (
        artifact,
        decide,
        new_task,
        pipeline_world,
        remote_refs,
        report,
        runs,
        take,
        task,
        tick,
        work_on,
    )

    monkeypatch.setenv(FACTORY_SWITCH, "1")
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PIPELINE_PLAN)
        v1 = artifact(w, task_id, "plan")
        r = await decide(w, task_id, "plan", "reject", sha256=v1.sha256,
                         reason="Also cover the timeout.")
        assert r.status_code == 200, r.text
        again = await take(w)
        assert again["stage"] == "plan"
        assert "Also cover the timeout." in [f["text"] for f in again["fragments"]]
        await report(w, again, summary=PIPELINE_PLAN + "- also the timeout\n")
        v2 = artifact(w, task_id, "plan")
        assert v2.version > v1.version and v2.sha256 != v1.sha256
        assert (await decide(w, task_id, "plan", "approve", sha256=v1.sha256)).status_code == 409
        assert (await decide(w, task_id, "plan", "approve", sha256=v2.sha256)).status_code == 200

        claimed = await take(w)
        assert claimed["stage"] == "implement" and claimed["plan_sha256"] == v2.sha256
        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        tick(w)
        key = pipeline.task_key(task(w, task_id))
        assert f"refs/celmis/{key}-a1" in remote_refs(w)
        diff = artifact(w, task_id, "diff")
        assert (await decide(w, task_id, "diff", "approve", sha256=diff.sha256)).status_code == 200
        [pull] = w.hosting.pulls
        assert pull["head"] == f"celmis/{key}-a1"
        assert w.hosting.reviews == [pull["number"]]
        impl = [r for r in runs(w, task_id) if r.stage == "implement"][0]
        with Session(w.engine) as s:
            kinds = {e.kind for e in s.scalars(select(FactoryEvidence).where(
                FactoryEvidence.run_id == impl.id))}
        assert "review" in kinds


@gap("clarify: nothing carries a person's answer back to the agent; heartbeat "
     "Control is always 'continue' and no route takes an answer", raises=AssertionError)
async def test_a_question_before_the_plan_is_answered_by_a_person_and_reaches_the_agent(
        tmp_path, monkeypatch):
    """S1 clarify: the agent asks before it plans; the run waits for a person;
    the person's answer reaches the runner as a steer."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id)
        runner = FakeRunner(w, server_runner(w)[1])
        lease = (await runner.claim()).json()["lease"]
        await runner.send(run_id, lease, [{"type": "question", "text": "Which README?"}])
        assert run_row(w, run_id).status == "awaiting_input"

        r = await w.client.post(f"{API}/runs/{run_id}/answer", headers=w.h("owner_a", "ws-a"),
                                json={"text": "The one at the root."})
        assert r.status_code == 200, r.text
        told = (await runner.heartbeat(run_id, lease)).json()
        assert told == {"action": "steer", "message": "The one at the root."}


@gap("batched plan comments: no route takes line comments on a plan, so none "
     "make a plan v2", raises=AssertionError)
async def test_batched_comments_on_a_plan_make_plan_v2(tmp_path, monkeypatch):
    """S1: a person leaves several comments on the plan and sends them as one
    batch; the next plan run carries every comment."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        seed_run(w, task_id)
        await FakeRunner(w, server_runner(w)[1]).work(make_engine("plan"))
        r = await w.client.post(f"{API}/tasks/{task_id}/plan/comments",
                                headers=w.h("owner_a", "ws-a"), json={"comments": [
                                    {"line": 1, "text": "Say hello in French too."},
                                    {"line": 2, "text": "Call it src/greet.py."}]})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "planning"


@gap("checks run by the system: nothing runs the verify commands after the agent "
     "or records their outcome as evidence of the run", raises=AssertionError)
async def test_the_system_runs_the_checks_after_the_agent_and_shows_them_as_evidence(
        tmp_path, monkeypatch):
    """S1: the implement run's checks are run by the system, not by the agent,
    and the run page lists them as evidence."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        _, done = await planned_and_implemented(w, runner, task_id)
        assert done.result_status == 200
        page = (await w.client.get(f"{API}/runs/{done.run_id}",
                                   headers=w.h("owner_a", "ws-a"))).json()
        assert [e for e in page["evidence"] if e["source"] == "checks"], page["evidence"]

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
        assert "under a .git* name" in items[".github/workflows/ci.yml"][0]
        assert items[".gitattributes"][0].startswith(".gitattributes:")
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
            path, why = ".gitmodules", ".gitmodules:"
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
        assert item.reasons[0].startswith(why)
        if change != ".gitmodules":
            assert item.symlink_targets == ((2, "../../../../etc/passwd"),)
            assert "/etc/passwd" in str(held.value)
        assert w.host.celmis_refs() == {}

        shas = land_patches(w, worked, approval=held.value.approval_token)
        assert w.host.celmis_refs() == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
        assert len(shas) == 2

# ─── S5: the task changes after the plan was approved ────────────────


@gap("no route edits a task, so a change of its text cannot send an approved "
     "plan back for approval", raises=AssertionError)
async def test_changing_the_task_text_after_the_plan_was_approved_sends_the_plan_back(
        tmp_path, monkeypatch):
    """S5: the task's description changes once its plan is approved; the
    approval no longer counts and the task waits for a plan approval again."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        seed_run(w, task_id)
        await FakeRunner(w, server_runner(w)[1]).work(make_engine("plan"))
        r = await w.client.patch(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"),
                                 json={"description": "Make the README say hello in French."})
        assert r.status_code == 200, r.text
        assert r.json()["status"] in {"planning", "awaiting_plan_approval"}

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


@gap("budget stop: the API does not compare a run's reported cost with its budget; "
     "heartbeat Control is always 'continue'", raises=AssertionError)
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


@gap("kill switch: nothing stops every run of a workspace at once", raises=AssertionError)
async def test_the_kill_switch_stops_every_run_in_the_workspace(tmp_path, monkeypatch):
    """S6: the owner throws the workspace's kill switch; each of its runs is
    stopped and its runner told so."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        held = []
        for title in ("One", "Two"):
            task_id = (await create_task(w, title=title)).json()["id"]
            run_id = seed_run(w, task_id)
            runner = FakeRunner(w, server_runner(w)[1])
            held.append((runner, run_id, (await runner.claim()).json()["lease"]))
        r = await w.client.post(f"{API}/runs/stop", headers=w.h("owner_a", "ws-a"), json={})
        assert r.status_code == 200, r.text
        for runner, run_id, lease in held:
            assert run_row(w, run_id).status == "cancelled"
            told = await runner.heartbeat(run_id, lease)
            assert told.status_code == 409 or told.json()["action"] == "stop"
