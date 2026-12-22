# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Who may use the Software Factory, end to end (release test plan, section 4,
items A1–A4).

The world is the e2e one (``e2e_world``): the licensed factory routes, the AGPL
task and run pages, a fake git host and a fake engine behind the real runner
API. People are the rbac cast: ``owner_a`` owns workspace A and has access
without a grant; ``admin_a``, ``editor_a``, ``member_a`` and ``viewer_a`` have
none until the owner gives it; ``su`` is the superadmin. Every grant and
revocation goes through ``PUT``/``DELETE /api/factory/access/{id}`` and is read
back in the audit spy (``w.audit``), in the pages, and in what a runner is
answered.

Not here (no browser): the explanation a person without access sees in the UI.
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from tests.ee.factory_e2e_support import (
    API,
    ENGINE,
    REPO,
    RUNNER,
    FakeRunner,
    claim_spec,
    create_task,
    e2e_world,
    gap,
    grant_access,
    make_engine,
    needs_integration,
    register_local,
    revoke_access,
    run_row,
    seed_run,
)
from tests.ee.factory_runner_support import WS_A, WS_B, add_run, server_runner

NO_ACCESS = ("You do not have access to the Software Factory in this workspace. "
             "Ask an owner of the workspace for it.")
NOT_A_GRANTOR = "Only the workspace owner gives or takes factory access"
NO_RUNNER_ACCESS = "you have no Software Factory access here"
NOT_A_MEMBER = "No such member of this workspace"
PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."


def reads_the_repo(w, who: str) -> None:
    """Put ``who`` on workspace A's team, which may read A's repository: then
    the factory grant is the only thing between them and a run."""
    from src.db.models import TeamMember

    with Session(w.engine) as s:
        s.add(TeamMember(team_id="team-a", user_id=w.uid(who), role="member"))
        s.commit()


def actions(w, action: str) -> list[dict]:
    return [a for a in w.audit if a["action"] == action]


def grant_rows(w, ws: str) -> dict[str, object]:
    import sqlalchemy as sa

    from src.db.models import FactoryAccess

    with Session(w.engine) as s:
        return {r.user_id: r.revoked_at for r in s.scalars(
            sa.select(FactoryAccess).where(FactoryAccess.workspace_id == ws))}


def run_tokens_revoked(w, run_id: str) -> list[bool]:
    """Whether each MCP token minted for the run at its claim is revoked."""
    import sqlalchemy as sa

    from src.db.models import McpToken
    from src.factory.run_token import issuer

    with Session(w.engine) as s:
        return [t.revoked_at is not None for t in s.scalars(
            sa.select(McpToken).where(McpToken.issued_by == issuer(run_id)))]


def runner_revoked(w, runner_id: str) -> bool:
    from src.db.models import FactoryRunner

    with Session(w.engine) as s:
        return s.get(FactoryRunner, runner_id).revoked_at is not None

# ─── A1: no grant, no factory ────────────────────────────────────────


