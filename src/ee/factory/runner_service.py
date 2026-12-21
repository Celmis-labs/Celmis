# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What the runner routes do, without HTTP (src/ee/factory/runner_api.py).

Synchronous (a sync ``Session``), like src/factory/access.py. Every refusal is
a :class:`Refused` with the status the route answers.

THE TWO CREDENTIALS (design §17.4 item 1)
-----------------------------------------
* The RUNNER TOKEN (``cfr_…``) is long-lived, shown once at registration and
  kept only as a hash. It says which runner is asking, and by itself it
  opens exactly two things: :func:`try_claim` and the runner's own heartbeat.
* The LEASE is handed out by a claim, one per run, kept only as a hash on the
  run. Every per-run call needs it AND the runner token of the runner the run
  was handed to: a lease alone names no runner, a runner token alone opens no
  run. A run that finished (complete, error, cancelled, stale) takes nothing
  more, whoever asks.

A per-run call that is not this runner's with this lease is answered as a
run that does not exist (404), so a runner cannot learn whether another
runner's run exists or how it ended. Only the holder of the right lease is
told that its run is over (409).

WHO GETS WHICH RUN
------------------
A claim hands out at most one PENDING run, and only one this runner may take:
same workspace, same placement (the placement the API stored for the runner,
never one the runner declared), an engine the runner has ready, an engine ×
placement × model source the terms allow (src/factory/engines.py: never a
subscription on the server), every repository of the run among the runner's.
A LOCAL runner takes only runs of tasks its owner is accountable for: a run
on somebody's laptop is that person's own work. The accountable person must
still have factory access. A runner holds one run at a time.

The run is taken by one conditional UPDATE (src/factory/transitions.py):
``pending → active`` only while it is still pending and has no runner, so two
runners that pick the same run cannot both get it.

SERVER RUNNERS
--------------
Never through the registration route: :func:`provision_server_runner`, for the
superadmin or the operator at the host's shell (``analyzer factory
add-server-runner``), creates them. A server runner belongs to one workspace,
so one runner never serves two workspaces.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError

from src.factory import engines, run_token
from src.factory.leases import SeqGap, StaleLease, check_report, lease_hash, new_events, new_lease
from src.factory.protocol import (
    EVENTS_NEEDING_A_PERSON,
    MAX_SHORT,
    Claim,
    Control,
    EventAck,
    EventBatch,
    LocalResult,
    Placement,
    RegisterIn,
    RegisterOut,
    ResultRefused,
    ServerResult,
    check_result,
)
from src.factory.states import RUN_HELD, IllegalTransition, RunStatus
from src.factory.transitions import transition

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "cfr_"
#: Live runners one person may have in one workspace.
MAX_RUNNERS_PER_PERSON = 20
#: Pending runs looked at per claim attempt, oldest first.
CANDIDATES = 50
#: Fields of ``factory_runs.claim_spec`` the pipeline may fill. Everything
#: that says WHICH run this is, where it runs and what pays for it comes from
#: the run's own columns, never from the spec.
SPEC_FIELDS = frozenset({
    "repos", "fragments", "snapshot_hash", "plan", "plan_sha256", "allowed_paths",
    "verify_commands", "deadline_seconds", "setting_sources",
})
INVALID_SPEC_REASON = "the run's work does not satisfy the runner contract"


