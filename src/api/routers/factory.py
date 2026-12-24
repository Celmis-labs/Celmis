"""Software Factory, the reads: what the page lists and shows (design §11.1, §16.7).

    GET /api/factory/status          what the licence allows, whether the workspace's factory
                                     is switched off, and what the caller may do here
    GET /api/factory/tasks           the workspace's tasks, newest change first
    GET /api/factory/tasks/{id}      one task with its artifacts, approvals, runs (each with
                                     its evidence), its spending against its limit and
                                     whether the caller may decide at its gates
    GET /api/factory/runs/{id}       one run with its evidence

The shapes are the contract in docs/handoff/factory-api-v1.md. Everything that
creates work or gives access (``POST /tasks``, ``/access``) is Enterprise and
lives in ``src/ee/factory``; this module imports nothing from ``src.ee`` and is
always mounted, so a lapsed licence leaves what exists readable.

Who may: every route but ``/status`` answers 403 to a person without factory
access in the active workspace (``src.factory.access.user_has_access``: a grant,
the workspace's owner, or the superadmin; a role such as admin is not access).
A task or run of another workspace is 404, never 403, and is looked up with the
workspace in the WHERE clause. A lease hash, a runner's token hash and a
tracker snapshot are not columns this module ever selects into a response.

``/status`` learns the licence from ``app.state.celmis_factory_entitlement``, a
callable the Enterprise package leaves there (nothing is imported from it);
without one the answer is "not licensed".
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from src.api.deps import current_workspace_id, get_current_user, get_users
from src.api.validators import StorableText
from src.factory import access, autonomy
from src.factory.states import Attention, RunStatus, TaskStatus, attention
from src.users import User, UserStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factory", tags=["factory"])

#: Where the Enterprise package leaves what the licence allows (a zero-argument
#: callable returning a dict; see ``src/ee/factory/entitlement.py``).
ENTITLEMENT_ATTR = "celmis_factory_entitlement"

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

#: The page's words for ``src.factory.states.Attention``. ``queued`` is the
#: API's split of WORKING (see :func:`attention_word`).
_ATTENTION = {
    Attention.WAITING_ON_ME: "needs_you",
    Attention.WORKING: "running",
    Attention.READY_FOR_REVIEW: "waiting",
    Attention.FAILED: "failed",
    Attention.DONE: "done",
}


def _session() -> Session:
    from src.access.resolver import _sync_engine

    return Session(_sync_engine())


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


# ─── ids in a path ───────────────────────────────────────────────────

#: What a user id looks like: a UUID, or one of the platform accounts' fixed ids
#: (``master-admin``, ``default``). Not every user id is a UUID, so the user id
#: is held to the characters user ids are made of rather than to a UUID.
_USER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def uuid_or_404(value: str, detail: str) -> str:
    """The canonical spelling of a task's or a run's id, or the same 404 an
    unknown id gets. Checked before the id reaches a query: a NUL byte or other
    junk in the path made PostgreSQL refuse the statement, and the request
    ended in a bare 500."""
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=404, detail=detail) from None


def user_id_or_404(value: str) -> str:
    """A path's user id, or the 404 a person who is not a member gets."""
    if not _USER_ID.fullmatch(value or ""):
        raise HTTPException(status_code=404, detail="No such member of this workspace")
    return value


# ─── who is asking ───────────────────────────────────────────────────


@dataclass(frozen=True)
class Caller:
    user: User
    workspace_id: str
    actor: access.Actor


def caller_of(user: User, workspace_id: str) -> Caller:
    with _session() as s:
        return Caller(user, workspace_id, access.actor_for(s, user, workspace_id))


