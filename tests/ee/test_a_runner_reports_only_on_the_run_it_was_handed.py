# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The runner protocol over HTTP, security first (design §5.1, §17.4, §17.7).

Two credentials: a runner token that by itself opens only the claim and the
runner's own heartbeat, and a lease per run that, with the token of the
runner the run was handed to, opens that run's reports and nothing else. A
run that finished takes nothing more. Who registers what, which runs a runner
is handed, and that no token travels anywhere but in the one answer that
issues it.
"""

from __future__ import annotations

import logging
import uuid

import jwt
import pytest
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_runner_support import (
    BASE,
    SECRET,
    WS_A,
    WS_B,
    add_run,
    bearer,
    claim,
    event_batch,
    grant,
    plan_result,
    register,
    run_row,
    runner_world,
    server_runner,
    spec,
)


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


async def _local(fw, who: str = "owner_a") -> tuple[str, str]:
    r = await register(fw, who)
    assert r.status_code == 201, r.text
    return r.json()["runner_id"], r.json()["token"]


async def _claimed(fw, token: str) -> dict:
    r = await claim(fw, token)
    assert r.status_code == 200, r.text
    return r.json()


# ─── the runner token opens no run ───────────────────────────────────


async def test_a_runner_token_alone_opens_no_run(fw) -> None:
    """Without the run's lease, the runner the run was handed to can neither
    report events nor a result nor a heartbeat on it."""
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    await _claimed(fw, token)
    other_lease = "x" * 32
    for path, body in (("events", event_batch(other_lease)), ("result", plan_result(other_lease)),
                       ("heartbeat", {"lease": other_lease})):
        r = await fw.client.post(f"{BASE}/runs/{run_id}/{path}", json=body, headers=bearer(token))
        assert r.status_code == 404, (path, r.text)
    row = run_row(fw, run_id)
    assert (row.status, row.last_seq, row.result) == ("active", -1, {})


async def test_a_lease_alone_opens_no_run(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    no_token = {k: v for k, v in bearer(token).items() if k != "Authorization"}
    r = await fw.client.post(f"{BASE}/runs/{run_id}/events", json=event_batch(lease),
                             headers=no_token)
    assert r.status_code == 401
    r = await fw.client.post(f"{BASE}/runs/{run_id}/events", json=event_batch(lease),
                             headers=bearer(lease))
    assert r.status_code == 401


async def test_the_lease_of_run_a_does_not_report_on_run_b(fw) -> None:
    """Both runs this runner's, one after the other: A's lease is not B's."""
    _rid, token = await _local(fw)
    run_a = add_run(fw)
    claim_a = await _claimed(fw, token)
    assert claim_a["run_id"] == run_a
    r = await fw.client.post(f"{BASE}/runs/{run_a}/result", json=plan_result(claim_a["lease"]),
                             headers=bearer(token))
    assert r.status_code == 200, r.text
    run_b = add_run(fw)
    claim_b = await _claimed(fw, token)
    assert claim_b["run_id"] == run_b
    for path, body in (("events", event_batch(claim_a["lease"])),
                       ("result", plan_result(claim_a["lease"])),
                       ("heartbeat", {"lease": claim_a["lease"]})):
        r = await fw.client.post(f"{BASE}/runs/{run_b}/{path}", json=body, headers=bearer(token))
        assert r.status_code == 404, (path, r.text)
    assert run_row(fw, run_b).status == "active"


async def test_another_runner_cannot_report_with_the_right_lease(fw) -> None:
    grant(fw, "editor_a")
    _r1, mine = await _local(fw, "owner_a")
    _r2, theirs = await _local(fw, "editor_a")
    run_id = add_run(fw)
    lease = (await _claimed(fw, mine))["lease"]
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", json=plan_result(lease),
                             headers=bearer(theirs))
    assert r.status_code == 404
    assert run_row(fw, run_id).status == "active"


