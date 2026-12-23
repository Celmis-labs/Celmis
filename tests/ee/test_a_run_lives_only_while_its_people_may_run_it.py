# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The runner protocol after review: what a claim may hand out and for how long.

A run waiting on a person can still end. Runs one runner may not take never
hide the runs it may, and a run no runner may ever take is cancelled with the
reason instead of sitting pending. The people a run works for are asked again
on every report and on every redelivery: when they lose their access or their
account, the run ends and its MCP token with it, and taking a person's access
away through the API ends every unfinished run of their tasks. A runner holds
one run, which the database holds it to. A claim nobody listens to takes
nothing, and a claim whose answer was lost is delivered again.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_runner_support import (
    BASE,
    SECRET,
    WS_A,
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
)

NONCE = "n" * 32


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


async def _local(fw, who: str = "owner_a") -> tuple[str, str]:
    r = await register(fw, who)
    assert r.status_code == 201, r.text
    return r.json()["runner_id"], r.json()["token"]


async def _claimed(fw, token: str, nonce: str | None = None) -> dict:
    r = await claim(fw, token, nonce=nonce)
    assert r.status_code == 200, r.text
    return r.json()


def _jti(mcp_token: str) -> str:
    return jwt.decode(mcp_token, SECRET, algorithms=["HS256"],
                      options={"verify_aud": False})["jti"]


def _revoked(fw, mcp_token: str) -> bool:
    from src.db.models import McpToken

    with Session(fw.engine) as s:
        return s.get(McpToken, _jti(mcp_token)).revoked_at is not None


def _tokens(fw) -> int:
    from src.db.models import McpToken

    with Session(fw.engine) as s:
        return s.query(McpToken).count()


def _cancel_audits(fw) -> list[tuple[str, str]]:
    return [(row["detail"]["run_id"], row["detail"]["reason"]) for row in fw.audit
            if row["action"] == "factory.run_cancelled"]


def _deactivate(fw, who: str) -> None:
    from src.users import get_user_store

    assert get_user_store().set_active(fw.uid(who), False)


# ─── F1: a run waiting on a person can still end ─────────────────────


async def test_a_resolved_event_takes_a_waiting_run_back_to_active(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    url = f"{BASE}/runs/{run_id}/events"
    await fw.client.post(url, json=event_batch(lease, 0, 1, kind="question"),
                         headers=bearer(token))
    assert run_row(fw, run_id).status == "awaiting_input"
    r = await fw.client.post(url, json=event_batch(lease, 1, 1, kind="resolved"),
                             headers=bearer(token))
    assert r.status_code == 200, r.text
    assert run_row(fw, run_id).status == "active"
    # A question asked and answered in one batch leaves the run active; one
    # answered and asked again leaves it waiting.
    batch = {"lease": lease, "events": [
        {"seq": 2, "type": "permission", "at": "2026-12-21T10:00:00Z"},
        {"seq": 3, "type": "resolved", "at": "2026-12-21T10:00:01Z"}]}
    await fw.client.post(url, json=batch, headers=bearer(token))
    assert run_row(fw, run_id).status == "active"
    batch = {"lease": lease, "events": [
        {"seq": 4, "type": "resolved", "at": "2026-12-21T10:00:02Z"},
        {"seq": 5, "type": "question", "at": "2026-12-21T10:00:03Z"}]}
    await fw.client.post(url, json=batch, headers=bearer(token))
    assert run_row(fw, run_id).status == "awaiting_input"


async def test_a_waiting_run_ends_with_its_result_and_its_token_dies(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw)
    body = await _claimed(fw, token)
    await fw.client.post(f"{BASE}/runs/{run_id}/events",
                         json=event_batch(body["lease"], 0, 1, kind="question"),
                         headers=bearer(token))
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result",
                             json=plan_result(body["lease"], outcome="error", summary="gave up"),
                             headers=bearer(token))
    assert r.status_code == 200, r.text
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("error", "gave up")
    assert _revoked(fw, body["mcp_token"])


# ─── F2: the claim pages past runs it may not take ───────────────────


async def test_runs_another_runner_must_take_do_not_hide_the_one_this_runner_may(
        fw, monkeypatch) -> None:
    from src.ee.factory import runner_service as svc

    monkeypatch.setattr(svc.People, "reads_all", lambda *_a: True)
    _sid, token = server_runner(fw, repos=(A_REPO,))
    start = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
    others = [add_run(fw, placement="server", repos=("github_aco-other",),
                      created_at=start + timedelta(seconds=i))
              for i in range(svc.CANDIDATES + 10)]
    mine = add_run(fw, placement="server", created_at=start + timedelta(hours=1))
    assert (await _claimed(fw, token))["run_id"] == mine
    assert {run_row(fw, r).status for r in others} == {"pending"}


