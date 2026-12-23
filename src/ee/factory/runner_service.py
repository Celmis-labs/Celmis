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
A LOCAL runner takes only the runs its owner started ("Start on my machine",
``factory_runs.started_by_user_id``, src/ee/factory/pipeline.py
``set_placement``): a run on somebody's laptop is that person's own work. The
accountable person and the one who started it must still have factory access
and read every repository of the run. A runner holds one run at a time, and
one person holds at most one run on their own subscription at a time (a
partial unique index: a second claim of theirs gets nothing until the first
run ends).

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
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError

from src.factory import engines, model_key, run_files, run_token, stops
from src.factory.leases import SeqGap, StaleLease, check_report, lease_hash, new_events, new_lease
from src.factory.patches import MAX_SERIES_BYTES
from src.factory.protocol import (
    EVENTS_ENDING_THE_WAIT,
    EVENTS_NEEDING_A_PERSON,
    MAX_SHORT,
    PROTOCOL_VERSION,
    UPDATE_NEEDED,
    Claim,
    Control,
    EventAck,
    EventBatch,
    Heartbeat,
    LocalResult,
    Placement,
    RegisterIn,
    RegisterOut,
    ResultRefused,
    ServerResult,
    Stage,
    check_result,
    protocol_needed,
)
from src.factory.states import RUN_HELD, IllegalTransition, RunStatus
from src.factory.transitions import transition

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "cfr_"
#: Live runners one person may have in one workspace.
MAX_RUNNERS_PER_PERSON = 20
#: Pending runs read per page of a claim attempt, oldest first, and how many
#: pages one attempt reads before it answers "nothing for you".
CANDIDATES = 50
MAX_PAGES = 20
#: Pending runs no runner can take, cancelled per pass at most, and how often
#: one process makes that pass per workspace and placement.
RETIRE_BATCH = 200
RETIRE_EVERY_SECONDS = 30.0
#: Fields of ``factory_runs.claim_spec`` the pipeline may fill. Everything
#: that says WHICH run this is, where it runs and what pays for it comes from
#: the run's own columns, never from the spec.
SPEC_FIELDS = frozenset({
    "repos", "fragments", "snapshot_hash", "plan", "plan_sha256", "allowed_paths",
    "verify_commands", "deadline_seconds", "setting_sources", "previous_plan", "plan_comments",
    "previous_checks", "previous_work", "rework", "changes_requested", "language", "context", "spec",
    "decompose", "reviewed",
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
    forgets ``token_ids`` (src.factory.run_token.forget) and the model keys
    of ``run_ids`` (src.factory.model_key.forget_run_keys)."""
    from src.db.models import FactoryRunner
    from src.factory.access import actor_for, can_grant

    # Locked: a claim of this runner locks the same row (_lock_live_runner).
    row = session.get(FactoryRunner, runner_id, with_for_update=True)
    if row is None:
        return None
    mine = row.owner_user_id is not None and row.owner_user_id == user.id
    if not mine and not can_grant(actor_for(session, user, row.workspace_id), row.workspace_id):
        return None
    return _revoke(session, row, by=f"user:{user.id}", now=now)


def revoke_itself(session, runner: RunnerRef, *, now: datetime | None = None) -> Revoked:
    """A runner revokes itself with its own token (`runner logout`): the same
    as its owner revoking it, the runs it holds cancelled."""
    from src.db.models import FactoryRunner

    row = session.get(FactoryRunner, runner.id, with_for_update=True)
    return _revoke(session, row, by=f"runner:{runner.id}", now=now)


def _revoke(session, row, *, by: str, now: datetime | None) -> Revoked:  # noqa: ANN001
    from src.db.models import FactoryRun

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
    tokens = run_token.revoke_run_tokens(session, cancelled, by=by, now=now)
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
            not run.started_by_user_id or run.started_by_user_id != runner.owner_user_id):
        return "another person's run"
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


class Unsure(Exception):
    """A rule a decision needs could not be read just now (the database was
    busy, the repository registry unreadable). Nothing is decided on it: the
    run stays as it is, and the next attempt asks again. Only a definite "no"
    ends a run."""


class People:
    """What one request learns about people, asked once each: is the account
    active, does the person have factory access in this workspace, may they
    read the code of these repositories (``effective_access_sync``, the rule
    every other route reads by, in its strict form).

    Each answer is True or False, and only those are kept; a rule that could
    not be read raises :class:`Unsure` and is asked again next time."""

    def __init__(self, session, workspace_id: str) -> None:
        self._session, self._ws = session, workspace_id
        self._users: dict[str, Any] = {}
        self._runs: dict[str, bool] = {}
        self._reads: dict[tuple[str, str], bool] = {}

    def user(self, user_id: str | None):  # noqa: ANN201
        """The active account, or None when there is no such active account."""
        if not user_id:
            return None
        if user_id not in self._users:
            from src.users import get_user_store

            try:
                found = get_user_store().get_by_id(user_id)
            except Exception as exc:
                logger.warning("factory_user_unreadable err=%s", type(exc).__name__)
                raise Unsure("the account could not be read") from None
            self._users[user_id] = found if found is not None and getattr(
                found, "is_active", True) else None
        return self._users[user_id]

    def may_run(self, user_id: str | None) -> bool:
        if not user_id:
            return False
        if user_id not in self._runs:
            from src.factory.access import user_has_access

            person = self.user(user_id)
            if person is None:
                self._runs[user_id] = False
            else:
                try:
                    self._runs[user_id] = bool(user_has_access(self._session, person, self._ws))
                except Exception as exc:
                    logger.warning("factory_access_unreadable ws=%s err=%s", self._ws,
                                   type(exc).__name__)
                    raise Unsure("factory access could not be read") from None
        return self._runs[user_id]

    def reads_all(self, user_id: str | None, slugs) -> bool:  # noqa: ANN001
        person = self.user(user_id)
        wanted = [str(s) for s in (slugs or [])]
        if person is None or not wanted:
            return False
        unknown = sorted({s for s in wanted if (person.id, s) not in self._reads})
        if unknown:
            from src.access.effective import Principal, effective_access_sync

            try:
                decisions = effective_access_sync(
                    self._session, Principal(user_id=str(person.id),
                                             is_admin=bool(getattr(person, "is_admin", False))),
                    self._ws, unknown, strict=True)
            except Exception as exc:
                logger.warning("factory_repo_access_unreadable ws=%s err=%s", self._ws,
                               type(exc).__name__)
                raise Unsure("repository access could not be read") from None
            for slug in unknown:
                d = decisions.get(slug)
                self._reads[(person.id, slug)] = bool(d is not None and d.code_visible)
        return all(self._reads[(person.id, s)] for s in wanted)


#: Why a run is taken by no runner at all; such a run is cancelled with the
#: reason rather than left pending, where it would hold its task for ever.
NO_PERSON = "nobody is accountable for the run's task"
NO_ACCESS = "the person accountable for the task has no Software Factory access here"
NO_READ = "the person accountable for the task may not read every repository of the run"
NO_REPOS = "a run with no repository"
NOT_A_MEMBER = "the person accountable for the task is not a member of this workspace"
PEOPLE_GONE = "the person the run works for no longer has Software Factory access"
NOBODY_STARTED = "nobody started this run on their own machine"
STARTER_NO_ACCESS = ("the person who started the run on their machine has no Software Factory "
                     "access here")
STARTER_NO_READ = ("the person who started the run on their machine may not read every "
                   "repository of the run")
#: A pending server run on an engine no server runner of its workspace offers.
ENGINE_NOT_OFFERED = ("no server runner of this workspace offers the {engine} engine "
                      "(CELMIS_FACTORY_RUNNER_ENGINES on the runner): add it there, or set the "
                      "factory policy's engine to one a runner offers")
#: How recent a server runner's last claim, or its last sign of life since
#: (a heartbeat while it works a run), must be for the engines its claim
#: named to count as offered: a runner that is up and idle claims every few
#: seconds, and one that is busy sends a heartbeat every 30.
OFFER_FRESH_SECONDS = 300
#: How often a server runner's offer is written again while it is unchanged.
_OFFER_REWRITE_SECONDS = 60


def untakeable(people: People, run, task) -> str | None:
    """Why NO runner may take ``run``, or None. Independent of who asks.
    Raises :class:`Unsure` when a rule could not be read, and for an engine
    this build does not know (a newer replica may know it): neither is a
    reason to cancel."""
    if run.engine not in engines.ENGINES:
        raise Unsure(f"an engine this build does not know: {run.engine}")
    if run.placement == Placement.SERVER.value and run.model_source == "subscription":
        return engines.SERVER_NEVER_SUBSCRIPTION
    try:
        engines.check(run.engine, run.placement, run.model_source)
    except engines.EngineNotAllowed as exc:
        return str(exc)
    if not run.repo_slugs:
        return NO_REPOS
    if not task.accountable_user_id:
        return NO_PERSON
    if not people.may_run(task.accountable_user_id):
        return NO_ACCESS
    if not people.reads_all(task.accountable_user_id, run.repo_slugs):
        return NO_READ
    if run.placement == Placement.LOCAL.value:
        if not run.started_by_user_id:
            return NOBODY_STARTED
        if not people.may_run(run.started_by_user_id):
            return STARTER_NO_ACCESS
        if not people.reads_all(run.started_by_user_id, run.repo_slugs):
            return STARTER_NO_READ
    if model_key.needed(run):
        try:
            reason = model_key.why_not(run)
        except model_key.Unsure as exc:
            raise Unsure(str(exc)) from None
        if reason is not None:
            return reason[:MAX_SHORT]
    try:
        build_claim(run, task, "x" * 32)
    except (ValidationError, ValueError, TypeError) as exc:
        return f"{INVALID_SPEC_REASON}: {_what_is_wrong(exc)}"[:MAX_SHORT]
    return None


def _what_is_wrong(exc: Exception) -> str:
    """Which part of the claim breaks the contract, in words a person can act
    on: the field and the rule, never the value (pydantic's ``input`` is left
    out)."""
    if isinstance(exc, ValidationError):
        parts = []
        for err in exc.errors(include_input=False, include_url=False, include_context=False)[:3]:
            where = ".".join(str(p) for p in err.get("loc", ())) or "claim"
            parts.append(f"{where}: {err.get('msg', '')}")
        return "; ".join(parts)
    return str(exc) or type(exc).__name__


def audit_cancelled(workspace_id: str, run_ids, reason: str, by: str) -> None:  # noqa: ANN001
    """One ``factory.run_cancelled`` audit row per run the factory itself
    cancelled (not a runner's own result). After the commit; never raises."""
    try:
        from src.security import audit

        for run_id in run_ids:
            audit.record_action(action="factory.run_cancelled", actor=by,
                                workspace_id=workspace_id, target=f"run:{run_id}",
                                detail={"run_id": run_id, "reason": reason, "by": by})
    except Exception:  # noqa: BLE001 — the run is cancelled; the audit must not undo it
        logger.warning("factory_run_cancel_audit_failed", exc_info=True)


def _allowed_cells(placement: str) -> list[tuple[str, str]]:
    """(engine, model source) pairs the terms allow at ``placement``."""
    where = Placement(placement)
    return [(name, source.value) for name, spec in engines.ENGINES.items()
            if where in spec.launch for source in spec.sources.get(where, ())]


def _cell_allowed(placement: str):  # noqa: ANN202
    from src.db.models import FactoryRun

    cells = _allowed_cells(placement)
    if not cells:
        return sa.false()
    return sa.or_(*[sa.and_(FactoryRun.engine == e, FactoryRun.model_source == m)
                    for e, m in cells])


def _is_member():  # noqa: ANN202
    from src.db.models import FactoryTask, WorkspaceMember

    return sa.exists().where(WorkspaceMember.workspace_id == FactoryTask.workspace_id,
                             WorkspaceMember.user_id == FactoryTask.accountable_user_id)


def _cancel_pending(session, run_id: str, reason: str, now: datetime) -> bool:
    from src.db.models import FactoryRun

    done = transition(session, FactoryRun, run_id, expected=RunStatus.PENDING,
                      target=RunStatus.CANCELLED, where=[FactoryRun.runner_id.is_(None)],
                      values={"status_reason": reason}, now=now)
    if done:
        logger.warning("factory_run_untakeable run=%s reason=%s", run_id, reason)
    return done


#: When this process last retired untakeable runs, per (workspace, placement).
#: Claims run in worker threads, so the read and the write are one step.
_RETIRED_AT: dict[tuple[str, str], float] = {}
_RETIRED_LOCK = threading.Lock()


def _retire_due(key: tuple[str, str]) -> bool:
    """True, and the pass counted as made now, when this process has not
    retired runs of ``key`` in the last :data:`RETIRE_EVERY_SECONDS`."""
    with _RETIRED_LOCK:
        clock = time.monotonic()
        if clock - _RETIRED_AT.get(key, -RETIRE_EVERY_SECONDS) < RETIRE_EVERY_SECONDS:
            return False
        _RETIRED_AT[key] = clock
        return True


def retire_untakeable(session, workspace_id: str, placement: str, now: datetime, *,
                      by: str = "factory") -> list[str]:
    """Cancel the pending runs of this workspace and placement that the
    candidate query can never return (the terms refuse their engine and model
    source, nobody is accountable, or the accountable person left the
    workspace), so none of them holds its task for ever. At most once per
    :data:`RETIRE_EVERY_SECONDS` per workspace and placement in one process;
    a run on an engine this build does not know is left alone. Commits."""
    from src.db.models import FactoryRun, FactoryTask

    if not _retire_due((workspace_id, placement)):
        return []
    known = list(engines.ENGINES)
    rows = session.execute(
        sa.select(FactoryRun, FactoryTask, _is_member().label("member"))
        .join(FactoryTask, FactoryTask.id == FactoryRun.task_id)
        .where(FactoryRun.workspace_id == workspace_id,
               FactoryRun.status == RunStatus.PENDING.value, FactoryRun.runner_id.is_(None),
               FactoryRun.placement == placement, FactoryRun.engine.in_(known),
               sa.or_(sa.not_(_cell_allowed(placement)),
                      FactoryTask.accountable_user_id.is_(None),
                      FactoryTask.workspace_id != workspace_id,
                      sa.not_(_is_member())))
        .order_by(FactoryRun.created_at, FactoryRun.id).limit(RETIRE_BATCH)).all()
    people = People(session, workspace_id)
    retired: dict[str, list[str]] = {}
    for run, task, member in rows:
        try:
            reason = (NOT_A_MEMBER if task.accountable_user_id and not member else None) or (
                untakeable(people, run, task) or NOT_A_MEMBER)
        except Unsure as exc:
            logger.warning("factory_run_left_pending run=%s why=%s", run.id, exc)
            continue
        if _cancel_pending(session, run.id, reason, now):
            retired.setdefault(reason, []).append(run.id)
    session.commit()
    for reason, ids in retired.items():
        audit_cancelled(workspace_id, ids, reason, by)
    return [r for ids in retired.values() for r in ids]


def _offered_at(capabilities: dict) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(capabilities.get("offered_at") or ""))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def record_offer(session, runner: RunnerRef, ready: tuple[str, ...], now: datetime) -> None:
    """Keep the engines a SERVER runner's claim names, and when, on its row
    (``capabilities.engines_ready``, ``offered_at``): what
    :func:`retire_not_offered` reads. Written when they change, and at most
    once a minute otherwise. Commits what it changes."""
    from src.db.models import FactoryRunner

    if runner.placement != Placement.SERVER.value or not ready:
        return
    row = session.get(FactoryRunner, runner.id)
    if row is None or row.revoked_at is not None:
        return
    caps = dict(row.capabilities or {})
    at = _offered_at(caps)
    if (caps.get("engines_ready") == list(ready) and at is not None
            and (now - at).total_seconds() < _OFFER_REWRITE_SECONDS):
        return
    caps["engines_ready"], caps["offered_at"] = list(ready), now.isoformat()
    row.capabilities = caps
    session.commit()


def retire_not_offered(session, workspace_id: str, now: datetime, *,
                       by: str = "factory") -> list[str]:
    """Cancel the pending SERVER runs of this workspace whose engine no live
    server runner offers (:data:`ENGINE_NOT_OFFERED`), so a runner set up
    without the policy's engine fails the task with the reason instead of
    leaving it pending for ever. Only once some server runner has claimed in
    the last :data:`OFFER_FRESH_SECONDS`, or has been seen since (a runner
    busy on a run claims nothing but sends heartbeats, and still offers its
    engines; with none up, nothing is known); an engine this build does not
    know is left alone. At most once per
    :data:`RETIRE_EVERY_SECONDS` per workspace in one process. Commits."""
    from src.db.models import FactoryRun, FactoryRunner

    if not _retire_due((workspace_id, "offered")):
        return []
    offered: set[str] = set()
    for caps, seen in session.execute(sa.select(FactoryRunner.capabilities,
                                                FactoryRunner.last_seen_at).where(
            FactoryRunner.workspace_id == workspace_id,
            FactoryRunner.placement == Placement.SERVER.value,
            FactoryRunner.revoked_at.is_(None))):
        at = _offered_at(caps or {})
        if at is None:
            continue
        if seen is not None:
            seen = seen if seen.tzinfo is not None else seen.replace(tzinfo=UTC)
            at = max(at, seen)
        if (now - at).total_seconds() <= OFFER_FRESH_SECONDS:
            offered.update(str(e) for e in (caps or {}).get("engines_ready") or [])
    if not offered:
        return []
    runs = session.scalars(
        sa.select(FactoryRun)
        .where(FactoryRun.workspace_id == workspace_id,
               FactoryRun.status == RunStatus.PENDING.value, FactoryRun.runner_id.is_(None),
               FactoryRun.placement == Placement.SERVER.value,
               FactoryRun.engine.in_(list(engines.ENGINES)),
               FactoryRun.engine.not_in(sorted(offered)))
        .order_by(FactoryRun.created_at, FactoryRun.id).limit(RETIRE_BATCH)).all()
    retired: dict[str, list[str]] = {}
    for run in runs:
        reason = ENGINE_NOT_OFFERED.format(engine=run.engine)
        if _cancel_pending(session, run.id, reason, now):
            retired.setdefault(reason, []).append(run.id)
    session.commit()
    for reason, ids in retired.items():
        logger.warning("factory_run_engine_not_offered ws=%s runs=%d", workspace_id, len(ids))
        audit_cancelled(workspace_id, ids, reason, by)
    return [r for ids in retired.values() for r in ids]


def _lock_live_runner(session, runner: RunnerRef) -> bool:
    """Lock the runner's row for the rest of this transaction and say whether
    it is still live. A revoke locks the same row, so a claim and a revoke of
    one runner are one after the other, never interleaved. Everything that
    writes both a runner and its run takes the runner first."""
    from src.db.models import FactoryRunner

    revoked = session.execute(sa.select(FactoryRunner.id, FactoryRunner.revoked_at)
                              .where(FactoryRunner.id == runner.id).with_for_update()).first()
    return revoked is not None and revoked.revoked_at is None


def _held_run(session, runner: RunnerRef):  # noqa: ANN202
    from src.db.models import FactoryRun

    return session.scalar(sa.select(FactoryRun).where(
        FactoryRun.runner_id == runner.id,
        FactoryRun.status.in_([s.value for s in RUN_HELD])))


def nonce_hash(nonce: str) -> str:
    return hashlib.sha256(nonce.encode()).hexdigest() if nonce else ""


def _never_reported(run) -> bool:
    """Claimed, and not a word from the runner since: no event, no heartbeat."""
    started, beat = run.started_at, run.heartbeat_at
    return (run.status == RunStatus.ACTIVE.value and run.last_seq == -1
            and started is not None and (beat is None or beat <= started))


def _aware(at: datetime | None) -> datetime | None:
    """``at`` with its zone (SQLite hands timestamps back without one)."""
    return at.replace(tzinfo=UTC) if at is not None and at.tzinfo is None else at


def redelivery_window() -> timedelta:
    """How long after the claim that took a run the same claim may be
    answered again: one lease (src/factory/sweeper.py). After it a runner
    that only ever re-claims gets nothing, its last delivery is at most this
    old when the window shuts, and the sweeper ends the run one lease later."""
    from src.factory.sweeper import stale_after_seconds

    return timedelta(seconds=stale_after_seconds())


def _within_redelivery(run, now: datetime) -> bool:
    claimed = _aware(run.claimed_at)
    return claimed is not None and now - claimed < redelivery_window()


def _same_claim(run, nonce: str) -> bool:
    """``nonce`` is the one the claim that took ``run`` came with."""
    stored = run.claim_nonce_hash or ""
    return bool(nonce and stored and hmac.compare_digest(stored, nonce_hash(nonce)))


def _deliver(session, runner: RunnerRef, run, task, lease: str, now: datetime) -> Claim:
    """Mint the run's MCP token into the open transaction and, for a server
    run on an API key, its model key on LiteLLM (src/factory/model_key.py);
    commit, and return the Claim to send. Refused(503) when either cannot be
    made just now; :class:`model_key.KeyDenied` when the run can definitely
    get no model key (rolled back: the caller ends the run with the reason)."""
    claim = build_claim(run, task, lease)
    try:
        # A run on somebody's own machine reads the code as that person.
        mcp, _expires = run_token.mint_run_token(
            session, run, user_id=run.started_by_user_id or task.accountable_user_id,
            lifetime_seconds=claim.deadline_seconds, now=now)
    except Exception as exc:
        session.rollback()
        logger.warning("factory_run_token_failed run=%s err=%s", run.id, type(exc).__name__)
        raise Refused(503, "the instance cannot issue the run's MCP token") from None
    endpoint: dict[str, str] = {}
    if model_key.needed(run):
        try:
            endpoint = model_key.mint_run_key(
                run, lifetime_seconds=claim.deadline_seconds, now=now).claim_fields()
        except model_key.KeyDenied:
            session.rollback()
            raise
        except Exception as exc:
            session.rollback()
            logger.warning("factory_model_key_failed run=%s err=%s", run.id,
                           type(exc).__name__)
            raise Refused(503, "the instance cannot issue the run's model key just now") from None
    if endpoint:
        # Validated with the key in it, BEFORE the commit: the contract
        # decides who may hold one, and a claim that breaks it is never a
        # run left active with a live key and no answer.
        try:
            delivered = Claim.model_validate({**claim.model_dump(), "mcp_token": mcp,
                                              **endpoint})
        except (ValidationError, ValueError, TypeError) as exc:
            session.rollback()
            model_key.forget_run_keys([run.id])
            raise model_key.KeyDenied(
                f"the run's model endpoint breaks the claim contract: "
                f"{_what_is_wrong(exc)}") from None
    else:
        delivered = claim.model_copy(update={"mcp_token": mcp})
    runner_seen(session, runner, now)
    try:
        session.commit()
    except Exception:
        if endpoint:
            model_key.forget_run_keys([run.id])
        raise
    return delivered


def _end_held(session, runner: RunnerRef, run, reason: str, now: datetime,
              where: list) -> None:
    """Cancel a run ``runner`` holds, revoke its MCP token, commit, audit."""
    from src.db.models import FactoryRun

    if transition(session, FactoryRun, run.id, expected=[s.value for s in RUN_HELD],
                  target=RunStatus.CANCELLED, where=where,
                  values={"status_reason": reason}, now=now):
        tokens = run_token.revoke_run_tokens(session, [run.id], by="factory", now=now)
        session.commit()
        run_token.forget(tokens)
        model_key.forget_run_keys([run.id])
        logger.warning("factory_run_cancelled run=%s reason=%s", run.id, reason)
        audit_cancelled(run.workspace_id, [run.id], reason, f"runner:{runner.id}")
    else:
        session.rollback()


def redeliver(session, runner: RunnerRef, run, nonce: str, now: datetime) -> Claim | None:
    """The runner retries the claim that took ``run`` (same nonce) and has
    not reported on the run since: the answer to that claim was lost. It gets
    the same run again under a NEW lease and a new MCP token; the old ones
    stop working, and the heartbeat clock starts again. Only within
    :func:`redelivery_window` of the ORIGINAL claim (``claimed_at``, which a
    redelivery never moves): a runner that keeps re-claiming and never
    reports cannot keep its run alive, the sweeper still ends it. Any other
    claim of a runner that holds a run (another process with the same token, a restart
    that lost the nonce) gets nothing; the lease sweeper ends a run nobody
    reports on. None if the run moved on meanwhile.

    The people are asked again first, as on a first claim: when the
    accountable person (or a local runner's owner) may definitely no longer
    run it, or read its repositories, the run is cancelled instead."""
    from src.db.models import FactoryRun, FactoryTask

    if not _same_claim(run, nonce) or not _never_reported(run) or not _within_redelivery(
            run, now):
        return None
    task = session.get(FactoryTask, run.task_id)
    if task is None:
        return None
    if not _lock_live_runner(session, runner):
        session.rollback()
        return None
    people = People(session, runner.workspace_id)
    try:
        reason = untakeable(people, run, task)
        if reason is None and runner.placement == Placement.LOCAL.value and not people.may_run(
                runner.owner_user_id):
            reason = PEOPLE_GONE
    except Unsure as exc:
        session.rollback()
        logger.warning("factory_run_not_redelivered run=%s why=%s", run.id, exc)
        return None
    if reason is not None:
        _end_held(session, runner, run, reason, now,
                  where=[FactoryRun.runner_id == runner.id,
                         FactoryRun.lease_hash == run.lease_hash])
        return None
    lease, digest = new_lease()
    moved = session.execute(
        sa.update(FactoryRun)
        .where(FactoryRun.id == run.id, FactoryRun.runner_id == runner.id,
               FactoryRun.status == RunStatus.ACTIVE.value, FactoryRun.last_seq == -1,
               FactoryRun.lease_hash == run.lease_hash,
               FactoryRun.claim_nonce_hash == run.claim_nonce_hash,
               sa.or_(FactoryRun.heartbeat_at.is_(None),
                      FactoryRun.heartbeat_at <= FactoryRun.started_at))
        # Handed out again now: the sweeper counts from here, and the run
        # still reads as never reported on until the runner speaks. The
        # window keeps this "now" within one lease of the original claim;
        # claimed_at stays as it was.
        .values(lease_hash=digest, heartbeat_at=now, started_at=now)
        .execution_options(synchronize_session=False)).rowcount
    if moved != 1:
        session.rollback()
        return None
    old = run_token.revoke_run_tokens(session, [run.id], by=f"runner:{runner.id}", now=now)
    try:
        claim = _deliver(session, runner, run, task, lease, now)
    except model_key.KeyDenied as exc:
        _end_held(session, runner, run, exc.reason[:MAX_SHORT], now,
                  where=[FactoryRun.runner_id == runner.id,
                         FactoryRun.lease_hash == run.lease_hash])
        return None
    run_token.forget(old)
    logger.info("factory_run_redelivered run=%s runner=%s", run.id, runner.id)
    return claim


def try_claim(session, runner: RunnerRef, engines_ready: list[str], *, nonce: str = "",
              now: datetime | None = None, protocol: int = PROTOCOL_VERSION,
              stages: list[str] | None = None) -> Claim | None:
    """Take at most one pending run for ``runner`` and return its Claim with
    the lease and the run's MCP token, or None when there is none to take.

    ``nonce`` names this claim; a retry of it with the same nonce, after the
    answer was lost, is handed the run again (:func:`redeliver`). ``stages``,
    when given, takes only runs of those stages (a server runner's checks
    slot: ``verify``).

    The rules that do not depend on the runner are in the query (workspace,
    placement, the terms' engine × model source cells, an accountable person
    who is a member); the rest are checked per run while the query is paged
    through, oldest first, so runs this runner may not take never hide the
    ones it may. A run whose claim needs a newer runner ``protocol`` than the
    runner speaks stays pending, with UPDATE_NEEDED as its reason. A run that no runner may definitely take is cancelled with
    the reason; one whose rules could not be read is left pending. Commits
    what it changes."""
    from src.db.models import FactoryRun, FactoryRunner, FactoryTask

    now = now or datetime.now(UTC)
    held = _held_run(session, runner)
    if held is not None:
        return redeliver(session, runner, held, nonce, now)
    people = People(session, runner.workspace_id)
    try:
        owner_may = (runner.placement != Placement.LOCAL.value
                     or people.may_run(runner.owner_user_id))
    except Unsure:
        return None
    if not owner_may:
        raise Refused(403, "the runner's owner has no factory access in this workspace")
    retire_untakeable(session, runner.workspace_id, runner.placement, now)
    ready = tuple(sorted({str(e) for e in engines_ready if e}))
    if not ready:
        return None
    if runner.placement == Placement.SERVER.value:
        record_offer(session, runner, ready, now)
        retire_not_offered(session, runner.workspace_id, now, by=f"runner:{runner.id}")
    base = (sa.select(FactoryRun, FactoryTask)
            .join(FactoryTask, FactoryTask.id == FactoryRun.task_id)
            .where(FactoryRun.workspace_id == runner.workspace_id,
                   FactoryTask.workspace_id == runner.workspace_id,
                   FactoryRun.status == RunStatus.PENDING.value,
                   FactoryRun.runner_id.is_(None),
                   FactoryRun.placement == runner.placement,
                   FactoryRun.engine.in_(ready),
                   _cell_allowed(runner.placement),
                   FactoryTask.accountable_user_id.is_not(None), _is_member()))
    if runner.placement == Placement.LOCAL.value:
        base = base.where(FactoryRun.started_by_user_id == runner.owner_user_id)
    if stages:
        base = base.where(FactoryRun.stage.in_(list(stages)))   # a checks slot
    # Every attempt reads from the oldest pending run again: runs are not
    # made in (created_at, id) order, so a position kept between attempts
    # would pass over a takeable run that sorts before it.
    after: tuple[Any, str] | None = None
    for _page in range(MAX_PAGES):
        query = base
        if after is not None:
            query = query.where(sa.or_(
                FactoryRun.created_at > after[0],
                sa.and_(FactoryRun.created_at == after[0], FactoryRun.id > after[1])))
        rows = session.execute(query.order_by(FactoryRun.created_at, FactoryRun.id)
                               .limit(CANDIDATES)).all()
        if not rows:
            return None
        after = (rows[-1][0].created_at, rows[-1][0].id)
        for run, task in rows:
            try:
                reason = untakeable(people, run, task)
            except Unsure as exc:
                logger.warning("factory_run_left_pending run=%s why=%s", run.id, exc)
                continue
            if reason is not None:
                if _cancel_pending(session, run.id, reason, now):
                    session.commit()
                    audit_cancelled(runner.workspace_id, [run.id], reason,
                                    f"runner:{runner.id}")
                else:
                    session.rollback()
                continue
            if unfit(runner, run, task) is not None:
                continue        # another runner's run: left pending
            if protocol_needed(dict(run.claim_spec or {})) > protocol:
                if run.status_reason != UPDATE_NEEDED:
                    run.status_reason = UPDATE_NEEDED
                    session.commit()
                continue        # left pending for a runner that speaks it
            if not _lock_live_runner(session, runner):
                session.rollback()
                return None
            lease, digest = new_lease()
            try:
                taken = transition(
                    session, FactoryRun, run.id, expected=RunStatus.PENDING,
                    target=RunStatus.ACTIVE,
                    where=[FactoryRun.runner_id.is_(None), FactoryRun.lease_hash == "",
                           sa.exists().where(FactoryRunner.id == runner.id,
                                             FactoryRunner.revoked_at.is_(None))],
                    values={"runner_id": runner.id, "lease_hash": digest, "heartbeat_at": now,
                            "status_reason": sa.case(
                                (FactoryRun.status_reason == UPDATE_NEEDED, ""),
                                else_=FactoryRun.status_reason),
                            "claimed_at": now, "claim_nonce_hash": nonce_hash(nonce),
                            "agent_session_id": sa.func.coalesce(FactoryRun.agent_session_id,
                                                                 FactoryRun.id)},
                    now=now)
            except sa.exc.IntegrityError:
                # The runner took another run in a claim running beside this one
                # (one held run per runner is a unique index), or its owner
                # already holds a run on their own subscription on another
                # runner (one per person, another one): this one waits.
                session.rollback()
                return None
            if not taken:
                session.rollback()
                continue
            try:
                claim = _deliver(session, runner, run, task, lease, now)
            except model_key.KeyDenied as exc:
                reason = exc.reason[:MAX_SHORT]
                if _cancel_pending(session, run.id, reason, now):
                    session.commit()
                    audit_cancelled(runner.workspace_id, [run.id], reason,
                                    f"runner:{runner.id}")
                else:
                    session.rollback()
                continue
            logger.info("factory_run_claimed run=%s runner=%s placement=%s",
                        run.id, runner.id, runner.placement)
            return claim
    return None


# ─── per-run reports ─────────────────────────────────────────────────


def _held_by(runner: RunnerRef, lease: str) -> list:
    from src.db.models import FactoryRun

    return [FactoryRun.runner_id == runner.id, FactoryRun.lease_hash == lease_hash(lease)]


def own_run(session, runner: RunnerRef, run_id: str, lease: str):
    """The run, if it is ``runner``'s with ``lease`` and not finished.
    Refused(404) when it is not this runner's with this lease (or does not
    exist), Refused(409) when it is but the run is over.

    And the people it works for must still be allowed to: the person
    accountable for the task, and a local runner's owner, active and with
    factory access. When one of them definitely is not any more the run is
    cancelled here, its MCP token revoked, and the runner told the run is
    over. When that cannot be read just now, the report is refused with 503
    and nothing changes."""
    from src.db.models import FactoryRun, FactoryTask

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
    task = session.get(FactoryTask, run.task_id)
    people = People(session, runner.workspace_id)
    try:
        allowed = task is not None and people.may_run(task.accountable_user_id) and (
            runner.placement != Placement.LOCAL.value or people.may_run(runner.owner_user_id))
    except Unsure:
        session.rollback()
        raise Refused(503, "the instance cannot check the run's access just now; "
                           "send it again") from None
    if not allowed and not (stops.requested(run) is not None
                            and runner.placement == Placement.SERVER.value):
        # A run asked to stop (src/factory/stops.py) on a server runner may
        # still hand back what it did; everything it reports ends it.
        _end_held(session, runner, run, PEOPLE_GONE, datetime.now(UTC),
                  where=_held_by(runner, lease))
        raise Refused(409, "the run is over", status=RunStatus.CANCELLED.value,
                      reason=PEOPLE_GONE)
    return run


def _refuse_after_a_lost_race(session, runner: RunnerRef, run_id: str, lease: str) -> Refused:
    session.rollback()
    own_run(session, runner, run_id, lease)
    return Refused(409, "the run changed while this report was written; send it again")


#: A run a runner took this recently is not called lost when its heartbeat
#: does not name it: the heartbeat may have left before the claim came back.
LOST_GRACE_SECONDS = 60


def release_unheld(session, runner: RunnerRef, holding: list[str],
                   now: datetime | None = None) -> list[str]:
    """The runner says it holds only ``holding``: every other run it holds,
    taken more than :data:`LOST_GRACE_SECONDS` ago, ends stale with
    :data:`LOST_REASON` (its tokens revoked, its keys deleted), and the
    pipeline makes it again. Commits. Returns the runs it ended."""
    from src.db.models import FactoryRun

    now = now or datetime.now(UTC)
    since = now - timedelta(seconds=LOST_GRACE_SECONDS)
    taken = sa.func.coalesce(FactoryRun.started_at, FactoryRun.created_at)
    candidates = session.execute(sa.select(FactoryRun.id, FactoryRun.status).where(
        FactoryRun.runner_id == runner.id,
        FactoryRun.status.in_([st.value for st in RUN_HELD]),
        FactoryRun.id.not_in(list(holding) or [""]), taken < since)).all()
    ended = [run_id for run_id, status in candidates
             if transition(session, FactoryRun, run_id, expected=status, target=RunStatus.STALE,
                           where=[FactoryRun.runner_id == runner.id],
                           values={"status_reason": LOST_REASON}, now=now)]
    tokens = run_token.revoke_run_tokens(session, ended, by=f"runner:{runner.id}", now=now)
    session.commit()
    run_token.forget(tokens)
    model_key.forget_run_keys(ended)
    for run_id in ended:
        logger.info("factory_run_lost run=%s runner=%s", run_id, runner.id)
        _after_result(run_id, RunStatus.STALE)
    return ended


def heartbeat(session, runner: RunnerRef, run_id: str, lease: str,
              now: datetime | None = None) -> Control:
    """Keep the lease, and answer ``stop`` (with why) when the run is to stop
    and hand back what it did (src/ee/factory/stops.py: access ended, the
    factory switched off, the licence ending, the tracker's text changed),
    else ``continue``. ``steer`` is not answered: nothing stores a person's
    answer to a running agent."""
    from src.db.models import FactoryRun

    now = now or datetime.now(UTC)
    stop = stops.requested(own_run(session, runner, run_id, lease))
    runner_seen(session, runner, now)       # the runner's row first, then the run's
    moved = session.execute(
        sa.update(FactoryRun)
        .where(FactoryRun.id == run_id, FactoryRun.status.in_([s.value for s in RUN_HELD]),
               *_held_by(runner, lease))
        .values(heartbeat_at=now)
        .execution_options(synchronize_session=False)).rowcount
    if moved != 1:
        raise _refuse_after_a_lost_race(session, runner, run_id, lease)
    session.commit()
    if stop is not None:
        # The runner stops the agent and hands back what it did so far.
        return Control(action="stop", message=stop[:MAX_SHORT])
    return Control()


def _status_after(status: str, events) -> str:  # noqa: ANN001
    """A question or permission request puts the run into awaiting_input,
    ``resolved`` takes it back to active, in the order the events came."""
    for e in events:
        if e.type in EVENTS_NEEDING_A_PERSON:
            status = RunStatus.AWAITING_INPUT.value
        elif e.type in EVENTS_ENDING_THE_WAIT:
            status = RunStatus.ACTIVE.value
    return status


def store_events(session, runner: RunnerRef, run_id: str, batch: EventBatch,
                 now: datetime | None = None) -> EventAck:
    """Store the events of ``batch`` not yet stored. A resend is harmless; a
    gap is Refused(409) with ``stored_through``. A question or a permission
    request puts the run into awaiting_input, ``resolved`` back to active."""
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
        target = _status_after(run.status, fresh)
        if target != run.status:
            transition(session, FactoryRun, run.id, expected=run.status, target=target,
                       where=_held_by(runner, batch.lease), now=now)
        session.commit()
        return EventAck(stored_through=fresh[-1].seq)
    raise Refused(409, "the run changed while this report was written; send it again")


# ─── a run's data plane (design §15.2, §17.4 items 1 and 6) ──────────

#: The largest transcript one run keeps (the engine's record, for resume).
MAX_TRANSCRIPT_BYTES = 16 * 1024 * 1024
#: The largest patch series one repository of a run takes: what the pipeline
#: reads it with (src/factory/patches.py) refuses anything larger anyway.
MAX_PATCH_BYTES = MAX_SERIES_BYTES


def _server_run(session, runner: RunnerRef, run_id: str, lease: str | None):  # noqa: ANN202
    """The run, for its data plane: ``runner``'s, with ``lease``, a server run.
    Refused(404) for anything else, like every per-run call; Refused(409) for
    the holder of the right lease when the run is over (:func:`own_run`)."""
    try:
        Heartbeat(lease=lease or "")      # the contract's shape of a lease
    except ValidationError:
        raise Refused(404, NOT_YOURS) from None
    run = own_run(session, runner, run_id, lease)
    if run.placement != Placement.SERVER.value:
        raise Refused(404, NOT_YOURS)
    return run


def _run_slug(run, slug: str) -> str:
    if slug not in [str(s) for s in (run.repo_slugs or [])]:
        raise Refused(404, NOT_YOURS)
    return slug


def bundle_file(session, runner: RunnerRef, run_id: str, lease: str | None, slug: str):  # noqa: ANN201
    """The path of the bundle the pipeline made of ``slug`` for this run, for
    the runner holding its lease. Refused(404) when there is none."""
    run = _server_run(session, runner, run_id, lease)
    _run_slug(run, slug)
    try:
        found = run_files.path(run.id, f"bundle/{slug}")
    except run_files.RunFileError:
        raise Refused(404, NOT_YOURS) from None
    if not found.is_file() or found.is_symlink():
        raise Refused(404, "no bundle for this repository of the run")
    return found


def check_upload(session, runner: RunnerRef, run_id: str, lease: str | None, *,
                 patch_slug: str | None = None) -> None:
    """Whether the runner holding this run's lease may send its transcript
    (``patch_slug`` None) or the patch series of ``patch_slug``. Asked before
    the body is read, and again when it is stored."""
    run = _server_run(session, runner, run_id, lease)
    if patch_slug is not None:
        _run_slug(run, patch_slug)
        if run.stage != Stage.IMPLEMENT.value:
            raise Refused(409, "only an implement run sends a patch series")


def store_patch(session, runner: RunnerRef, run_id: str, lease: str | None, slug: str,
                data: bytes) -> str:
    """Keep the patch series of ``slug`` as ``patch/<slug>`` of the run,
    replacing an earlier upload whole; returns its sha256, which the result's
    ``PatchFile`` must name. What the series holds is the pipeline's to judge
    (src/factory/patches.py): here it is bytes."""
    check_upload(session, runner, run_id, lease, patch_slug=slug)
    if len(data) > MAX_PATCH_BYTES:
        raise Refused(413, f"a patch series is at most {MAX_PATCH_BYTES} bytes")
    return run_files.put(run_id, f"patch/{slug}", data)


def store_transcript(session, runner: RunnerRef, run_id: str, lease: str | None,
                     data: bytes) -> str:
    """Keep the run's transcript, replacing the one before whole."""
    check_upload(session, runner, run_id, lease)
    if len(data) > MAX_TRANSCRIPT_BYTES:
        raise Refused(413, f"a transcript is at most {MAX_TRANSCRIPT_BYTES} bytes")
    return run_files.put(run_id, "transcript", data)


def read_transcript(session, runner: RunnerRef, run_id: str, lease: str | None) -> bytes:
    run = _server_run(session, runner, run_id, lease)
    data = run_files.read(run.id, "transcript")
    if data is None:
        raise Refused(404, "no transcript for this run")
    return data


_OUTCOME = {"complete": RunStatus.COMPLETE, "error": RunStatus.ERROR,
            "cancelled": RunStatus.CANCELLED, "lost": RunStatus.STALE}
LOST_REASON = "the runner restarted and lost the run"

#: Called after a result is committed, with the run's id and the status it
#: finished in: how the pipeline (src/ee/factory/pipeline.py) hears of it. A
#: hook that fails is logged and changes nothing about the stored result.
ResultHook = Callable[[str, RunStatus], None]
_RESULT_HOOKS: list[ResultHook] = []


def on_result(hook: ResultHook) -> None:
    """Register ``hook``; once, however often it is registered."""
    if hook not in _RESULT_HOOKS:
        _RESULT_HOOKS.append(hook)


def _after_result(run_id: str, status: RunStatus) -> None:
    for hook in list(_RESULT_HOOKS):
        try:
            hook(run_id, status)
        except Exception as exc:  # noqa: BLE001 — the result is stored; the pipeline retries
            logger.warning("factory_result_hook_failed run=%s err=%s", run_id,
                           type(exc).__name__)


def store_result(session, runner: RunnerRef, run_id: str,
                 result: ServerResult | LocalResult, now: datetime | None = None) -> RunStatus:
    """Check the result against the run's claim, store it with its usage and
    finish the run. Returns the status the run finished in.

    A run waiting on a person may still end complete: the agent finished,
    so the wait is over (a local developer answers in their own terminal,
    which the API never hears of). It moves awaiting_input → active →
    complete in the one transaction, each step a conditional UPDATE."""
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
    # A series the result names that was not uploaded, or not as named, does
    # not refuse the result: the run ends now, with its keys, and the
    # pipeline, which reads each series back and checks its sha256 before
    # anything is built from it, counts the attempt as failed and makes the
    # next one (src/ee/factory/pipeline.py). Refused, the runner could only
    # send the same result again, and the run would hold its keys until its
    # lease ran out.
    target = _OUTCOME[result.outcome]
    stored = result.model_dump(mode="json", exclude={"lease"})
    reason = "" if target is RunStatus.COMPLETE else result.summary[:MAX_SHORT]
    if target is RunStatus.STALE:
        reason = (f"{LOST_REASON}: {result.summary}" if result.summary else LOST_REASON)[:MAX_SHORT]
    stop = stops.requested(run)
    if stop is not None:
        # Asked to stop (src/factory/stops.py): whatever the runner says, the
        # run ends cancelled with the reason it was stopped for, and the
        # request stays with the result for the wind-down to read.
        target, reason = RunStatus.CANCELLED, stop[:MAX_SHORT]
        stored[stops.STOP_KEY] = (run.result or {}).get(stops.STOP_KEY)
    # What the run's model key spent, as LiteLLM counted it, read before the
    # key is deleted: that is what was charged, and the budget LiteLLM holds
    # the key to. The engine's own figure comes from its own price table and
    # can be higher (Claude Code priced Sonnet 5.6's cache reads at twice
    # their price), so it counts only when LiteLLM said nothing, or nothing
    # yet: the proxy writes its spend in batches. A run that ended in error
    # with its budget spent, or on LiteLLM's budget refusal, ended because of
    # its budget, and says so.
    counted = model_key.spent(run)
    spent = counted if counted else result.usage.cost_usd
    budget = float(run.budget_usd or 0)
    if target is RunStatus.ERROR and budget > 0 and (
            spent >= budget - 1e-9 or model_key.budget_refused(result.summary)):
        reason = model_key.budget_reason(budget)
    values = {
        "tokens_in": result.usage.tokens_in, "tokens_out": result.usage.tokens_out,
        "spent_usd": spent, "heartbeat_at": now,
        "result": stored, "status_reason": reason,
    }
    current = run.status
    runner_seen(session, runner, now)       # the runner's row first, then the run's
    if current == RunStatus.AWAITING_INPUT.value and target is RunStatus.COMPLETE:
        if not transition(session, FactoryRun, run.id, expected=current,
                          target=RunStatus.ACTIVE, where=_held_by(runner, result.lease), now=now):
            raise _refuse_after_a_lost_race(session, runner, run_id, result.lease)
        current = RunStatus.ACTIVE.value
    try:
        moved = transition(session, FactoryRun, run.id, expected=current, target=target,
                           where=_held_by(runner, result.lease), values=values, now=now)
    except IllegalTransition:
        raise Refused(409, f"a run that is {run.status} cannot end as {target.value}") from None
    if not moved:
        raise _refuse_after_a_lost_race(session, runner, run_id, result.lease)
    tokens = run_token.revoke_run_tokens(session, [run.id], by=f"runner:{runner.id}", now=now)
    session.commit()
    run_token.forget(tokens)
    model_key.forget_run_keys([run.id])
    logger.info("factory_run_finished run=%s runner=%s status=%s", run.id, runner.id, target.value)
    _after_result(run.id, target)
    return target


__all__ = [
    "ENGINE_NOT_OFFERED", "OFFER_FRESH_SECONDS", "record_offer", "retire_not_offered",
    "MAX_PATCH_BYTES", "MAX_RUNNERS_PER_PERSON", "MAX_TRANSCRIPT_BYTES", "NOT_YOURS", "OPERATOR",
    "TOKEN_PREFIX", "People", "Refused",
    "Revoked", "RunnerRef", "Unsure", "audit_cancelled", "authenticate", "build_claim",
    "bundle_file", "check_upload", "heartbeat", "new_runner_token", "nonce_hash", "on_result",
    "own_run", "provision_server_runner", "read_transcript", "redeliver",
    "register_local_runner",
    "retire_untakeable", "revoke_runner", "runner_seen", "runner_token_hash", "store_events",
    "store_patch", "store_result", "store_transcript", "try_claim", "unfit", "untakeable",
]