async def test_a_finished_run_takes_no_more_reports(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", json=plan_result(lease),
                             headers=bearer(token))
    assert r.json() == {"run_id": run_id, "status": "complete"}
    for path, body in (("events", event_batch(lease)), ("heartbeat", {"lease": lease}),
                       ("result", plan_result(lease, outcome="error", summary="late"))):
        r = await fw.client.post(f"{BASE}/runs/{run_id}/{path}", json=body, headers=bearer(token))
        assert r.status_code == 409, (path, r.text)
        assert r.json()["detail"]["message"] == "the run is over"
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason, row.last_seq) == ("complete", "", -1)


async def test_a_stale_lease_is_refused(fw) -> None:
    """The sweeper marked the run stale while the laptop slept: the laptop's
    lease is void when it wakes."""
    from datetime import UTC, datetime, timedelta

    from src.factory.sweeper import sweep_stale_runs

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    with Session(fw.engine) as s:
        assert sweep_stale_runs(s, now=datetime.now(UTC) + timedelta(hours=1)) == [run_id]
    for path, body in (("heartbeat", {"lease": lease}), ("events", event_batch(lease)),
                       ("result", plan_result(lease))):
        r = await fw.client.post(f"{BASE}/runs/{run_id}/{path}", json=body, headers=bearer(token))
        assert r.status_code == 409, (path, r.text)
    assert run_row(fw, run_id).status == "stale"


