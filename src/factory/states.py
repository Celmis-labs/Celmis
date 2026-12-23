"""Task and run states, and the only moves between them (design §3.3, §15.9).

Two machines, because they answer different questions. A TASK is the unit a
person cares about ("PROJ-123: where is it?") and lives as long as the tracker
issue. A RUN is one attempt at one stage on one runner; a task has many.

Every status change in the factory goes through :func:`move_task` or
:func:`move_run`. A transition missing from the tables below is a bug in the
caller, not a state to be quietly written: the page groups tasks by these
values, and a task in a state nothing leads out of is a task nobody sees again.
"""

from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    NEW = "new"
    #: Came from somebody who is not a linked member, or the trigger did not
    #: identify who asked: a member decides whether it is work at all.
    NEEDS_TRIAGE = "needs_triage"
    #: An external author's task a member has to approve before any agent reads it.
    AWAITING_TASK_APPROVAL = "awaiting_task_approval"
    CLARIFYING = "clarifying"
    SPECIFYING = "specifying"
    AWAITING_SPEC_APPROVAL = "awaiting_spec_approval"
    PLANNING = "planning"
    AWAITING_PLAN_APPROVAL = "awaiting_plan_approval"
    IMPLEMENTING = "implementing"
    #: Celmis's own step after an implementation: it turns the runner's patch
    #: series into commits, pushes them where no CI runs, and later opens the
    #: branch and the PR. No agent works in it.
    VERIFYING = "verifying"
    #: The series touches protected paths (src/factory/patches.py): a person
    #: approves exactly what is listed before any commit is pushed.
    AWAITING_PATCH_APPROVAL = "awaiting_patch_approval"
    #: The commits are on ``refs/celmis/…``, where no CI with secrets runs; a
    #: person reviews the diff in Celmis before the branch and the PR exist
    #: (design §17.9, the "diff" gate).
    AWAITING_DIFF_REVIEW = "awaiting_diff_review"
    PR_OPEN = "pr_open"
    #: Review or CI asked for changes on the open PR.
    CHANGES_REQUESTED = "changes_requested"
    MERGED = "merged"
    #: Outcome measurement after the merge (design §11a); only with a metric.
    MEASURING = "measuring"
    MEASURED = "measured"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    #: Queued; no runner has claimed it.
    PENDING = "pending"
    ACTIVE = "active"
    #: A question, a permission request or an approval the agent waits on.
    AWAITING_INPUT = "awaiting_input"
    ERROR = "error"
    COMPLETE = "complete"
    #: The runner stopped sending heartbeats. Its lease is void: a runner that
    #: comes back is refused, and the task gets a new attempt instead.
    STALE = "stale"
    CANCELLED = "cancelled"


T = TaskStatus
R = RunStatus