def require_factory_access(
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> Caller:
    """403 unless the caller has factory access in the active workspace."""
    with _session() as s:
        actor = access.actor_for(s, user, workspace_id)
        granted = access.is_granted(s, workspace_id, user.id)
    if not access.has_access(actor, granted=granted):
        raise HTTPException(status_code=403, detail="You do not have access to the Software "
                            "Factory in this workspace. Ask an owner of the workspace for it.")
    return Caller(user, workspace_id, actor)


def entitlement(request: Request) -> dict[str, Any]:
    provider = getattr(request.app.state, ENTITLEMENT_ATTR, None)
    if callable(provider):
        try:
            return dict(provider())
        except Exception:  # noqa: BLE001 - a status page must not 500 on a licence problem
            pass
    return {"licensed": False, "trial": False, "expires_at": None, "ended": False,
            "suspended": None, "limits": None, "tasks_used": 0, "installation_id": None,
            "trial_used": False}


class Visible:
    """Which repositories the caller may read in full, asked once per slug.

    The same rule as everywhere else (``effective_access_sync``): the workspace's
    owners and admins and the superadmin read what they read elsewhere, everybody
    else what a team or the provider grants. A slug that is not registered in the
    workspace is not visible to anybody. One instance per request."""

    def __init__(self, session: Session, caller: Caller) -> None:
        self._session, self._caller, self._known = session, caller, {}

    def of(self, slugs: Any) -> set[str]:
        from src.access.effective import Principal, effective_access_sync

        wanted = {s for s in slugs if s not in self._known}
        if wanted:
            decisions = effective_access_sync(
                self._session,
                Principal(user_id=str(self._caller.user.id),
                          is_admin=bool(getattr(self._caller.user, "is_admin", False))),
                self._caller.workspace_id, sorted(wanted))
            for slug in wanted:
                d = decisions.get(slug)
                self._known[slug] = bool(d is not None and d.code_visible)
        return {s for s in slugs if self._known[s]}

    def all_of(self, slugs: Any) -> bool:
        """Every repository of a task is visible (a task with none, trivially)."""
        slugs = set(slugs or [])
        return self.of(slugs) == slugs


def installation_repos(session: Session) -> set[str]:
    """The distinct repositories every task of the installation names: what a
    trial's repository limit counts."""
    from src.db.models import FactoryTask

    used: set[str] = set()
    for slugs in session.scalars(sa.select(FactoryTask.repo_slugs)):
        used.update(slugs or [])
    return used


# ─── shapes ──────────────────────────────────────────────────────────


class _People:
    """Names for user ids, looked up once per response."""

    def __init__(self, users: UserStore) -> None:
        self._users, self._seen = users, {}

    def get(self, user_id: str | None) -> dict[str, str] | None:
        if not user_id:
            return None
        if user_id not in self._seen:
            u = self._users.get_by_id(user_id)
            self._seen[user_id] = {"id": user_id, "name": (u.name or u.email) if u else ""}
        return self._seen[user_id]


def run_out(run: Any) -> dict[str, Any]:
    return {
        "id": run.id, "task_id": run.task_id, "stage": run.stage, "attempt": run.attempt,
        "status": run.status, "status_reason": run.status_reason,
        "placement": run.placement, "engine": run.engine, "model_source": run.model_source,
        "branch": run.branch, "pr_url": run.pr_url, "agent_session_id": run.agent_session_id,
        "budget_usd": run.budget_usd, "spent_usd": run.spent_usd,
        "tokens_in": run.tokens_in, "tokens_out": run.tokens_out,
        "created_at": iso(run.created_at), "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at), "heartbeat_at": iso(run.heartbeat_at),
    }


def _reviews(detail: dict[str, Any], workspace_id: str) -> dict[str, dict[str, Any]]:
    """The Celmis review of each PR a run opened, read back from its review
    run: how many findings, what it cost, and where to read it. Advice from an
    LLM, never a passed check: there is no outcome here, only what it found.
    A review run of another workspace, or one that is gone, says nothing."""
    from src.api.review_runs import get_review_run_store

    store = get_review_run_store()
    out: dict[str, dict[str, Any]] = {}
    for slug, review_id in sorted((detail.get("review_run_ids") or {}).items()):
        try:
            row = store.get(str(review_id)) if review_id else None
        except Exception:  # noqa: BLE001 — the task stays readable; the review says nothing
            logger.warning("factory_review_unread review=%s", review_id)
            row = None
        if row is None or (row.workspace_id or "default") != workspace_id:
            out[slug] = {"id": None, "finished": False}
            continue
        out[slug] = {"id": row.id, "finished": row.finished_at is not None,
                     "status": row.status, "findings": row.findings_count,
                     "cost_usd": row.cost_usd, "url": f"/reviews/{row.id}"}
    return out


def evidence_out(e: Any) -> dict[str, Any]:
    detail = dict(e.detail or {})
    if e.kind == "review":
        detail["reviews"] = _reviews(detail, e.workspace_id)
    return {"id": e.id, "kind": e.kind, "title": e.title, "outcome": e.outcome,
            "source": e.source, "detail": detail, "created_at": iso(e.created_at)}


def task_budget(runs: list[Any], base: Any | None) -> dict[str, Any]:
    """What the task spent since its latest start (a task started again has its
    budget again) against the limit the pipeline holds it to, as recorded on
    that start (None before its first run was made). Runs on a person's own
    subscription spend no money the limit holds: their CLI's estimate is
    ``subscription_usd``, apart."""
    structured = (base.structured or {}) if base is not None else {}
    first = structured.get("first_attempt") or {}
    this_start = [r for r in runs if r.attempt >= int(first.get(r.stage, 1))]
    spent = sum(float(r.spent_usd or 0) for r in this_start if r.model_source != "subscription")
    on_plan = sum(float(r.spent_usd or 0) for r in this_start if r.model_source == "subscription")
    limit = structured.get("task_cost_limit_usd")
    return {"spent_usd": spent, "limit_usd": float(limit) if limit is not None else None,
            "subscription_usd": on_plan}


def _newest(runs: list[Any]) -> Any | None:
    return max(runs, key=lambda r: (_utc(r.created_at), r.attempt), default=None)


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def attention_word(task_status: str, run_status: str | None, reason: str = "") -> str:
    """The page's group for a task whose latest run is ``run_status``.

    An open PR whose task says why (``reason``: what holds it back from the
    merge, a conflict) waits for a person: ``needs_you``, not ``waiting``.

    ``src.factory.states.attention`` puts a new task with the working ones; the
    page tells them apart. Nothing works on a task until a runner holds its run,
    so a working-group task is ``queued`` while its latest run is missing, has
    not been claimed (pending) or is over (a new task started again), and
    ``running`` only while that run is active."""
    group = attention(task_status, run_status)
    if task_status == TaskStatus.PR_OPEN.value and (reason or "").strip():
        return _ATTENTION[Attention.WAITING_ON_ME]
    if group is Attention.WORKING and (
            run_status == RunStatus.PENDING
            or (TaskStatus(task_status) is TaskStatus.NEW and run_status != RunStatus.ACTIVE)):
        return "queued"
    return _ATTENTION[group]


def _step_out(st: dict[str, Any]) -> dict[str, Any]:
    return {"n": int(st.get("n") or 0), "title": str(st.get("title") or ""),
            "repos": [str(r) for r in st.get("repos") or []],
            "depends_on": [int(d) for d in st.get("depends_on") or []],
            "body": str(st.get("body") or "")}


def artifact_out(a: Any) -> dict[str, Any]:
    """One artifact as a person reads it. With a plan, the file boundary
    Celmis read from it (what its approval lets the implementation change,
    unless the person names another) and its verify commands; with a diff or protected paths, the
    files whose diff the artifact does not show in full."""
    structured = a.structured or {}
    out = {"id": a.id, "kind": a.kind, "version": a.version, "author": a.author,
           "sha256": a.sha256, "created_at": iso(a.created_at), "content": a.content}
    if a.kind == "plan":
        out["allowed_paths"] = [str(p) for p in structured.get("allowed_paths") or []]
        # The commands of its ``## Verify`` section: approving the plan approves
        # them, and Celmis runs them on the applied commit (src/ee/factory/pipeline.py).
        out["verify_commands"] = [str(c) for c in structured.get("verify_commands") or []]
        # A complex task's plan is its steps (src/ee/factory/complex.py).
        out["decompose"] = bool(structured.get("decompose"))
        out["steps"] = [_step_out(st) for st in structured.get("steps") or []
                        if isinstance(st, dict)]
        docs = structured.get("docs_step")
        out["docs_step"] = _step_out(docs) if isinstance(docs, dict) else None
    if a.kind == "spec":
        out["adrs"] = [{"n": int(x.get("n") or 0), "title": str(x.get("title") or ""),
                        "decision": str(x.get("decision") or "")}
                       for x in structured.get("adrs") or [] if isinstance(x, dict)]
    if a.kind == autonomy.KIND:
        # A change of the task's own level: to (None, back to the
        # workspace's) and what it was held to before.
        before = structured.get("before") or {}
        out["autonomy"] = {"to": structured.get("autonomy"), "from": before.get("level"),
                           "from_source": before.get("source")}
    if a.kind in ("diff", "protected"):
        out["files_not_shown"] = [str(p) for p in structured.get("not_shown") or []]
    if a.kind == "diff":
        # Each repository's change as the page draws its head: base → head,
        # the ref it is on, and each file with its status. The text above is
        # what an approval covers; this is the same facts, read from it.
        out["repos"] = [
            {"slug": str(slug), "base_sha": str(r.get("base_sha") or ""),
             "head_sha": str(r.get("head_sha") or ""), "ref": str(r.get("ref") or ""),
             "local": bool(r.get("local")),
             "files": [[str(f[0]), str(f[1])] for f in r.get("files") or [] if len(f) >= 2],
             "outside_plan": [str(p) for p in r.get("outside_plan") or []]}
            for slug, r in sorted((structured.get("repos") or {}).items())
            if isinstance(r, dict)]
    if a.kind == "clarification":
        out["questions"] = [str(q) for q in structured.get("questions") or []]
    if a.kind == "tracker_writeback":
        out["refused"] = bool(structured.get("refused"))
    return out


def _autonomy_out(task: Any) -> dict[str, Any]:
    """The level the task is held to (src/factory/autonomy.py), read in the
    session the task came from; nothing when it came from none."""
    from sqlalchemy.orm import object_session

    try:
        session = object_session(task)
    except sa.exc.NoInspectionAvailable:
        session = None
    if session is None:
        return {}
    found = autonomy.of(session, task)
    return {"autonomy": found.level, "autonomy_source": found.source,
            "autonomy_override": found.override}


def task_out(task: Any, latest: Any | None, people: _People) -> dict[str, Any]:
    return {
        "id": task.id, "source": task.source, "external_key": task.external_key,
        "external_url": task.external_url, "title": task.title, "status": task.status,
        "status_reason": task.status_reason,
        "attention": attention_word(task.status, latest.status if latest else None,
                                    task.status_reason or ""),
        "size_class": task.size_class, "repo_slugs": list(task.repo_slugs or []),
        "parent_id": getattr(task, "parent_id", None),
        "depends_on": list(getattr(task, "depends_on", None) or []),
        "accountable_user": people.get(task.accountable_user_id),
        "created_at": iso(task.created_at), "updated_at": iso(task.updated_at),
        "latest_run": run_out(latest) if latest is not None else None,
        **_autonomy_out(task),
    }


def latest_runs(session: Session, workspace_id: str, task_ids: list[str]) -> dict[str, Any]:
    from src.db.models import FactoryRun

    by_task: dict[str, list[Any]] = {}
    if task_ids:
        for run in session.scalars(sa.select(FactoryRun).where(
                FactoryRun.workspace_id == workspace_id, FactoryRun.task_id.in_(task_ids))):
            by_task.setdefault(run.task_id, []).append(run)
    return {tid: _newest(runs) for tid, runs in by_task.items()}


# ─── routes ──────────────────────────────────────────────────────────


@router.get("/status")
def factory_status(
    request: Request,
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
    users: UserStore = Depends(get_users),
) -> dict[str, Any]:
    """What the licence allows, and whether the caller may use the factory here.
    The one route that answers a person without access: it says whom to ask."""
    from src.db.models import FactoryPolicy, WorkspaceMember

    ent = entitlement(request)
    with _session() as s:
        policy = s.get(FactoryPolicy, workspace_id)
        # The workspace's switch (src/ee/factory/winddown.py, POLICY_KEY).
        off = (policy.policy or {}).get("stopped") if policy is not None else None
        level = autonomy.workspace(s, workspace_id)
        actor = access.actor_for(s, user, workspace_id)
        has = access.has_access(actor, granted=access.is_granted(s, workspace_id, user.id))
        grantors: list[dict[str, str]] = []
        if not has:
            owners = s.scalars(sa.select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.role.in_(sorted(access.FACTORY_GRANTOR_ROLES)))).all()
            grantors = _grantors(users, owners)
    limits = ent.get("limits")
    repos_used: int | None = None
    trial_repos: list[str] = []
    if limits is not None:
        # The trial's repository cap is installation-wide: say how much of it is used,
        # and name only the counted repositories this caller can see here.
        with _session() as s:
            counted = installation_repos(s)
            repos_used = len(counted)
            if has:
                trial_repos = sorted(Visible(s, Caller(user, workspace_id, actor)).of(counted))
    return {
        "licensed": bool(ent.get("licensed")), "trial": bool(ent.get("trial")),
        "expires_at": ent.get("expires_at"), "ended": bool(ent.get("ended")),
        "suspended": ent.get("suspended") or None,
        "limits": limits, "repos_used": repos_used, "trial_repos": trial_repos,
        "tasks_used": int(ent.get("tasks_used") or 0),
        "installation_id": ent.get("installation_id"),
        "trial_used": bool(ent.get("trial_used")),
        "switched_off": ({"by": _People(users).get(str(off.get("by") or "")),
                          "at": off.get("at")} if isinstance(off, dict) else None),
        "has_access": has, "can_grant": access.can_grant(actor, workspace_id),
        "grantors": grantors, "workspace_autonomy": level,
    }