async def test_a_revoked_runner_cannot_claim_and_its_run_is_cancelled(fw) -> None:
    runner_id, token = await _local(fw)
    held = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    r = await fw.client.post(f"{BASE}/runners/{runner_id}/revoke", headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 204
    assert run_row(fw, held).status == "cancelled"
    add_run(fw)
    assert (await claim(fw, token)).status_code == 401
    r = await fw.client.post(f"{BASE}/runs/{held}/heartbeat", json={"lease": lease},
                             headers=bearer(token))
    assert r.status_code == 401
    assert (await fw.client.post(f"{BASE}/heartbeat", headers=bearer(token))).status_code == 401


async def test_only_the_owner_and_the_grantors_revoke_a_runner(fw) -> None:
    grant(fw, "editor_a")
    runner_id, _token = await _local(fw, "editor_a")
    for who, ws in (("admin_a", "ws-a"), ("member_a", "ws-a"), ("admin_b", "ws-b"),
                    ("gadmin", "ws-a")):
        r = await fw.client.post(f"{BASE}/runners/{runner_id}/revoke", headers=fw.h(who, ws))
        assert r.status_code == 404, who
    r = await fw.client.post(f"{BASE}/runners/{runner_id}/revoke", headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 204
    assert [a["action"] for a in fw.audit if a["action"].startswith("factory.")] == [
        "factory.runner_registered", "factory.runner_revoked"]


# ─── who registers, and what ─────────────────────────────────────────


async def test_a_person_without_factory_access_cannot_register_a_runner(fw) -> None:
    for who, ws in (("member_a", "ws-a"), ("admin_a", "ws-a"), ("gadmin", "ws-a"),
                    ("admin_b", "ws-b")):
        r = await register(fw, who, ws, repos=(A_REPO if ws == "ws-a" else B_REPO,))
        assert r.status_code == 403, who
    grant(fw, "editor_a")
    assert (await register(fw, "editor_a")).status_code == 201
    # A grant to a person who may read none of the repositories registers nothing.
    grant(fw, "member_a")
    assert (await register(fw, "member_a")).status_code == 422


async def test_a_registered_runner_is_local_and_a_server_one_cannot_be_asked_for(fw) -> None:
    from src.db.models import FactoryRunner

    r = await register(fw, placement="server")
    assert r.status_code == 422
    runner_id, token = await _local(fw)
    with Session(fw.engine) as s:
        row = s.get(FactoryRunner, runner_id)
        assert (row.placement, row.owner_user_id, row.repo_slugs) == (
            "local", fw.uid("owner_a"), [A_REPO])
        # Only the hash is kept.
        assert token not in (row.token_hash, row.name, str(row.capabilities))


async def test_a_runner_is_registered_only_on_repositories_of_its_workspace(fw) -> None:
    """B's repository named from A is dropped; nothing left is a refusal."""
    r = await register(fw, repos=(A_REPO, B_REPO))
    assert r.status_code == 201
    from src.db.models import FactoryRunner

    with Session(fw.engine) as s:
        assert s.get(FactoryRunner, r.json()["runner_id"]).repo_slugs == [A_REPO]
    assert (await register(fw, repos=(B_REPO,))).status_code == 422


async def test_a_user_registered_runner_never_receives_a_server_run(fw) -> None:
    _rid, token = await _local(fw)
    add_run(fw, placement="server")
    assert (await claim(fw, token)).status_code == 204


def test_a_global_admin_who_is_not_the_superadmin_cannot_make_a_server_runner(tmp_path) -> None:
    from types import SimpleNamespace

    import sqlalchemy as sa

    from src.db.models import FactoryRunner, Workspace
    from src.ee.factory.runner_service import OPERATOR, provision_server_runner
    from src.factory.access import AccessDenied

    engine = sa.create_engine(f"sqlite:///{tmp_path}/s.db")
    for model in (Workspace, FactoryRunner):
        model.__table__.create(engine)
    gadmin = SimpleNamespace(id="u-gadmin", is_admin=True, is_active=True,
                             email="gadmin@example.com", has_google=False, has_oidc=True)
    master = SimpleNamespace(id="master-admin", is_admin=True, is_active=True,
                             email="root@example.com", has_google=False, has_oidc=False)
    with Session(engine) as s:
        s.add(Workspace(id=WS_A, name="Alpha", slug="ws-a"))
        s.flush()
        with pytest.raises(AccessDenied):
            provision_server_runner(s, by=gadmin, workspace_id=WS_A, name="x", repo_slugs=["*"])
        assert provision_server_runner(s, by=master, workspace_id=WS_A, name="x",
                                       repo_slugs=["*"]).token
        assert provision_server_runner(s, by=OPERATOR, workspace_id=WS_A, name="y",
                                       repo_slugs=["*"]).token
        assert {r.placement for r in s.query(FactoryRunner)} == {"server"}
    engine.dispose()


# ─── which run a runner is handed ────────────────────────────────────


async def test_two_runners_claiming_one_run_one_wins(fw) -> None:
    import asyncio

    grant(fw, "editor_a")
    _a, ta = server_runner(fw)
    _b, tb = server_runner(fw)
    run_id = add_run(fw, placement="server")
    ra, rb = await asyncio.gather(claim(fw, ta), claim(fw, tb))
    assert sorted((ra.status_code, rb.status_code)) == [200, 204]
    won = ra if ra.status_code == 200 else rb
    assert won.json()["run_id"] == run_id
    row = run_row(fw, run_id)
    assert row.status == "active" and row.runner_id in (_a, _b)


async def test_a_runner_of_one_workspace_never_sees_runs_of_another(fw) -> None:
    _rid, token = await _local(fw)
    add_run(fw, ws=WS_B, repos=(A_REPO,))
    _sid, server = server_runner(fw, WS_A)
    add_run(fw, ws=WS_B, placement="server", accountable="admin_b", repos=(B_REPO,))
    assert (await claim(fw, token)).status_code == 204
    assert (await claim(fw, server)).status_code == 204


async def test_a_local_runner_takes_only_its_owner_s_tasks(fw) -> None:
    grant(fw, "editor_a")
    _rid, token = await _local(fw, "editor_a")
    add_run(fw, accountable="owner_a")
    assert (await claim(fw, token)).status_code == 204
    mine = add_run(fw, accountable="editor_a")
    assert (await _claimed(fw, token))["run_id"] == mine


async def test_a_runner_takes_no_run_outside_its_repositories_or_engines(fw) -> None:
    _sid, token = server_runner(fw, repos=(A_REPO,))
    add_run(fw, placement="server", repos=(B_REPO,))
    assert (await claim(fw, token)).status_code == 204
    add_run(fw, placement="server", engine="codex")
    assert (await claim(fw, token)).status_code == 204
    assert (await claim(fw, token, engines=())).status_code == 204


def test_a_subscription_never_runs_on_the_server(tmp_path) -> None:
    """The claim refuses it whatever the row says, and the database refuses
    to hold such a row in the first place."""
    from types import SimpleNamespace

    from src.ee.factory.runner_service import RunnerRef, unfit
    from src.factory.engines import SERVER_NEVER_SUBSCRIPTION

    runner = RunnerRef(id="r", workspace_id=WS_A, placement="server", owner_user_id=None,
                       repo_slugs=("*",))
    task = SimpleNamespace(workspace_id=WS_A, accountable_user_id="u")
    run = SimpleNamespace(workspace_id=WS_A, placement="server", engine="claude-code",
                          model_source="subscription", repo_slugs=[A_REPO])
    assert unfit(runner, run, task) == SERVER_NEVER_SUBSCRIPTION
    assert unfit(runner, SimpleNamespace(**{**vars(run), "model_source": "api_key"}), task) is None


async def test_a_run_whose_work_breaks_the_contract_is_cancelled_not_handed_out(fw) -> None:
    _sid, token = server_runner(fw)
    bad = add_run(fw, placement="server", claim_spec={"run_id": "other", "deadline_seconds": 60})
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, bad)
    assert (row.status, row.runner_id) == ("cancelled", None)
    assert row.status_reason.startswith("the run's work does not satisfy the runner contract: ")
    assert "run_id" in row.status_reason


async def test_the_reason_names_the_rule_a_local_claim_breaks_not_its_value(fw) -> None:
    """A local run whose spec asks for project settings is cancelled, and the
    reason says it was the settings sources and why; the value is not echoed."""
    _rid, token = await _local(fw)
    bad = add_run(fw, claim_spec={**spec("local", (A_REPO,)),
                                  "setting_sources": ["user", "project"]})
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, bad)
    assert row.status == "cancelled"
    assert "developer's choice" in row.status_reason, row.status_reason
    assert "['user', 'project']" not in row.status_reason


