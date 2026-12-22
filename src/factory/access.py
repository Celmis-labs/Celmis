"""Who may use the Software Factory, and who may say so.

The rule (the product owner's, 21.12): the factory is not available to every
user. Access is a GRANT to a person in one workspace, not a consequence of a
role, and only the superadmin (any workspace) and the workspace's owner give
or take it away. An admin or an editor without a grant has no access and
cannot hand it out, and neither can a global admin who is not the superadmin
(an SSO admin role, say): the superadmin is the env master account only, as
everywhere else (src/users/roles.py).

Assumption, to be confirmed with the product owner: the superadmin and the
workspace's owner have access themselves without a grant row.

Taking access away stops the person's work with what it did kept: a run a
server runner holds for one of their tasks is asked to stop and hand back its
work, which is pushed to the attempt's ``refs/celmis/…`` ref
(src/factory/stops.py); their own runners are revoked and the runs on them
cancelled.

A grant ends with the membership. Removing somebody from the workspace,
deleting their account or deleting the workspace revokes the grant and the
person's runners in the same transaction, so re-inviting them later does not
bring access back: only a new grant does. As a second line, a grant older
than the current membership is not honoured.

The server checks this on every factory route (creating a task, starting a
run, approving a plan, registering a runner, claiming work), not only the UI;
and a tracker trigger starts a run only when the person who caused it, linked
to a member, has access.

Nothing here writes the audit log. Every change returns an
:class:`AccessChange`, and the caller records it with
:func:`record_access_changes` AFTER its commit, as membership changes are
recorded: an audit line for a grant that was rolled back would be a lie.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from src.users.roles import FACTORY_GRANTOR_ROLES


@dataclass(frozen=True)
class Actor:
    user_id: str
    #: The workspace this Actor was built for. A grant or revoke anywhere else
    #: is refused unless the actor is the superadmin.
    workspace_id: str
    is_superadmin: bool
    #: The person's role in ``workspace_id``; None = not a member.
    role: str | None


class AccessDenied(PermissionError):
    """The person may not do this in this workspace."""


@dataclass(frozen=True)
class AccessChange:
    """One change to factory access, for the audit log and for the pipeline.

    ``runner_ids`` and ``run_ids`` are what the change revoked and cancelled
    with it (the runs on the person's runners, and the runs of the tasks they
    answer for that no runner had claimed); the runner of such a run is
    refused on its next call. ``stopping_run_ids`` are the runs of those tasks
    that a server runner holds: they were asked to stop and hand back their
    work, which is then pushed (src/factory/stops.py). ``token_ids`` are the
    run MCP tokens it revoked."""

    action: str
    workspace_id: str
    user_id: str
    by: str
    runner_ids: tuple[str, ...] = ()
    run_ids: tuple[str, ...] = ()
    token_ids: tuple[str, ...] = ()
    stopping_run_ids: tuple[str, ...] = ()
    detail: dict = field(default_factory=dict)


def can_grant(actor: Actor, workspace_id: str) -> bool:
    if actor.is_superadmin:
        return True
    return actor.workspace_id == workspace_id and actor.role in FACTORY_GRANTOR_ROLES


def has_access(actor: Actor, *, granted: bool) -> bool:
    if actor.is_superadmin:
        return True
    if actor.role is None:
        # Someone who left the workspace has no access to its factory,
        # whatever a row says.
        return False
    if actor.role in FACTORY_GRANTOR_ROLES:
        return True
    return granted


# ─── persisted (sync Session; async callers go through run_sync) ─────


def actor_for(session, user, workspace_id: str) -> Actor:
    """The Actor for ``user`` (a User, or anything :func:`is_superadmin` reads)."""
    from src.db.models import WorkspaceMember
    from src.users.roles import is_superadmin

    member = session.get(WorkspaceMember, (workspace_id, user.id))
    return Actor(user_id=user.id, workspace_id=workspace_id,
                 is_superadmin=is_superadmin(user),
                 role=member.role if member is not None else None)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def is_granted(session, workspace_id: str, user_id: str) -> bool:
    from src.db.models import FactoryAccess, WorkspaceMember

    row = session.get(FactoryAccess, (workspace_id, user_id))
    if row is None or row.revoked_at is not None:
        return False
    member = session.get(WorkspaceMember, (workspace_id, user_id))
    if member is None:
        return False
    # A grant from before the current membership belongs to an earlier one.
    joined, granted = _aware(member.added_at), _aware(row.granted_at)
    return joined is None or granted is None or granted >= joined


def user_has_access(session, user, workspace_id: str) -> bool:
    actor = actor_for(session, user, workspace_id)
    return has_access(actor, granted=is_granted(session, workspace_id, user.id))


def grant(session, *, actor: Actor, workspace_id: str, user_id: str,
          now: datetime | None = None) -> AccessChange:
    """Give ``user_id`` access in ``workspace_id``. The target must be a member."""
    from src.db.models import FactoryAccess, WorkspaceMember

    if not can_grant(actor, workspace_id):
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
    # A conflicting row fails here, inside grant(), not at the caller's commit.
    session.flush()
    return AccessChange("factory.access_granted", workspace_id, user_id, actor.user_id)


def revoke(session, *, actor: Actor, workspace_id: str, user_id: str,
           now: datetime | None = None) -> AccessChange | None:
    """Take access away, revoke the person's runners in this workspace and
    cancel their unfinished runs. None if there was no live grant (nothing
    changed, nothing to audit)."""
    if not can_grant(actor, workspace_id):
        raise AccessDenied("only the workspace owner or the superadmin takes factory access away")
    return _end(session, workspace_id=workspace_id, user_id=user_id, by=actor.user_id,
                action="factory.access_revoked", now=now)


def end_on_removal(session, *, user_id: str, workspace_ids: Iterable[str], by: str,
                   now: datetime | None = None) -> list[AccessChange]:
    """The person left these workspaces: end their grants and runners there.
    A system action with no permission check of its own; the removal it
    belongs to was checked. Called in the removal's own transaction."""
    changes = []
    for ws_id in workspace_ids:
        change = _end(session, workspace_id=ws_id, user_id=user_id, by=by,
                      action="factory.access_revoked_on_removal", now=now)
        if change is not None:
            changes.append(change)
    return changes


