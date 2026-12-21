# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Entering licence keys from the UI — for a global admin.

    GET    /api/license          the keys, what is in force, where from, why not
    PUT    /api/license          {"token": "..."} — verify, ADD to the set, apply now
    DELETE /api/license/{key_id} remove one key entered here, apply now
    DELETE /api/license          remove every key entered here, apply now

An installation holds a SET of keys (src/ee/license.py, "A SET OF KEYS"):
paid modules bought one by one, and a trial beside a paid licence. PUT adds
a key — or, when a key with the same id is already stored, replaces that
one. What is in force is the aggregate of the valid keys; every key is
listed with its own state (``keys``), and the installation id a trial is
issued for is shown beside them (``installation_id``).

Mounted by ``src.ee.mount_enterprise`` ALWAYS, licensed or not: it is how a
community installation becomes an enterprise one without a restart.

Global admins only (``require_admin``): a licence is installation-wide, and
a workspace owner does not decide the edition of everybody else's
installation.

PRECEDENCE
----------
``CELMIS_LICENSE_KEY`` > ``CELMIS_LICENSE_FILE`` > the stored keys. While an
environment variable is set, PUT and DELETE answer 409: storing a key the
variable would shadow is a save that silently does nothing, which is worse
than a refusal that says where the licence is managed.

WHAT TAKES EFFECT, AND WHEN
---------------------------
At once, in this process. PUT mounts the features the new key adds; DELETE
unmounts the features no remaining key grants — and every enterprise route
also re-checks the licence in force per request, so nothing is served on a
licence that is no longer there. The stored keys are read at start-up too,
so the same state survives a restart.

PUT and DELETE are serialised (one write lock per event loop): the store
write and the apply that follows it happen as one step, so two admins acting
at the same moment cannot leave in force something other than what is
stored.

No token is in any response or log line, and the audit rows carry the key
id, customer, features and expiry — never the token.

A note on scale: this applies to the process that answered the request. A
deployment running several API replicas applies a UI change on the others at
their next restart; the shipped compose runs one. A key taken out of
CELMIS_LICENSE_KEY / CELMIS_LICENSE_FILE likewise stays in force until the
restart that reads the variable again.

