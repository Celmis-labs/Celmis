"""Who may use the Software Factory, and who may say so.

The rule (the product owner's, 21.12): the factory is not available to every
user. Access is a GRANT to a person in one workspace, not a consequence of a
role, and only the superadmin (any workspace) and the workspace's owner give
or take it away. An admin or an editor without a grant has no access and
cannot hand it out.

Assumption, to be confirmed with the product owner: the superadmin and the
workspace's owner have access themselves without a grant row.

The server checks this on every factory route (creating a task, starting a
run, approving a plan, registering a runner, claiming work), not only the UI;
and a tracker trigger starts a run only when the person who caused it, linked
to a member, has access. Revoking access is followed by stopping that
person's active runs and revoking their runners; that is the pipeline's job,
on the `revoke` result.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from src.users.roles import FACTORY_GRANTOR_ROLES


@dataclass(frozen=True)
class Actor:
    user_id: str
    is_superadmin: bool
    #: The person's role in the workspace in question; None = not a member.
    role: str | None


class AccessDenied(PermissionError):
    """The person may not do this in this workspace."""


def can_grant(actor: Actor) -> bool:
    return actor.is_superadmin or actor.role in FACTORY_GRANTOR_ROLES


def has_access(actor: Actor, *, granted: bool) -> bool:
    if actor.is_superadmin:
        return True
    if actor.role is None:
        # A grant outlives a membership only on paper: someone who left the
        # workspace has no access to its factory, whatever a row says.
        return False
    if actor.role in FACTORY_GRANTOR_ROLES:
        return True
    return granted


# ─── persisted ───────────────────────────────────────────────────────


def actor_for(session, user, workspace_id: str) -> Actor:
    """The Actor for ``user`` (anything with ``id`` and ``is_admin``) in ``workspace_id``."""
    from src.db.models import WorkspaceMember

    member = session.get(WorkspaceMember, (workspace_id, user.id))
    return Actor(user_id=user.id, is_superadmin=bool(getattr(user, "is_admin", False)),
                 role=member.role if member is not None else None)


def is_granted(session, workspace_id: str, user_id: str) -> bool:
    from src.db.models import FactoryAccess

    row = session.get(FactoryAccess, (workspace_id, user_id))
    return row is not None and row.revoked_at is None


def user_has_access(session, user, workspace_id: str) -> bool:
    actor = actor_for(session, user, workspace_id)
    return has_access(actor, granted=is_granted(session, workspace_id, user.id))


def grant(session, *, actor: Actor, workspace_id: str, user_id: str,
          now: datetime | None = None) -> None:
    """Give ``user_id`` access in ``workspace_id``. The target must be a member."""
    from src.db.models import FactoryAccess, WorkspaceMember

    if not can_grant(actor):
        raise AccessDenied("only the workspace owner or the superadmin gives factory access")
    if session.get(WorkspaceMember, (workspace_id, user_id)) is None:
        raise ValueError("factory access goes to a member of this workspace")
    now = now or datetime.now(UTC)
    row = session.get(FactoryAccess, (workspace_id, user_id))
    if row is None:
        session.add(FactoryAccess(workspace_id=workspace_id, user_id=user_id,
                                  granted_by=actor.user_id, granted_at=now))
    else:
        row.granted_by, row.granted_at = actor.user_id, now
        row.revoked_by, row.revoked_at = None, None
    _audit("factory.access_granted", actor, workspace_id, user_id)


def revoke(session, *, actor: Actor, workspace_id: str, user_id: str,
           now: datetime | None = None) -> bool:
    """Take access away. True if the person had a grant: the caller then stops
    their active runs and revokes their runners."""
    from src.db.models import FactoryAccess

    if not can_grant(actor):
        raise AccessDenied("only the workspace owner or the superadmin takes factory access away")
    row = session.get(FactoryAccess, (workspace_id, user_id))
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_by, row.revoked_at = actor.user_id, now or datetime.now(UTC)
    _audit("factory.access_revoked", actor, workspace_id, user_id)
    return True


def _audit(action: str, actor: Actor, workspace_id: str, user_id: str) -> None:
    from src.security import audit

    audit.record_action(action=action, actor_id=actor.user_id, workspace_id=workspace_id,
                        target=f"user:{user_id}", detail={"user_id": user_id})


__all__ = [
    "AccessDenied",
    "Actor",
    "actor_for",
    "can_grant",
    "grant",
    "has_access",
    "is_granted",
    "revoke",
    "user_has_access",
]
