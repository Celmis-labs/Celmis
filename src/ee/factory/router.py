# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Software Factory, the licensed routes: a task typed in by hand, and who may use it.

    POST   /api/factory/tasks              create a manual task (trial limits apply; review
                                           or admin on each repository); the pipeline then
                                           makes its clarify or plan run. ``autonomy``: "L1"
                                           or "L2" instead of the workspace's level (who may
                                           change the policy)
    POST   /api/factory/tasks/{id}/autonomy  {"autonomy": "L1" | "L2" | null}: the task's own
                                           level, or back to the workspace's (null); a step
                                           has its complex task's (src/factory/autonomy.py)
    GET    /api/factory/access             the workspace's people and who has access
    PUT    /api/factory/access/{user_id}   give a person access
    DELETE /api/factory/access/{user_id}   take it away (their runners and open runs end)

Mounted by ``src.ee.mount_enterprise`` while the licence grants ``factory``, and
asked about the licence again on every request (``src.ee._still_licensed``). The
reads are AGPL and stay mounted (``src/api/routers/factory.py``). Who may: creating
a task needs factory access; the three access routes need the right to give it
(the workspace's owner, or the superadmin: ``src.factory.access.can_grant``), and
an admin, a global admin who is not the superadmin or an editor with a grant has
neither. Each success is audited.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.api.deps import client_ip, get_users
from src.api.routers.factory import (
    Caller,
    Visible,
    _People,
    _session,
    _task_or_404,
    installation_repos,
    iso,
    require_factory_access,
    task_out,
    user_id_or_404,
    uuid_or_404,
)
from src.api.validators import StorableText
from src.ee import installation
from src.ee.factory import entitlement
from src.ee.license import LicenseError
from src.factory import access
from src.users import UserStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/factory", tags=["factory"])

MAX_REPOS = 20


class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # StorableText: no NUL and no lone surrogate, which PostgreSQL cannot store
    # and the 422 body could not encode (src/api/validators.py).
    title: StorableText = Field(min_length=1, max_length=300)
    description: StorableText = Field(default="", max_length=20000)
    repo_slugs: list[StorableText] = Field(min_length=1, max_length=MAX_REPOS)
    #: "complex": specified, decided, split into steps and built step by step
    #: (src/ee/factory/complex.py); "small": one plan, one PR.
    size_class: Literal["small", "complex"] = "small"
    #: The task's own autonomy level instead of the workspace's (its steps
    #: have it too); None, the workspace's.
    autonomy: Literal["L1", "L2"] | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title must not be blank")
        return v

    @field_validator("repo_slugs")
    @classmethod
    def _repos(cls, v: list[str]) -> list[str]:
        slugs = list(dict.fromkeys(s.strip() for s in v))
        if any(not s or len(s) > 300 for s in slugs):
            raise ValueError("a repository slug is empty or too long")
        return slugs


def _trial_limit(detail: str) -> JSONResponse:
    return JSONResponse(status_code=402, content={"detail": detail, "code": "trial_limit"})


def _runtime_license(request: Request):
    from src.ee import runtime

    return runtime(request.app).license


def _readable_repos(session, caller: Caller, slugs: list[str]) -> None:
    """Every slug is a repository of this workspace that the caller may read in
    full; otherwise 422 naming it (the same answer for "not there" and "not yours")."""
    visible = Visible(session, caller).of(slugs)
    for slug in slugs:
        if slug not in visible:
            raise HTTPException(status_code=422, detail=f"No such repository: {slug}")


@router.post("/tasks", status_code=201)
def create_task(
    payload: TaskIn,
    request: Request,
    caller: Caller = Depends(require_factory_access),
    users: UserStore = Depends(get_users),
) -> Any:
    from src.db.models import FactoryArtifact, FactoryTask
    from src.security.audit import record_action

    lic = _runtime_license(request)
    limits = entitlement.limits_of(lic)
    with _session() as s:
        _readable_repos(s, caller, payload.repo_slugs)
    # What the factory then pushes and opens with the workspace's token takes
    # the review or admin permission on each repository (design §9.4).
    from src.ee.factory.gates import require_review

    require_review(caller, payload.repo_slugs)
    if payload.autonomy is not None and not access.can_grant(caller.actor, caller.workspace_id):
        raise HTTPException(status_code=403, detail=AUTONOMY_REFUSED)
    from src.ee.factory import winddown

    with _session() as s:
        stopped = winddown.refusal(s, caller.workspace_id)
    if stopped is not None:
        return JSONResponse(status_code=409, content={
            "detail": f"No new task starts: {stopped}.", "code": "factory_stopped"})
    if limits is not None:
        try:
            installation.observe_clock()
        except LicenseError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from None
    # On a trial the limits, the task and the count are one step under the
    # ledger's lock; two requests cannot both pass a limit one of them uses up.
    try:
        gate = installation.locked_trial() if limits is not None else contextlib.nullcontext(None)
        with gate as ledger:
            if limits is not None:
                if ledger is None:
                    return _trial_limit("This trial is not recorded on this installation.")
                tasks_limit, repos_limit = limits.get("tasks"), limits.get("repos")
                if tasks_limit is not None and ledger.used >= tasks_limit:
                    return _trial_limit(f"The trial covers {tasks_limit} tasks, and they are used.")
                if repos_limit is not None:
                    with _session() as s:
                        used_repos = installation_repos(s)
                    if len(used_repos | set(payload.repo_slugs)) > repos_limit:
                        return _trial_limit(f"The trial covers {repos_limit} "
                                            f"repositor{'y' if repos_limit == 1 else 'ies'}.")
            with _session() as s:
                task = FactoryTask(
                    id=str(uuid.uuid4()), workspace_id=caller.workspace_id, source="manual",
                    site="", external_id=str(uuid.uuid4()), title=payload.title, status="new",
                    accountable_user_id=caller.user.id, repo_slugs=list(payload.repo_slugs),
                    size_class=payload.size_class)
                s.add(task)
                s.flush()
                if payload.description.strip():
                    s.add(FactoryArtifact(
                        id=str(uuid.uuid4()), workspace_id=caller.workspace_id, task_id=task.id,
                        kind="brief", version=1, content=payload.description,
                        sha256=hashlib.sha256(payload.description.encode()).hexdigest(),
                        author=f"user:{caller.user.id}"))
                task_id = task.id
                if payload.autonomy is not None:
                    _autonomy_set(s, task, payload.autonomy, caller)
                # Counted before the commit: if either fails, neither stands.
                if ledger is not None:
                    ledger.count_one()
                s.commit()
            # The task exists from here on, so it is audited whatever follows.
            record_action(
                action="factory.task_created", actor=caller.user.email, actor_id=caller.user.id,
                workspace_id=caller.workspace_id, target=f"task:{task_id}",
                ip=client_ip(request),
                detail={"source": "manual", "repo_slugs": list(payload.repo_slugs),
                        "trial": limits is not None, "autonomy": payload.autonomy})
    except LicenseError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    # The pipeline's worker makes the plan run (src/ee/factory/pipeline.py):
    # it fetches the code, which is no work for this request.
    from src.ee.factory import pipeline

    pipeline.kick()
    with _session() as s:
        return task_out(_task_or_404(s, caller.workspace_id, task_id), None, _People(users))


# ─── a task's own autonomy level ─────────────────────────────────────

AUTONOMY_REFUSED = ("Only who may change the factory's policy (the workspace owner) gives a "
                    "task its own autonomy level")


class AutonomyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    autonomy: Literal["L1", "L2"] | None


def _autonomy_set(session, task, level: str | None, caller: Caller) -> dict[str, Any]:  # noqa: ANN001
    """One version of the task's ``autonomy`` artifact: the level it is held
    to from its next decision on, and the one it had before."""
    from src.ee.factory import pipeline
    from src.factory import autonomy

    before = autonomy.of(session, task)
    pipeline._add_artifact(
        session, task, autonomy.KIND, level or "",
        {"autonomy": level, "before": {"level": before.level, "source": before.source}},
        author=f"user:{caller.user.id}")
    return {"from": before.level, "from_source": before.source, "to": level}


@router.post("/tasks/{task_id}/autonomy")
def set_task_autonomy(
    task_id: str,
    payload: AutonomyIn,
    request: Request,
    caller: Caller = Depends(require_factory_access),
    users: UserStore = Depends(get_users),
) -> Any:
    """The task's own autonomy level, or back to the workspace's: it holds
    from the task's next gate or decision (a run under way goes on as it
    was; a gate already waiting waits for a person). The hard stops hold at
    every level."""
    from src.api.routers.factory import get_task, may_set_autonomy
    from src.ee.factory import pipeline
    from src.factory import autonomy
    from src.security.audit import record_action

    task_id = uuid_or_404(task_id, "No such task")
    with _session() as s:
        task = _task_or_404(s, caller.workspace_id, task_id)
        if not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such task")
        if not access.can_grant(caller.actor, caller.workspace_id):
            raise HTTPException(status_code=403, detail=AUTONOMY_REFUSED)
        if task.parent_id:
            raise HTTPException(status_code=409, detail="A step is held to its complex task's "
                                                        "autonomy level; change that one")
        if not may_set_autonomy(caller, task):
            raise HTTPException(status_code=409, detail=f"The task is {task.status}")
        changed = None
        if autonomy.own(s, task.id) != payload.autonomy:
            changed = _autonomy_set(s, task, payload.autonomy, caller)
            s.commit()
    if changed is not None:
        record_action(
            action="factory.task_autonomy_set", actor=caller.user.email,
            actor_id=caller.user.id, workspace_id=caller.workspace_id, target=f"task:{task_id}",
            ip=client_ip(request), detail=changed)
        pipeline.kick()
    return get_task(task_id, caller, users)


# ─── who may use the factory ─────────────────────────────────────────


def require_grantor(caller: Caller = Depends(require_factory_access)) -> Caller:
    if not access.can_grant(caller.actor, caller.workspace_id):
        raise HTTPException(status_code=403,
                            detail="Only the workspace owner gives or takes factory access")
    return caller


@router.get("/access")
def list_access(
    caller: Caller = Depends(require_grantor),
    users: UserStore = Depends(get_users),
) -> dict[str, Any]:
    from src.db.models import FactoryAccess, WorkspaceMember

    ws = caller.workspace_id
    people = _People(users)
    out: list[dict[str, Any]] = []
    with _session() as s:
        members = s.scalars(sa.select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == ws)).all()
        grants = {g.user_id: g for g in s.scalars(sa.select(FactoryAccess).where(
            FactoryAccess.workspace_id == ws))}
        for m in members:
            u = users.get_by_id(m.user_id)
            if u is None:
                continue
            granted = access.is_granted(s, ws, m.user_id)
            has = access.has_access(access.actor_for(s, u, ws), granted=granted)
            row = grants.get(m.user_id) if granted else None
            out.append({
                "id": u.id, "name": u.name or u.email, "email": u.email, "role": m.role,
                "has_access": has,
                "granted_by": people.get(row.granted_by) if row else None,
                "granted_at": iso(row.granted_at) if row else None,
            })
    out.sort(key=lambda p: (p["name"].lower(), p["id"]))
    return {"people": out}


