# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A complex task's own view, and the complex tasks of the overview
(docs/factory-complex-tasks.md §6, web/lib/factory-complex.ts).

    GET /api/factory/tasks/{id}/complex   ComplexTaskDetail; 404 for a task that
                                          is not complex, or one the caller may
                                          not read
    GET /api/factory/overview             (the AGPL route) gains ``complex``, the
                                          workspace's complex tasks the caller may
                                          read, and ``autonomy``, the policy's level
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException

from src.api.deps import get_users
from src.api.routers import factory as reads
from src.api.routers.factory import (
    Caller,
    Visible,
    _People,
    _session,
    _task_or_404,
    latest_runs,
    require_factory_access,
    task_out,
    uuid_or_404,
)
from src.ee.factory import complex as cx
from src.ee.factory import policy as policies
from src.users import UserStore

router = APIRouter(prefix="/api/factory", tags=["factory"])


@router.get("/tasks/{task_id}/complex")
def get_complex(task_id: str, caller: Caller = Depends(require_factory_access),
                users: UserStore = Depends(get_users)) -> dict[str, Any]:
    task_id = uuid_or_404(task_id, "No such task")
    with _session() as s:
        task = _task_or_404(s, caller.workspace_id, task_id)
        if not cx.is_complex(task) or not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such complex task")
        return cx.detail(s, task, people=_People(users), task_out=task_out,
                         latest_runs=latest_runs)


def _overview(session, caller, tasks: list, runs: list, body: dict[str, Any]) -> None:  # noqa: ANN001
    from src.db.models import FactoryTask

    ws = caller.workspace_id
    body["autonomy"] = policies.for_workspace(session, ws).autonomy
    seen = Visible(session, caller)
    roots = [t for t in session.scalars(sa.select(FactoryTask).where(
        FactoryTask.workspace_id == ws, FactoryTask.size_class == cx.COMPLEX,
        FactoryTask.parent_id.is_(None)).order_by(FactoryTask.updated_at.desc())
        .limit(reads.OVERVIEW_TASKS)) if seen.all_of(t.repo_slugs)]
    people = _People(_users())
    body["complex"] = [cx.summary(session, t, people=people) for t in roots]
    by_id = {t.id: t for t in tasks}
    for item in (*body.get("needs_you", []), *body.get("blocked", [])):
        if item.get("task_id") in by_id:
            item["hard_stop"] = cx.hard_stop_of(session, by_id[item["task_id"]])
    from src.factory import autonomy

    for item in (*body.get("needs_you", []), *body.get("running", []),
                 *body.get("blocked", [])):
        if item.get("task_id") in by_id:
            level = autonomy.of(session, by_id[item["task_id"]])
            item["autonomy"], item["autonomy_source"] = level.level, level.source


def _users() -> UserStore:
    return get_users()


def _task_blockers(session, caller, task, body: dict[str, Any]) -> None:  # noqa: ANN001
    """A task's page: its open blockers, each with what to do (``owner.action``).
    A step's are those it raised; a plain task's are all of its own."""
    from src.ee.factory import artefacts

    root = artefacts.root_of(session, task)
    rows = artefacts.of(session, root.id, kind="blocker", open_only=True)
    if root.id != task.id:
        rows = [r for r in rows if r.step_id == task.id or f":{task.id}:" in f":{r.dedup_key}:"]
    body["blockers"] = [artefacts.artefact_out(r) for r in rows]


reads.OVERVIEW_HOOKS[:] = [h for h in reads.OVERVIEW_HOOKS
                           if getattr(h, "__name__", "") != "_overview"] + [_overview]
reads.TASK_HOOKS[:] = [h for h in reads.TASK_HOOKS
                       if getattr(h, "__name__", "") != "_task_blockers"] + [_task_blockers]

__all__ = ["router"]