async def test_a_run_whose_person_may_not_read_its_code_is_cancelled_and_given_no_token(
        fw) -> None:
    from src.ee.factory.runner_service import NO_READ

    _sid, token = server_runner(fw)
    run_id = add_run(fw, placement="server", repos=(B_REPO,))
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason, row.runner_id) == ("cancelled", NO_READ, None)
    assert _tokens(fw) == 0


async def test_runs_no_runner_may_ever_take_are_cancelled_with_the_reason(fw) -> None:
    from src.ee.factory.runner_service import NO_ACCESS, NO_PERSON, NOT_A_MEMBER

    at = iter(datetime(2026, 12, 21, 9, tzinfo=UTC) + timedelta(minutes=i) for i in range(9))
    _sid, token = server_runner(fw)
    nobody = add_run(fw, placement="server", accountable=None, created_at=next(at))
    no_access = add_run(fw, placement="server", accountable="member_a", created_at=next(at))
    stranger = add_run(fw, placement="server", accountable="admin_b", created_at=next(at))
    _rid, local = await _local(fw)
    refused_cell = add_run(fw, engine="codex", model_source="subscription", created_at=next(at))
    fine = add_run(fw, placement="server", created_at=next(at))
    assert (await _claimed(fw, token))["run_id"] == fine
    assert (await claim(fw, local)).status_code == 204
    reasons = {r: (run_row(fw, r).status, run_row(fw, r).status_reason)
               for r in (nobody, no_access, stranger)}
    assert reasons == {nobody: ("cancelled", NO_PERSON), no_access: ("cancelled", NO_ACCESS),
                       stranger: ("cancelled", NOT_A_MEMBER)}
    row = run_row(fw, refused_cell)
    assert row.status == "cancelled" and "codex" in row.status_reason.lower()


# ─── F3 and F7: the people are asked again ───────────────────────────


@pytest.mark.parametrize("path", ["heartbeat", "events", "result"])
async def test_a_run_ends_when_its_local_owner_loses_the_account(fw, path) -> None:
    from src.ee.factory.runner_service import PEOPLE_GONE

    grant(fw, "editor_a")
    _rid, token = await _local(fw, "editor_a")
    run_id = add_run(fw, accountable="editor_a")
    body = await _claimed(fw, token)
    _deactivate(fw, "editor_a")
    payload = {"heartbeat": {"lease": body["lease"]}, "events": event_batch(body["lease"]),
               "result": plan_result(body["lease"])}[path]
    r = await fw.client.post(f"{BASE}/runs/{run_id}/{path}", json=payload, headers=bearer(token))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["status"] == "cancelled"
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("cancelled", PEOPLE_GONE)
    assert _revoked(fw, body["mcp_token"])


async def test_a_server_run_ends_when_the_person_it_works_for_loses_access(fw) -> None:
    from src.db.models import FactoryAccess

    grant(fw, "editor_a")
    _sid, token = server_runner(fw)
    run_id = add_run(fw, placement="server", accountable="editor_a")
    body = await _claimed(fw, token)
    with Session(fw.engine) as s:          # the grant ends without the access route
        s.get(FactoryAccess, (WS_A, fw.uid("editor_a"))).revoked_at = datetime.now(UTC)
        s.commit()
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": body["lease"]},
                             headers=bearer(token))
    assert r.status_code == 409
    assert run_row(fw, run_id).status == "cancelled"
    assert _revoked(fw, body["mcp_token"])


async def test_a_lost_claim_is_not_delivered_again_to_a_person_who_lost_access(fw) -> None:
    from src.ee.factory.runner_service import NO_ACCESS

    grant(fw, "editor_a")
    _sid, token = server_runner(fw)
    run_id = add_run(fw, placement="server", accountable="editor_a")
    body = await _claimed(fw, token, nonce=NONCE)
    _deactivate(fw, "editor_a")
    assert (await claim(fw, token, nonce=NONCE)).status_code == 204
    assert run_row(fw, run_id).status == "cancelled"
    assert _revoked(fw, body["mcp_token"])
    assert _tokens(fw) == 1
    assert _cancel_audits(fw) == [(run_id, NO_ACCESS)]


# ─── F4: one held run per runner, in the database ────────────────────


async def test_a_runner_racing_itself_takes_one_run(fw, monkeypatch) -> None:
    """Two claims of one runner side by side both see it holding nothing;
    the database lets only one of them take a run."""
    from src.ee.factory import runner_service as svc

    runner_id, token = server_runner(fw)
    first = add_run(fw, placement="server", created_at=datetime(2026, 12, 21, 9, tzinfo=UTC))
    second = add_run(fw, placement="server", created_at=datetime(2026, 12, 21, 10, tzinfo=UTC))
    assert (await _claimed(fw, token))["run_id"] == first
    monkeypatch.setattr(svc, "_held_run", lambda *_a: None)
    assert (await claim(fw, token)).status_code == 204
    assert (run_row(fw, second).status, run_row(fw, second).runner_id) == ("pending", None)
    assert run_row(fw, first).runner_id == runner_id


