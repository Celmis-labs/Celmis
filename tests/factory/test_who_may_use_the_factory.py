"""The factory is not for every user (the product owner's rule, 21.12): access
is a grant to a person in one workspace, given and taken only by the
superadmin and that workspace's owner."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from src.db.models import (
    FactoryAccess,
    FactoryRun,
    FactoryRunner,
    FactoryTask,
    McpToken,
    WorkspaceMember,
)
from src.factory import access
from src.factory.access import AccessDenied, Actor, can_grant, has_access
from src.users.roles import VALID_WORKSPACE_ROLES

WS, OTHER_WS = "ws-1", "ws-2"


@pytest.mark.parametrize("role", sorted(VALID_WORKSPACE_ROLES - {"owner"}))
def test_no_role_but_owner_gives_access(role) -> None:
    assert not can_grant(Actor("u", WS, is_superadmin=False, role=role), WS)


def test_the_owner_and_the_superadmin_give_access() -> None:
    assert can_grant(Actor("u", WS, is_superadmin=False, role="owner"), WS)
    assert can_grant(Actor("u", WS, is_superadmin=True, role=None), WS)
    assert can_grant(Actor("u", WS, is_superadmin=True, role=None), OTHER_WS)


def test_an_owner_s_actor_says_nothing_about_another_workspace() -> None:
    """The contract holds on its own: an Actor built for one workspace does not
    give or take access in another, whoever built it."""
    assert not can_grant(Actor("u", OTHER_WS, is_superadmin=False, role="owner"), WS)


@pytest.mark.parametrize("role", sorted(VALID_WORKSPACE_ROLES - {"owner"}))
def test_a_role_alone_is_not_access(role) -> None:
    actor = Actor("u", WS, is_superadmin=False, role=role)
    assert not has_access(actor, granted=False)
    assert has_access(actor, granted=True)


def test_the_owner_has_access_without_a_grant() -> None:
    assert has_access(Actor("u", WS, is_superadmin=False, role="owner"), granted=False)


def test_a_grant_does_not_survive_leaving_the_workspace() -> None:
    assert not has_access(Actor("u", WS, is_superadmin=False, role=None), granted=True)


@pytest.fixture
def session(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/a.db")
    for model in (WorkspaceMember, FactoryAccess, FactoryRunner, FactoryTask, FactoryRun, McpToken):
        model.__table__.create(engine)
    with Session(engine) as s:
        for ws, uid, role in ((WS, "owner", "owner"), (WS, "admin", "admin"),
                              (WS, "dev", "editor"), (OTHER_WS, "owner2", "owner"),
                              (OTHER_WS, "dev", "member")):
            s.add(WorkspaceMember(workspace_id=ws, user_id=uid, role=role,
                                  added_at=datetime(2026, 1, 1, tzinfo=UTC)))
        s.commit()
        yield s
    engine.dispose()


def _user(uid, admin=False, **extra):
    return SimpleNamespace(id=uid, is_admin=admin, is_active=True, email=f"{uid}@example.com",
                           has_google=False, has_oidc=False, **extra)


MASTER = "master-admin"


def test_the_owner_grants_and_the_member_gets_access(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    assert not access.user_has_access(session, _user("dev"), WS)
    change = access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert access.user_has_access(session, _user("dev"), WS)
    # Only in that workspace.
    assert not access.user_has_access(session, _user("dev"), OTHER_WS)
    assert (change.action, change.by, change.workspace_id) == ("factory.access_granted", "owner", WS)


@pytest.mark.parametrize("op", ["grant", "revoke"])
def test_an_admin_neither_grants_nor_revokes(session, op) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    admin = access.actor_for(session, _user("admin"), WS)
    with pytest.raises(AccessDenied):
        getattr(access, op)(session, actor=admin, workspace_id=WS, user_id="dev")
    assert session.get(FactoryAccess, (WS, "dev")).revoked_at is None


@pytest.mark.parametrize("op", ["grant", "revoke"])
def test_an_owner_acts_only_in_their_own_workspace(session, op) -> None:
    # An actor built for the wrong workspace, as a careless caller might.
    misbuilt = access.actor_for(session, _user("owner2"), OTHER_WS)
    with pytest.raises(AccessDenied):
        getattr(access, op)(session, actor=misbuilt, workspace_id=WS, user_id="dev")
    for_ws = access.actor_for(session, _user("owner2"), WS)
    assert for_ws.role is None
    with pytest.raises(AccessDenied):
        getattr(access, op)(session, actor=for_ws, workspace_id=WS, user_id="dev")


def test_the_superadmin_is_the_master_account_and_grants_anywhere(session) -> None:
    root = access.actor_for(session, _user(MASTER, admin=True), OTHER_WS)
    assert root.is_superadmin
    access.grant(session, actor=root, workspace_id=OTHER_WS, user_id="dev")
    session.commit()
    assert access.user_has_access(session, _user("dev"), OTHER_WS)


@pytest.mark.parametrize("binding", [{}, {"has_oidc": True}, {"has_google": True}])
def test_a_global_admin_who_is_not_the_superadmin_neither_has_nor_gives_access(
        session, binding) -> None:
    """is_admin alone (an SSO admin role, say) is not the superadmin."""
    sso_admin = _user("sso-admin", admin=True)
    for k, v in binding.items():
        setattr(sso_admin, k, v)
    actor = access.actor_for(session, sso_admin, WS)
    assert not actor.is_superadmin
    assert not access.user_has_access(session, sso_admin, WS)
    with pytest.raises(AccessDenied):
        access.grant(session, actor=actor, workspace_id=WS, user_id="dev")


def test_access_goes_only_to_a_member(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    with pytest.raises(ValueError):
        access.grant(session, actor=owner, workspace_id=WS, user_id="stranger")


def test_revoking_takes_access_away_and_reports_it_once(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    change = access.revoke(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert change is not None and change.action == "factory.access_revoked"
    assert not access.user_has_access(session, _user("dev"), WS)
    assert access.revoke(session, actor=owner, workspace_id=WS, user_id="dev") is None
    row = session.get(FactoryAccess, (WS, "dev"))
    assert (row.revoked_by, row.granted_by) == ("owner", "owner")


def test_revoking_without_a_grant_changes_nothing(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    assert access.revoke(session, actor=owner, workspace_id=WS, user_id="dev") is None
    assert session.get(FactoryAccess, (WS, "dev")) is None


def test_a_new_grant_after_a_revoke_reuses_the_row(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    access.revoke(session, actor=owner, workspace_id=WS, user_id="dev")
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert session.query(FactoryAccess).count() == 1
    assert access.user_has_access(session, _user("dev"), WS)


def _runner_with_a_run(session, user_id: str, ws: str = WS) -> tuple[str, str]:
    runner = FactoryRunner(workspace_id=ws, owner_user_id=user_id, placement="local",
                           token_hash=f"h-{user_id}-{ws}")
    session.add(runner)
    session.flush()
    run = FactoryRun(workspace_id=ws, task_id=f"t-{user_id}-{ws}", stage="plan", placement="local",
                     engine="claude-code", model_source="api_key", runner_id=runner.id,
                     status="active")
    session.add(run)
    session.flush()
    return runner.id, run.id


def test_revoking_stops_the_person_s_runs_and_revokes_their_runners(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    runner_id, run_id = _runner_with_a_run(session, "dev")
    other_runner, other_run = _runner_with_a_run(session, "dev", OTHER_WS)
    change = access.revoke(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert change.runner_ids == (runner_id,) and change.run_ids == (run_id,)
    assert session.get(FactoryRunner, runner_id).revoked_at is not None
    assert session.get(FactoryRun, run_id).status == "cancelled"
    # The other workspace's runner and run are not this owner's to stop.
    assert session.get(FactoryRunner, other_runner).revoked_at is None
    assert session.get(FactoryRun, other_run).status == "active"


def test_a_grant_ends_with_the_membership(session) -> None:
    """Remove, then re-invite as a plain member: no access, until an owner
    grants it again. Otherwise an admin, who may remove and invite but not
    grant, could hand access back."""
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev",
                 now=datetime(2026, 2, 1, tzinfo=UTC))
    runner_id, run_id = _runner_with_a_run(session, "dev")
    session.delete(session.get(WorkspaceMember, (WS, "dev")))
    changes = access.end_on_removal(session, user_id="dev", workspace_ids=[WS],
                                    by="membership_removed:admin")
    session.commit()
    assert [c.action for c in changes] == ["factory.access_revoked_on_removal"]
    assert session.get(FactoryRun, run_id).status == "cancelled"
    session.add(WorkspaceMember(workspace_id=WS, user_id="dev", role="member",
                                added_at=datetime(2026, 3, 1, tzinfo=UTC)))
    session.commit()
    assert not access.user_has_access(session, _user("dev"), WS)


def test_a_grant_older_than_the_membership_is_not_honoured(session) -> None:
    """The second line: a row nobody revoked (a path that forgot to) still
    does not carry over into a later membership."""
    session.add(FactoryAccess(workspace_id=WS, user_id="dev", granted_by="owner",
                              granted_at=datetime(2025, 6, 1, tzinfo=UTC)))
    session.commit()
    assert not access.is_granted(session, WS, "dev")


def test_account_deletion_ends_every_grant_and_runner(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    _runner_with_a_run(session, "dev", OTHER_WS)
    changes = access.end_for_account(session, user_id="dev", by="account_deleted:dev")
    session.commit()
    assert sorted(c.workspace_id for c in changes) == [WS, OTHER_WS]
    assert session.query(FactoryRunner).filter(FactoryRunner.revoked_at.is_(None)).count() == 0


def test_nothing_is_audited_until_the_caller_records_it(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    with patch("src.security.audit.record_action") as record:
        change = access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
        session.rollback()
        assert record.call_args_list == []
        access.record_access_changes([change, None], actor="owner@example.com", via="api")
    (call,) = record.call_args_list
    assert call.kwargs["action"] == "factory.access_granted"
    assert call.kwargs["actor_id"] == "owner"
    assert call.kwargs["target"] == "user:dev"


def test_the_web_copy_of_the_grantor_roles_matches() -> None:
    import re
    from pathlib import Path

    from src.users.roles import FACTORY_GRANTOR_ROLES

    ts = (Path(__file__).resolve().parents[2] / "web" / "lib" / "roles.ts").read_text()
    m = re.search(r"FACTORY_GRANTOR_ROLES[^=]*=\s*\[([^\]]*)\]", ts)
    assert m is not None
    assert set(re.findall(r'"([a-z]+)"', m.group(1))) == set(FACTORY_GRANTOR_ROLES)