def _grantors(users: UserStore, owner_ids: Any) -> list[dict[str, str]]:
    """Whom a member without access can ask: the workspace's owners, people they
    can reach. The superadmin is named only when the workspace has no other
    owner, so the installation's master account is not shown to every member."""
    from src.users.roles import MASTER_ADMIN_ID, is_superadmin, master_email

    def card(u: User) -> dict[str, str]:
        return {"id": u.id, "name": u.name or u.email, "email": u.email}

    found: dict[str, User] = {}
    for uid in owner_ids:
        u = users.get_by_id(uid)
        if u is not None and u.is_active:
            found[u.id] = u
    owners = sorted((u for u in found.values() if not is_superadmin(u)),
                    key=lambda u: ((u.name or u.email).lower(), u.id))
    if owners:
        return [card(u) for u in owners]
    root = next((u for u in found.values() if is_superadmin(u)), None)
    if root is None:
        email = master_email()
        for u in (users.get_by_id(MASTER_ADMIN_ID), users.get_by_email(email) if email else None):
            if u is not None and is_superadmin(u):
                root = u
                break
    return [card(root)] if root is not None else []


def _encode_cursor(task: Any) -> str:
    raw = f"{_utc(task.updated_at).isoformat()}|{task.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        stamp, task_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        # The id goes into the query: held to a UUID, as a path id is.
        return datetime.fromisoformat(stamp), str(uuid.UUID(task_id))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid cursor") from None


