# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""`runner login` through the browser: a device-code flow (design §18.3 c),
and a person's own runners (§18.3 d).

    POST /api/factory/runner/device/start    no session: the companion asks
    POST /api/factory/runner/device/confirm  a signed-in person with factory access
    POST /api/factory/runner/device/token    no session: the companion polls
    GET  /api/factory/runner/runners         the person's live runners here

The companion starts with the runner it wants (RegisterIn) and gets a device
code, which only it knows, and a user code, which it shows in the terminal
and puts in the confirm page's address. The person signs in, sees the code
and confirms it in their active workspace; their factory access is checked
there and the repositories are cut down to those they may read (a login
that names none asks for every repository of the workspace). The next
poll registers the runner (runner_service.register_local_runner) and answers
its token, once: the row is marked delivered by a conditional UPDATE, so two
polls cannot both get a token. Access is checked again at that moment.

Both codes are kept only as hashes and expire after :data:`EXPIRES_SECONDS`.
The token is in the one poll answer that registers the runner and nowhere
else; every answer here says ``Cache-Control: no-store``. Revoking is the
existing ``POST /api/factory/runner/runners/{id}/revoke``.

The API contract for the companion is in docs/factory-device-flow.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.api.deps import client_ip, current_workspace_id, get_current_user, get_users
from src.ee.factory import runner_service as svc
from src.ee.factory.runner_api import (
    _audit,
    _http,
    _repos_the_person_may_read,
    _session,
    protocol_spoken,
)
from src.factory.protocol import RegisterIn
from src.users import User, UserStore

router = APIRouter(prefix="/api/factory/runner", tags=["factory"])

EXPIRES_SECONDS = 600
#: How often the companion should poll.
INTERVAL_SECONDS = 5
#: Unexpired codes the instance holds at most; a start beyond it is 429.
MAX_LIVE = 1000
#: No 0/O, 1/I/L and no vowels: easy to read aloud, spells no words.
ALPHABET = "BCDFGHJKMNPQRSTVWXZ"
CONFIRM_PATH = "/factory/device"
_NO_STORE = {"Cache-Control": "no-store"}
GONE = "this code expired, was used already or does not exist; run the login again"


class DeviceCodeIn(BaseModel):
    device_code: str = Field(min_length=1, max_length=200, repr=False)


class UserCodeIn(BaseModel):
    user_code: str = Field(min_length=1, max_length=40)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normal_user_code(text: str) -> str:
    """The user code as typed, upper-cased, with dashes and spaces dropped."""
    return "".join(c for c in text.upper() if c.isalnum())


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _workspace_repos(workspace_id: str) -> list[str]:
    """Every repository of the workspace: what a login that names none asks for."""
    from src.api.auto_review import get_auto_review_store

    configs = await asyncio.to_thread(get_auto_review_store().list_for_workspace, workspace_id)
    return [c.repo_slug for c in configs]


@router.post("/device/start")
def start(payload: RegisterIn, _protocol: int = Depends(protocol_spoken)) -> JSONResponse:
    from src.config import get_settings
    from src.db.models import FactoryDeviceCode

    now = _now()
    device_code = "cfd_" + secrets.token_urlsafe(32)
    user_code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    with _session() as s:
        s.execute(sa.delete(FactoryDeviceCode).where(
            FactoryDeviceCode.expires_at < now - timedelta(hours=1)))
        live = s.scalar(sa.select(sa.func.count()).select_from(FactoryDeviceCode).where(
            FactoryDeviceCode.expires_at > now)) or 0
        if live >= MAX_LIVE:
            s.commit()
            raise HTTPException(status_code=429, detail="too many logins in flight; try later")
        s.add(FactoryDeviceCode(
            device_code_hash=_hash(device_code), user_code_hash=_hash(user_code),
            request=payload.model_dump(mode="json"),
            expires_at=now + timedelta(seconds=EXPIRES_SECONDS)))
        s.commit()
    shown = f"{user_code[:4]}-{user_code[4:]}"
    base = (get_settings().public_base_url or "").strip().rstrip("/")
    return JSONResponse(headers=_NO_STORE, content={
        "device_code": device_code,
        "user_code": shown,
        "verification_path": CONFIRM_PATH,
        "verification_path_complete": f"{CONFIRM_PATH}?code={shown}",
        "verification_uri": f"{base}{CONFIRM_PATH}" if base else None,
        "expires_in": EXPIRES_SECONDS,
        "interval": INTERVAL_SECONDS,
    })