def end_for_account(session, *, user_id: str, by: str,
                    now: datetime | None = None) -> list[AccessChange]:
    """The account is being deleted: every workspace it had a grant or a runner in."""
    import sqlalchemy as sa

    from src.db.models import FactoryAccess, FactoryRunner

    ws_ids = set(session.scalars(sa.select(FactoryAccess.workspace_id)
                                 .where(FactoryAccess.user_id == user_id)))
    ws_ids |= set(session.scalars(sa.select(FactoryRunner.workspace_id)
                                  .where(FactoryRunner.owner_user_id == user_id)))
    return end_on_removal(session, user_id=user_id, workspace_ids=sorted(ws_ids), by=by, now=now)


def delete_workspace_sync(session, workspace_id: str) -> int:
    """The workspace is being deleted: its factory rows go with it, runner
    token hashes included. Returns the number of runners that were live."""
    import sqlalchemy as sa

    from src.db import models as m

    live = session.scalar(sa.select(sa.func.count()).select_from(m.FactoryRunner).where(
        m.FactoryRunner.workspace_id == workspace_id, m.FactoryRunner.revoked_at.is_(None))) or 0
    # Children before parents: SQLite runs without enforced foreign keys.
    for model in (m.FactoryEvidence, m.FactoryRun, m.FactoryApproval, m.FactoryArtifact,
                  m.FactoryMeasurement, m.FactoryTask, m.FactoryRunner, m.FactoryAccess,
                  m.FactoryPolicy, m.TrackerDelivery, m.TrackerAccountLink):
        session.execute(sa.delete(model).where(model.workspace_id == workspace_id))
    return live


#: The reason a run cancelled because its person's factory access ended carries.
ACCESS_ENDED = "factory access ended"