@router.get("/tasks")
def list_tasks(
    status: str | None = Query(default=None),
    repo: StorableText | None = Query(default=None, max_length=300),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: str | None = Query(default=None, max_length=300),
    caller: Caller = Depends(require_factory_access),
    users: UserStore = Depends(get_users),
) -> dict[str, Any]:
    from src.db.models import FactoryTask

    if status is not None and status not in {s.value for s in TaskStatus}:
        raise HTTPException(status_code=422, detail="Unknown status")
    after = _decode_cursor(cursor) if cursor else None
    with _session() as s:
        query = (sa.select(FactoryTask).where(FactoryTask.workspace_id == caller.workspace_id)
                 .order_by(FactoryTask.updated_at.desc(), FactoryTask.id.desc()))
        if status is not None:
            query = query.where(FactoryTask.status == status)
        if after is not None:
            when, task_id = after
            query = query.where(sa.or_(
                FactoryTask.updated_at < when,
                sa.and_(FactoryTask.updated_at == when, FactoryTask.id < task_id)))
        picked: list[Any] = []
        offset = 0
        # A task is listed only when EVERY repository it names is readable by the
        # caller; ?repo=<hidden> is therefore an empty list, like an unknown slug.
        seen = Visible(s, caller)
        # The repository filter is applied here, not in SQL: a JSON array
        # contains-test is not the same on every database this runs on.
        while len(picked) <= limit:
            chunk = s.scalars(query.limit(MAX_LIMIT).offset(offset)).all()
            offset += len(chunk)
            picked += [t for t in chunk
                       if (repo is None or repo in (t.repo_slugs or []))
                       and seen.all_of(t.repo_slugs)]
            if len(chunk) < MAX_LIMIT:
                break
        more = len(picked) > limit
        page = picked[:limit]
        runs = latest_runs(s, caller.workspace_id, [t.id for t in page])
        people = _People(users)
        return {"tasks": [task_out(t, runs.get(t.id), people) for t in page],
                "next_cursor": _encode_cursor(page[-1]) if more else None}


