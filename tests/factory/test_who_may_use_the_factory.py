"""The factory is not for every user (the product owner's rule, 21.12): access
is a grant to a person in one workspace, given and taken only by the
superadmin and that workspace's owner."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from src.db.models import FactoryAccess, WorkspaceMember
from src.factory import access
from src.factory.access import AccessDenied, Actor, can_grant, has_access
from src.users.roles import VALID_WORKSPACE_ROLES

WS, OTHER_WS = "ws-1", "ws-2"


@pytest.mark.parametrize("role", sorted(VALID_WORKSPACE_ROLES - {"owner"}))
def test_no_role_but_owner_gives_access(role) -> None:
    assert not can_grant(Actor("u", is_superadmin=False, role=role))


def test_the_owner_and_the_superadmin_give_access() -> None:
    assert can_grant(Actor("u", is_superadmin=False, role="owner"))
    assert can_grant(Actor("u", is_superadmin=True, role=None))


@pytest.mark.parametrize("role", sorted(VALID_WORKSPACE_ROLES - {"owner"}))
def test_a_role_alone_is_not_access(role) -> None:
    actor = Actor("u", is_superadmin=False, role=role)
    assert not has_access(actor, granted=False)
    assert has_access(actor, granted=True)


def test_a_grant_does_not_survive_leaving_the_workspace() -> None:
    assert not has_access(Actor("u", is_superadmin=False, role=None), granted=True)


@pytest.fixture
def session(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/a.db")
    WorkspaceMember.__table__.create(engine)
    FactoryAccess.__table__.create(engine)
    with Session(engine) as s:
        for ws, uid, role in ((WS, "owner", "owner"), (WS, "admin", "admin"),
                              (WS, "dev", "editor"), (OTHER_WS, "owner2", "owner"),
                              (OTHER_WS, "dev", "member")):
            s.add(WorkspaceMember(workspace_id=ws, user_id=uid, role=role))
        s.commit()
        with patch("src.security.audit.record_action") as record:
            s.audit = record
            yield s
    engine.dispose()


def _user(uid, admin=False):
    return SimpleNamespace(id=uid, is_admin=admin)


def test_the_owner_grants_and_the_member_gets_access(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    assert not access.user_has_access(session, _user("dev"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert access.user_has_access(session, _user("dev"), WS)
    # Only in that workspace.
    assert not access.user_has_access(session, _user("dev"), OTHER_WS)
    (call,) = session.audit.call_args_list
    assert call.kwargs["action"] == "factory.access_granted"
    assert call.kwargs["actor_id"] == "owner"


def test_an_admin_cannot_grant(session) -> None:
    admin = access.actor_for(session, _user("admin"), WS)
    with pytest.raises(AccessDenied):
        access.grant(session, actor=admin, workspace_id=WS, user_id="dev")
    assert session.audit.call_args_list == []


def test_an_owner_grants_only_in_their_own_workspace(session) -> None:
    other_owner = access.actor_for(session, _user("owner2"), WS)
    assert other_owner.role is None
    with pytest.raises(AccessDenied):
        access.grant(session, actor=other_owner, workspace_id=WS, user_id="dev")


def test_the_superadmin_grants_anywhere(session) -> None:
    root = access.actor_for(session, _user("root", admin=True), OTHER_WS)
    access.grant(session, actor=root, workspace_id=OTHER_WS, user_id="dev")
    session.commit()
    assert access.user_has_access(session, _user("dev"), OTHER_WS)


def test_access_goes_only_to_a_member(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    with pytest.raises(ValueError):
        access.grant(session, actor=owner, workspace_id=WS, user_id="stranger")


def test_revoking_takes_access_away_and_says_so_once(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    assert access.revoke(session, actor=owner, workspace_id=WS, user_id="dev") is True
    session.commit()
    assert not access.user_has_access(session, _user("dev"), WS)
    assert access.revoke(session, actor=owner, workspace_id=WS, user_id="dev") is False
    actions = [c.kwargs["action"] for c in session.audit.call_args_list]
    assert actions == ["factory.access_granted", "factory.access_revoked"]
    row = session.get(FactoryAccess, (WS, "dev"))
    assert (row.revoked_by, row.granted_by) == ("owner", "owner")


def test_a_new_grant_after_a_revoke_reuses_the_row(session) -> None:
    owner = access.actor_for(session, _user("owner"), WS)
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    access.revoke(session, actor=owner, workspace_id=WS, user_id="dev")
    access.grant(session, actor=owner, workspace_id=WS, user_id="dev")
    session.commit()
    assert session.query(FactoryAccess).count() == 1
    assert access.user_has_access(session, _user("dev"), WS)


def test_the_web_copy_of_the_grantor_roles_matches() -> None:
    import re
    from pathlib import Path

    from src.users.roles import FACTORY_GRANTOR_ROLES

    ts = (Path(__file__).resolve().parents[2] / "web" / "lib" / "roles.ts").read_text()
    m = re.search(r"FACTORY_GRANTOR_ROLES[^=]*=\s*\[([^\]]*)\]", ts)
    assert m is not None
    assert set(re.findall(r'"([a-z]+)"', m.group(1))) == set(FACTORY_GRANTOR_ROLES)