# ─── F5: nobody listening, or the answer lost ────────────────────────


async def test_a_claim_whose_runner_went_away_takes_nothing(monkeypatch) -> None:
    from src.ee.factory import runner_api
    from src.ee.factory import runner_service as svc
    from src.factory.protocol import ClaimIn

    asked: list[object] = []
    monkeypatch.setattr(svc, "try_claim", lambda *a, **k: asked.append(a))

    class Gone:
        async def is_disconnected(self) -> bool:
            return True

    runner = svc.RunnerRef(id="r", workspace_id=WS_A, placement="server", owner_user_id=None,
                           repo_slugs=("*",))
    r = await runner_api.claim_run(ClaimIn(engines=["claude-code"], nonce=NONCE), Gone(), wait=25,
                                   runner=runner)
    assert r.status_code == 204
    assert asked == []


async def test_a_claim_whose_answer_was_lost_is_delivered_again_under_a_new_lease(fw) -> None:
    _rid, token = await _local(fw)
    run_id = add_run(fw, created_at=datetime(2026, 12, 21, 9, tzinfo=UTC))
    add_run(fw, created_at=datetime(2026, 12, 21, 10, tzinfo=UTC))
    lost = await _claimed(fw, token, nonce=NONCE)
    again = await _claimed(fw, token, nonce=NONCE)
    assert again["run_id"] == run_id
    assert again["lease"] != lost["lease"] and again["mcp_token"] != lost["mcp_token"]
    assert _revoked(fw, lost["mcp_token"]) and not _revoked(fw, again["mcp_token"])
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": lost["lease"]},
                             headers=bearer(token))
    assert r.status_code == 404
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": again["lease"]},
                             headers=bearer(token))
    assert r.status_code == 200
    # Once the runner has spoken on the run, it is no longer handed out again.
    assert (await claim(fw, token, nonce=NONCE)).status_code == 204


async def test_a_second_process_with_the_same_token_does_not_take_the_run_over(fw) -> None:
    """Between its claim and its first report (a long clone) the first process
    keeps its run: another process with the same runner token, or a restart
    that lost the nonce, gets nothing and kills no lease."""
    _rid, token = await _local(fw)
    add_run(fw)
    add_run(fw)
    first = await _claimed(fw, token, nonce=NONCE)
    run_id = first["run_id"]
    assert (await claim(fw, token, nonce="b" * 32)).status_code == 204
    assert (await claim(fw, token, nonce="c" * 32)).status_code == 204
    assert not _revoked(fw, first["mcp_token"])
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": first["lease"]},
                             headers=bearer(token))
    assert r.status_code == 200


async def test_a_run_handed_out_again_starts_its_heartbeat_clock_again(fw) -> None:
    from src.db.models import FactoryRun

    _rid, token = await _local(fw)
    run_id = add_run(fw)
    await _claimed(fw, token, nonce=NONCE)
    long_ago = datetime.now(UTC) - timedelta(minutes=10)
    with Session(fw.engine) as s:
        row = s.get(FactoryRun, run_id)
        row.started_at = row.heartbeat_at = long_ago
        s.commit()
    await _claimed(fw, token, nonce=NONCE)
    beat = run_row(fw, run_id).heartbeat_at
    beat = beat if beat.tzinfo else beat.replace(tzinfo=UTC)
    assert beat > datetime.now(UTC) - timedelta(minutes=1)


async def test_a_runner_that_only_re_claims_is_swept_within_one_lease_of_its_claim(
        fw, monkeypatch) -> None:
    """A runner that retries its claim with the same nonce every 30 s and
    never reports is handed the run again only within one lease of the
    original claim; then it gets nothing, and the sweeper ends the run one
    lease after the last delivery at the latest."""
    from src.ee.factory import runner_service as svc
    from src.factory.sweeper import STALE_REASON, stale_after_seconds, sweep_stale_runs

    monkeypatch.delenv("CELMIS_FACTORY_LEASE_SECONDS", raising=False)
    lease = timedelta(seconds=stale_after_seconds())
    runner_id, _token = server_runner(fw, repos=(A_REPO,))
    runner = svc.RunnerRef(id=runner_id, workspace_id=WS_A, placement="server",
                           owner_user_id=None, repo_slugs=(A_REPO,))
    run_id = add_run(fw, placement="server")
    t0 = datetime.now(UTC)
    with Session(fw.engine) as s:
        assert svc.try_claim(s, runner, ["claude-code"], nonce=NONCE, now=t0).run_id == run_id
    delivered: list[timedelta] = []
    swept_at = None
    for k in range(1, 21):          # ten minutes of retries, five leases
        at = t0 + timedelta(seconds=30 * k)
        with Session(fw.engine) as s:
            if sweep_stale_runs(s, now=at) == [run_id]:
                swept_at = at - t0
                break
            if svc.try_claim(s, runner, ["claude-code"], nonce=NONCE, now=at) is not None:
                delivered.append(at - t0)
    assert delivered and max(delivered) < lease
    assert swept_at is not None and swept_at <= 2 * lease + timedelta(seconds=30)
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("stale", STALE_REASON)
    claimed = row.claimed_at if row.claimed_at.tzinfo else row.claimed_at.replace(tzinfo=UTC)
    assert claimed == t0