def _task_or_404(session: Session, workspace_id: str, task_id: str) -> Any:
    from src.db.models import FactoryTask

    task = session.scalar(sa.select(FactoryTask).where(
        FactoryTask.id == task_id, FactoryTask.workspace_id == workspace_id))
    if task is None:
        raise HTTPException(status_code=404, detail="No such task")
    return task


def may_review(caller: Caller, slugs: Any) -> bool:
    """The caller holds ``review`` (or ``admin``) on every one of ``slugs``, as
    the gates ask it (src/ee/factory/gates.py): the page offers the gate's
    buttons only then. From a route's worker thread."""
    from anyio import from_thread

    from src.api.deps import enforce_repo_permission

    for slug in sorted(set(slugs or [])):
        try:
            from_thread.run(enforce_repo_permission, slug, caller.user, "review",
                            caller.workspace_id)
        except HTTPException:
            return False
    return True


_WEEK_SECONDS = 7 * 24 * 3600
#: How many of the workspace's newest tasks the overview reads.
OVERVIEW_TASKS = 500


#: What the licensed build adds to the overview (src/ee/factory/complex_routes.py
#: registers its complex tasks here): ``hook(session, caller, tasks, runs, body)``.
OVERVIEW_HOOKS: list[Any] = []
#: What the licensed build adds to a task's page (src/ee/factory/complex_routes.py
#: adds its open blockers): ``hook(session, caller, task, body)``.
TASK_HOOKS: list[Any] = []