async def test_a_runner_holds_one_run_at_a_time(fw) -> None:
    _rid, token = await _local(fw)
    add_run(fw)
    add_run(fw)
    body = await _claimed(fw, token)
    r = await fw.client.post(f"{BASE}/runs/{body['run_id']}/heartbeat",
                             json={"lease": body["lease"]}, headers=bearer(token))
    assert r.status_code == 200
    assert (await claim(fw, token)).status_code == 204


# ─── the claim and its MCP token ─────────────────────────────────────


async def test_the_claim_carries_a_run_mcp_token_for_the_run_s_repositories(fw) -> None:
    from datetime import UTC, datetime, timedelta

    from src.db.models import McpToken
    from src.mcp_server.identity import resolve_grant

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    body = await _claimed(fw, token)
    assert (body["run_id"], body["placement"], body["stage"]) == (run_id, "local", "plan")
    payload = jwt.decode(body["mcp_token"], SECRET, algorithms=["HS256"],
                         options={"verify_aud": False})
    assert sorted(payload["scope"].split()) == ["read:code", "read:graph"]
    with Session(fw.engine) as s:
        row = s.get(McpToken, payload["jti"])
        assert (row.kind, row.repo_patterns, row.allow_write, row.workspace_id, row.user_id) == (
            "factory_run", [A_REPO], False, WS_A, fw.uid("owner_a"))
        assert sorted(row.scopes) == ["read:code", "read:graph"]
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        assert expires <= datetime.now(UTC) + timedelta(seconds=3600 + 5)
    grant_ = resolve_grant(payload, fw.uid("owner_a"))
    assert not grant_.refused
    assert (grant_.patterns, grant_.shares, grant_.allow_write) == ((A_REPO,), (), False)