def _end(session, *, workspace_id: str, user_id: str, by: str, action: str,
         now: datetime | None) -> AccessChange | None:
    import sqlalchemy as sa

    from src.db.models import FactoryAccess, FactoryRun, FactoryRunner, FactoryTask
    from src.factory import run_token, stops
    from src.factory.states import RUN_LIVE, RunStatus
    from src.factory.transitions import transition

    now = now or datetime.now(UTC)
    row = session.get(FactoryAccess, (workspace_id, user_id))
    had_grant = row is not None and row.revoked_at is None
    if had_grant:
        row.revoked_by, row.revoked_at = by, now
    runner_ids: list[str] = []
    run_ids: list[str] = []
    runners = list(session.scalars(sa.select(FactoryRunner).where(
        FactoryRunner.workspace_id == workspace_id,
        FactoryRunner.owner_user_id == user_id,
        FactoryRunner.revoked_at.is_(None)).with_for_update()))
    for runner in runners:
        runner.revoked_at = now
        runner_ids.append(runner.id)
    session.flush()
    # The runs on the person's runners, and every unfinished run of a task the
    # person answers for, on whichever runner (design §16.7 item 6): work done
    # in somebody's name stops when their access does.
    theirs = sa.select(FactoryTask.id).where(FactoryTask.workspace_id == workspace_id,
                                             FactoryTask.accountable_user_id == user_id)
    reach = [FactoryRun.task_id.in_(theirs)]
    if runner_ids:
        reach.append(FactoryRun.runner_id.in_(runner_ids))
    open_runs = session.execute(sa.select(FactoryRun.id, FactoryRun.runner_id).where(
        FactoryRun.workspace_id == workspace_id, sa.or_(*reach),
        FactoryRun.status.in_([s.value for s in RUN_LIVE]))).all()
    live = [s.value for s in RUN_LIVE]
    revoked = set(runner_ids)
    # A run on a runner that is not the person's (a server runner) is asked to
    # stop and hand back what it did (src/factory/stops.py), so the work is
    # pushed rather than lost; one on the person's own runner, revoked above,
    # could not report anything and is cancelled now.
    elsewhere = [run_id for run_id, runner_id in open_runs
                 if runner_id is not None and runner_id not in revoked]
    stopped = stops.request_stop(session, elsewhere, reason=ACCESS_ENDED, by=by, now=now)
    run_ids.extend(stopped.cancelled)
    stopping = list(stopped.asked)
    for run_id, _runner_id in open_runs:
        if run_id in elsewhere:
            continue
        # Against every live status, not the one read above: a claim that
        # moved the run pending → active meanwhile must not keep it alive.
        if transition(session, FactoryRun, run_id, expected=live, target=RunStatus.CANCELLED,
                      values={"status_reason": ACCESS_ENDED}, now=now):
            run_ids.append(run_id)
    token_ids = [*stopped.token_ids, *run_token.revoke_run_tokens(
        session, [r for r in run_ids if r not in stopped.cancelled], by=by, now=now)]
    if not had_grant and not runner_ids and not run_ids and not stopping:
        return None
    session.flush()
    return AccessChange(action, workspace_id, user_id, by,
                        runner_ids=tuple(runner_ids), run_ids=tuple(run_ids),
                        token_ids=tuple(token_ids), stopping_run_ids=tuple(stopping),
                        detail={"had_grant": had_grant})


def record_access_changes(changes: Iterable[AccessChange | None], *, actor: str | None = None,
                          ip: str | None = None, via: str | None = None) -> None:
    """Audit committed changes, stop trusting the run MCP tokens they revoked
    in this process's cache, and delete the model keys of the runs they
    cancelled. Call AFTER the commit. Never raises."""
    changes = [c for c in changes if c is not None]
    try:
        from src.factory import run_token

        run_token.forget([t for c in changes for t in c.token_ids])
    except Exception:  # noqa: BLE001 - the rows are revoked; the cache expires on its own
        pass
    try:
        from src.factory import model_key

        # On a thread: this runs on the event loop, and the keys expire anyway.
        model_key.forget_run_keys([r for c in changes for r in (*c.run_ids, *c.stopping_run_ids)],
                                  background=True)
    except Exception:  # noqa: BLE001 - the keys expire at the runs' deadlines
        pass
    try:
        from src.security.audit import record_action

        for change in changes:
            if change is None:
                continue
            record_action(
                action=change.action, actor=actor, actor_id=change.by,
                workspace_id=change.workspace_id, target=f"user:{change.user_id}", ip=ip,
                detail={"user_id": change.user_id, "runner_ids": list(change.runner_ids),
                        "run_ids": list(change.run_ids),
                        "stopping_run_ids": list(change.stopping_run_ids), **change.detail,
                        **({"via": via} if via else {})},
            )
            for run_id in change.run_ids:
                record_action(
                    action="factory.run_cancelled", actor=actor, actor_id=change.by,
                    workspace_id=change.workspace_id, target=f"run:{run_id}", ip=ip,
                    detail={"run_id": run_id, "reason": ACCESS_ENDED, "by": change.by,
                            "user_id": change.user_id})
    except Exception:  # noqa: BLE001 - the change is committed; the audit must not undo the request
        import logging

        logging.getLogger(__name__).warning("factory_access_audit_failed", exc_info=True)


__all__ = [
    "ACCESS_ENDED",
    "AccessChange",
    "AccessDenied",
    "Actor",
    "actor_for",
    "can_grant",
    "delete_workspace_sync",
    "end_for_account",
    "end_on_removal",
    "grant",
    "has_access",
    "is_granted",
    "record_access_changes",
    "revoke",
    "user_has_access",
]