def _item(task: Any, what: str, since: str | None, placement: str | None = None,
          titles: dict[str, str] | None = None) -> dict[str, Any]:
    parent = getattr(task, "parent_id", None)
    return {"task_id": task.id, "title": task.title, "parent_id": parent,
            "parent_title": (titles or {}).get(parent) if parent else None,
            "what": what, "hard_stop": None, "placement": placement, "since": since,
            "budget_step": None}


def budget_step(own: list[Any], run: Any) -> int | None:
    """While an implementation goes on from work the ones before it handed
    back at their run budget: how many did, so it is budget step N + 1 of
    one piece of work and not a new attempt (src/ee/factory/pipeline.py
    ``continuations``). None for any other run."""
    from src.factory.model_key import budget_refused

    if run.stage != "implement":
        return None
    earlier = sorted((r for r in own if r.stage == "implement" and r.attempt < run.attempt),
                     key=lambda r: r.attempt)
    steps = 0
    for r in reversed(earlier):
        if not (r.status == RunStatus.ERROR.value and budget_refused(r.status_reason or "")
                and (r.result or {}).get("patches")):
            break
        steps += 1
    return steps + 1 if steps else None


#: A pending server run older than this, while no server runner of the
#: workspace has been heard from in :data:`RUNNER_HEARD_SECONDS`, is blocked
#: (``no_server_runner``): it waits, and runs once a runner is up.
NO_RUNNER_AFTER_SECONDS = 120
#: A runner that is up claims every few seconds, or sends a heartbeat every 30
#: while it works (src/ee/factory/runner_service.py OFFER_FRESH_SECONDS).
RUNNER_HEARD_SECONDS = 300


def _server_runner_heard(session: Any, workspace_id: str) -> list[datetime]:
    """When each live server runner of the workspace was last heard from: its
    last heartbeat, or the last offer its claims wrote."""
    from src.db.models import FactoryRunner

    heard: list[datetime] = []
    for caps, seen in session.execute(sa.select(FactoryRunner.capabilities,
                                                FactoryRunner.last_seen_at).where(
            FactoryRunner.workspace_id == workspace_id,
            FactoryRunner.placement == "server", FactoryRunner.revoked_at.is_(None))):
        times = [seen] if seen is not None else []
        with contextlib.suppress(ValueError):
            times.append(datetime.fromisoformat(str((caps or {}).get("offered_at") or "")))
        if times:
            heard.append(max(_utc(t) for t in times))
    return heard


def overview_out(tasks: list[Any], runs: list[Any], now: datetime,
                 server_runners: list[datetime] | None = None) -> dict[str, Any]:
    """The overview of ``tasks`` (the caller may read each) and their ``runs``
    (web/lib/factory-complex.ts ``FactoryOverview``): what waits for a person
    (``what`` is the task's status, or ``step_failed`` for a failed step of
    an open complex task), what runs now (its stage), what failed
    this week, is a cancelled step of an open complex task, or waits for a
    server runner none of which is up (``blocked``; ``server_runners``, when
    each was last heard from, None for not looked at), and the week's spend
    with a subscription's CLI estimate apart. ``complex`` is null until this
    server has complex tasks."""
    nobody_up = server_runners is not None and not any(
        now.timestamp() - _utc(at).timestamp() <= RUNNER_HEARD_SECONDS for at in server_runners)
    by_task: dict[str, list[Any]] = {}
    for r in runs:
        by_task.setdefault(r.task_id, []).append(r)
    since = now.timestamp() - _WEEK_SECONDS
    titles = {t.id: t.title for t in tasks}
    statuses = {t.id: t.status for t in tasks}
    ended = {TaskStatus.MERGED.value, TaskStatus.MEASURED.value, TaskStatus.FAILED.value,
             TaskStatus.CANCELLED.value}
    needs_you: list[dict[str, Any]] = []
    running: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for t in tasks:
        own = by_task.get(t.id, [])
        newest = _newest(own)
        word = attention_word(t.status, newest.status if newest is not None else None,
                              t.status_reason or "")
        if word in ("needs_you", "waiting"):
            needs_you.append(_item(t, t.status, iso(t.updated_at),
                                   newest.placement if newest is not None else None, titles))
        for r in own:
            if r.status in (RunStatus.ACTIVE.value, RunStatus.AWAITING_INPUT.value):
                running.append({**_item(t, r.stage, iso(r.started_at or r.created_at),
                                        r.placement, titles),
                                "budget_step": budget_step(own, r)})
        open_step = (getattr(t, "parent_id", None)
                     and statuses.get(t.parent_id, TaskStatus.CANCELLED.value) not in ended)
        if t.status == TaskStatus.FAILED.value and open_step:
            # A failed step stops its complex task until a person tries it
            # again or raises the money limit: it needs them, whenever it failed.
            needs_you.append(_item(t, "step_failed", iso(t.updated_at), titles=titles))
        elif t.status == TaskStatus.FAILED.value and _utc(t.updated_at).timestamp() >= since:
            blocked.append(_item(t, "failed_run", iso(t.updated_at), titles=titles))
        elif t.status == TaskStatus.CANCELLED.value and open_step:
            # A cancelled step holds its complex task and the steps after it
            # until it is tried again (POST …/retry) or the task is cancelled.
            blocked.append(_item(t, "cancelled_step", iso(t.updated_at), titles=titles))
        elif (nobody_up and newest is not None and newest.status == RunStatus.PENDING.value
              and newest.placement == "server" and newest.created_at is not None
              and now.timestamp() - _utc(newest.created_at).timestamp()
              > NO_RUNNER_AFTER_SECONDS):
            blocked.append(_item(t, "no_server_runner", iso(newest.created_at), "server",
                                 titles))
    week = [r for r in runs if r.created_at is not None and _utc(r.created_at).timestamp() >= since]
    money = {"spent_usd": round(sum(float(r.spent_usd or 0) for r in week
                                    if r.model_source != "subscription"), 4),
             "cap_usd": None,
             "subscription_usd": round(sum(float(r.spent_usd or 0) for r in week
                                           if r.model_source == "subscription"), 4)}
    standalone = [t for t in tasks if not getattr(t, "parent_id", None)
                  and getattr(t, "size_class", "") != "complex"]
    return {"needs_you": needs_you, "running": running, "blocked": blocked, "week": money,
            "complex": None, "autonomy": None, "standalone_tasks": len(standalone)}