#: Where a task may go from each status. FAILED and CANCELLED are reachable from
#: every status that is not finished (added below), so they are not repeated.
_TASK_MOVES: dict[TaskStatus, frozenset[TaskStatus]] = {
    # A started task is clarified first (policy ``clarify: auto``), or goes
    # straight to its plan; the plan's approval is the gate that is always
    # there (design §4.1).
    # A complex task (src/ee/factory/complex.py) is specified first.
    T.NEW: frozenset({T.NEEDS_TRIAGE, T.AWAITING_TASK_APPROVAL, T.CLARIFYING, T.SPECIFYING,
                      T.PLANNING}),
    # A member takes the task (POST /api/factory/tasks/{id}/accept): back to
    # NEW, where the pipeline starts it like any other.
    T.NEEDS_TRIAGE: frozenset({T.AWAITING_TASK_APPROVAL, T.CLARIFYING, T.NEW}),
    T.AWAITING_TASK_APPROVAL: frozenset({T.CLARIFYING, T.NEW}),
    # Small tasks skip the specification (design §4.2).
    T.CLARIFYING: frozenset({T.SPECIFYING, T.PLANNING}),
    T.SPECIFYING: frozenset({T.AWAITING_SPEC_APPROVAL}),
    T.AWAITING_SPEC_APPROVAL: frozenset({T.PLANNING, T.SPECIFYING}),
    # Back to PLANNING on "changes requested", and when the tracker text changed
    # after the plan was approved (design §15.3, snapshot hash).
    T.PLANNING: frozenset({T.AWAITING_PLAN_APPROVAL}),
    # A step of a complex task whose plan changes files a sibling planned
    # first starts again (NEW) once that one merged, from the new base.
    T.AWAITING_PLAN_APPROVAL: frozenset({T.IMPLEMENTING, T.PLANNING, T.NEW}),
    # A complex task is merged once every one of its steps is.
    T.IMPLEMENTING: frozenset({T.VERIFYING, T.PLANNING, T.MERGED}),
    # Red checks send the task back for another attempt, up to the policy's
    # limit; a change of tracker text since the approval sends it back to the plan.
    # Protected paths wait for a person before anything is pushed; the diff
    # waits for one before the branch and the PR exist (§17.9), unless the
    # policy lifts that gate, and then the PR opens at once.
    T.VERIFYING: frozenset({T.PR_OPEN, T.IMPLEMENTING, T.PLANNING,
                            T.AWAITING_PATCH_APPROVAL, T.AWAITING_DIFF_REVIEW}),
    T.AWAITING_PATCH_APPROVAL: frozenset({T.VERIFYING}),
    T.AWAITING_DIFF_REVIEW: frozenset({T.VERIFYING, T.IMPLEMENTING}),
    # A step's PR that no longer merges into its base (a sibling merged
    # first) is closed and the step starts again from the new base.
    T.PR_OPEN: frozenset({T.MERGED, T.CHANGES_REQUESTED, T.NEW}),
    # Review asks for a fix inside the plan (IMPLEMENTING) or a different one (PLANNING).
    T.CHANGES_REQUESTED: frozenset({T.IMPLEMENTING, T.PLANNING}),
    T.MERGED: frozenset({T.MEASURING, T.NEW}),
    # A new trigger during the measurement starts the task again; a person
    # may give the measurement up.
    T.MEASURING: frozenset({T.MEASURED, T.NEW, T.CANCELLED}),
    T.MEASURED: frozenset({T.NEW}),
    # A new trigger on a finished task starts it again: one task per tracker
    # issue, as many attempts as people ask for (design §15.3).
    # A person tries a failed task again (POST /api/factory/tasks/{id}/retry):
    # from its start, or from its implementation when its plan stays approved.
    T.FAILED: frozenset({T.NEW, T.IMPLEMENTING}),
    # After the PR is open its state in git is the authority (design §17.7
    # item 1): a task cancelled while its PR lived on follows the PR when it
    # is merged after all, or reopened.
    T.CANCELLED: frozenset({T.NEW, T.IMPLEMENTING, T.MERGED, T.PR_OPEN}),
}

#: Statuses with nothing left to do. Only a new trigger leads out of them.
TASK_FINISHED: frozenset[TaskStatus] = frozenset({T.MERGED, T.MEASURED, T.FAILED, T.CANCELLED})

for _status, _moves in list(_TASK_MOVES.items()):
    if _status not in TASK_FINISHED and _status is not T.MEASURING:
        _TASK_MOVES[_status] = _moves | {T.FAILED, T.CANCELLED}
_TASK_MOVES[T.MEASURING] = _TASK_MOVES[T.MEASURING] | {T.FAILED}

_RUN_MOVES: dict[RunStatus, frozenset[RunStatus]] = {
    R.PENDING: frozenset({R.ACTIVE, R.CANCELLED}),
    R.ACTIVE: frozenset({R.AWAITING_INPUT, R.ERROR, R.COMPLETE, R.STALE, R.CANCELLED}),
    R.AWAITING_INPUT: frozenset({R.ACTIVE, R.ERROR, R.STALE, R.CANCELLED}),
    R.ERROR: frozenset(),
    R.COMPLETE: frozenset(),
    R.STALE: frozenset(),
    R.CANCELLED: frozenset(),
}