@pytest.mark.parametrize("who", ["member_a", "editor_a", "admin_a", "viewer_a"])
async def test_a_person_without_the_grant_is_refused_on_every_factory_route(
        tmp_path, monkeypatch, who):
    """A1: create task, list and read tasks and runs, register a runner, claim:
    each refused for a member, an editor, an admin or a viewer of workspace A
    who was not given access, and the status page says who can give it."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id)
        h = w.h(who, "ws-a")
        before = len(w.audit)

        made = await create_task(w, who)
        assert made.status_code == 403, made.text
        assert made.json()["detail"] == NO_ACCESS
        for path in ("/tasks", f"/tasks/{task_id}", f"/runs/{run_id}"):
            r = await w.client.get(f"{API}{path}", headers=h)
            assert (r.status_code, r.json()["detail"]) == (403, NO_ACCESS), path
        from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_VERSION

        reg = await w.client.post(f"{RUNNER}/register", headers={
            **h, PROTOCOL_HEADER: str(PROTOCOL_VERSION)}, json={
            "name": "laptop", "placement": "local", "engines": [{"name": ENGINE}],
            "os": "darwin", "repo_slugs": [REPO]})
        assert (reg.status_code, reg.json()["detail"]) == (403, NO_RUNNER_ACCESS)
        claim = await w.client.post(f"{RUNNER}/claim?wait=0", headers={
            **h, PROTOCOL_HEADER: str(PROTOCOL_VERSION)},
            json={"engines": [ENGINE], "nonce": "n" * 22})
        assert claim.status_code == 401, "a person's sign-in claims nothing"

        status = (await w.client.get(f"{API}/status", headers=h)).json()
        assert status["has_access"] is False and status["can_grant"] is False
        assert w.uid("owner_a") in [g["id"] for g in status["grantors"]]
        assert run_row(w, run_id).status == "pending", "nothing they did touched the run"
        assert not [a for a in w.audit[before:] if a["action"].startswith("factory.")]


async def test_a_server_runner_does_not_work_a_run_for_a_person_without_the_grant(
        tmp_path, monkeypatch):
    """A1: a run whose accountable person has no access is never handed out; the
    runner gets nothing and the run is cancelled with the reason. Once the owner
    gives the grant, the next run of the same task goes through."""
    from src.ee.factory.runner_service import NO_ACCESS as NO_ACCESS_RUN

    async with e2e_world(tmp_path, monkeypatch) as w:
        reads_the_repo(w, "member_a")
        refused = add_run(w, placement="server", accountable="member_a", engine=ENGINE,
                          claim_spec=claim_spec(w, "server"))
        task_id = run_row(w, refused).task_id
        runner_id, token = server_runner(w)
        runner = FakeRunner(w, token)

        nothing = await runner.claim()
        assert nothing.status_code == 204, nothing.text
        row = run_row(w, refused)
        assert (row.status, row.status_reason) == ("cancelled", NO_ACCESS_RUN)
        assert row.runner_id is None and row.started_at is None
        [cancelled] = actions(w, "factory.run_cancelled")
        assert cancelled["target"] == f"run:{refused}"
        assert cancelled["detail"]["reason"] == NO_ACCESS_RUN
        assert cancelled["actor"] == f"runner:{runner_id}"

        assert (await grant_access(w, "member_a")).status_code == 204
        again = seed_run(w, task_id, attempt=2)
        worked = await runner.work(make_engine("plan"))
        assert worked.run_id == again and worked.result_status == 200, worked.result
        assert run_row(w, again).status == "complete"


@needs_integration
async def test_a_person_without_the_grant_cannot_approve_a_plan(tmp_path, monkeypatch):
    """A1: the plan gate is a factory route too: without the grant, 403 before
    anything about the plan is looked at."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        r = await w.client.post(f"{API}/tasks/{task_id}/plan/approve",
                                headers=w.h("member_a", "ws-a"), json={"sha256": "0" * 64})
        assert (r.status_code, r.json()["detail"]) == (403, NO_ACCESS)
        assert not actions(w, "factory.plan_approved")

# ─── A2: who gives access ────────────────────────────────────────────


async def test_an_admin_cannot_give_or_take_access_even_with_a_grant_of_their_own(
        tmp_path, monkeypatch):
    """A2: an admin of the workspace without the grant is refused as anybody
    without access is; with a grant of their own, they still cannot hand it on."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        r = await grant_access(w, "member_a", by="admin_a")
        assert (r.status_code, r.json()["detail"]) == (403, NO_ACCESS)

        assert (await grant_access(w, "admin_a")).status_code == 204
        before = len(w.audit)
        r = await grant_access(w, "member_a", by="admin_a")
        assert (r.status_code, r.json()["detail"]) == (403, NOT_A_GRANTOR)
        r = await revoke_access(w, "admin_a", by="admin_a")
        assert (r.status_code, r.json()["detail"]) == (403, NOT_A_GRANTOR)
        listed = await w.client.get(f"{API}/access", headers=w.h("admin_a", "ws-a"))
        assert listed.status_code == 403
        assert w.uid("member_a") not in grant_rows(w, WS_A)
        assert w.audit[before:] == []


async def test_the_owner_gives_access_and_the_member_works_a_run_then_loses_it(
        tmp_path, monkeypatch):
    """A2: the owner grants, the audit log says who; the member then really
    creates a task, registers a local runner and works its run to the end; the
    owner revokes, the audit log says who, and the factory is closed again."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        reads_the_repo(w, "member_a")
        assert (await grant_access(w, "member_a")).status_code == 204
        [given] = actions(w, "factory.access_granted")
        assert given["actor_id"] == w.uid("owner_a")
        assert given["actor"] == "owner-a@acme-corp.io"
        assert given["workspace_id"] == WS_A
        assert given["target"] == f"user:{w.uid('member_a')}"
        people = (await w.client.get(f"{API}/access", headers=w.h("owner_a", "ws-a"))).json()
        [mine] = [p for p in people["people"] if p["id"] == w.uid("member_a")]
        assert mine["has_access"] is True
        assert mine["granted_by"]["id"] == w.uid("owner_a")

        made = await create_task(w, "member_a")
        assert made.status_code == 201, made.text
        task = made.json()
        assert task["accountable_user"]["id"] == w.uid("member_a")
        runner_id, token = await register_local(w, "member_a")
        run_id = seed_run(w, task["id"], placement="local")
        worked = await FakeRunner(w, token).work(make_engine("plan"))
        assert worked.run_id == run_id and worked.result_status == 200, worked.result
        assert PLAN in worked.messages
        page = await w.client.get(f"{API}/runs/{run_id}", headers=w.h("member_a", "ws-a"))
        assert page.status_code == 200 and page.json()["status"] == "complete"

        assert (await revoke_access(w, "member_a")).status_code == 204
        [taken] = actions(w, "factory.access_revoked")
        assert taken["actor_id"] == w.uid("owner_a")
        assert taken["target"] == f"user:{w.uid('member_a')}"
        assert taken["detail"]["had_grant"] is True
        assert taken["detail"]["runner_ids"] == [runner_id]
        assert taken["detail"]["run_ids"] == [], "the run was over already"
        r = await w.client.get(f"{API}/tasks", headers=w.h("member_a", "ws-a"))
        assert r.status_code == 403
        assert (await create_task(w, "member_a")).status_code == 403