@router.get("/overview")
def get_overview(
    caller: Caller = Depends(require_factory_access),
) -> dict[str, Any]:
    """The factory's landing view (web/lib/factory-complex.ts), over
    the workspace's newest tasks whose every repository the caller may read."""
    from src.db.models import FactoryRun, FactoryTask

    ws = caller.workspace_id
    with _session() as s:
        seen = Visible(s, caller)
        tasks = [t for t in s.scalars(
            sa.select(FactoryTask).where(FactoryTask.workspace_id == ws)
            .order_by(FactoryTask.updated_at.desc(), FactoryTask.id.desc())
            .limit(OVERVIEW_TASKS)) if seen.all_of(t.repo_slugs)]
        ids = [t.id for t in tasks]
        runs = list(s.scalars(sa.select(FactoryRun).where(
            FactoryRun.workspace_id == ws, FactoryRun.task_id.in_(ids)))) if ids else []
        body = overview_out(tasks, runs, datetime.now(UTC), _server_runner_heard(s, ws))
        slugs = {t.id: t.repo_slugs for t in tasks}
        reviews: dict[str, bool] = {}
        for item in body["needs_you"] + body["running"] + body["blocked"]:
            tid = item["task_id"]
            if tid not in reviews:
                reviews[tid] = may_review(caller, slugs[tid])
            item["can_review"] = reviews[tid]
        for hook in list(OVERVIEW_HOOKS):
            try:
                hook(s, caller, tasks, runs, body)
            except Exception:  # noqa: BLE001 — the overview stands without what a hook adds
                s.rollback()
                logger.warning("factory_overview_hook_failed", exc_info=True)
        return body


def retry_from(task: Any, artifacts: list[Any], approvals: list[Any]) -> str | None:
    """Where a failed or cancelled task can be tried again (POST …/retry):
    "implement" when its latest plan was approved since its latest start, else
    "start"; None for a task that neither failed nor was cancelled. The server
    checks again on retry."""
    if task.status not in ("failed", "cancelled"):
        return None
    plans = [a for a in artifacts if a.kind == "plan"]
    bases = [a for a in artifacts if a.kind == "base"]
    plan = max(plans, key=lambda a: a.version, default=None)
    base = max(bases, key=lambda a: a.version, default=None)
    if plan is None or base is None or (base.structured or {}).get("fetching"):
        return "start"
    approved = any(a.gate == "plan" and a.decision == "approved" and a.artifact_id == plan.id
                   for a in approvals)
    # A start, or a retry from the implementation, which keeps the plan.
    this_start = (_utc(plan.created_at) >= _utc(base.created_at)
                  or (base.structured or {}).get("plan_id") == plan.id)
    return "implement" if approved and this_start else "start"


