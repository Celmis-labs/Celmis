"""Every status change is one conditional UPDATE (design §17.7 item 3).

Whoever read a row and decided to move it learns from :func:`transition`
whether somebody moved it first; the loser writes nothing. A move the state
machine does not have is refused before any SQL.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from src.db.models import FactoryRun, FactoryTask
from src.factory.states import IllegalTransition, RunStatus, TaskStatus
from src.factory.transitions import transition


@pytest.fixture
def engine(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"timeout": 10})
    for model in (FactoryTask, FactoryRun):
        model.__table__.create(e)
    yield e
    e.dispose()


def _run(engine, status: str = "pending") -> str:
    with Session(engine) as s:
        task = FactoryTask(workspace_id="ws", source="manual", external_id="m1", title="t")
        s.add(task)
        s.flush()
        run = FactoryRun(workspace_id="ws", task_id=task.id, stage="plan", placement="server",
                         engine="claude-code", model_source="api_key", status=status)
        s.add(run)
        s.commit()
        return run.id


def _row(engine, run_id: str) -> FactoryRun:
    with Session(engine) as s:
        row = s.get(FactoryRun, run_id)
        s.expunge(row)
        return row


def test_two_who_read_the_same_pending_run_cannot_both_take_it(engine) -> None:
    run_id = _run(engine)
    with Session(engine) as a, Session(engine) as b:
        # Both saw it pending.
        assert a.get(FactoryRun, run_id).status == b.get(FactoryRun, run_id).status == "pending"
        a.commit()
        b.commit()
        won_a = transition(a, FactoryRun, run_id, expected="pending", target="active",
                           where=[FactoryRun.runner_id.is_(None)], values={"runner_id": "A"})
        a.commit()
        won_b = transition(b, FactoryRun, run_id, expected="pending", target="active",
                           where=[FactoryRun.runner_id.is_(None)], values={"runner_id": "B"})
        b.commit()
    assert (won_a, won_b) == (True, False)
    assert _row(engine, run_id).runner_id == "A"


def test_many_threads_at_once_and_exactly_one_wins(engine) -> None:
    run_id = _run(engine)
    start = threading.Barrier(8)
    wins: list[str] = []
    errors: list[BaseException] = []

    def take(name: str) -> None:
        try:
            with Session(engine) as s:
                start.wait()
                if transition(s, FactoryRun, run_id, expected="pending", target="active",
                              where=[FactoryRun.runner_id.is_(None)], values={"runner_id": name}):
                    wins.append(name)
                s.commit()
        except BaseException as exc:  # noqa: BLE001 — reported below
            errors.append(exc)

    threads = [threading.Thread(target=take, args=(f"r{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(wins) == 1
    assert _row(engine, run_id).runner_id == wins[0]


def test_a_move_the_machine_does_not_have_writes_nothing(engine) -> None:
    run_id = _run(engine, "complete")
    with Session(engine) as s:
        with pytest.raises(IllegalTransition):
            transition(s, FactoryRun, run_id, expected="complete", target="active")
        with pytest.raises(IllegalTransition):
            transition(s, FactoryRun, run_id, expected=["active", "complete"], target="error")
    assert _row(engine, run_id).status == "complete"


def test_a_run_that_moved_on_is_not_overwritten(engine) -> None:
    """The sweeper marked it stale; the late result from its runner loses."""
    run_id = _run(engine, "active")
    with Session(engine) as s:
        assert transition(s, FactoryRun, run_id, expected="active", target="stale")
        s.commit()
        assert not transition(s, FactoryRun, run_id, expected="active", target="complete",
                              values={"spent_usd": 9.0})
        s.commit()
    row = _row(engine, run_id)
    assert (row.status, row.spent_usd) == ("stale", 0)


def test_finishing_and_starting_stamp_their_times(engine) -> None:
    run_id = _run(engine)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
    with Session(engine) as s:
        transition(s, FactoryRun, run_id, expected=RunStatus.PENDING, target=RunStatus.ACTIVE,
                   now=now)
        s.commit()
    assert _row(engine, run_id).started_at is not None
    assert _row(engine, run_id).finished_at is None
    with Session(engine) as s:
        transition(s, FactoryRun, run_id, expected="active", target="error", now=now,
                   values={"status_reason": "boom"})
        s.commit()
    row = _row(engine, run_id)
    assert (row.status, row.status_reason) == ("error", "boom")
    assert row.finished_at is not None


def test_a_task_moves_the_same_way(engine) -> None:
    with Session(engine) as s:
        task = FactoryTask(workspace_id="ws", source="manual", external_id="m2", title="t")
        s.add(task)
        s.commit()
        assert transition(s, FactoryTask, task.id, expected=TaskStatus.NEW,
                          target=TaskStatus.CLARIFYING)
        assert not transition(s, FactoryTask, task.id, expected=TaskStatus.NEW,
                              target=TaskStatus.CLARIFYING)
        with pytest.raises(IllegalTransition):
            transition(s, FactoryTask, task.id, expected=TaskStatus.CLARIFYING,
                       target=TaskStatus.MERGED)
        s.commit()
        assert s.get(FactoryTask, task.id, populate_existing=True).status == "clarifying"