async def test_an_owner_gives_access_only_in_their_own_workspace(tmp_path, monkeypatch):
    """A2: the owner of A naming workspace B is still working in A, where B's
    member is nobody: 404, and no grant in B."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        r = await grant_access(w, "member_b", ws="ws-b")
        assert (r.status_code, r.json()["detail"]) == (404, NOT_A_MEMBER)
        r = await revoke_access(w, "member_b", ws="ws-b")
        assert r.status_code == 404
        assert grant_rows(w, WS_B) == {}
        assert not [a for a in w.audit if a["action"].startswith("factory.access")]


async def test_the_superadmin_gives_and_takes_access_in_any_workspace(tmp_path, monkeypatch):
    """A2: the superadmin, who is a member of neither workspace, grants in B
    (which has no owner) and revokes there; both audited with the superadmin's id."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        assert (await grant_access(w, "member_b", by="su", ws="ws-b")).status_code == 204
        assert grant_rows(w, WS_B) == {w.uid("member_b"): None}
        [given] = actions(w, "factory.access_granted")
        assert (given["actor_id"], given["workspace_id"]) == ("master-admin", WS_B)
        assert given["target"] == f"user:{w.uid('member_b')}"
        status = await w.client.get(f"{API}/status", headers=w.h("member_b", "ws-b"))
        assert status.json()["has_access"] is True

        assert (await revoke_access(w, "member_b", by="su", ws="ws-b")).status_code == 204
        [taken] = actions(w, "factory.access_revoked")
        assert (taken["actor_id"], taken["workspace_id"]) == ("master-admin", WS_B)
        assert grant_rows(w, WS_B)[w.uid("member_b")] is not None
        r = await w.client.get(f"{API}/tasks", headers=w.h("member_b", "ws-b"))
        assert r.status_code == 403

# ─── A3: revoking stops the work ─────────────────────────────────────


async def test_revoking_a_grant_stops_the_persons_running_work_and_revokes_their_runners(
        tmp_path, monkeypatch):
    """A3: member_a has a run on their laptop and another of their tasks on the
    server runner. The owner revokes: both runs are cancelled with the reason,
    their tokens revoked; the laptop's runner token opens nothing, the server
    runner is told its run is over; each cancellation is audited."""
    from src.factory.access import ACCESS_ENDED

    async with e2e_world(tmp_path, monkeypatch) as w:
        reads_the_repo(w, "member_a")
        assert (await grant_access(w, "member_a")).status_code == 204
        laptop_task = (await create_task(w, "member_a")).json()["id"]
        server_task = (await create_task(w, "member_a", title="Another")).json()["id"]
        runner_id, token = await register_local(w, "member_a")
        laptop, server = FakeRunner(w, token), FakeRunner(w, server_runner(w)[1])
        on_laptop = seed_run(w, laptop_task, placement="local", stage="implement", plan=PLAN)
        on_server = seed_run(w, server_task)
        local_lease = (await laptop.claim()).json()["lease"]
        server_lease = (await server.claim()).json()["lease"]
        await laptop.send(on_laptop, local_lease, [{"type": "message", "text": "working"}])
        assert run_row(w, on_laptop).status == "active"

        assert (await revoke_access(w, "member_a")).status_code == 204
        for run_id in (on_laptop, on_server):
            row = run_row(w, run_id)
            assert (row.status, row.status_reason) == ("cancelled", ACCESS_ENDED), run_id
            assert run_tokens_revoked(w, run_id) == [True], run_id
        assert runner_revoked(w, runner_id)

        assert (await laptop.heartbeat(on_laptop, local_lease)).status_code == 401
        late = await laptop.post(on_laptop, "result", {
            "placement": "local", "lease": local_lease, "outcome": "cancelled",
            "summary": "stopped"})
        assert late.status_code == 401
        assert (await laptop.claim()).status_code == 401
        told = await server.heartbeat(on_server, server_lease)
        assert told.status_code == 409
        assert told.json()["detail"] == {"message": "the run is over", "status": "cancelled"}

        [taken] = actions(w, "factory.access_revoked")
        assert taken["actor_id"] == w.uid("owner_a")
        assert taken["detail"]["runner_ids"] == [runner_id]
        assert sorted(taken["detail"]["run_ids"]) == sorted([on_laptop, on_server])
        cancelled = {a["target"]: a for a in actions(w, "factory.run_cancelled")}
        assert set(cancelled) == {f"run:{on_laptop}", f"run:{on_server}"}
        for a in cancelled.values():
            assert a["actor_id"] == w.uid("owner_a")
            assert a["detail"]["reason"] == ACCESS_ENDED
        page = await w.client.get(f"{API}/tasks/{laptop_task}", headers=w.h("owner_a", "ws-a"))
        assert page.json()["runs"][0]["status_reason"] == ACCESS_ENDED