_NOT_A_MEMBER = "No such member of this workspace"


def _member_or_404(session: Any, workspace_id: str, user_id: str) -> Any:
    """The path's person as a member of this workspace, or 404 (PUT and DELETE
    alike). The id is checked first, so junk never reaches the query."""
    from src.db.models import WorkspaceMember

    member = session.get(WorkspaceMember, (workspace_id, user_id_or_404(user_id)))
    if member is None:
        raise HTTPException(status_code=404, detail=_NOT_A_MEMBER)
    return member


@router.put("/access/{user_id}", status_code=204)
def grant_access(user_id: str, request: Request,
                 caller: Caller = Depends(require_grantor),
                 users: UserStore = Depends(get_users)) -> Response:
    """Idempotent. A member who has access already (a live grant, the workspace's
    owner, the superadmin) is left as they are: no row is written, a grant keeps
    who gave it and when, and nothing is audited."""
    with _session() as s:
        _member_or_404(s, caller.workspace_id, user_id)
        target = users.get_by_id(user_id)
        if target is not None and access.user_has_access(s, target, caller.workspace_id):
            return Response(status_code=204)
        try:
            change = access.grant(s, actor=caller.actor, workspace_id=caller.workspace_id,
                                  user_id=user_id)
            s.commit()
        except access.AccessDenied as exc:
            s.rollback()
            raise HTTPException(status_code=403, detail=str(exc)) from None
        except ValueError:
            s.rollback()
            raise HTTPException(status_code=404, detail=_NOT_A_MEMBER) from None
    access.record_access_changes([change], actor=caller.user.email, ip=client_ip(request))
    return Response(status_code=204)


@router.delete("/access/{user_id}", status_code=204)
def revoke_access(user_id: str, request: Request,
                  caller: Caller = Depends(require_grantor)) -> Response:
    """404 for a person who is not a member, as PUT answers. 204 for a member,
    whether or not there was a grant to take; only a real change is audited."""
    with _session() as s:
        _member_or_404(s, caller.workspace_id, user_id)
        try:
            change = access.revoke(s, actor=caller.actor, workspace_id=caller.workspace_id,
                                   user_id=user_id)
            s.commit()
        except access.AccessDenied as exc:
            s.rollback()
            raise HTTPException(status_code=403, detail=str(exc)) from None
    access.record_access_changes([change], actor=caller.user.email, ip=client_ip(request))
    return Response(status_code=204)


__all__ = ["router"]
