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
    # FAILED, CANCELLED: a retry from the implementation; AWAITING_DIFF_REVIEW:
    # a diff sent back. The pipeline makes each only on a plan a person
    # approved (src/ee/factory/pipeline.py ``_implement_afresh``).
    builders = {s for s in TaskStatus if can_move_task(s, TaskStatus.IMPLEMENTING)}
    assert builders == {TaskStatus.AWAITING_PLAN_APPROVAL, TaskStatus.VERIFYING,
                        TaskStatus.CHANGES_REQUESTED, TaskStatus.FAILED,
                        TaskStatus.CANCELLED, TaskStatus.AWAITING_DIFF_REVIEW}


def test_a_plan_can_be_redone_from_every_stage_after_it() -> None:
    """Review asks for a different approach, or the tracker text changed after
    the approval: back to PLANNING, never straight on."""
    redo = {s for s in TaskStatus if can_move_task(s, TaskStatus.PLANNING)}
    # NEW is not a stage after the plan: a member's manual task starts there.
    assert redo == {TaskStatus.NEW, TaskStatus.CLARIFYING, TaskStatus.AWAITING_SPEC_APPROVAL,
                    TaskStatus.AWAITING_PLAN_APPROVAL, TaskStatus.IMPLEMENTING,
                    TaskStatus.VERIFYING, TaskStatus.CHANGES_REQUESTED}


def test_the_spec_gate_is_passed_only_by_approval_or_rework() -> None:
    assert {t for t in TaskStatus if can_move_task(TaskStatus.SPECIFYING, t)} == {
        TaskStatus.AWAITING_SPEC_APPROVAL, TaskStatus.FAILED, TaskStatus.CANCELLED}
    assert {s for s in TaskStatus if can_move_task(s, TaskStatus.AWAITING_SPEC_APPROVAL)} == {
        TaskStatus.SPECIFYING}


def test_a_measurement_can_be_given_up_or_restarted() -> None:
    assert {t for t in TaskStatus if can_move_task(TaskStatus.MEASURING, t)} == {
        TaskStatus.MEASURED, TaskStatus.NEW, TaskStatus.CANCELLED, TaskStatus.FAILED}
    assert {t for t in TaskStatus if can_move_task(TaskStatus.MERGED, t)} == {
        TaskStatus.MEASURING, TaskStatus.NEW}


def test_finished_runs_are_exactly_these_and_go_nowhere() -> None:
    expected = {RunStatus.ERROR, RunStatus.COMPLETE, RunStatus.STALE, RunStatus.CANCELLED}
    assert expected == RUN_FINISHED
    for status in RUN_FINISHED:
        assert not [t for t in RunStatus if can_move_run(status, t)]


def test_the_whole_transition_table_is_a_decision() -> None:
    """A golden copy: any edge added or removed is a deliberate edit here."""
    table = {s.value: sorted(t.value for t in TaskStatus if can_move_task(s, t))
             for s in TaskStatus}
    assert table == {
        "new": ["awaiting_task_approval", "cancelled", "clarifying", "failed", "needs_triage",
                "planning", "specifying"],
        "needs_triage": ["awaiting_task_approval", "cancelled", "clarifying", "failed", "new"],
        "awaiting_task_approval": ["cancelled", "clarifying", "failed", "new"],
        "clarifying": ["cancelled", "failed", "planning", "specifying"],
        "specifying": ["awaiting_spec_approval", "cancelled", "failed"],
        "awaiting_spec_approval": ["cancelled", "failed", "planning", "specifying"],
        "planning": ["awaiting_plan_approval", "cancelled", "failed"],
        "awaiting_plan_approval": ["cancelled", "failed", "implementing", "new", "planning"],
        "implementing": ["cancelled", "failed", "merged", "planning", "verifying"],
        "verifying": ["awaiting_diff_review", "awaiting_patch_approval", "cancelled", "failed",
                      "implementing", "planning", "pr_open"],
        "awaiting_patch_approval": ["cancelled", "failed", "verifying"],
        "awaiting_diff_review": ["cancelled", "failed", "implementing", "verifying"],
        "pr_open": ["cancelled", "changes_requested", "failed", "merged", "new"],
        "changes_requested": ["cancelled", "failed", "implementing", "planning"],
        "merged": ["measuring", "new"],
        "measuring": ["cancelled", "failed", "measured", "new"],
        "measured": ["new"],
        "failed": ["implementing", "new"],
        "cancelled": ["implementing", "merged", "new", "pr_open"],
    }
    runs = {s.value: sorted(t.value for t in RunStatus if can_move_run(s, t)) for s in RunStatus}
    assert runs == {
        "pending": ["active", "cancelled"],
        "active": ["awaiting_input", "cancelled", "complete", "error", "stale"],
        "awaiting_input": ["active", "cancelled", "error", "stale"],
        "error": [], "complete": [], "stale": [], "cancelled": [],
    }


def test_a_pr_opens_only_after_verification() -> None:
    """Or again: a cancelled task whose PR is reopened (design §17.7 item 1)."""
    assert {s for s in TaskStatus if can_move_task(s, TaskStatus.PR_OPEN)} == {
        TaskStatus.VERIFYING, TaskStatus.CANCELLED}


def test_the_gates_after_the_implementation_lead_only_back_to_celmis_own_step() -> None:
    """Neither the protected paths nor the diff gate lets anything past it but
    Celmis's own step, which a person's approval starts; a person may send the
    diff back to the implementation."""
    for gate in (TaskStatus.AWAITING_PATCH_APPROVAL, TaskStatus.AWAITING_DIFF_REVIEW):
        back = {TaskStatus.IMPLEMENTING} if gate is TaskStatus.AWAITING_DIFF_REVIEW else set()
        assert {t for t in TaskStatus if can_move_task(gate, t)} == {
            TaskStatus.VERIFYING, TaskStatus.FAILED, TaskStatus.CANCELLED} | back
        assert {s for s in TaskStatus if can_move_task(s, gate)} == {TaskStatus.VERIFYING}
        assert attention(gate) is Attention.WAITING_ON_ME


def test_only_a_new_trigger_leaves_a_finished_task() -> None:
    """And the PR of a cancelled task: git is the authority once it is open, so
    a cancelled task follows its PR when it is merged or reopened (§17.7 item 1)."""
    for status in TASK_FINISHED - {TaskStatus.MERGED, TaskStatus.CANCELLED, TaskStatus.FAILED}:
        assert {t for t in TaskStatus if can_move_task(status, t)} == {TaskStatus.NEW}
    # A person tries a failed or cancelled task again, from its start or its
    # implementation.
    assert {t for t in TaskStatus if can_move_task(TaskStatus.FAILED, t)} == {
        TaskStatus.NEW, TaskStatus.IMPLEMENTING}
    assert {t for t in TaskStatus if can_move_task(TaskStatus.CANCELLED, t)} == {
        TaskStatus.NEW, TaskStatus.IMPLEMENTING, TaskStatus.MERGED, TaskStatus.PR_OPEN}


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
    # A clarify run that is over while its task still clarifies asked questions.
    assert attention(TaskStatus.CLARIFYING, RunStatus.COMPLETE) is Attention.WAITING_ON_ME
    assert attention(TaskStatus.CLARIFYING, RunStatus.ACTIVE) is Attention.WORKING
