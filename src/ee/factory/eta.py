# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""How long a complex task still takes (web/lib/factory-complex.ts
``FactoryEta``): a range, never a date.

From the workspace's own history of the last :data:`HISTORY_DAYS` days:

* each stage's run time (claimed to finished), by stage and placement, of the
  runs that completed, of complex tasks' steps when there are enough of them: p50 is the range's low end, p80 its high end, summed
  over the runs the task still needs (a step not planned yet needs a plan, an
  implementation and its checks; a task not decomposed yet needs as many
  steps as the workspace's complex tasks had, at the median);
* the time people took at each gate (the artifact made to the decision on
  it), at the median, times the gates still ahead: ``people_hours``, apart
  from the range.

A stage with fewer than :data:`MIN_SAMPLES` runs where the task runs is
counted from its runs on every placement; with fewer than that in all, the
whole estimate is ``no_history``: a number from two runs would read as a
promise.
"""

from __future__ import annotations

import statistics
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from src.factory.protocol import Stage
from src.factory.states import TaskStatus as T

HISTORY_DAYS = 90
MIN_SAMPLES = 3
#: Steps a task not decomposed yet is taken to have, with no history of it.
DEFAULT_STEPS = 3
#: How long one workspace's history is kept between overviews.
CACHE_SECONDS = 60

_EARLY = {T.NEW.value, T.NEEDS_TRIAGE.value, T.AWAITING_TASK_APPROVAL.value,
          T.CLARIFYING.value, T.SPECIFYING.value}
_DECIDING = {T.AWAITING_SPEC_APPROVAL.value, T.PLANNING.value}
_DONE = {T.MERGED.value, T.MEASURING.value, T.MEASURED.value, T.CANCELLED.value}
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    return statistics.quantiles(ordered, n=100, method="inclusive")[int(q * 100) - 1]


def history(session, workspace_id: str, now: datetime | None = None) -> dict[str, Any]:  # noqa: ANN001
    """The workspace's stage times (hours, by ``stage/placement``), its gate
    waits (hours) and its complex tasks' step counts."""
    from src.db.models import FactoryApproval, FactoryArtifact, FactoryRun, FactoryTask

    cached = _cache.get(workspace_id)
    if cached is not None and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    now = now or datetime.now(UTC)
    since = now - timedelta(days=HISTORY_DAYS)
    stages: dict[str, list[float]] = {}
    step_stages: dict[str, list[float]] = {}
    rows = session.execute(sa.select(FactoryRun.stage, FactoryRun.placement,
                                     FactoryRun.claimed_at, FactoryRun.started_at,
                                     FactoryRun.finished_at, FactoryTask.parent_id)
                           .join(FactoryTask, FactoryTask.id == FactoryRun.task_id)
                           .where(FactoryRun.workspace_id == workspace_id,
                                  FactoryRun.status == "complete",
                                  FactoryRun.created_at >= since))
    for stage, placement, claimed, started, finished, parent in rows:
        begun = claimed or started
        if begun is None or finished is None:
            continue
        hours = (_utc(finished) - _utc(begun)).total_seconds() / 3600
        if hours >= 0:
            stages.setdefault(f"{stage}/{placement}", []).append(hours)
            if parent is not None:
                step_stages.setdefault(f"{stage}/{placement}", []).append(hours)
    waits: list[float] = []
    decided = session.execute(sa.select(FactoryApproval.decided_at, FactoryArtifact.created_at)
                              .join(FactoryArtifact,
                                    FactoryArtifact.id == FactoryApproval.artifact_id)
                              .where(FactoryApproval.workspace_id == workspace_id,
                                     FactoryApproval.decided_by.not_like("celmis:%"),
                                     FactoryApproval.decided_at >= since))
    for at, made in decided:
        if at is not None and made is not None:
            waits.append(max(0.0, (_utc(at) - _utc(made)).total_seconds() / 3600))
    counts = [n for (n,) in session.execute(
        sa.select(sa.func.count(FactoryTask.id)).where(
            FactoryTask.workspace_id == workspace_id, FactoryTask.parent_id.is_not(None),
            FactoryTask.created_at >= since).group_by(FactoryTask.parent_id))]
    found = {"stages": stages, "step_stages": step_stages, "waits": waits, "steps": counts}
    _cache[workspace_id] = (time.monotonic(), found)
    return found


def _times(past: dict[str, Any], stage: str, where: str) -> list[float]:
    """The stage's run times: of complex tasks' steps if there are
    :data:`MIN_SAMPLES` of them (a step is bigger than the workspace's usual
    task), else of every task; where the task runs, or, with too few there,
    wherever the stage ran."""
    for pool in (past.get("step_stages") or {}, past["stages"]):
        times = pool.get(f"{stage}/{where}") or []
        if len(times) < MIN_SAMPLES:
            times = [h for key, hours in pool.items() if key.split("/", 1)[0] == stage
                     for h in hours]
        if len(times) >= MIN_SAMPLES:
            return times
    return []


def _runs_left(task, made: list, steps_typical: int) -> list[str]:  # noqa: ANN001
    """The stages the task and its steps still run, in no particular order."""
    left: list[str] = []
    if task.status in _EARLY:
        left += [Stage.SPEC.value, Stage.PLAN.value]
    elif task.status in _DECIDING:
        left.append(Stage.PLAN.value)
    if not made and task.status not in _DONE:
        return left + [Stage.PLAN.value, Stage.IMPLEMENT.value, Stage.VERIFY.value] * steps_typical
    for s in made:
        if s.status in _DONE:
            continue
        if s.status in _EARLY | _DECIDING | {T.AWAITING_PLAN_APPROVAL.value}:
            left += [Stage.PLAN.value, Stage.IMPLEMENT.value, Stage.VERIFY.value]
        elif s.status in (T.IMPLEMENTING.value, T.CHANGES_REQUESTED.value, T.FAILED.value):
            left += [Stage.IMPLEMENT.value, Stage.VERIFY.value]
        elif s.status == T.VERIFYING.value:
            left.append(Stage.VERIFY.value)
    return left


def estimate(session, task, made: list, *, placement: str, gates_left: int,  # noqa: ANN001
             level: str) -> dict[str, Any]:
    """``FactoryEta`` for ``task`` (a complex task) and its steps ``made``."""
    out: dict[str, Any] = {"basis": "no_history", "gates_left": gates_left}
    try:
        past = history(session, task.workspace_id)
    except Exception:  # noqa: BLE001 — no estimate is better than no overview
        session.rollback()
        return out
    steps_typical = int(statistics.median(past["steps"])) if past["steps"] else DEFAULT_STEPS
    left = _runs_left(task, made, steps_typical)
    low = high = 0.0
    for stage in left:
        # A VERIFY run is always the server's; the other stages run where the task does.
        where = "server" if stage == Stage.VERIFY.value else placement
        times = _times(past, stage, where)
        if len(times) < MIN_SAMPLES:
            return out
        low += _quantile(times, 0.5)
        high += _quantile(times, 0.8)
    out.update(basis="history", low_hours=round(low, 2), high_hours=round(max(high, low), 2))
    if level != "L2" and gates_left and len(past["waits"]) >= MIN_SAMPLES:
        out["people_hours"] = round(statistics.median(past["waits"]) * gates_left, 2)
    elif level == "L2" or not gates_left:
        out["people_hours"] = 0.0
    return out


__all__ = ["DEFAULT_STEPS", "HISTORY_DAYS", "MIN_SAMPLES", "estimate", "history"]
