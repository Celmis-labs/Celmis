# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A workspace's tracker connections and account links, for the factory.

    GET    /api/factory/trackers             the connections (no secret, only
                                             whether one is stored) and where
                                             each tracker delivers its webhook
    PUT    /api/factory/trackers/{source}    create or change one; ``token`` and
                                             ``webhook_secret`` are write-only:
                                             left out, the stored ones are kept
    DELETE /api/factory/trackers/{source}

    GET    /api/factory/tracker-links        who is which tracker account
    PUT    /api/factory/tracker-links        link an account to a member
    DELETE /api/factory/tracker-links        unlink an account

Only the workspace's owner or the superadmin (the people who give factory
access): a tracker connection decides who can start work, and a link makes a
tracker account act as a member (design §17.10 item 3: "or only the admin";
nobody links an account to themselves). Every change is in the audit log with
who made it; no secret is ever in a response, a log line or an audit row.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from src.api.deps import client_ip, get_users
from src.api.routers.factory import Caller, _People, _session, iso
from src.api.validators import StorableText
from src.ee.factory.router import _readable_repos, require_grantor
from src.users import UserStore

router = APIRouter(prefix="/api/factory", tags=["factory"])


class TrackerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: StorableText = Field(default="", max_length=300)
    site: StorableText = Field(default="", max_length=128)
    bot_account_id: StorableText = Field(min_length=1, max_length=128)
    bot_name: StorableText = Field(default="", max_length=64)
    email: StorableText = Field(default="", max_length=254)
    trigger_label: StorableText = Field(default="celmis", max_length=64)
    repo_slugs: list[StorableText] = Field(default_factory=list, max_length=20)
    poll_minutes: int = Field(default=0, ge=0, le=1440)
    #: Write-only. Empty: keep the stored one.
    token: StorableText = Field(default="", max_length=4096)
    webhook_secret: StorableText = Field(default="", max_length=1024)


def _audit(request: Request, caller: Caller, action: str, target: str,
           detail: dict[str, Any]) -> None:
    from src.security.audit import record_action

    record_action(action=action, actor=caller.user.email, actor_id=caller.user.id,
                  workspace_id=caller.workspace_id, target=target, ip=client_ip(request),
                  detail=detail)


@router.get("/trackers")
def list_trackers(caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.ee.factory import tracker_connections as tc

    return {"sources": list(tc.SOURCES), "own_secrets": sorted(tc.OWN_SECRETS),
            "connections": [c.public() for c in tc.list_for(caller.workspace_id)]}


@router.put("/trackers/{source}")
def save_tracker(source: str, payload: TrackerIn, request: Request,
                 caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.ee.factory import tracker_connections as tc

    if source not in tc.SOURCES:
        raise HTTPException(status_code=404, detail="No such tracker")
    slugs = sorted({s.strip() for s in payload.repo_slugs if s.strip()})
    if slugs:
        with _session() as s:
            _readable_repos(s, caller, slugs)
    given = payload.model_dump()
    given["repo_slugs"] = slugs
    try:
        saved = tc.save(caller.workspace_id, source, given, by=caller.user.id)
    except tc.ConnectionError_ as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _audit(request, caller, "factory.tracker_saved", f"tracker:{source}", {
        "source": source, "site": saved.site, "repo_slugs": list(saved.repo_slugs),
        "poll_minutes": saved.poll_minutes, "token_given": bool(payload.token),
        "webhook_secret_given": bool(payload.webhook_secret)})
    return saved.public()


@router.delete("/trackers/{source}")
def remove_tracker(source: str, request: Request,
                   caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.ee.factory import tracker_connections as tc

    if not tc.delete(caller.workspace_id, source):
        raise HTTPException(status_code=404, detail="No such tracker connection")
    _audit(request, caller, "factory.tracker_removed", f"tracker:{source}", {"source": source})
    return {"removed": source}


# ─── account links ───────────────────────────────────────────────────


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: StorableText = Field(min_length=1, max_length=32)
    site: StorableText = Field(min_length=1, max_length=255)
    account_id: StorableText = Field(min_length=1, max_length=128)
    user_id: StorableText = Field(default="", max_length=128)


@router.get("/tracker-links")
def list_links(caller: Caller = Depends(require_grantor),
               users: UserStore = Depends(get_users)) -> dict[str, Any]:
    import sqlalchemy as sa

    from src.db.models import TrackerAccountLink as L

    people = _People(users)
    with _session() as s:
        rows = list(s.scalars(sa.select(L).where(L.workspace_id == caller.workspace_id)
                              .order_by(L.source, L.site, L.account_id)))
        return {"links": [{
            "source": r.source, "site": r.site, "account_id": r.account_id,
            "user": people.get(r.user_id), "linked_by": people.get(r.linked_by),
            "linked_at": iso(r.linked_at)} for r in rows]}


def _source(source: str) -> str:
    from src.ee.factory import tracker_connections as tc

    if source not in tc.SOURCES:
        raise HTTPException(status_code=422, detail="No such tracker")
    return source


@router.put("/tracker-links")
def link_account(payload: LinkIn, request: Request,
                 caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.db.models import WorkspaceMember
    from src.factory import tracker_links

    source = _source(payload.source)
    with _session() as s:
        if not payload.user_id or s.get(WorkspaceMember,
                                         (caller.workspace_id, payload.user_id)) is None:
            raise HTTPException(status_code=422, detail="Link a member of this workspace")
        tracker_links.link_account(s, workspace_id=caller.workspace_id, source=source,
                                   site=payload.site, account_id=payload.account_id,
                                   user_id=payload.user_id, by=caller.user.id)
        s.commit()
    _audit(request, caller, "factory.tracker_linked", f"user:{payload.user_id}",
           {"source": source, "site": payload.site.strip(),
            "account_id": payload.account_id.strip()})
    return {"source": source, "site": payload.site.strip(),
            "account_id": payload.account_id.strip(), "user_id": payload.user_id}


@router.delete("/tracker-links")
def unlink_account(payload: LinkIn, request: Request,
                   caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.factory import tracker_links

    source = _source(payload.source)
    with _session() as s:
        gone = tracker_links.unlink_account(s, workspace_id=caller.workspace_id, source=source,
                                            site=payload.site.strip(),
                                            account_id=payload.account_id.strip())
        s.commit()
    if not gone:
        raise HTTPException(status_code=404, detail="No such link")
    _audit(request, caller, "factory.tracker_unlinked", f"account:{payload.account_id}",
           {"source": source, "site": payload.site.strip()})
    return {"removed": True}


__all__ = ["router"]
