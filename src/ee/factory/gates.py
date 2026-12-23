# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A person's decisions at the factory's gates (design §4.1, §17.8, §17.9).

    POST /api/factory/tasks/{id}/plan/approve      {sha256, allowed_paths?}
    POST /api/factory/tasks/{id}/plan/reject       {sha256, reason?, comments?}  another plan
                                                   (comments: [{quote, line?, text}], one batch)
    POST /api/factory/tasks/{id}/spec/approve      {sha256}  a complex task's spec and its
                                                   ADRs (src/ee/factory/complex.py)
    POST /api/factory/tasks/{id}/spec/reject       {sha256, reason?, comments?}  another spec
    POST /api/factory/tasks/{id}/answers           {sha256, answers}  the clarify run's questions
    POST /api/factory/tasks/{id}/edit              {title?, description?}  a manual task's text;
                                                   from the plan's gate on, the plan goes back
                                                   (a path of its own: the reads' GET of the
                                                   task is AGPL, in another router)
    POST /api/factory/tasks/{id}/patches/approve   {sha256, files_not_shown?}  the protected paths
    POST /api/factory/tasks/{id}/patches/reject    {sha256, reason}   the task is cancelled
    POST /api/factory/tasks/{id}/diff/approve      {sha256, files_not_shown?}  the branch and the PR
    POST /api/factory/tasks/{id}/diff/reject       {sha256, reason}   the task is cancelled
    POST /api/factory/tasks/{id}/diff/send-back    {sha256, reason}   the implementation starts
                                                   afresh from the sent-back series, told why
    POST /api/factory/tasks/{id}/request-changes   {sha256, text, comments?}  on an open PR: a
                                                   new commit on its head, on its branch
                                                   (comments: [{path, line?, text}])
    POST /api/factory/tasks/{id}/retry             {from?: "start" | "implement"}  a failed
                                                   or cancelled task again, attempts counted
                                                   afresh;
                                                   "implement" keeps the approved plan;
                                                   402 for a step whose complex task's
                                                   money limit refuses the next run
    POST /api/factory/tasks/{id}/placement         {placement: "local" | "server"}  where the
                                                   task's next runs work: "local" is the
                                                   caller's own machine, through their own
                                                   runner and subscription

For a signed-in person with factory access in the active workspace and the
``review`` or ``admin`` permission on every repository of the task (design
§9.4: what follows is pushed and opened with the workspace's token, so it
takes what pushing it would take). A task they may not read is a 404, as on
the reads; one they may read and not review is a 403. A runner's token is not
a person and opens none of these. Each decision names the sha256 of exactly
what was shown (the artifact on ``GET /api/factory/tasks/{id}``); anything
else is a 409. An artifact that does not show every file's diff in full names
those files (``files_not_shown``), and its approval must name exactly them, or
it is a 422. Each is audited (src/ee/factory/pipeline.py). An approval of the
protected paths or of the diff pushes and opens the PR in the request, so it
answers when that is done.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.api.deps import client_ip, get_users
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
from src.api.validators import StorableText
from src.ee.factory import clarify, pipeline
from src.ee.factory import complex as complex_tasks
from src.ee.factory.clarify import MAX_ANSWER, MAX_QUESTIONS
from src.factory.protocol import MAX_PLAN_COMMENTS
from src.users import UserStore

router = APIRouter(prefix="/api/factory", tags=["factory"])

Sha256 = Field(pattern=r"^[0-9a-f]{64}$")


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str = Sha256


class SeenDecision(Decision):
    #: Exactly the artifact's ``files_not_shown``, when it has any: the person
    #: approves those files without having read their diff in Celmis.
    files_not_shown: list[StorableText] | None = Field(default=None, max_length=10_000)


class PlanApproval(Decision):
    #: The files the implementation may change, when the person sets them
    #: instead of the plan's own list.
    allowed_paths: list[StorableText] | None = Field(default=None, max_length=pipeline.MAX_PATHS)


class Rejection(Decision):
    reason: StorableText = Field(min_length=1, max_length=2000)


class PlanCommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: The text of the plan line the comment is on, and its number (from 1).
    quote: StorableText = Field(default="", max_length=4000)
    line: int | None = Field(default=None, ge=1, le=100_000)
    text: StorableText = Field(min_length=1, max_length=4000)


class PlanRejection(Decision):
    reason: StorableText = Field(default="", max_length=2000)
    comments: list[PlanCommentIn] = Field(default_factory=list, max_length=MAX_PLAN_COMMENTS)


class Answers(Decision):
    answers: list[StorableText] = Field(min_length=1, max_length=MAX_QUESTIONS)

    @field_validator("answers")
    @classmethod
    def _short(cls, v: list[str]) -> list[str]:
        if any(len(a) > MAX_ANSWER for a in v):
            raise ValueError(f"an answer is at most {MAX_ANSWER} characters")
        return v


class TaskEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StorableText | None = Field(default=None, max_length=300)
    description: StorableText | None = Field(default=None, max_length=20000)


class FileCommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: StorableText = Field(default="", max_length=500)
    line: int | None = Field(default=None, ge=1, le=10_000_000)
    text: StorableText = Field(min_length=1, max_length=4000)


class ChangesRequest(Decision):
    text: StorableText = Field(min_length=1, max_length=4000)
    comments: list[FileCommentIn] = Field(default_factory=list, max_length=MAX_PLAN_COMMENTS)

    @field_validator("text")
    @classmethod
    def _said(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("say what to change")
        return v


class RetryIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: Literal["start", "implement"] = Field(default="start", alias="from")


class PlacementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    placement: Literal["local", "server"]


REVIEW_NEEDED = ("Deciding at a factory gate takes the review or admin permission on every "
                 "repository of the task")


def require_review(caller: Caller, slugs) -> None:  # noqa: ANN001
    """The caller may review (or administer) every one of ``slugs``, as
    src/api/deps.py ``enforce_repo_permission`` reads it; else 403, or 404 for
    a repository they cannot even read. From a route's worker thread."""
    from anyio import from_thread

    from src.api.deps import enforce_repo_permission

    for slug in sorted(set(slugs or [])):
        try:
            from_thread.run(enforce_repo_permission, slug, caller.user, "review",
                            caller.workspace_id)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(status_code=404, detail="No such task") from None
            raise HTTPException(status_code=403, detail=REVIEW_NEEDED) from None


def _decide(task_id: str, caller: Caller, users: UserStore, act) -> dict[str, Any]:  # noqa: ANN001
    task_id = uuid_or_404(task_id, "No such task")
    with _session() as s:
        task = _task_or_404(s, caller.workspace_id, task_id)
        if not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such task")
        require_review(caller, task.repo_slugs)
        try:
            act(s, task)
        except pipeline.GateRefused as exc:
            s.rollback()
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
        s.expire_all()
        task = _task_or_404(s, caller.workspace_id, task_id)
        latest = latest_runs(s, caller.workspace_id, [task.id]).get(task.id)
        return task_out(task, latest, _People(users))


@router.post("/tasks/{task_id}/plan/approve")
def approve_plan(task_id: str, payload: PlanApproval, request: Request,
                 caller: Caller = Depends(require_factory_access),
                 users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.approve_plan(
        s, t, user=caller.user, sha256=payload.sha256,
        allowed_paths=list(payload.allowed_paths) if payload.allowed_paths else None,
        ip=client_ip(request)))


@router.post("/tasks/{task_id}/plan/reject")
def reject_plan(task_id: str, payload: PlanRejection, request: Request,
                caller: Caller = Depends(require_factory_access),
                users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.reject_plan(
        s, t, user=caller.user, sha256=payload.sha256, reason=payload.reason,
        comments=[c.model_dump() for c in payload.comments], ip=client_ip(request)))


@router.post("/tasks/{task_id}/spec/approve")
def approve_spec(task_id: str, payload: Decision, request: Request,
                 caller: Caller = Depends(require_factory_access),
                 users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: complex_tasks.approve_spec(
        s, t, user=caller.user, sha256=payload.sha256, ip=client_ip(request)))


@router.post("/tasks/{task_id}/spec/reject")
def reject_spec(task_id: str, payload: PlanRejection, request: Request,
                caller: Caller = Depends(require_factory_access),
                users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: complex_tasks.reject_spec(
        s, t, user=caller.user, sha256=payload.sha256, reason=payload.reason,
        comments=[c.model_dump() for c in payload.comments], ip=client_ip(request)))


@router.post("/tasks/{task_id}/answers")
def answer_questions(task_id: str, payload: Answers, request: Request,
                     caller: Caller = Depends(require_factory_access),
                     users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: clarify.answer(
        s, t, user=caller.user, sha256=payload.sha256, answers=list(payload.answers),
        ip=client_ip(request)))


@router.post("/tasks/{task_id}/edit")
def edit_task(task_id: str, payload: TaskEdit, request: Request,
              caller: Caller = Depends(require_factory_access),
              users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.edit_task(
        s, t, user=caller.user, title=payload.title, description=payload.description,
        ip=client_ip(request)))


@router.post("/tasks/{task_id}/patches/approve")
def approve_patches(task_id: str, payload: SeenDecision, request: Request,
                    caller: Caller = Depends(require_factory_access),
                    users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.approve_protected(
        s, t, user=caller.user, sha256=payload.sha256,
        files_not_shown=list(payload.files_not_shown or []), ip=client_ip(request)))


@router.post("/tasks/{task_id}/patches/reject")
def reject_patches(task_id: str, payload: Rejection, request: Request,
                   caller: Caller = Depends(require_factory_access),
                   users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.reject(
        s, t, user=caller.user, gate="protected", sha256=payload.sha256,
        reason=payload.reason, ip=client_ip(request)))


@router.post("/tasks/{task_id}/diff/approve")
def approve_diff(task_id: str, payload: SeenDecision, request: Request,
                 caller: Caller = Depends(require_factory_access),
                 users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.approve_diff(
        s, t, user=caller.user, sha256=payload.sha256,
        files_not_shown=list(payload.files_not_shown or []), ip=client_ip(request)))


@router.post("/tasks/{task_id}/diff/reject")
def reject_diff(task_id: str, payload: Rejection, request: Request,
                caller: Caller = Depends(require_factory_access),
                users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.reject(
        s, t, user=caller.user, gate="diff", sha256=payload.sha256, reason=payload.reason,
        ip=client_ip(request)))


@router.post("/tasks/{task_id}/diff/send-back")
def send_back_diff(task_id: str, payload: Rejection, request: Request,
                   caller: Caller = Depends(require_factory_access),
                   users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.send_back(
        s, t, user=caller.user, sha256=payload.sha256, reason=payload.reason,
        ip=client_ip(request)))


@router.post("/tasks/{task_id}/request-changes")
def request_changes(task_id: str, payload: ChangesRequest, request: Request,
                    caller: Caller = Depends(require_factory_access),
                    users: UserStore = Depends(get_users)) -> dict[str, Any]:
    return _decide(task_id, caller, users, lambda s, t: pipeline.request_changes(
        s, t, user=caller.user, sha256=payload.sha256, text=payload.text,
        comments=[c.model_dump() for c in payload.comments], ip=client_ip(request)))


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, request: Request, payload: RetryIn | None = None,
               caller: Caller = Depends(require_factory_access),
               users: UserStore = Depends(get_users)) -> dict[str, Any]:
    chosen = payload.from_ if payload is not None else "start"
    return _decide(task_id, caller, users, lambda s, t: pipeline.retry(
        s, t, user=caller.user, from_=chosen, ip=client_ip(request)))


@router.post("/tasks/{task_id}/placement")
def set_placement(task_id: str, payload: PlacementIn, request: Request,
                  caller: Caller = Depends(require_factory_access),
                  users: UserStore = Depends(get_users)) -> dict[str, Any]:
    """"Start on my machine" (``local``) or back to the server (``server``)."""
    return _decide(task_id, caller, users, lambda s, t: pipeline.set_placement(
        s, t, user=caller.user, placement=payload.placement, ip=client_ip(request)))


__all__ = ["REVIEW_NEEDED", "require_review", "router"]