async def test_the_run_mcp_token_dies_with_the_run(fw) -> None:
    from src.db.models import McpToken
    from src.mcp_server.identity import resolve_grant

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    body = await _claimed(fw, token)
    await fw.client.post(f"{BASE}/runs/{run_id}/result", json=plan_result(body["lease"]),
                         headers=bearer(token))
    payload = jwt.decode(body["mcp_token"], SECRET, algorithms=["HS256"],
                         options={"verify_aud": False})
    with Session(fw.engine) as s:
        assert s.get(McpToken, payload["jti"]).revoked_at is not None
    assert resolve_grant(payload, fw.uid("owner_a")).refused


async def test_the_run_mcp_token_is_in_no_token_list(fw) -> None:
    from src.mcp_server import token_store

    _rid, token = await _local(fw)
    add_run(fw)
    await _claimed(fw, token)
    with Session(fw.engine) as s:
        assert token_store.list_rows(s, kinds=token_store.KINDS) == []


# ─── events ──────────────────────────────────────────────────────────


async def test_a_resent_event_batch_is_harmless_and_a_gap_is_reported(fw) -> None:
    from src.db.models import AgentSessionEvent

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    url = f"{BASE}/runs/{run_id}/events"
    r = await fw.client.post(url, json=event_batch(lease, 0, 3), headers=bearer(token))
    assert r.json() == {"stored_through": 2}
    r = await fw.client.post(url, json=event_batch(lease, 0, 3), headers=bearer(token))
    assert r.json() == {"stored_through": 2}
    r = await fw.client.post(url, json=event_batch(lease, 1, 4), headers=bearer(token))
    assert r.json() == {"stored_through": 4}
    r = await fw.client.post(url, json=event_batch(lease, 9, 1), headers=bearer(token))
    assert r.status_code == 409
    assert r.json()["detail"]["stored_through"] == 4
    row = run_row(fw, run_id)
    with Session(fw.engine) as s:
        seqs = [e.data["seq"] for e in s.query(AgentSessionEvent)
                .filter_by(session_id=row.agent_session_id).order_by(AgentSessionEvent.id)]
    assert seqs == [0, 1, 2, 3, 4]
    assert row.last_seq == 4


async def test_a_question_puts_the_run_into_awaiting_input(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    r = await fw.client.post(f"{BASE}/runs/{run_id}/events",
                             json=event_batch(lease, 0, 1, kind="question"), headers=bearer(token))
    assert r.status_code == 200
    assert run_row(fw, run_id).status == "awaiting_input"
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": lease},
                             headers=bearer(token))
    assert r.json() == {"action": "continue", "message": ""}
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", json=plan_result(lease),
                             headers=bearer(token))
    assert r.status_code == 200, r.text
    assert run_row(fw, run_id).status == "complete"


# ─── result ──────────────────────────────────────────────────────────


