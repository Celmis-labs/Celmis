"""Teams + RBAC (Stage 14).

Endpoints:
    GET    /api/teams                          — list
    POST   /api/teams                          — create (admin)
    DELETE /api/teams/{id}                     — delete (admin)
    GET    /api/teams/{id}/members             — list members
    GET    /api/teams/{id}/candidates?q=       — workspace members to pick from (admin)
    POST   /api/teams/{id}/members             — add several people at once (admin)
    PUT    /api/teams/{id}/members/{user}      — add/update role (admin); `user`
                                                 is an id or an email address
    DELETE /api/teams/{id}/members/{user}      — remove (admin); id or email
    GET    /api/teams/{id}/repos               — repos this team can access
    POST   /api/teams/{id}/repos               — grant several repos at once (admin)
    PUT    /api/teams/{id}/repos/{slug}        — grant access (admin)
    DELETE /api/teams/{id}/repos/{slug}        — revoke (admin)
    GET    /api/teams/me                       — my teams + effective permissions

The permission model is intentionally minimal: a user's repo permission is
the *highest* level granted through any team they're in. `is_admin=True`
on the user itself always wins.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete as sql_delete
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    current_workspace_id,
    get_current_user,
    require_workspace_admin,
)
from src.db.models import RepoTeamAccess, Team, TeamMember, WorkspaceMember
from src.db.session import get_async_session
from src.users import User
from src.users.roles import TEAM_ROLES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/teams", tags=["teams"])

#: A team role is a label inside the team (what the team may do to a repo is
#: its `RepoTeamAccess.permission`). The table lives in src/users/roles.py with
#: the workspace roles — this module's own copy had already missed `editor`.
_VALID_ROLES = TEAM_ROLES
_VALID_PERMS = {"admin", "review", "read"}
_PERM_RANK = {"read": 1, "review": 2, "admin": 3}


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    model_config = ConfigDict(extra="forbid")


class TeamOut(BaseModel):
    id: str
    name: str
    description: str
    member_count: int


class MemberIn(BaseModel):
    role: str = Field(default="member")
    model_config = ConfigDict(extra="forbid")


class MemberOut(BaseModel):
    user_id: str
    role: str
    #: Who the id is. The page used to show the bare id, which is how the
    #: "type an email or an internal id" box came to ask for something the
    #: UI never displayed anywhere.
    email: str = ""
    name: str = ""


class CandidateOut(BaseModel):
    user_id: str
    email: str = ""
    name: str = ""
    #: Their WORKSPACE role, so the picker can say who is who.
    workspace_role: str = ""


class CandidatesOut(BaseModel):
    members: list[CandidateOut]
    #: Every match — may exceed `len(members)`; the page says how many it hides.
    total: int


class RepoAccessIn(BaseModel):
    permission: str = Field(default="review")
    model_config = ConfigDict(extra="forbid")


class RepoAccessOut(BaseModel):
    repo_slug: str
    permission: str


#: The most people or repositories one bulk request adds. "Select all" on a
#: large workspace stays one request; a bound keeps that request small.
_BULK_LIMIT = 500


class MembersBulkIn(BaseModel):
    #: Each entry is an id or an email address of a member of this workspace.
    users: list[str] = Field(min_length=1, max_length=_BULK_LIMIT)
    role: str = Field(default="member")
    model_config = ConfigDict(extra="forbid")


class ReposBulkIn(BaseModel):
    #: Each entry is a repository of this workspace: its indexed slug or its
    #: ``owner/name``. The grant is stored under the indexed slug.
    repos: list[str] = Field(min_length=1, max_length=_BULK_LIMIT)
    permission: str = Field(default="review")
    model_config = ConfigDict(extra="forbid")


class MyTeamsOut(BaseModel):
    teams: list[TeamOut]
    repo_permissions: dict[str, str]   # {repo_slug: highest_perm}


# ─── Teams ────────────────────────────────────────────────────────────


@router.get("", response_model=list[TeamOut])
async def list_teams(
    session: AsyncSession = Depends(get_async_session),
    _user: User = Depends(get_current_user),
    ws_id: str = Depends(current_workspace_id),
) -> list[TeamOut]:
    teams = (await session.scalars(
        select(Team).where(Team.workspace_id == ws_id).order_by(Team.name)
    )).all()
    out: list[TeamOut] = []
    for t in teams:
        cnt = len((await session.scalars(
            select(TeamMember).where(TeamMember.team_id == t.id)
        )).all())
        out.append(TeamOut(id=t.id, name=t.name, description=t.description,
                           member_count=cnt))
    return out


@router.post("", response_model=TeamOut, status_code=201)
async def create_team(
    payload: TeamIn,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> TeamOut:
    row = Team(id=str(uuid.uuid4()), name=payload.name,
               description=payload.description, workspace_id=ws_id)
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        # A fixed sentence. `str(exc)` carried the SQL, its parameters and the
        # clashing value, and the name used to be unique across ALL
        # workspaces, so the text confirmed that another tenant had a team of
        # that name. Names are unique per workspace now, so this can only be
        # this workspace's own team.
        await session.rollback()
        logger.info("team_create_conflict ws=%s err=%s", ws_id, type(exc.orig).__name__)
        raise HTTPException(
            status_code=409,
            detail="A team with that name already exists in this workspace.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        logger.warning("team_create_failed ws=%s err=%s", ws_id, type(exc).__name__)
        raise HTTPException(status_code=400, detail="Could not create the team.") from exc
    logger.info("team_created id=%s name=%s by=%s", row.id, row.name, user.email)
    return TeamOut(id=row.id, name=row.name, description=row.description,
                   member_count=0)


@router.delete("/{team_id}", status_code=204)
async def delete_team(
    team_id: str,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> None:
    row = await _team_in_workspace(session, team_id, ws_id)
    # The team's pack grants go with it: no FK is relied on, and a grant to a
    # team that no longer exists must not linger to be matched by a recycled id.
    from src.knowledge import store as pack_store

    await pack_store.delete_team_grants(session, row.id)
    await session.delete(row)
    await session.commit()
    logger.info("team_deleted id=%s by=%s", team_id, user.email)


async def _team_in_workspace(session: AsyncSession, team_id: str, ws_id: str) -> Team:
    """The team, if it belongs to the caller's workspace. 404 otherwise.

    EVERY ROUTE BELOW TAKES A `team_id` FROM THE PATH and, until now, none of
    them asked whose team it was. That was survivable only because they all
    required the INSTALLATION's admin — and two of them (`GET
    /{team_id}/members`, `GET /{team_id}/repos`) required nothing at all, so
    any authenticated user could read another tenant's team membership,
    including its user ids, with a plain 200. Reproduced against production.

    404 and not 403: a tenant asking about a team it does not own should not
    learn that the team exists. That is the same choice `_load_owned` makes for
    groups and the chat routes make for chats.
    """
    row = await session.get(Team, team_id)
    if row is None or row.workspace_id != ws_id:
        raise HTTPException(status_code=404, detail="team not found")
    return row


# ─── Members ──────────────────────────────────────────────────────────

#: Rows the candidate picker returns per search. A workspace with more matching
#: people than this is told to refine the search, not handed a silent slice.
_CANDIDATE_LIMIT = 50


def _person(user_id: str) -> tuple[str, str]:
    """(email, name) for display; blanks for an id the user store lacks."""
    from src.users.store import get_user_store

    u = get_user_store().get_by_id(user_id)
    return ((u.email or "") if u else "", (u.name or "") if u else "")


async def _workspace_people(session: AsyncSession, ws_id: str) -> list[tuple[WorkspaceMember, str, str]]:
    """Every member of the workspace with their (email, name)."""
    rows = (await session.scalars(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws_id)
    )).all()
    return [(m, *_person(m.user_id)) for m in rows]


async def _resolve_workspace_member(session: AsyncSession, ws_id: str, ref: str) -> str:
    """The user id ``ref`` names among THIS workspace's members.

    ``ref`` is an internal id (the API's original contract) or an email
    address, compared without case. Only members of the workspace are
    candidates, so an address that belongs to an account elsewhere reads
    exactly like one that belongs to nobody — this is not a way to learn who
    has an account on the installation.
    """
    ref = (ref or "").strip()
    if not ref:
        raise HTTPException(status_code=422, detail="Name a workspace member.")
    if await session.get(WorkspaceMember, (ws_id, ref)) is not None:
        return ref   # an id, exactly as before
    if "@" not in ref:
        raise HTTPException(status_code=404, detail="Not a member of this workspace")
    wanted = ref.casefold()
    matches = {m.user_id for m, email, _name in await _workspace_people(session, ws_id)
               if email and email.strip().casefold() == wanted}
    if not matches:
        raise HTTPException(
            status_code=404,
            detail=(f"No member of this workspace has the email {ref}. Add or "
                    "invite them to the workspace first, then to the team."),
        )
    if len(matches) > 1:
        # Two accounts whose addresses differ only in case. Picking one would
        # be a guess about whose grants these become.
        raise HTTPException(
            status_code=422,
            detail=(f"More than one member of this workspace has the email {ref}. "
                    "Pick the person from the list instead."),
        )
    return matches.pop()


@router.get("/{team_id}/candidates", response_model=CandidatesOut)
async def list_candidates(
    team_id: str,
    q: str = Query(default="", max_length=200),
    session: AsyncSession = Depends(get_async_session),
    _admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> CandidatesOut:
    """Members of this workspace who are not in the team yet, by name/email.

    What the "add member" picker lists. The same people the PUT below accepts:
    a team is a subset of the workspace, so nobody outside it is offered.
    """
    await _team_in_workspace(session, team_id, ws_id)
    in_team = set((await session.scalars(
        select(TeamMember.user_id).where(TeamMember.team_id == team_id)
    )).all())
    needle = q.strip().casefold()
    found: list[CandidateOut] = []
    for m, email, name in await _workspace_people(session, ws_id):
        if m.user_id in in_team:
            continue
        if needle and needle not in email.casefold() and needle not in name.casefold():
            continue
        found.append(CandidateOut(user_id=m.user_id, email=email, name=name,
                                  workspace_role=m.role))
    found.sort(key=lambda c: ((c.name or c.email).casefold(), c.email.casefold()))
    return CandidatesOut(members=found[:_CANDIDATE_LIMIT], total=len(found))


@router.get("/{team_id}/members", response_model=list[MemberOut])
async def list_members(
    team_id: str,
    session: AsyncSession = Depends(get_async_session),
    ws_id: str = Depends(current_workspace_id),
    _user: User = Depends(get_current_user),
) -> list[MemberOut]:
    await _team_in_workspace(session, team_id, ws_id)
    rows = (await session.scalars(
        select(TeamMember).where(TeamMember.team_id == team_id)
    )).all()
    out: list[MemberOut] = []
    for r in rows:
        email, name = _person(r.user_id)
        out.append(MemberOut(user_id=r.user_id, role=r.role, email=email, name=name))
    return out


@router.put("/{team_id}/members/{user_ref}", response_model=MemberOut)
async def upsert_member(
    team_id: str,
    user_ref: str,
    payload: MemberIn,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> MemberOut:
    if payload.role not in _VALID_ROLES:
        raise HTTPException(status_code=400,
                            detail=f"role must be one of {sorted(_VALID_ROLES)}")
    await _team_in_workspace(session, team_id, ws_id)
    # A team is a subset of the workspace's people. Putting somebody from
    # outside it into a team handed them the team's repo grants without ever
    # making them a member — the side door around the invite/grant rules.
    # The resolver answers only from this workspace's members, by id or email.
    user_id = await _resolve_workspace_member(session, ws_id, user_ref)
    row = await session.get(TeamMember, (team_id, user_id))
    if row is None:
        row = TeamMember(team_id=team_id, user_id=user_id, role=payload.role)
        session.add(row)
    else:
        row.role = payload.role
    await session.commit()
    logger.info("team_member_upserted team=%s user=%s role=%s by=%s",
                team_id, user_id, payload.role, admin.email)
    email, name = _person(row.user_id)
    return MemberOut(user_id=row.user_id, role=row.role, email=email, name=name)


@router.post("/{team_id}/members", response_model=list[MemberOut])
async def add_members(
    team_id: str,
    payload: MembersBulkIn,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> list[MemberOut]:
    """Add several members of this workspace to the team, all with one role.

    The same rule as the PUT for one person: each entry must name a member of
    THIS workspace. All or nothing: every entry is resolved before anything is
    written, so one unknown entry adds nobody. A person already in the team
    gets the new role.
    """
    if payload.role not in _VALID_ROLES:
        raise HTTPException(status_code=400,
                            detail=f"role must be one of {sorted(_VALID_ROLES)}")
    await _team_in_workspace(session, team_id, ws_id)
    refs = list(dict.fromkeys((r or "").strip() for r in payload.users))
    if any(len(r) > 320 for r in refs):
        raise HTTPException(status_code=422, detail="An entry is too long to be an id or an email.")
    user_ids = list(dict.fromkeys(
        [await _resolve_workspace_member(session, ws_id, r) for r in refs]))
    rows: list[TeamMember] = []
    for user_id in user_ids:
        row = await session.get(TeamMember, (team_id, user_id))
        if row is None:
            row = TeamMember(team_id=team_id, user_id=user_id, role=payload.role)
            session.add(row)
        else:
            row.role = payload.role
        rows.append(row)
    await session.commit()
    for row in rows:
        logger.info("team_member_upserted team=%s user=%s role=%s by=%s",
                    team_id, row.user_id, row.role, admin.email)
    out: list[MemberOut] = []
    for row in rows:
        email, name = _person(row.user_id)
        out.append(MemberOut(user_id=row.user_id, role=row.role, email=email, name=name))
    return out


@router.delete("/{team_id}/members/{user_ref}", status_code=204)
async def remove_member(
    team_id: str,
    user_ref: str,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> None:
    await _team_in_workspace(session, team_id, ws_id)
    user_id = user_ref.strip()
    if "@" in user_id:
        # By email, among the TEAM's members: somebody already removed from
        # the workspace may still sit in the team, and must be removable.
        wanted = user_id.casefold()
        ids = (await session.scalars(
            select(TeamMember.user_id).where(TeamMember.team_id == team_id)
        )).all()
        hits = [i for i in ids if _person(i)[0].strip().casefold() == wanted]
        if len(hits) > 1:
            raise HTTPException(
                status_code=422,
                detail=f"More than one team member has the email {user_ref}.",
            )
        if not hits:
            return
        user_id = hits[0]
    row = await session.get(TeamMember, (team_id, user_id))
    if row is None:
        return
    await session.delete(row)
    await session.commit()
    logger.info("team_member_removed team=%s user=%s by=%s",
                team_id, user_id, admin.email)


# ─── Repo access ──────────────────────────────────────────────────────


@router.get("/{team_id}/repos", response_model=list[RepoAccessOut])
async def list_team_repos(
    team_id: str,
    session: AsyncSession = Depends(get_async_session),
    ws_id: str = Depends(current_workspace_id),
    _user: User = Depends(get_current_user),
) -> list[RepoAccessOut]:
    await _team_in_workspace(session, team_id, ws_id)
    rows = (await session.scalars(
        select(RepoTeamAccess).where(RepoTeamAccess.team_id == team_id)
    )).all()
    return [RepoAccessOut(repo_slug=r.repo_slug, permission=r.permission) for r in rows]


@router.put("/{team_id}/repos/{repo_slug:path}", response_model=RepoAccessOut)
async def grant_repo(
    team_id: str,
    repo_slug: str,
    payload: RepoAccessIn,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> RepoAccessOut:
    if payload.permission not in _VALID_PERMS:
        raise HTTPException(status_code=400,
                            detail=f"permission must be one of {_VALID_PERMS}")
    await _team_in_workspace(session, team_id, ws_id)
    # The bulk route's rule, which this one skipped: a grant is stored only on
    # a repository of this workspace, under its indexed slug. Any other string
    # was a grant the permission checks then found for somebody else's
    # repository, a review trigger among them.
    try:
        own = await asyncio.to_thread(_own_repo_spellings, ws_id)
    except Exception as exc:  # noqa: BLE001 — refuse rather than grant blind
        logger.warning("repo_registry_unreadable ws=%s err=%s", ws_id, type(exc).__name__)
        raise HTTPException(status_code=503,
                            detail="The repository list cannot be read now. Try again.") from exc
    asked = (repo_slug or "").strip()
    if asked not in own:
        raise HTTPException(
            status_code=400,
            detail=(f"Not a repository of this workspace: {asked}. A repository that "
                    "another workspace shares is open to every member and takes no grant."),
        )
    repo_slug = own[asked]
    row = await session.get(RepoTeamAccess, (repo_slug, team_id))
    if row is None:
        row = RepoTeamAccess(
            repo_slug=repo_slug, team_id=team_id, permission=payload.permission,
        )
        session.add(row)
    else:
        row.permission = payload.permission
    await session.commit()
    logger.info("repo_access_granted repo=%s team=%s perm=%s by=%s",
                repo_slug, team_id, payload.permission, admin.email)
    return RepoAccessOut(repo_slug=row.repo_slug, permission=row.permission)


def _own_repo_spellings(ws_id: str) -> dict[str, str]:
    """``{spelling: indexed slug}`` for every repository registered in the
    workspace, under both spellings (indexed slug and ``owner/name``). Blocking."""
    from src.api.auto_review import get_auto_review_store

    out: dict[str, str] = {}
    for cfg in get_auto_review_store().list_for_workspace(ws_id):
        out[cfg.repo_slug] = cfg.repo_slug
        if cfg.full_name:
            out.setdefault(cfg.full_name, cfg.repo_slug)
    return out


@router.post("/{team_id}/repos", response_model=list[RepoAccessOut])
async def grant_repos(
    team_id: str,
    payload: ReposBulkIn,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> list[RepoAccessOut]:
    """Grant the team one permission on several repositories at once.

    Only this workspace's own repositories: a grant is what lets a team member
    read a repository of the workspace. A repository that another workspace
    shares is open to every member through the share, and a grant on it would
    change nothing, so it is refused like a repository that does not exist.
    All or nothing: one unknown entry grants nothing. A repository the team
    already holds gets the new permission.
    """
    if payload.permission not in _VALID_PERMS:
        raise HTTPException(status_code=400,
                            detail=f"permission must be one of {_VALID_PERMS}")
    await _team_in_workspace(session, team_id, ws_id)
    try:
        own = await asyncio.to_thread(_own_repo_spellings, ws_id)
    except Exception as exc:  # noqa: BLE001 — refuse rather than grant blind
        logger.warning("repo_registry_unreadable ws=%s err=%s", ws_id, type(exc).__name__)
        raise HTTPException(status_code=503,
                            detail="The repository list cannot be read now. Try again.") from exc
    asked = list(dict.fromkeys((r or "").strip() for r in payload.repos))
    unknown = [r for r in asked if r not in own]
    if unknown:
        shown = ", ".join(unknown[:5]) + (f" (+{len(unknown) - 5})" if len(unknown) > 5 else "")
        raise HTTPException(
            status_code=400,
            detail=(f"Not a repository of this workspace: {shown}. A repository that "
                    "another workspace shares is open to every member and takes no grant."),
        )
    slugs = list(dict.fromkeys(own[r] for r in asked))
    rows: list[RepoTeamAccess] = []
    for slug in slugs:
        row = await session.get(RepoTeamAccess, (slug, team_id))
        if row is None:
            row = RepoTeamAccess(repo_slug=slug, team_id=team_id, permission=payload.permission)
            session.add(row)
        else:
            row.permission = payload.permission
        rows.append(row)
    await session.commit()
    for row in rows:
        logger.info("repo_access_granted repo=%s team=%s perm=%s by=%s",
                    row.repo_slug, team_id, row.permission, admin.email)
    return [RepoAccessOut(repo_slug=r.repo_slug, permission=r.permission) for r in rows]


@router.delete("/{team_id}/repos/{repo_slug:path}", status_code=204)
async def revoke_repo(
    team_id: str,
    repo_slug: str,
    session: AsyncSession = Depends(get_async_session),
    admin: User = Depends(require_workspace_admin),
    ws_id: str = Depends(current_workspace_id),
) -> None:
    await _team_in_workspace(session, team_id, ws_id)
    await session.execute(sql_delete(RepoTeamAccess).where(
        RepoTeamAccess.repo_slug == repo_slug,
        RepoTeamAccess.team_id == team_id,
    ))
    await session.commit()
    logger.info("repo_access_revoked repo=%s team=%s by=%s",
                repo_slug, team_id, admin.email)


# ─── Self-serve introspection ────────────────────────────────────────


@router.get("/me", response_model=MyTeamsOut)
async def my_teams(
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(get_current_user),
) -> MyTeamsOut:
    """Return teams the caller is in + effective per-repo permission map."""
    my_memberships = (await session.scalars(
        select(TeamMember).where(TeamMember.user_id == user.id)
    )).all()
    team_ids = [m.team_id for m in my_memberships]
    teams: list[TeamOut] = []
    perms: dict[str, str] = {}
    if team_ids:
        for tid in team_ids:
            t = await session.get(Team, tid)
            if t is None:
                continue
            teams.append(TeamOut(
                id=t.id, name=t.name, description=t.description,
                member_count=0,
            ))
            grants = (await session.scalars(
                select(RepoTeamAccess).where(RepoTeamAccess.team_id == tid)
            )).all()
            for g in grants:
                existing = perms.get(g.repo_slug)
                if existing is None or _PERM_RANK[g.permission] > _PERM_RANK[existing]:
                    perms[g.repo_slug] = g.permission
    return MyTeamsOut(teams=teams, repo_permissions=perms)


__all__ = ["router"]