def test_the_claim_nonce_is_kept_only_as_a_hash_and_out_of_repr() -> None:
    from src.ee.factory.runner_service import nonce_hash
    from src.factory.protocol import ClaimIn

    shape = ClaimIn(engines=["claude-code"], nonce=NONCE)
    assert NONCE not in repr(shape) and NONCE not in str(shape)
    assert nonce_hash(NONCE) != NONCE and len(nonce_hash(NONCE)) == 64
    assert nonce_hash("") == ""


# ─── F6: taking access away through the API ──────────────────────────


async def test_taking_access_away_ends_the_person_s_runners_runs_and_run_tokens(fw) -> None:
    from src.mcp_server.identity import resolve_grant

    grant(fw, "editor_a")
    runner_id, local = await _local(fw, "editor_a")
    on_laptop = add_run(fw, accountable="editor_a")
    laptop = await _claimed(fw, local)
    _sid, server = server_runner(fw)
    on_server = add_run(fw, placement="server", accountable="editor_a")
    sandbox = await _claimed(fw, server)
    waiting = add_run(fw, placement="server", accountable="editor_a")
    someone_else = add_run(fw, placement="server", accountable="owner_a")

    r = await fw.client.delete(f"/api/factory/access/{fw.uid('editor_a')}",
                               headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 204, r.text

    for run_id in (on_laptop, waiting):
        assert run_row(fw, run_id).status == "cancelled", run_id
    # The run a server runner holds is asked to stop and hand back its work,
    # which is then pushed (src/factory/stops.py); it is not thrown away.
    held = run_row(fw, on_server)
    assert held.status == "active"
    assert held.result["stop"]["reason"] == "factory access ended"
    assert run_row(fw, someone_else).status == "pending"
    from src.db.models import FactoryRunner

    with Session(fw.engine) as s:
        assert s.get(FactoryRunner, runner_id).revoked_at is not None
    for body in (laptop, sandbox):
        assert _revoked(fw, body["mcp_token"])
        payload = jwt.decode(body["mcp_token"], SECRET, algorithms=["HS256"],
                             options={"verify_aud": False})
        assert resolve_grant(payload, fw.uid("editor_a")).refused
    r = await fw.client.post(f"{BASE}/runs/{on_server}/heartbeat",
                             json={"lease": sandbox["lease"]}, headers=bearer(server))
    assert r.status_code == 200, r.text
    assert r.json() == {"action": "stop", "message": "factory access ended"}
    # Whatever it reports, the run ends cancelled with the reason.
    r = await fw.client.post(f"{BASE}/runs/{on_server}/result", headers=bearer(server),
                             json=plan_result(sandbox["lease"], "server"))
    assert r.status_code == 200, r.text
    ended = run_row(fw, on_server)
    assert (ended.status, ended.status_reason) == ("cancelled", "factory access ended")
    assert (await claim(fw, local)).status_code == 401


# ─── F8: a claim and a revoke of one runner do not interleave ────────


async def test_a_claim_and_a_revoke_lock_the_runner_s_row(fw) -> None:
    from src.ee.factory import runner_service as svc

    runner_id, _token = server_runner(fw)
    add_run(fw, placement="server")
    locked: list[str] = []

    def _watch(state) -> None:  # noqa: ANN001
        stmt = state.statement
        if (state.is_select and getattr(stmt, "_for_update_arg", None) is not None
                and "factory_runners" in {t.name for t in stmt.get_final_froms()}):
            locked.append("runner")

    runner = svc.RunnerRef(id=runner_id, workspace_id=WS_A, placement="server",
                           owner_user_id=None, repo_slugs=("*",))
    with Session(fw.engine) as s:
        sa_event.listen(s, "do_orm_execute", _watch)
        assert svc.try_claim(s, runner, ["claude-code"]) is not None
        assert locked == ["runner"]
        locked.clear()
        assert svc.revoke_runner(s, user=fw.users["owner_a"], runner_id=runner_id) is not None
        assert locked == ["runner"]