async def test_a_result_is_checked_against_its_claim_and_its_usage_stored(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    url = f"{BASE}/runs/{run_id}/result"
    r = await fw.client.post(url, json=plan_result(lease, placement="server"),
                             headers=bearer(token))
    assert r.status_code == 422
    r = await fw.client.post(url, json=plan_result(lease, pushed=[{
        "repo_slug": B_REPO, "branch": "celmis/x", "head_sha": "b" * 40}]), headers=bearer(token))
    assert r.status_code == 422
    assert run_row(fw, run_id).status == "active"
    r = await fw.client.post(url, json=plan_result(lease), headers=bearer(token))
    assert r.status_code == 200
    row = run_row(fw, run_id)
    assert (row.status, row.tokens_in, row.tokens_out, row.spent_usd) == ("complete", 10, 20, 0.5)
    assert row.finished_at is not None
    assert row.result["summary"] == "planned" and "lease" not in row.result


# ─── secrets stay where they were issued ─────────────────────────────


async def test_no_token_or_lease_reaches_a_log_an_audit_row_or_another_answer(fw, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    answers: list[str] = []
    r = await register(fw)
    runner_token = r.json()["token"]
    run_id = add_run(fw)
    body = await _claimed(fw, runner_token)
    lease, mcp = body["lease"], body["mcp_token"]
    for path, payload in (("heartbeat", {"lease": lease}), ("events", event_batch(lease)),
                          ("events", {"lease": lease, "events": [{"seq": 0}]}),
                          ("events", {"lease": lease}),
                          ("result", {"lease": lease, "placement": "local"}),
                          ("result", plan_result(lease))):
        r = await fw.client.post(f"{BASE}/runs/{run_id}/{path}", json=payload,
                                 headers=bearer(runner_token))
        answers.append(r.text)
    answers.append((await claim(fw, runner_token)).text)
    answers.append((await fw.client.post(f"{BASE}/heartbeat", headers=bearer(runner_token))).text)
    assert any('"stored_through"' in a for a in answers)
    assert any("Field required" in a or "missing" in a for a in answers)
    for secret in (runner_token, lease, mcp):
        assert secret not in caplog.text
        assert secret not in repr(fw.audit)
        assert not [a for a in answers if secret in a]


def test_the_contract_shapes_keep_their_secrets_out_of_repr() -> None:
    from src.factory.protocol import Claim, EventBatch, Heartbeat, LocalResult, RegisterOut

    lease = "L" * 32
    shapes = [
        RegisterOut(runner_id="r", token="cfr_SECRET"),
        Heartbeat(lease=lease),
        EventBatch.model_validate(event_batch(lease)),
        LocalResult.model_validate(plan_result(lease)),
        Claim.model_validate({
            "run_id": "r", "lease": lease, "task_id": "t", "placement": "local",
            "stage": "plan", "engine": "claude-code", "model_source": "api_key",
            "repos": [{"slug": A_REPO, "base_sha": "a" * 40,
                       "remote_url": "https://github.com/aco/app.git"}],
            "title": "t", "budget_usd": 0, "deadline_seconds": 600, "mcp_token": "MCPSECRET"}),
    ]
    for shape in shapes:
        text = repr(shape) + str(shape)
        assert lease not in text and "cfr_SECRET" not in text and "MCPSECRET" not in text


# ─── the licence ─────────────────────────────────────────────────────


async def test_without_a_factory_licence_there_are_no_runner_routes(tmp_path, monkeypatch) -> None:
    async with runner_world(tmp_path, monkeypatch, features=()) as w:
        r = await register(w)
        assert r.status_code == 404
        assert (await claim(w, "cfr_x")).status_code == 404


async def test_a_runner_revoked_while_its_claim_waits_takes_nothing(fw) -> None:
    """The claim reads the runner when the request arrives and waits for work;
    the run is taken only while the runner is still live."""
    from datetime import UTC, datetime

    from src.db.models import FactoryRunner, McpToken
    from src.ee.factory import runner_service as svc

    runner_id, _token = server_runner(fw)
    run_id = add_run(fw, placement="server")
    runner = svc.RunnerRef(id=runner_id, workspace_id=WS_A, placement="server",
                           owner_user_id=None, repo_slugs=("*",))
    with Session(fw.engine) as s:
        s.get(FactoryRunner, runner_id).revoked_at = datetime.now(UTC)
        s.commit()
        assert svc.try_claim(s, runner, ["claude-code"]) is None
        assert s.query(McpToken).count() == 0
    row = run_row(fw, run_id)
    assert (row.status, row.runner_id) == ("pending", None)


# ─── the protocol version and the claim nonce (design §18.3 a, b) ────


async def test_a_runner_that_names_no_supported_protocol_is_told_to_update(fw) -> None:
    """Every runner request, the registration included, names its protocol
    version; a missing or unsupported one gets 426 with the supported range,
    and nothing is registered or handed out."""
    from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_SUPPORTED, PROTOCOL_VERSION

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    auth = {"Authorization": f"Bearer {token}"}
    body = {"engines": ["claude-code"], "nonce": "n" * 32}
    for header in ({}, {PROTOCOL_HEADER: str(PROTOCOL_SUPPORTED[1] + 1)},
                   {PROTOCOL_HEADER: "0"}, {PROTOCOL_HEADER: "one"}, {PROTOCOL_HEADER: "9" * 40}):
        r = await fw.client.post(f"{BASE}/claim?wait=0", json=body, headers={**auth, **header})
        assert r.status_code == 426, (header, r.text)
        assert r.json()["detail"]["supported"] == {"min": PROTOCOL_SUPPORTED[0],
                                                   "max": PROTOCOL_SUPPORTED[1]}
        assert r.headers[PROTOCOL_HEADER] == str(PROTOCOL_VERSION)
    r = await fw.client.post(f"{BASE}/register", json={"name": "old"},
                             headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 426, r.text
    assert run_row(fw, run_id).status == "pending"
    r = await register(fw)
    assert r.status_code == 201 and r.json()["protocol"] == PROTOCOL_VERSION


async def _claim_in(fw, token: str, protocol: int):  # noqa: ANN202
    from src.factory.protocol import PROTOCOL_HEADER

    body = {"engines": ["claude-code"], "nonce": uuid.uuid4().hex}
    return await fw.client.post(f"{BASE}/claim?wait=0", json=body,
                                headers={**bearer(token), PROTOCOL_HEADER: str(protocol)})


async def test_a_companion_one_protocol_behind_gets_claims_it_can_read(fw) -> None:
    """A companion that speaks protocol 1 is sent a claim without the fields
    version 2 added: its Claim forbids fields it does not know, so one more
    would leave it failing every claim."""
    from src.factory.protocol import CLAIM_FIELDS_SINCE

    _rid, token = await _local(fw)
    add_run(fw)
    r = await _claim_in(fw, token, 1)
    assert r.status_code == 200, r.text
    assert not set(CLAIM_FIELDS_SINCE) & set(r.json())


async def test_a_run_that_needs_a_newer_companion_waits_for_one(fw) -> None:
    """A run whose claim sets a version-2 field (a complex task's steps) is
    not handed to a protocol-1 companion: it stays pending and says why, and
    an updated companion takes it with the field."""
    from src.factory.protocol import UPDATE_NEEDED

    _rid, token = await _local(fw)
    run_id = add_run(fw, claim_spec=spec("local", decompose=True, context="the index"))
    r = await _claim_in(fw, token, 1)
    assert r.status_code == 204, r.text
    row = run_row(fw, run_id)
    assert (row.status, row.runner_id, row.status_reason) == ("pending", None, UPDATE_NEEDED)
    r = await _claim_in(fw, token, 2)
    assert r.status_code == 200, r.text
    assert (r.json()["decompose"], r.json()["context"]) == (True, "the index")
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("active", "")


async def test_a_claim_without_a_nonce_is_refused(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    for body in ({"engines": ["claude-code"]}, {"engines": ["claude-code"], "nonce": ""},
                 {"engines": ["claude-code"], "nonce": "short"}):
        r = await fw.client.post(f"{BASE}/claim?wait=0", json=body, headers=bearer(token))
        assert r.status_code == 422, (body, r.text)
    assert run_row(fw, run_id).status == "pending"
    assert (await claim(fw, token)).status_code == 200


async def test_a_runner_can_ask_who_it_is_without_changing_anything(fw) -> None:
    """`celmis runner doctor` and the desktop app's "connected": the token's
    runner and the protocol range, 401 for a token no live runner holds."""
    from src.factory.protocol import PROTOCOL_SUPPORTED, PROTOCOL_VERSION

    rid, token = await _local(fw)
    r = await fw.client.get(f"{BASE}/whoami", headers=bearer(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["runner_id"] == rid and body["placement"] == "local"
    # The ids claims carry, and the same repositories as people know them.
    from tests.api.rbac_world import A_REPO, A_REPO_FULL

    assert body["repo_slugs"] == [A_REPO] and body["repo_names"] == [A_REPO_FULL]
    assert body["protocol"] == {"spoken": PROTOCOL_VERSION, "min": PROTOCOL_SUPPORTED[0],
                                "max": PROTOCOL_SUPPORTED[1]}
    assert (await fw.client.get(f"{BASE}/whoami", headers=bearer("cfr_" + "x" * 40))
            ).status_code == 401


async def test_a_runner_lists_the_tasks_that_need_a_person_or_run_on_its_machine(fw) -> None:
    """`celmis runner tasks`: of the repositories the runner serves, the tasks
    that need a person and those it ran, newest first, nothing else of them."""
    from src.db.models import FactoryTask
    from src.ee.factory import pipeline

    _rid, token = await _local(fw)
    mine = run_row(fw, add_run(fw)).task_id
    await _claimed(fw, token)                       # this machine runs it
    with Session(fw.engine) as s:                   # chosen: on the person's own machine
        pipeline._add_artifact(s, s.get(FactoryTask, mine), "placement", "local",
                               {"placement": "local", "user_id": "owner_a"}, author="user:x")
        s.commit()

    def task(status: str, reason: str = "", repos=(A_REPO,)) -> str:
        run_id = add_run(fw, repos=repos, status="complete")
        tid = run_row(fw, run_id).task_id
        with Session(fw.engine) as s:
            row = s.get(FactoryTask, tid)
            row.status, row.status_reason = status, reason
            s.commit()
        return tid

    plan = task("awaiting_plan_approval")
    held = task("pr_open", "Celmis did not merge the PR: aco/app: CI failed on the PR's commit")
    task("pr_open")                                  # an open PR nobody holds: not listed
    task("awaiting_plan_approval", repos=(B_REPO,))  # not a repository it serves

    r = await fw.client.get(f"{BASE}/tasks", headers=bearer(token))
    assert r.status_code == 200, r.text
    listed = {t["id"]: t for t in r.json()["tasks"]}
    assert set(listed) == {mine, plan, held}
    assert listed[held]["attention"] == "needs_you"
    assert listed[held]["status_reason"].startswith("Celmis did not merge the PR")
    assert listed[plan]["attention"] == "needs_you" and listed[mine]["attention"] == "running"
    assert listed[mine]["placement"] == "local" and listed[plan]["placement"] == "server"
    assert listed[plan]["url"].endswith(f"/factory/{plan}")
    assert set(listed[plan]) == {"id", "title", "status", "attention", "status_reason",
                                 "placement", "spent_usd", "url"}
    assert (await fw.client.get(f"{BASE}/tasks", headers=bearer("cfr_" + "x" * 40))
            ).status_code == 401


async def test_a_checks_slot_takes_verify_runs_only(tmp_path, monkeypatch):
    # A server runner's checks slot asks for verify runs alone: an
    # implementation or a plan waiting is left for the general slots.
    from tests.ee.factory_pipeline_support import new_task, pipeline_world, tick

    async with pipeline_world(tmp_path, monkeypatch) as w:
        await new_task(w)
        tick(w)                                       # a plan run waits
        body = {"engines": ["claude-code"], "nonce": "n" * 32, "stages": ["verify"]}
        r = await w.client.post(f"{BASE}/claim?wait=0", json=body,
                                headers=bearer(w.runner_token))
        assert r.status_code == 204, r.text
        r = await w.client.post(f"{BASE}/claim?wait=0",
                                json={**body, "stages": [], "nonce": "m" * 32},
                                headers=bearer(w.runner_token))
        assert r.status_code == 200 and r.json()["stage"] == "plan", r.text