class Refused(Exception):
    """A refusal, with the HTTP status the route answers."""

    def __init__(self, status_code: int, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.extra = extra


#: The answer for a run that is not this runner's with this lease, or none.
NOT_YOURS = "no such run for this runner"


@dataclass(frozen=True)
class RunnerRef:
    """The runner a token belongs to, read once per request."""

    id: str
    workspace_id: str
    placement: str
    owner_user_id: str | None
    repo_slugs: tuple[str, ...]


# ─── runner tokens ───────────────────────────────────────────────────


def runner_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_runner_token() -> tuple[str, str]:
    """(token for the runner, shown once; hash for the row)."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return token, runner_token_hash(token)


def authenticate(session, token: str) -> RunnerRef | None:
    """The live runner behind ``token``, or None (unknown, revoked, malformed)."""
    from src.db.models import FactoryRunner

    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        return None
    row = session.scalar(sa.select(FactoryRunner).where(
        FactoryRunner.token_hash == runner_token_hash(token)))
    if row is None or row.revoked_at is not None:
        return None
    if row.placement not in (Placement.LOCAL.value, Placement.SERVER.value):
        return None
    return RunnerRef(id=row.id, workspace_id=row.workspace_id, placement=row.placement,
                     owner_user_id=row.owner_user_id,
                     repo_slugs=tuple(str(s) for s in (row.repo_slugs or [])))


def runner_seen(session, runner: RunnerRef, now: datetime | None = None) -> None:
    """The runner's own heartbeat. The caller commits."""
    from src.db.models import FactoryRunner

    session.execute(sa.update(FactoryRunner)
                    .where(FactoryRunner.id == runner.id, FactoryRunner.revoked_at.is_(None))
                    .values(last_seen_at=now or datetime.now(UTC))
                    .execution_options(synchronize_session=False))


# ─── registering, provisioning, revoking ─────────────────────────────


def register_local_runner(session, *, user, workspace_id: str, payload: RegisterIn,
                          repo_slugs: list[str]) -> RegisterOut:
    """A LOCAL runner for ``user`` in ``workspace_id``, on ``repo_slugs`` (the
    caller has intersected them with what the person may read). The caller
    checked factory access and commits."""
    from src.db.models import FactoryRunner

    if payload.placement != Placement.LOCAL.value:
        raise Refused(422, "a runner a person registers is local")
    if not repo_slugs:
        raise Refused(422, "none of these repositories is one of this workspace's that you may read")
    live = session.scalar(sa.select(sa.func.count()).select_from(FactoryRunner).where(
        FactoryRunner.workspace_id == workspace_id, FactoryRunner.owner_user_id == user.id,
        FactoryRunner.revoked_at.is_(None))) or 0
    if live >= MAX_RUNNERS_PER_PERSON:
        raise Refused(409, f"at most {MAX_RUNNERS_PER_PERSON} runners per person; revoke one first")
    token, digest = new_runner_token()
    row = FactoryRunner(
        id=str(uuid.uuid4()), workspace_id=workspace_id, owner_user_id=user.id,
        placement=Placement.LOCAL.value, name=payload.name, token_hash=digest,
        repo_slugs=list(repo_slugs),
        capabilities={"engines": [e.model_dump() for e in payload.engines], "os": payload.os},
    )
    session.add(row)
    session.flush()
    return RegisterOut(runner_id=row.id, token=token)


class _Operator:
    """The person at the host's shell: whoever runs the command line already
    holds the database, so the command acts with the superadmin's standing."""

    def __repr__(self) -> str:
        return "OPERATOR"


OPERATOR = _Operator()


def provision_server_runner(session, *, by, workspace_id: str, name: str,
                            repo_slugs: list[str]) -> RegisterOut:
    """A SERVER runner for one workspace. Only the superadmin (never a global
    admin who is not the master account) or :data:`OPERATOR`. ``repo_slugs``
    may hold globs (``*`` is every repository of the workspace). The caller
    commits."""
    from src.db.models import FactoryRunner, Workspace
    from src.factory.access import AccessDenied
    from src.mcp_server import token_store
    from src.users.roles import is_superadmin

    if not (by is OPERATOR or is_superadmin(by)):
        raise AccessDenied("only the superadmin creates a server runner")
    if session.get(Workspace, workspace_id) is None:
        raise ValueError(f"no such workspace: {workspace_id}")
    patterns = token_store.normalise_patterns(repo_slugs)
    token, digest = new_runner_token()
    row = FactoryRunner(
        id=str(uuid.uuid4()), workspace_id=workspace_id, owner_user_id=None,
        placement=Placement.SERVER.value, name=(name or "server")[:MAX_SHORT],
        token_hash=digest, repo_slugs=patterns, capabilities={},
    )
    session.add(row)
    session.flush()
    return RegisterOut(runner_id=row.id, token=token)


@dataclass(frozen=True)
class Revoked:
    runner_id: str
    workspace_id: str
    run_ids: tuple[str, ...]
    token_ids: tuple[str, ...]
    already: bool


def revoke_runner(session, *, user, runner_id: str,
                  now: datetime | None = None) -> Revoked | None:
    """Revoke a runner and cancel the runs it holds. For its owner, and for
    whoever gives factory access in its workspace (the owner of the
    workspace, the superadmin). None for anybody else and for a runner that
    does not exist: the route answers both alike. The caller commits, then
    forgets ``token_ids`` (src.factory.run_token.forget)."""
    from src.db.models import FactoryRun, FactoryRunner
    from src.factory.access import actor_for, can_grant

    row = session.get(FactoryRunner, runner_id)
    if row is None:
        return None
    mine = row.owner_user_id is not None and row.owner_user_id == user.id
    if not mine and not can_grant(actor_for(session, user, row.workspace_id), row.workspace_id):
        return None
    now = now or datetime.now(UTC)
    already = row.revoked_at is not None
    if not already:
        row.revoked_at = now
    cancelled: list[str] = []
    held = session.execute(sa.select(FactoryRun.id, FactoryRun.status).where(
        FactoryRun.runner_id == row.id,
        FactoryRun.status.in_([s.value for s in RUN_HELD]))).all()
    for run_id, current in held:
        if transition(session, FactoryRun, run_id, expected=current, target=RunStatus.CANCELLED,
                      where=[FactoryRun.runner_id == row.id],
                      values={"status_reason": "the runner was revoked"}, now=now):
            cancelled.append(run_id)
    tokens = run_token.revoke_run_tokens(session, cancelled, by=f"user:{user.id}", now=now)
    session.flush()
    return Revoked(row.id, row.workspace_id, tuple(cancelled), tuple(tokens), already)


# ─── claim ───────────────────────────────────────────────────────────


def _covers(patterns: tuple[str, ...], slug: str) -> bool:
    return any(p == slug or (any(c in p for c in "*?[") and fnmatchcase(slug, p))
               for p in patterns)


def unfit(runner: RunnerRef, run, task) -> str | None:
    """Why ``runner`` may not take ``run`` (of ``task``), or None if it may.
    Checked again in Python on top of the query, so no single filter is the
    only line."""
    if run.workspace_id != runner.workspace_id or task.workspace_id != runner.workspace_id:
        return "another workspace"
    if run.placement != runner.placement:
        return "another placement"
    if runner.placement == Placement.SERVER.value and run.model_source == "subscription":
        return engines.SERVER_NEVER_SUBSCRIPTION
    try:
        engines.check(run.engine, run.placement, run.model_source)
    except engines.EngineNotAllowed as exc:
        return str(exc)
    slugs = [str(s) for s in (run.repo_slugs or [])]
    if not slugs:
        return "a run with no repository"
    if not all(_covers(runner.repo_slugs, s) for s in slugs):
        return "a repository this runner is not registered for"
    if runner.placement == Placement.LOCAL.value and (
            not task.accountable_user_id or task.accountable_user_id != runner.owner_user_id):
        return "another person's task"
    return None


def build_claim(run, task, lease: str) -> Claim:
    """The Claim for ``run``: the pipeline's ``claim_spec`` plus the run's
    identity from its columns, checked against the contract. Raises
    ValueError (ValidationError is one) when they do not make a valid claim."""
    spec = dict(run.claim_spec or {})
    unknown = set(spec) - SPEC_FIELDS
    if unknown:
        raise ValueError(f"claim_spec names fields it may not set: {sorted(unknown)}")
    repos = spec.get("repos") or []
    if sorted(str(r.get("slug", "")) for r in repos if isinstance(r, dict)) != sorted(
            str(s) for s in (run.repo_slugs or [])):
        raise ValueError("the checkouts are not the run's repositories")
    return Claim.model_validate({
        **spec,
        "run_id": run.id, "lease": lease, "task_id": run.task_id,
        "placement": run.placement, "stage": run.stage, "engine": run.engine,
        "model_source": run.model_source, "title": (task.title or "")[:MAX_SHORT],
        "budget_usd": float(run.budget_usd or 0), "branch": run.branch or None,
    })


def _person_may_run(session, user_id: str | None, workspace_id: str) -> bool:
    if not user_id:
        return False
    from src.factory.access import user_has_access
    from src.users import get_user_store

    user = get_user_store().get_by_id(user_id)
    if user is None or not getattr(user, "is_active", True):
        return False
    return user_has_access(session, user, workspace_id)


def try_claim(session, runner: RunnerRef, engines_ready: list[str], *,
              now: datetime | None = None) -> Claim | None:
    """Take at most one pending run for ``runner`` and return its Claim with
    the lease and the run's MCP token, or None when there is none to take.
    Commits what it takes."""
    from src.db.models import FactoryRun, FactoryRunner, FactoryTask

    now = now or datetime.now(UTC)
    holding = session.scalar(sa.select(sa.func.count()).select_from(FactoryRun).where(
        FactoryRun.runner_id == runner.id,
        FactoryRun.status.in_([s.value for s in RUN_HELD]))) or 0
    if holding:
        return None
    if runner.placement == Placement.LOCAL.value and not _person_may_run(
            session, runner.owner_user_id, runner.workspace_id):
        raise Refused(403, "the runner's owner has no factory access in this workspace")
    ready = sorted({str(e) for e in engines_ready if e})
    if not ready:
        return None
    query = (sa.select(FactoryRun, FactoryTask)
             .join(FactoryTask, FactoryTask.id == FactoryRun.task_id)
             .where(FactoryRun.workspace_id == runner.workspace_id,
                    FactoryTask.workspace_id == runner.workspace_id,
                    FactoryRun.status == RunStatus.PENDING.value,
                    FactoryRun.runner_id.is_(None),
                    FactoryRun.placement == runner.placement,
                    FactoryRun.engine.in_(ready))
             .order_by(FactoryRun.created_at, FactoryRun.id)
             .limit(CANDIDATES))
    if runner.placement == Placement.LOCAL.value:
        query = query.where(FactoryTask.accountable_user_id == runner.owner_user_id)
    for run, task in session.execute(query).all():
        if unfit(runner, run, task) is not None:
            continue
        if not _person_may_run(session, task.accountable_user_id, runner.workspace_id):
            continue
        lease, digest = new_lease()
        try:
            claim = build_claim(run, task, lease)
        except (ValidationError, ValueError, TypeError) as exc:
            # A run nobody can ever take would hold its task for ever.
            if transition(session, FactoryRun, run.id, expected=RunStatus.PENDING,
                          target=RunStatus.CANCELLED, where=[FactoryRun.runner_id.is_(None)],
                          values={"status_reason": INVALID_SPEC_REASON}, now=now):
                session.commit()
                logger.warning("factory_run_spec_invalid run=%s err=%s", run.id,
                               type(exc).__name__)
            else:
                session.rollback()
            continue
        taken = transition(
            session, FactoryRun, run.id, expected=RunStatus.PENDING, target=RunStatus.ACTIVE,
            # The runner is read again here, not only when the request came in:
            # a claim waits up to CLAIM_WAIT_SECONDS, and a runner revoked
            # meanwhile takes nothing.
            where=[FactoryRun.runner_id.is_(None), FactoryRun.lease_hash == "",
                   sa.exists().where(FactoryRunner.id == runner.id,
                                     FactoryRunner.revoked_at.is_(None))],
            values={"runner_id": runner.id, "lease_hash": digest, "heartbeat_at": now,
                    "agent_session_id": sa.func.coalesce(FactoryRun.agent_session_id,
                                                         FactoryRun.id)},
            now=now)
        if not taken:
            session.rollback()
            continue
        try:
            mcp, _expires = run_token.mint_run_token(
                session, run, user_id=task.accountable_user_id,
                lifetime_seconds=claim.deadline_seconds, now=now)
        except Exception as exc:
            # The run stays pending for a runner of an instance that can sign.
            session.rollback()
            logger.warning("factory_run_token_failed run=%s err=%s", run.id, type(exc).__name__)
            raise Refused(503, "the instance cannot issue the run's MCP token") from None
        runner_seen(session, runner, now)
        session.commit()
        logger.info("factory_run_claimed run=%s runner=%s placement=%s",
                    run.id, runner.id, runner.placement)
        return claim.model_copy(update={"mcp_token": mcp})
    return None


# ─── per-run reports ─────────────────────────────────────────────────


def _held_by(runner: RunnerRef, lease: str) -> list:
    from src.db.models import FactoryRun

    return [FactoryRun.runner_id == runner.id, FactoryRun.lease_hash == lease_hash(lease)]


def own_run(session, runner: RunnerRef, run_id: str, lease: str):
    """The run, if it is ``runner``'s with ``lease`` and not finished.
    Refused(404) when it is not this runner's with this lease (or does not
    exist), Refused(409) when it is but the run is over."""
    from src.db.models import FactoryRun

    run = session.get(FactoryRun, run_id, populate_existing=True)
    if (run is None or run.workspace_id != runner.workspace_id or run.runner_id is None
            or not hmac.compare_digest(run.runner_id, runner.id)
            or not run.lease_hash
            or not hmac.compare_digest(run.lease_hash, lease_hash(lease))):
        raise Refused(404, NOT_YOURS)
    try:
        check_report(run_status=run.status, run_runner_id=run.runner_id,
                     run_lease_hash=run.lease_hash, runner_id=runner.id, lease=lease)
    except StaleLease:
        raise Refused(409, "the run is over", status=run.status) from None
    return run


def _refuse_after_a_lost_race(session, runner: RunnerRef, run_id: str, lease: str) -> Refused:
    session.rollback()
    own_run(session, runner, run_id, lease)
    return Refused(409, "the run changed while this report was written; send it again")


def heartbeat(session, runner: RunnerRef, run_id: str, lease: str,
              now: datetime | None = None) -> Control:
    from src.db.models import FactoryRun

    now = now or datetime.now(UTC)
    own_run(session, runner, run_id, lease)
    moved = session.execute(
        sa.update(FactoryRun)
        .where(FactoryRun.id == run_id, FactoryRun.status.in_([s.value for s in RUN_HELD]),
               *_held_by(runner, lease))
        .values(heartbeat_at=now)
        .execution_options(synchronize_session=False)).rowcount
    if moved != 1:
        raise _refuse_after_a_lost_race(session, runner, run_id, lease)
    runner_seen(session, runner, now)
    session.commit()
    return Control()


def store_events(session, runner: RunnerRef, run_id: str, batch: EventBatch,
                 now: datetime | None = None) -> EventAck:
    """Store the events of ``batch`` not yet stored. A resend is harmless; a
    gap is Refused(409) with ``stored_through``. A question or a permission
    request puts an active run into awaiting_input."""
    from src.db.models import AgentSessionEvent, FactoryRun

    now = now or datetime.now(UTC)
    for _attempt in range(3):
        run = own_run(session, runner, run_id, batch.lease)
        try:
            fresh = new_events(run.last_seq, batch)
        except SeqGap as gap:
            raise Refused(409, str(gap), stored_through=gap.stored_through) from None
        if not fresh:
            return EventAck(stored_through=run.last_seq)
        moved = session.execute(
            sa.update(FactoryRun)
            .where(FactoryRun.id == run_id,
                   FactoryRun.status.in_([s.value for s in RUN_HELD]),
                   FactoryRun.last_seq == run.last_seq, *_held_by(runner, batch.lease))
            .values(last_seq=fresh[-1].seq, heartbeat_at=now)
            .execution_options(synchronize_session=False)).rowcount
        if moved != 1:
            # Another batch of the same run landed first: read it again.
            session.rollback()
            continue
        stream = run.agent_session_id or run.id
        session.add_all([
            AgentSessionEvent(session_id=stream, event=e.type.value, data={
                "run_id": run.id, "seq": e.seq, "at": e.at, "text": e.text, "data": dict(e.data)})
            for e in fresh])
        if run.status == RunStatus.ACTIVE.value and any(
                e.type in EVENTS_NEEDING_A_PERSON for e in fresh):
            transition(session, FactoryRun, run.id, expected=RunStatus.ACTIVE,
                       target=RunStatus.AWAITING_INPUT, where=_held_by(runner, batch.lease),
                       now=now)
        session.commit()
        return EventAck(stored_through=fresh[-1].seq)
    raise Refused(409, "the run changed while this report was written; send it again")


_OUTCOME = {"complete": RunStatus.COMPLETE, "error": RunStatus.ERROR,
            "cancelled": RunStatus.CANCELLED}


def store_result(session, runner: RunnerRef, run_id: str,
                 result: ServerResult | LocalResult, now: datetime | None = None) -> RunStatus:
    """Check the result against the run's claim, store it with its usage and
    finish the run. Returns the status the run finished in."""
    from src.db.models import FactoryRun, FactoryTask

    now = now or datetime.now(UTC)
    run = own_run(session, runner, run_id, result.lease)
    task = session.get(FactoryTask, run.task_id)
    if task is None:
        raise Refused(409, "the run's task is gone")
    try:
        claim = build_claim(run, task, result.lease)
    except (ValidationError, ValueError, TypeError):
        raise Refused(409, "the run's work no longer makes a valid claim") from None
    try:
        check_result(claim, result)
    except ResultRefused as exc:
        raise Refused(422, str(exc)) from None
    target = _OUTCOME[result.outcome]
    values = {
        "tokens_in": result.usage.tokens_in, "tokens_out": result.usage.tokens_out,
        "spent_usd": result.usage.cost_usd, "heartbeat_at": now,
        "result": result.model_dump(mode="json", exclude={"lease"}),
        "status_reason": "" if target is RunStatus.COMPLETE else result.summary[:MAX_SHORT],
    }
    try:
        moved = transition(session, FactoryRun, run.id, expected=run.status, target=target,
                           where=_held_by(runner, result.lease), values=values, now=now)
    except IllegalTransition:
        raise Refused(409, f"a run that is {run.status} cannot end as {target.value}") from None
    if not moved:
        raise _refuse_after_a_lost_race(session, runner, run_id, result.lease)
    tokens = run_token.revoke_run_tokens(session, [run.id], by=f"runner:{runner.id}", now=now)
    runner_seen(session, runner, now)
    session.commit()
    run_token.forget(tokens)
    logger.info("factory_run_finished run=%s runner=%s status=%s", run.id, runner.id, target.value)
    return target


__all__ = [
    "MAX_RUNNERS_PER_PERSON", "NOT_YOURS", "OPERATOR", "TOKEN_PREFIX", "Refused", "Revoked",
    "RunnerRef", "authenticate", "build_claim", "heartbeat", "new_runner_token", "own_run",
    "provision_server_runner", "register_local_runner", "revoke_runner", "runner_seen",
    "runner_token_hash", "store_events", "store_result", "try_claim", "unfit",
]