A trial key is recorded as this installation's one trial only after it is
saved. "One per installation" holds within one database: a copy of the
database carries the same installation id and record (src/ee/installation.py).
"""

from __future__ import annotations

import asyncio
import logging
import weakref
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from src.api.deps import client_ip, require_admin
from src.ee import installation, license_store
from src.ee.license import (
    ENV_FILE,
    ENV_KEY,
    SOURCE_ENV_FILE,
    SOURCE_ENV_KEY,
    SOURCE_UI,
    TRIAL_ALREADY_USED,
    TRIAL_CLOCK_BEHIND,
    TRIAL_INSTALLATION_UNKNOWN,
    TRIAL_KEYS_NOT_CONFIGURED,
    TRIAL_OTHER_INSTALLATION,
    KeyState,
    License,
    LicenseError,
    env_source,
    is_trial_token,
    key_id,
    split_tokens,
    verify,
)
from src.users import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/license", tags=["license", "enterprise"])

#: Far above any real licence (a few hundred bytes). Checked in the handler,
#: not as a pydantic `max_length`: a model error would answer 422 with a list
#: of error objects as `detail`, which the UI cannot show as a sentence.
#: (`verify` refuses above 16 KiB with the same reason.)
_MAX_BODY_CHARS = 64 * 1024

#: One write lock per event loop. asyncio.Lock binds to the loop it is first
#: contended on, and a test process runs several loops (one per TestClient).
_WRITE_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _write_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _WRITE_LOCKS.get(loop)
    if lock is None:
        lock = _WRITE_LOCKS[loop] = asyncio.Lock()
    return lock

_ENV_NAME = {SOURCE_ENV_KEY: ENV_KEY, SOURCE_ENV_FILE: ENV_FILE}

#: LicenseError reasons → what an administrator should read. Anything not
#: listed is shown as "Not a valid Celmis licence: <reason>".
_MESSAGES = {
    "empty": "Paste a licence key first.",
    "expired": "This licence has expired. Ask for a renewed one.",
    "not valid yet": "This licence is not valid yet — its start date is in the future.",
    "wrong issuer": "This is not a Celmis licence (wrong issuer).",
    "signature does not verify":
        "This licence was not signed by Celmis — the signature does not verify. "
        "Check that it was copied whole.",
    "not a JWT": "This is not a licence key — check that it was copied whole.",
    "too large to be a licence": "This is far too large to be a licence key.",
    "grants no feature this build has":
        "This licence grants no feature this version of Celmis has.",
    "several": "Paste one licence key at a time.",
    TRIAL_KEYS_NOT_CONFIGURED: "This version of Celmis does not accept trial keys.",
    TRIAL_ALREADY_USED: "A trial was already used on this installation.",
    TRIAL_CLOCK_BEHIND:
        "This server's clock is more than a day behind a time it has already "
        "seen, so trial keys are off. Correct the clock and try again.",
    TRIAL_OTHER_INSTALLATION:
        "This trial key was issued for another installation. Ask for one for "
        "the installation id shown on this page.",
    TRIAL_INSTALLATION_UNKNOWN:
        "This installation's id could not be read, so a trial key cannot be "
        "checked. Try again once the database is reachable.",
    installation.LEDGER_UNREADABLE:
        "The record of trials could not be read, so a trial key cannot be "
        "checked. Try again once the database is reachable.",
}


class LicenseIn(BaseModel):
    token: str


class LicenseSummaryOut(BaseModel):
    """The aggregate of the valid keys: what is in force."""

    customer: str
    features: list[str]
    issued_at: str
    expires_at: str
    expired: bool
    #: People the installation may hold / sign in through single sign-on,
    #: from the paid keys only; None = unlimited.
    seats: int | None = None
    sso_seats: int | None = None


class LicenseKeyOut(BaseModel):
    """One key of the set. Never the token."""

    #: The key's `jti`, or a hash of the token for a key without one.
    id: str
    #: "paid" | "trial"
    type: str
    #: Where it came from: "env_key", "env_file" or "ui".
    source: str | None = None
    #: Only a key entered in the UI can be removed from the UI.
    removable: bool = False
    #: For a key that did not verify, what it CLAIMS (unverified).
    customer: str | None = None
    features: list[str] = []
    issued_at: str | None = None
    expires_at: str | None = None
    expired: bool = False
    seats: int | None = None
    sso_seats: int | None = None
    #: A trial's limits, e.g. {"tasks": 7, "repos": 4}; None for a paid key.
    limits: dict[str, int] | None = None
    #: Why this key is not in force; None when it is.
    problem: str | None = None


class LicenseStateOut(BaseModel):
    #: "enterprise" | "community"
    edition: str
    #: Where the keys (in force or refused) came from: "env_key",
    #: "env_file", "ui", or None when none was given.
    source: str | None
    #: True while CELMIS_LICENSE_KEY or CELMIS_LICENSE_FILE is set: the UI
    #: shows the keys read-only and PUT / DELETE answer 409.
    managed_by_env: bool
    #: The variable that manages it, for the message — a name, not a value.
    env_variable: str | None = None
    #: Why keys that were given are not in force (e.g. "expired"), summed up.
    problem: str | None = None
    #: The aggregate in force, or None.
    license: LicenseSummaryOut | None = None
    #: Every key, valid or not.
    keys: list[LicenseKeyOut] = []
    #: This installation's id — what a trial key is issued for. None when
    #: the database could not be read.
    installation_id: str | None = None


def _summary(lic: License) -> LicenseSummaryOut:
    return LicenseSummaryOut(
        customer=lic.customer,
        features=sorted(lic.features),
        issued_at=lic.issued_at.isoformat(),
        expires_at=lic.expires_at.isoformat(),
        expired=lic.expired(datetime.now(UTC)),
        seats=lic.seats,
        sso_seats=lic.sso_seats,
    )


def _key_out(state: KeyState, source: str | None) -> LicenseKeyOut:
    now = datetime.now(UTC)
    lic = state.license
    out = LicenseKeyOut(
        id=state.key_id, type=state.kind, source=source,
        removable=source == SOURCE_UI, customer=state.customer,
        expires_at=state.expires_at.isoformat() if state.expires_at else None,
        expired=bool(state.expires_at and now >= state.expires_at),
        problem=state.problem,
    )
    if lic is not None:
        out.features = sorted(lic.features)
        out.issued_at = lic.issued_at.isoformat()
        out.seats, out.sso_seats = lic.seats, lic.sso_seats
        out.limits = dict(lic.limits) if lic.trial else None
    return out


def _state(app: Any, inst: str | None) -> LicenseStateOut:
    from src.ee import runtime

    rt = runtime(app)
    managed = env_source(rt.env)
    return LicenseStateOut(
        edition="enterprise" if rt.license is not None else "community",
        source=rt.source,
        managed_by_env=managed is not None,
        env_variable=_ENV_NAME.get(managed or ""),
        problem=rt.problem,
        license=_summary(rt.license) if rt.license is not None else None,
        keys=[_key_out(k, rt.source) for k in rt.keys],
        installation_id=inst,
    )


async def _state_now(app: Any) -> LicenseStateOut:
    return _state(app, await asyncio.to_thread(installation.try_installation_id))


def _refuse_if_env_managed(app: Any) -> None:
    from src.ee import runtime

    managed = env_source(runtime(app).env)
    if managed is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"The licence is managed by the server environment "
                    f"({_ENV_NAME[managed]}). Change it there and restart the API."),
        )


def _refused(reason: str, user: User) -> HTTPException:
    logger.warning("license_ui_refused reason=%s actor=%s", reason, user.id)
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=_MESSAGES.get(reason, f"Not a valid Celmis licence: {reason}."),
    )


def _detail(lic: License | None, prefix: str = "") -> dict[str, Any]:
    if lic is None:
        return {}
    return {f"{prefix}key_id": lic.key_id, f"{prefix}type": lic.kind,
            f"{prefix}customer": lic.customer,
            f"{prefix}features": sorted(lic.features),
            f"{prefix}expires_at": lic.expires_at.isoformat()}


def _audit(action: str, request: Request, user: User, detail: dict[str, Any]) -> None:
    from src.security.audit import record_action

    record_action(action=action, actor=user.email, actor_id=user.id,
                  target="license", ip=client_ip(request), detail=detail)


def _metadata(tokens: list[str]) -> dict[str, object]:
    """What the store keeps beside the tokens: their ids, never a token."""
    return {"key_ids": [key_id(t) for t in tokens]}


async def _apply_stored(app: Any) -> None:
    """Read the stored keys back and apply them — the same path a restart
    takes. The read (and a trial's database check) runs off the loop; the
    route table is changed on it."""
    from src.ee import apply_license, load_configured, runtime

    loaded = await asyncio.to_thread(load_configured, runtime(app).env)
    apply_license(app, loaded)


@router.get("", response_model=LicenseStateOut)
async def get_license(request: Request,
                      _: User = Depends(require_admin)) -> LicenseStateOut:
    return await _state_now(request.app)


@router.put("", response_model=LicenseStateOut)
async def put_license(body: LicenseIn, request: Request,
                      user: User = Depends(require_admin)) -> LicenseStateOut:
    from src.ee import runtime

    app = request.app
    _refuse_if_env_managed(app)
    if len(body.token) > _MAX_BODY_CHARS:
        raise _refused("too large to be a licence", user)
    tokens = split_tokens(body.token)
    if len(tokens) > 1:
        raise _refused("several", user)
    token = tokens[0] if tokens else ""
    inst: str | None = None
    try:
        if is_trial_token(token):
            inst = await asyncio.to_thread(installation.try_installation_id)
        lic = verify(token, installation_id=inst)
    except LicenseError as exc:
        raise _refused(str(exc), user) from None

    async with _write_lock():
        # A trial is only ASKED about here, and recorded once the key is
        # saved: a save that fails must not use up the installation's trial.
        try:
            if lic.trial:
                await asyncio.to_thread(installation.admit_trial, lic, record=False)
        except LicenseError as exc:
            raise _refused(str(exc), user) from None
        # Read under the lock, so the audit row's "previous" is what this
        # write actually replaced.
        stored = await asyncio.to_thread(license_store.read_tokens)
        previous = next((s.license for s in runtime(app).keys if s.key_id == lic.key_id), None)
        replaced = any(_same_key(t, lic.key_id) for t in stored)
        kept = [t for t in stored if not _same_key(t, lic.key_id)]
        tokens = [*kept, token]
        await asyncio.to_thread(license_store.save_tokens, tokens, metadata=_metadata(tokens))
        if lic.trial:
            try:
                await asyncio.to_thread(installation.admit_trial, lic)
            except LicenseError as exc:
                # Another process took the installation's trial in between:
                # put the store back as it was, and say so.
                await asyncio.to_thread(license_store.save_tokens, stored,
                                        metadata=_metadata(stored))
                raise _refused(str(exc), user) from None
        await _apply_stored(app)
    logger.info("license_ui_saved key=%s type=%s customer=%s features=%s expires_at=%s "
                "actor=%s", lic.key_id, lic.kind, lic.customer,
                ",".join(sorted(lic.features)), lic.expires_at.isoformat(), user.id)
    _audit("license.replaced" if replaced else "license.saved", request, user,
           {**_detail(lic), **_detail(previous, "previous_")})
    return await _state_now(app)


def _same_key(token: str, key: str) -> bool:
    return key_id(token) == key


@router.delete("/{key}", response_model=LicenseStateOut)
async def delete_license_key(key: str, request: Request,
                             user: User = Depends(require_admin)) -> LicenseStateOut:
    from src.ee import runtime

    app = request.app
    _refuse_if_env_managed(app)
    async with _write_lock():
        stored = await asyncio.to_thread(license_store.read_tokens)
        kept = [t for t in stored if not _same_key(t, key)]
        if len(kept) == len(stored):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="No licence key with this id was entered in the UI.")
        removed = next((s.license for s in runtime(app).keys if s.key_id == key), None)
        await asyncio.to_thread(license_store.save_tokens, kept, metadata=_metadata(kept))
        await _apply_stored(app)
    logger.info("license_ui_key_removed key=%s actor=%s", key, user.id)
    _audit("license.removed", request, user,
           {"key_id": key, **_detail(removed, "previous_")})
    return await _state_now(app)


@router.delete("", response_model=LicenseStateOut)
async def delete_license(request: Request,
                         user: User = Depends(require_admin)) -> LicenseStateOut:
    from src.ee import runtime

    app = request.app
    _refuse_if_env_managed(app)
    async with _write_lock():
        previous = runtime(app).license
        removed = await asyncio.to_thread(license_store.delete_token)
        if not removed:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="No licence was entered in the UI.")
        await _apply_stored(app)
    logger.info("license_ui_removed actor=%s", user.id)
    detail: dict[str, Any] = {}
    if previous is not None:
        detail.update(previous_customer=previous.customer,
                      previous_features=sorted(previous.features),
                      previous_expires_at=previous.expires_at.isoformat())
    _audit("license.removed", request, user, detail)
    return await _state_now(app)


__all__ = ["router"]