@gap("revoking a grant revokes the runner at once (401): the run is not told to "
     "stop and cannot push the work it has done", raises=AssertionError)
async def test_revoking_a_grant_stops_the_running_work_with_its_work_pushed(
        tmp_path, monkeypatch):
    """A3: the plan wants the running work stopped WITH its work pushed: the
    laptop's runner is told to stop, pushes its branch and reports, and only then
    is its token worthless."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        reads_the_repo(w, "member_a")
        assert (await grant_access(w, "member_a")).status_code == 204
        task_id = (await create_task(w, "member_a")).json()["id"]
        _, token = await register_local(w, "member_a")
        laptop = FakeRunner(w, token)
        run_id = seed_run(w, task_id, placement="local", stage="implement", plan=PLAN)
        lease = (await laptop.claim()).json()["lease"]

        assert (await revoke_access(w, "member_a")).status_code == 204
        told = await laptop.heartbeat(run_id, lease)
        assert told.status_code == 200 and told.json()["action"] == "stop", told.text
        branch = run_row(w, run_id).branch
        done = await laptop.post(run_id, "result", {
            "placement": "local", "lease": lease, "outcome": "cancelled", "summary": "stopped",
            "pushed": [{"repo_slug": REPO, "branch": branch, "head_sha": w.host.base_sha}]})
        assert done.status_code == 200, done.text
        assert run_row(w, run_id).result.get("pushed")

# ─── A4: a tracker trigger ───────────────────────────────────────────


@gap("no product path turns a tracker delivery into a task: there is no tracker "
     "webhook route, and TrackerDelivery is never written", raises=AssertionError)
async def test_a_tracker_trigger_by_a_linked_person_without_the_grant_starts_no_task(
        tmp_path, monkeypatch):
    """A4: the issue is labelled by a person linked to member_a, who has no grant:
    the delivery is verified (the adapter reads it as a trigger) but starts no
    task; the same label from a linked person with the grant does."""
    import sqlalchemy as sa

    from src.db.models import FactoryTask
    from src.factory.issues_github import GitHubIssueAdapter
    from src.factory.trackers import TriggerKind
    from tests.factory.tracker_support import GITHUB_SECRET, delivery, refusing_client

    alice = "9000002"
    headers, body = delivery("github", "issue_labelled")
    adapter = GitHubIssueAdapter(http=refusing_client(), webhook_secret=GITHUB_SECRET,
                                 bot_account_id="9000001", bot_login="celmis-bot",
                                 is_member={alice}, repository_ids=("700001",))
    signal = adapter.verify_webhook(headers, body)
    assert signal is not None and signal.trigger is TriggerKind.LABELLED
    assert signal.actor_id == alice

    async with e2e_world(tmp_path, monkeypatch) as w:
        hook = f"{API}/trackers/github/webhook"

        def tasks() -> list:
            with Session(w.engine) as s:
                return list(s.scalars(sa.select(FactoryTask.id).where(
                    FactoryTask.source == "github_issue")))

        r = await w.client.post(hook, headers=headers, content=body)
        assert r.status_code == 202, r.text
        assert tasks() == [], "no grant, no task"
        assert (await grant_access(w, "member_a")).status_code == 204
        redelivered = {**headers, "X-GitHub-Delivery": "6a1b0000-0000-4000-8000-0000000000f4"}
        r = await w.client.post(hook, headers=redelivered, content=body)
        assert r.status_code == 202, r.text
        assert len(tasks()) == 1, "with the grant, the same trigger starts the task"