@router.post("/device/confirm")
async def confirm(
    payload: UserCodeIn,
    request: Request,
    workspace_id: str = Depends(current_workspace_id),
    user: User = Depends(get_current_user),
) -> JSONResponse:
    """The signed-in person confirms the code their terminal shows, in the
    active workspace. 403 without factory access; 404 for a code that is
    unknown, expired or confirmed already."""
    from src.db.models import FactoryDeviceCode
    from src.factory.access import user_has_access

    def allowed() -> bool:
        with _session() as s:
            return user_has_access(s, user, workspace_id)

    if not await asyncio.to_thread(allowed):
        raise HTTPException(status_code=403, detail="you have no Software Factory access here")
    code_hash = _hash(normal_user_code(payload.user_code))

    def pending() -> dict | None:
        with _session() as s:
            row = s.scalar(sa.select(FactoryDeviceCode).where(
                FactoryDeviceCode.user_code_hash == code_hash))
            if row is None or row.confirmed_at is not None or _aware(row.expires_at) <= _now():
                return None
            return dict(row.request or {})

    asked = await asyncio.to_thread(pending)
    if asked is None:
        raise HTTPException(status_code=404, detail="no such code waiting; run the login again")
    wanted = list(asked.get("repo_slugs") or []) or await _workspace_repos(workspace_id)
    repos = await _repos_the_person_may_read(user, workspace_id, wanted)
    if not repos:
        raise HTTPException(status_code=422, detail=(
            "none of these repositories is one of this workspace's that you may read"))

    def take() -> bool:
        with _session() as s:
            done = s.execute(sa.update(FactoryDeviceCode).where(
                FactoryDeviceCode.user_code_hash == code_hash,
                FactoryDeviceCode.confirmed_at.is_(None),
                FactoryDeviceCode.expires_at > _now(),
            ).values(confirmed_at=_now(), confirmed_by=user.id, workspace_id=workspace_id,
                     repo_slugs=repos).execution_options(synchronize_session=False))
            s.commit()
            return done.rowcount == 1

    if not await asyncio.to_thread(take):
        raise HTTPException(status_code=404, detail="no such code waiting; run the login again")
    _audit(action="factory.runner_device_confirmed", actor=user.email, actor_id=user.id,
           workspace_id=workspace_id, target=f"device:{code_hash[:12]}", ip=client_ip(request),
           detail={"name": asked.get("name"), "repos": repos})
    return JSONResponse(headers=_NO_STORE, content={
        "name": asked.get("name", ""), "os": asked.get("os", ""), "repo_slugs": repos})


@router.post("/device/token")
def token(payload: DeviceCodeIn, request: Request,
          users: UserStore = Depends(get_users),
          _protocol: int = Depends(protocol_spoken)) -> JSONResponse:
    """202 ``{"status": "pending"}`` until the person confirms; then, once,
    201 with the runner id and token. 410 for a code that expired, was
    handed out already or never was; 403 when the confirming person no
    longer has factory access."""
    from src.db.models import FactoryDeviceCode
    from src.factory.access import user_has_access

    code_hash = _hash(payload.device_code)
    now = _now()
    with _session() as s:
        row = s.get(FactoryDeviceCode, code_hash)
        if row is None or row.delivered_at is not None or _aware(row.expires_at) <= now:
            raise HTTPException(status_code=410, detail=GONE)
        if row.confirmed_at is None:
            return JSONResponse(status_code=202, content={"status": "pending"}, headers=_NO_STORE)
        taken = s.execute(sa.update(FactoryDeviceCode).where(
            FactoryDeviceCode.device_code_hash == code_hash,
            FactoryDeviceCode.delivered_at.is_(None),
        ).values(delivered_at=now).execution_options(synchronize_session=False))
        if taken.rowcount != 1:
            s.rollback()
            raise HTTPException(status_code=410, detail=GONE)
        workspace_id, slugs = row.workspace_id or "", list(row.repo_slugs or [])
        asked = RegisterIn.model_validate(row.request or {})
        user = users.get_by_id(row.confirmed_by or "")
        if user is None or not user.is_active or not user_has_access(s, user, workspace_id):
            s.commit()  # the code is spent either way
            raise HTTPException(status_code=403, detail="you have no Software Factory access here")
        try:
            out = svc.register_local_runner(s, user=user, workspace_id=workspace_id,
                                            payload=asked, repo_slugs=slugs)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None
        s.commit()
    _audit(action="factory.runner_registered", actor=user.email, actor_id=user.id,
           workspace_id=workspace_id, target=f"runner:{out.runner_id}", ip=client_ip(request),
           detail={"placement": "local", "name": asked.name, "repos": slugs, "via": "device"})
    return JSONResponse(status_code=201, content=out.model_dump(mode="json"), headers=_NO_STORE)


@router.get("/runners")
async def my_runners(workspace_id: str = Depends(current_workspace_id),
                     user: User = Depends(get_current_user)) -> JSONResponse:
    """The person's own live runners in the active workspace, newest first."""
    from src.db.models import FactoryRunner
    from src.factory.access import user_has_access

    def read() -> list[dict] | None:
        with _session() as s:
            if not user_has_access(s, user, workspace_id):
                return None
            rows = s.scalars(sa.select(FactoryRunner).where(
                FactoryRunner.workspace_id == workspace_id,
                FactoryRunner.owner_user_id == user.id,
                FactoryRunner.revoked_at.is_(None),
            ).order_by(FactoryRunner.created_at.desc())).all()
            return [{
                "id": r.id, "name": r.name, "placement": r.placement,
                "os": str((r.capabilities or {}).get("os") or ""),
                "engines": [str(e.get("name", "")) for e in (r.capabilities or {}).get("engines", [])
                            if isinstance(e, dict)],
                "repo_slugs": list(r.repo_slugs or []),
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
            } for r in rows]

    runners = await asyncio.to_thread(read)
    if runners is None:
        raise HTTPException(status_code=403, detail="you have no Software Factory access here")
    return JSONResponse(content={"runners": runners}, headers=_NO_STORE)


__all__ = ["router"]
