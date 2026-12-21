"""Task and run states: every status is reachable, nothing is a dead end, and
the moves that would lose work or hide it are refused."""

from __future__ import annotations

from collections import deque

import pytest

from src.factory.states import (
    RUN_FINISHED,
    TASK_FINISHED,
    Attention,
    IllegalTransition,
    RunStatus,
    TaskStatus,
    attention,
    can_move_run,
    can_move_task,
    move_run,
    move_task,
)


def _reachable(start, statuses, can):
    seen, todo = {start}, deque([start])
    while todo:
        cur = todo.popleft()
        for nxt in statuses:
            if nxt not in seen and can(cur, nxt):
                seen.add(nxt)
                todo.append(nxt)
    return seen


def test_every_task_status_is_reachable_from_new() -> None:
    assert _reachable(TaskStatus.NEW, list(TaskStatus), can_move_task) == set(TaskStatus)


def test_every_run_status_is_reachable_from_pending() -> None:
    assert _reachable(RunStatus.PENDING, list(RunStatus), can_move_run) == set(RunStatus)


def test_no_task_status_is_a_dead_end() -> None:
    """A finished task can be triggered again; nothing else may strand a task."""
    for status in TaskStatus:
        assert any(can_move_task(status, t) for t in TaskStatus), status


@pytest.mark.parametrize("status", [s for s in TaskStatus if s not in TASK_FINISHED])
def test_unfinished_work_can_always_fail(status) -> None:
    assert can_move_task(status, TaskStatus.FAILED)


@pytest.mark.parametrize("status", [s for s in TaskStatus
                                    if s not in TASK_FINISHED and s is not TaskStatus.MEASURING])
def test_unfinished_work_can_always_be_cancelled(status) -> None:
    assert can_move_task(status, TaskStatus.CANCELLED)


def test_nothing_is_built_without_an_approved_plan() -> None:
    builders = {s for s in TaskStatus if can_move_task(s, TaskStatus.IMPLEMENTING)}
    assert builders == {TaskStatus.AWAITING_PLAN_APPROVAL, TaskStatus.VERIFYING,
                        TaskStatus.CHANGES_REQUESTED}


def test_a_pr_opens_only_after_verification() -> None:
    assert {s for s in TaskStatus if can_move_task(s, TaskStatus.PR_OPEN)} == {TaskStatus.VERIFYING}


def test_only_a_new_trigger_leaves_a_finished_task() -> None:
    for status in TASK_FINISHED - {TaskStatus.MERGED}:
        assert {t for t in TaskStatus if can_move_task(status, t)} == {TaskStatus.NEW}


def test_a_stale_run_never_comes_back() -> None:
    """Its lease is void: the runner that wakes up is refused, and the task
    gets a new attempt instead of the old one overwriting it."""
    assert RunStatus.STALE in RUN_FINISHED
    with pytest.raises(IllegalTransition):
        move_run(RunStatus.STALE, RunStatus.ACTIVE)


def test_illegal_moves_raise_and_legal_ones_return_the_target() -> None:
    assert move_task("planning", "awaiting_plan_approval") is TaskStatus.AWAITING_PLAN_APPROVAL
    with pytest.raises(IllegalTransition):
        move_task(TaskStatus.NEW, TaskStatus.PR_OPEN)
    with pytest.raises(IllegalTransition):
        move_run(RunStatus.COMPLETE, RunStatus.ACTIVE)


def test_every_task_status_has_a_group_on_the_page() -> None:
    for status in TaskStatus:
        assert isinstance(attention(status), Attention)


def test_a_run_waiting_for_an_answer_needs_a_person_whatever_the_stage() -> None:
    assert attention(TaskStatus.IMPLEMENTING, RunStatus.AWAITING_INPUT) is Attention.WAITING_ON_ME
    assert attention(TaskStatus.PLANNING, RunStatus.STALE) is Attention.FAILED
    assert attention(TaskStatus.MERGED, RunStatus.ERROR) is Attention.DONE