RUN_FINISHED: frozenset[RunStatus] = frozenset(s for s, m in _RUN_MOVES.items() if not m)
#: A run that holds its task: at most one per task (a partial unique index on
#: factory_runs), and what the lease sweeper and a revoke look at.
RUN_LIVE: frozenset[RunStatus] = frozenset({R.PENDING, R.ACTIVE, R.AWAITING_INPUT})
#: A run a runner holds: it heartbeats, and goes STALE when it stops.
RUN_HELD: frozenset[RunStatus] = frozenset({R.ACTIVE, R.AWAITING_INPUT})


class IllegalTransition(ValueError):
    """A status change the state machine does not have."""


def can_move_task(current: TaskStatus | str, target: TaskStatus | str) -> bool:
    return TaskStatus(target) in _TASK_MOVES[TaskStatus(current)]


def can_move_run(current: RunStatus | str, target: RunStatus | str) -> bool:
    return RunStatus(target) in _RUN_MOVES[RunStatus(current)]


def move_task(current: TaskStatus | str, target: TaskStatus | str) -> TaskStatus:
    """``target`` if the task may go there from ``current``, else IllegalTransition."""
    if not can_move_task(current, target):
        raise IllegalTransition(f"task: {current} → {target}")
    return TaskStatus(target)


def move_run(current: RunStatus | str, target: RunStatus | str) -> RunStatus:
    """``target`` if the run may go there from ``current``, else IllegalTransition."""
    if not can_move_run(current, target):
        raise IllegalTransition(f"run: {current} → {target}")
    return RunStatus(target)


class Attention(StrEnum):
    """How the factory page groups work: by what it needs from a person."""

    WAITING_ON_ME = "waiting_on_me"
    WORKING = "working"
    READY_FOR_REVIEW = "ready_for_review"
    FAILED = "failed"
    DONE = "done"


_TASK_ATTENTION: dict[TaskStatus, Attention] = {
    T.NEEDS_TRIAGE: Attention.WAITING_ON_ME,
    T.AWAITING_TASK_APPROVAL: Attention.WAITING_ON_ME,
    T.AWAITING_SPEC_APPROVAL: Attention.WAITING_ON_ME,
    T.AWAITING_PLAN_APPROVAL: Attention.WAITING_ON_ME,
    T.AWAITING_PATCH_APPROVAL: Attention.WAITING_ON_ME,
    T.AWAITING_DIFF_REVIEW: Attention.WAITING_ON_ME,
    T.NEW: Attention.WORKING,
    T.CLARIFYING: Attention.WORKING,
    T.SPECIFYING: Attention.WORKING,
    T.PLANNING: Attention.WORKING,
    T.IMPLEMENTING: Attention.WORKING,
    T.VERIFYING: Attention.WORKING,
    T.CHANGES_REQUESTED: Attention.WORKING,
    T.MEASURING: Attention.WORKING,
    T.PR_OPEN: Attention.READY_FOR_REVIEW,
    T.FAILED: Attention.FAILED,
    T.MERGED: Attention.DONE,
    T.MEASURED: Attention.DONE,
    T.CANCELLED: Attention.DONE,
}


def attention(task: TaskStatus | str, run: RunStatus | str | None = None) -> Attention:
    """The group a task is shown in. Its latest run can raise it: a run waiting
    for an answer, a clarify run whose questions wait, or one whose runner
    vanished, needs a person whatever stage the task is at."""
    if run is not None:
        r = RunStatus(run)
        if r is R.AWAITING_INPUT:
            return Attention.WAITING_ON_ME
        if r is R.COMPLETE and TaskStatus(task) is T.CLARIFYING:
            # Its clarify run asked questions: they wait for a person's answers.
            return Attention.WAITING_ON_ME
        if r in (R.ERROR, R.STALE) and TaskStatus(task) not in TASK_FINISHED:
            return Attention.FAILED
    return _TASK_ATTENTION[TaskStatus(task)]


__all__ = [
    "RUN_FINISHED",
    "RUN_HELD",
    "RUN_LIVE",
    "TASK_FINISHED",
    "Attention",
    "IllegalTransition",
    "RunStatus",
    "TaskStatus",
    "attention",
    "can_move_run",
    "can_move_task",
    "move_run",
    "move_task",
]
