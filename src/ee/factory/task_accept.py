# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A member takes a tracker task that waits for one (design §15.3, §17.10 item 2).

    POST /api/factory/tasks/{task_id}/accept   {"sha256": "<the held-back text's>"}

A tracker task waits in ``needs_triage`` when the tracker did not say who
handed the issue to the bot (a poll), and in ``awaiting_task_approval`` when
its description is not by a linked member. Its ``held_back`` artifact holds
the text no agent has read: each fragment with its author and content hash.

The caller has factory access and the review permission on every repository
of the task, as for a task typed in by hand. They name the held-back text they
were shown by its sha256; if the tracker changed it since, the answer is 409
and they read it again. Taking the task:

  * approves exactly those fragments, pinned by their hashes
    (``approved_fragments``): a fragment edited later is held back again;
  * adds the approved text to a new version of the brief;
  * makes the caller the one who answers for a task nobody did;
  * moves the task to ``new``, where the pipeline starts it.

Audited as ``factory.task_accepted``.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.api.deps import client_ip, get_users
from src.api.routers.factory import (
    Caller,
    Visible,
    _People,
    _session,
    _task_or_404,
    require_factory_access,
    task_out,
    uuid_or_404,
)
from src.factory.states import TaskStatus as T
from src.users import UserStore

router = APIRouter(prefix="/api/factory", tags=["factory"])

WAITING = (T.NEEDS_TRIAGE.value, T.AWAITING_TASK_APPROVAL.value)


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _conflict(detail: str, code: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": detail, "code": code})


def _latest(session, task_id: str, kind: str):  # noqa: ANN001, ANN202
    from src.db.models import FactoryArtifact

    return session.scalars(sa.select(FactoryArtifact).where(
        FactoryArtifact.task_id == task_id, FactoryArtifact.kind == kind)
        .order_by(FactoryArtifact.version.desc())).first()


def brief_with(old: str, held: list[dict[str, Any]], limit: int) -> str:
    """The brief with the approved text: a held description first, the
    members' text as it was, then the approved comments."""
    first = [str(h.get("text") or "").strip() for h in held if h.get("kind") == "description"]
    rest = [str(h.get("text") or "").strip() for h in held if h.get("kind") != "description"]
    parts = [p for p in (*first, old.strip(), *rest) if p]
    return "\n\n".join(parts)[:limit]


@router.post("/tasks/{task_id}/accept")
def accept_task(
    task_id: str,
    payload: AcceptIn,
    request: Request,
    caller: Caller = Depends(require_factory_access),
    users: UserStore = Depends(get_users),
) -> Any:
    from src.db.models import FactoryArtifact, FactoryTask
    from src.ee.factory import pipeline, triggers, winddown
    from src.ee.factory.gates import require_review
    from src.factory.transitions import transition
    from src.security.audit import record_action

    task_id = uuid_or_404(task_id, "No such task")
    ws = caller.workspace_id
    with _session() as s:
        task = _task_or_404(s, ws, task_id)
        if not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such task")
        slugs = list(task.repo_slugs or [])
    require_review(caller, slugs)
    with _session() as s:
        stopped = winddown.refusal(s, ws)
    if stopped is not None:
        return _conflict(f"No task starts: {stopped}.", "factory_stopped")

    with _session() as s:
        task = _task_or_404(s, ws, task_id)
        if task.status not in WAITING:
            return _conflict("This task is not waiting for a member.", "not_waiting")
        held_row = _latest(s, task.id, "held_back")
        if held_row is None or held_row.sha256 != payload.sha256:
            return _conflict("The issue's text changed since it was shown; read it again.",
                             "held_back_changed")
        held = [h for h in json.loads(held_row.content or "[]") if isinstance(h, dict)]
        approved = dict(task.approved_fragments or {})
        for h in held:
            approved[str(h.get("id") or "")] = str(h.get("hash") or "")
        brief_row = _latest(s, task.id, "brief")
        old = brief_row.content if brief_row is not None else ""
        brief = brief_with(old, held, triggers.MAX_BRIEF)
        if brief and brief != old:
            s.add(FactoryArtifact(
                id=str(uuid.uuid4()), workspace_id=ws, task_id=task.id, kind="brief",
                version=(brief_row.version + 1) if brief_row is not None else 1, content=brief,
                sha256=hashlib.sha256(brief.encode("utf-8")).hexdigest(),
                author=f"user:{caller.user.id}"))
        before = task.status
        accountable = task.accountable_user_id or caller.user.id
        if not transition(s, FactoryTask, task.id, expected=before, target=T.NEW,
                          values={"approved_fragments": approved, "status_reason": "",
                                  "accountable_user_id": accountable}):
            s.rollback()
            return _conflict("This task is not waiting for a member.", "not_waiting")
        s.commit()
    record_action(
        action="factory.task_accepted", actor=caller.user.email, actor_id=caller.user.id,
        workspace_id=ws, target=f"task:{task_id}", ip=client_ip(request),
        detail={"from": before, "fragments": len(held), "held_back_sha256": payload.sha256,
                "accountable_user_id": accountable})
    pipeline.kick()
    with _session() as s:
        return task_out(_task_or_404(s, ws, task_id), None, _People(users))


__all__ = ["AcceptIn", "accept_task", "brief_with", "router"]
