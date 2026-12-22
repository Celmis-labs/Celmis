"""The one way a task or a run changes status (design §17.7 item 3).

:func:`move_task` and :func:`move_run` (src/factory/states.py) say whether a
move is in the table; they write nothing. This writes it, as ONE conditional
UPDATE::

    UPDATE factory_runs SET status = :target, …
     WHERE id = :id AND status IN (:expected…) [AND <the caller's conditions>]

and answers whether the row moved. Whoever read the row a moment ago and
decided to move it learns here whether somebody else moved it first: two
runners claiming one run, the lease sweeper marking a run stale while its
runner reports a result, a person cancelling while the agent finishes. The
loser gets ``False`` and nothing is written; it never overwrites the winner.

A move missing from the table raises :class:`IllegalTransition` before any SQL
is sent: that is a bug in the caller, not a race.

Synchronous (a sync ``Session``), like src/factory/access.py; async callers go
through ``run_sync`` or a thread. The caller commits.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

from src.factory.states import (
    RUN_FINISHED,
    RunStatus,
    TaskStatus,
    move_run,
    move_task,
)


def _statuses(expected: str | Iterable[str]) -> tuple[str, ...]:
    if isinstance(expected, str):
        return (str(expected),)
    out = tuple(str(e) for e in expected)
    if not out:
        raise ValueError("a transition needs at least one status to move from")
    return out


def transition(session, model, row_id: str, *, expected: str | Iterable[str],
               target: str, where: Iterable[Any] = (), values: dict[str, Any] | None = None,
               now: datetime | None = None) -> bool:
    """Move one row of ``model`` (FactoryRun or FactoryTask) from one of
    ``expected`` to ``target``; True if it moved, False if it was no longer in
    ``expected`` or ``where`` no longer held.

    ``where`` are extra SQL conditions on the same row (the runner and lease a
    report came with, a heartbeat older than the cutoff); ``values`` are
    columns written in the same statement. A run that reaches a finished
    status gets ``finished_at`` unless ``values`` sets it; a run that becomes
    ACTIVE for the first time gets ``started_at`` the same way."""
    from src.db.models import FactoryRun, FactoryTask

    sources = _statuses(expected)
    if model is FactoryRun:
        goal = RunStatus(target)
        for source in sources:
            move_run(source, goal)
    elif model is FactoryTask:
        goal = TaskStatus(target)
        for source in sources:
            move_task(source, goal)
    else:
        raise TypeError(f"no state machine for {model!r}")

    now = now or datetime.now(UTC)
    written: dict[str, Any] = dict(values or {})
    written["status"] = goal.value
    if model is FactoryRun:
        if goal in RUN_FINISHED:
            written.setdefault("finished_at", now)
        if goal is RunStatus.ACTIVE and RunStatus.PENDING.value in sources:
            written.setdefault("started_at", now)
    stmt = (sa.update(model)
            .where(model.id == row_id, model.status.in_(sources), *where)
            .values(**written)
            .execution_options(synchronize_session=False))
    return session.execute(stmt).rowcount == 1


__all__ = ["transition"]
