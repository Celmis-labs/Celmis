"""Software Factory access ends with the membership, on every path that ends one.

Only the owner and the superadmin give factory access (src/factory/access.py).
An admin may remove a member and invite them back; if the grant survived
that, an admin could hand back access only an owner may give. So removing a
member, deleting their account and deleting the workspace each end the grant
and the person's runners in the same transaction, cancel their runs, and
audit it once. Re-adding the person brings nothing back.

The world is `tests/api/rbac_world.py`: real routers, SQLite.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from tests.api.codebase_support import call
from tests.api.rbac_world import _sqlite_booleans, world

AUDIT = "factory.access_revoked_on_removal"


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    from src.config import get_settings

    monkeypatch.setenv("MCP_JWT_SECRET", "test-secret-long-enough-for-hs256-aaaaaaaaaaaa")
    from src.api.routers import auth

    async with world(tmp_path, monkeypatch, extra_routers=(auth.router,)) as w:
        import src.llm.budget as budget

        engine = create_engine(f"sqlite:///{tmp_path / 'celmis.db'}")
        event.listen(engine, "connect", _sqlite_booleans)
        monkeypatch.setattr(budget, "_ENGINE", engine)
        monkeypatch.setattr(auth, "record_action", lambda **kw: w.audit.append(kw))
        w.engine = engine
        try:
            yield w
        finally:
            engine.dispose()
            get_settings.cache_clear()


def _grant_with_a_runner(w, who: str, ws: str = "ws-a") -> tuple[str, str]:
    """An owner's grant to `who` in `ws`, plus a live runner of theirs with an
    active run. Returns (runner id, run id)."""
    from src.db.models import FactoryRun, FactoryRunner
    from src.factory import access

    with Session(w.engine) as s:
        owner = access.Actor(w.uid("owner_a"), w.ws[ws], is_superadmin=False, role="owner")
        access.grant(s, actor=owner, workspace_id=w.ws[ws], user_id=w.uid(who),
                     now=datetime.now(UTC))
        runner = FactoryRunner(workspace_id=w.ws[ws], owner_user_id=w.uid(who),
                               placement="local", token_hash=f"hash-{who}-{ws}")
        s.add(runner)
        s.flush()
        run = FactoryRun(workspace_id=w.ws[ws], task_id=f"task-{who}", stage="plan",
                         placement="local", engine="claude-code", model_source="api_key",
                         runner_id=runner.id, status="active")
        s.add(run)
        s.commit()
        return runner.id, run.id


def _has_access(w, who: str, ws: str = "ws-a") -> bool:
    from src.factory import access

    with Session(w.engine) as s:
        return access.is_granted(s, w.ws[ws], w.uid(who))


def _state(w, runner_id: str, run_id: str):
    from src.db.models import FactoryRun, FactoryRunner

    with Session(w.engine) as s:
        runner, run = s.get(FactoryRunner, runner_id), s.get(FactoryRun, run_id)
        return (runner.revoked_at if runner else "gone", run.status if run else "gone")


def _audit(w) -> list[dict]:
    return [a for a in w.audit if a.get("action") == AUDIT]


async def test_an_admin_removing_a_member_ends_their_factory_access(fw):
    w = fw
    runner_id, run_id = _grant_with_a_runner(w, "member_a")
    assert _has_access(w, "member_a")

    r = await call(w, "admin_a", "DELETE",
                   f"/api/workspaces/{w.ws['ws-a']}/members/{w.uid('member_a')}", None)
    assert r.status_code == 204, r.text

    revoked_at, status = _state(w, runner_id, run_id)
    assert revoked_at is not None and status == "cancelled"
    [entry] = _audit(w)
    assert entry["workspace_id"] == w.ws["ws-a"] and entry["target"] == f"user:{w.uid('member_a')}"
    assert entry["detail"]["runner_ids"] == [runner_id] and entry["detail"]["run_ids"] == [run_id]


async def test_inviting_the_person_back_brings_no_access_back(fw):
    w = fw
    _grant_with_a_runner(w, "member_a")
    base = f"/api/workspaces/{w.ws['ws-a']}/members/{w.uid('member_a')}"
    assert (await call(w, "admin_a", "DELETE", base, None)).status_code == 204
    # Back in by any route that adds a member (an accepted invite, the superadmin).
    r = await call(w, "su", "PUT", base, None, json={"role": "member"})
    assert r.status_code == 200, r.text
    assert not _has_access(w, "member_a")


async def test_a_change_of_role_ends_nothing(fw):
    w = fw
    runner_id, run_id = _grant_with_a_runner(w, "member_a")
    r = await call(w, "admin_a", "PUT",
                   f"/api/workspaces/{w.ws['ws-a']}/members/{w.uid('member_a')}", None,
                   json={"role": "viewer"})
    assert r.status_code == 200, r.text
    assert _has_access(w, "member_a")
    assert _state(w, runner_id, run_id) == (None, "active")
    assert _audit(w) == []


async def test_deleting_the_account_ends_access_everywhere(fw):
    w = fw
    runner_id, run_id = _grant_with_a_runner(w, "admin_a")
    r = await w.client.delete("/api/auth/me", headers=w.h("admin_a"))
    assert r.status_code == 204, r.text
    revoked_at, status = _state(w, runner_id, run_id)
    assert revoked_at is not None and status == "cancelled"
    assert [(a["workspace_id"], a["detail"]["via"]) for a in _audit(w)] == [
        (w.ws["ws-a"], "account_deleted")]


async def test_deleting_the_workspace_takes_its_factory_rows_with_it(fw):
    from src.db.models import FactoryAccess, FactoryRunner

    w = fw
    _grant_with_a_runner(w, "member_b", "ws-b")
    keep_runner, _ = _grant_with_a_runner(w, "viewer_a", "ws-a")
    r = await w.client.delete(f"/api/workspaces/{w.ws['ws-b']}", headers=w.h("su"))
    assert r.status_code == 204, r.text
    with Session(w.engine) as s:
        assert s.scalars(select(FactoryRunner).where(
            FactoryRunner.workspace_id == w.ws["ws-b"])).all() == []
        assert s.scalars(select(FactoryAccess).where(
            FactoryAccess.workspace_id == w.ws["ws-b"])).all() == []
        assert s.get(FactoryRunner, keep_runner).revoked_at is None