@router.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    caller: Caller = Depends(require_factory_access),
    users: UserStore = Depends(get_users),
) -> dict[str, Any]:
    from src.db.models import FactoryApproval, FactoryArtifact, FactoryEvidence, FactoryRun

    task_id = uuid_or_404(task_id, "No such task")
    ws = caller.workspace_id
    with _session() as s:
        task = _task_or_404(s, ws, task_id)
        if not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such task")
        runs = list(s.scalars(sa.select(FactoryRun).where(
            FactoryRun.workspace_id == ws, FactoryRun.task_id == task.id)))
        runs.sort(key=lambda r: (_utc(r.created_at), r.attempt))
        artifacts = list(s.scalars(sa.select(FactoryArtifact).where(
            FactoryArtifact.workspace_id == ws, FactoryArtifact.task_id == task.id)))
        artifacts.sort(key=lambda a: (_utc(a.created_at), a.kind, a.version))
        approvals = list(s.scalars(sa.select(FactoryApproval).where(
            FactoryApproval.workspace_id == ws, FactoryApproval.task_id == task.id)))
        approvals.sort(key=lambda a: _utc(a.decided_at))
        people = _People(users)
        body = task_out(task, _newest(runs), people)
        body["artifacts"] = [artifact_out(a) for a in artifacts]
        body["approvals"] = [
            {"id": a.id, "gate": a.gate, "decision": a.decision, "artifact_id": a.artifact_id,
             "artifact_sha256": a.artifact_sha256, "decided_by": people.get(a.decided_by),
             "decided_at": iso(a.decided_at), "comments": list(a.comments or [])}
            for a in approvals]
        evidence: dict[str, list[dict[str, Any]]] = {}
        if runs:
            rows = list(s.scalars(sa.select(FactoryEvidence).where(
                FactoryEvidence.workspace_id == ws,
                FactoryEvidence.run_id.in_([r.id for r in runs]))))
            rows.sort(key=lambda e: _utc(e.created_at))
            for e in rows:
                evidence.setdefault(e.run_id, []).append(evidence_out(e))
        body["runs"] = [{**run_out(r), "evidence": evidence.get(r.id, [])} for r in runs]
        bases = [a for a in artifacts if a.kind == "base"]
        body["budget"] = task_budget(runs, max(bases, key=lambda a: a.version, default=None))
        body["retry_from"] = retry_from(task, artifacts, approvals)
        for hook in list(TASK_HOOKS):
            try:
                hook(s, caller, task, body)
            except Exception:  # noqa: BLE001 — the page stands without what a hook adds
                s.rollback()
                logger.warning("factory_task_hook_failed", exc_info=True)
    body["can_review"] = may_review(caller, task.repo_slugs)
    body["can_set_autonomy"] = may_set_autonomy(caller, task)
    return body


def may_set_autonomy(caller: Caller, task: Any) -> bool:
    """Whether ``caller`` may give ``task`` its own autonomy level: who may
    change the workspace's policy, on a task of its own (a step has its
    complex task's) that has not merged."""
    from src.factory.states import TaskStatus as T

    done = {T.MERGED.value, T.MEASURING.value, T.MEASURED.value}
    return (access.can_grant(caller.actor, caller.workspace_id)
            and not getattr(task, "parent_id", None) and task.status not in done)


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    caller: Caller = Depends(require_factory_access),
) -> dict[str, Any]:
    from src.db.models import FactoryEvidence, FactoryRun, FactoryTask

    run_id = uuid_or_404(run_id, "No such run")
    ws = caller.workspace_id
    with _session() as s:
        run = s.scalar(sa.select(FactoryRun).where(
            FactoryRun.id == run_id, FactoryRun.workspace_id == ws))
        task = s.scalar(sa.select(FactoryTask).where(
            FactoryTask.id == run.task_id, FactoryTask.workspace_id == ws)) if run else None
        if run is None or task is None or not Visible(s, caller).all_of(task.repo_slugs):
            raise HTTPException(status_code=404, detail="No such run")
        evidence = list(s.scalars(sa.select(FactoryEvidence).where(
            FactoryEvidence.workspace_id == ws, FactoryEvidence.run_id == run.id)))
        evidence.sort(key=lambda e: _utc(e.created_at))
        body = run_out(run)
        body["evidence"] = [evidence_out(e) for e in evidence]
        return body


__all__ = ["TASK_HOOKS", "Caller", "ENTITLEMENT_ATTR", "Visible", "artifact_out", "attention_word", "caller_of",
           "evidence_out", "task_budget",
           "installation_repos", "iso", "latest_runs", "require_factory_access", "router", "task_out", "user_id_or_404",
           "uuid_or_404"]
