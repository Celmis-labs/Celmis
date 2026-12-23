# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The runner protocol over HTTP (design §5.1, §17.4): what a runner calls.

    POST /api/factory/runner/register                   a person registers a LOCAL runner
    POST /api/factory/runner/runners/{runner_id}/revoke its owner, or a grantor, revokes one
    POST /api/factory/runner/claim                      runner token → a Claim, or 204
    POST /api/factory/runner/heartbeat                  runner token → 204 (the runner itself)
    POST /api/factory/runner/runs/{run_id}/heartbeat    runner token + lease → Control
    POST /api/factory/runner/runs/{run_id}/events       runner token + lease → EventAck
    POST /api/factory/runner/runs/{run_id}/result       runner token + lease → the final status

    A server run's data plane, runner token + lease in ``Celmis-Run-Lease``:
    GET  /api/factory/runner/runs/{run_id}/bundles/{slug}  the bundle the pipeline made
    PUT  /api/factory/runner/runs/{run_id}/patches/{slug}  the patch series of a repository
    PUT  /api/factory/runner/runs/{run_id}/transcript      the engine's transcript
    GET  /api/factory/runner/runs/{run_id}/transcript

The runner's token travels as ``Authorization: Bearer cfr_…``; the lease
inside the body, as the contract has it (src/factory/protocol.py), and in the
``Celmis-Run-Lease`` header on the data plane, which has no JSON body. A data
plane request without the runner token, the protocol header and the run's
lease is answered like any other request for a run that is not the caller's:
404 (401 and 426 for the token and the version, before anything else). Each
answer says ``Cache-Control: no-store``; a body larger than its limit is 413. What each
credential opens, and why a per-run refusal is a 404, is in
src/ee/factory/runner_service.py.

Registration is for a signed-in person WITH factory access in the active
workspace (src/factory/access.py), and makes a LOCAL runner on the
repositories of that workspace the person may read: the body cannot ask for
a server runner (the contract allows only ``local``). Server runners come
from the command line (``analyzer factory add-server-runner``).

A claim waits up to ``wait`` seconds (at most CLAIM_WAIT_SECONDS) for a run
to take, then answers 204.

Secrets: the runner token appears in exactly one response, the registration's;
the lease and the run's MCP token in exactly one, the claim's. Both answers
say ``Cache-Control: no-store``. Nothing here logs a token or a lease: the log
lines carry run and runner ids. A 422 does not echo a lease either (the
validation handler of src/api/main.py redacts the field).

An enterprise feature: mounted by ``src.ee.mount_enterprise`` when the licence
grants ``factory``, and asked about the licence again on every request.
"""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from src.api.deps import client_ip, code_readable_repo_slugs, current_workspace_id, get_current_user
from src.ee.factory import runner_service as svc
from src.factory import model_key, run_token
from src.factory.protocol import (
    CLAIM_WAIT_SECONDS,
    LEASE_HEADER,
    PROTOCOL_HEADER,
    PROTOCOL_SUPPORTED,
    PROTOCOL_VERSION,
    ClaimIn,
    Control,
    EventAck,
    EventBatch,
    Heartbeat,
    RegisterIn,
    Result,
    RunnerHeartbeat,
    claim_json,
)
from src.users import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/factory/runner", tags=["factory"])

#: How often a waiting claim looks for work again.
POLL_SECONDS = 2.0
_NO_STORE = {"Cache-Control": "no-store"}


def _session():  # noqa: ANN202
    from sqlalchemy.orm import Session

    from src.access.resolver import _sync_engine

    return Session(_sync_engine())


def _http(exc: svc.Refused) -> HTTPException:
    detail: object = exc.detail
    if exc.extra:
        detail = {"message": exc.detail, **exc.extra}
    return HTTPException(status_code=exc.status_code, detail=detail)


def _audit(**kw) -> None:
    from src.security import audit

    audit.record_action(**kw)


def protocol_spoken(
    version: str | None = Header(default=None, alias=PROTOCOL_HEADER),
) -> int:
    """The runner protocol version the client names; 426 with the supported
    range for a missing or unsupported one (design §18.3 a)."""
    low, high = PROTOCOL_SUPPORTED
    spoken = int(version) if version and version.isdigit() and len(version) <= 6 else None
    if spoken is None or not low <= spoken <= high:
        raise HTTPException(
            status_code=426,
            detail={"message": f"this instance speaks runner protocol {low}–{high}; "
                               "update the runner", "supported": {"min": low, "max": high}},
            headers={PROTOCOL_HEADER: str(PROTOCOL_VERSION)})
    return spoken


def current_runner(authorization: str | None = Header(default=None),
                   _protocol: int = Depends(protocol_spoken)) -> svc.RunnerRef:
    """The live runner behind the bearer token; 401 for anything else, a
    person's sign-in token included. The protocol version is checked first."""
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    with _session() as s:
        runner = svc.authenticate(s, token)
    if runner is None:
        raise HTTPException(status_code=401, detail="not a runner token, or the runner was revoked",
                            headers={"WWW-Authenticate": "Bearer"})
    return runner


# ─── a person: register, revoke ──────────────────────────────────────


async def _repos_the_person_may_read(user: User, workspace_id: str, asked: list[str]) -> list[str]:
    """``asked`` (slugs or full names) among this workspace's own repositories
    the person may read the code of, as slugs, in the order asked."""
    from src.api.auto_review import get_auto_review_store

    configs = await asyncio.to_thread(get_auto_review_store().list_for_workspace, workspace_id)
    canonical: dict[str, str] = {}
    for c in configs:
        canonical[c.repo_slug] = c.repo_slug
        if c.full_name:
            canonical.setdefault(c.full_name, c.repo_slug)
    wanted = list(dict.fromkeys(canonical[a] for a in asked if a in canonical))
    readable = await code_readable_repo_slugs(user, workspace_id, wanted)
    return [s for s in wanted if s in readable]


@router.post("/register", status_code=201)
async def register_runner(
    payload: RegisterIn,
    request: Request,
    workspace_id: str = Depends(current_workspace_id),
    user: User = Depends(get_current_user),
    _protocol: int = Depends(protocol_spoken),
) -> JSONResponse:
    """Register a LOCAL runner of the signed-in person in the active
    workspace. The token is in this answer and nowhere else, ever."""
    from src.factory.access import user_has_access

    def allowed() -> bool:
        with _session() as s:
            return user_has_access(s, user, workspace_id)

    if not await asyncio.to_thread(allowed):
        raise HTTPException(status_code=403, detail="you have no Software Factory access here")
    repos = await _repos_the_person_may_read(user, workspace_id, list(payload.repo_slugs))

    def register():  # noqa: ANN202
        with _session() as s:
            out = svc.register_local_runner(s, user=user, workspace_id=workspace_id,
                                            payload=payload, repo_slugs=repos)
            s.commit()
            return out

    try:
        out = await asyncio.to_thread(register)
    except svc.Refused as exc:
        raise _http(exc) from None
    _audit(action="factory.runner_registered", actor=user.email, actor_id=user.id,
           workspace_id=workspace_id, target=f"runner:{out.runner_id}", ip=client_ip(request),
           detail={"placement": "local", "name": payload.name, "repos": repos})
    return JSONResponse(status_code=201, content=out.model_dump(mode="json"), headers=_NO_STORE)


@router.post("/runners/{runner_id}/revoke", status_code=204)
def revoke_runner(runner_id: str, request: Request,
                  user: User = Depends(get_current_user)) -> Response:
    """Revoke a runner: it can claim nothing more, and the runs it holds are
    cancelled. Its owner, the workspace's owner and the superadmin may; for
    anybody else, as for a runner that does not exist, 404."""
    with _session() as s:
        done = svc.revoke_runner(s, user=user, runner_id=runner_id)
        if done is None:
            s.rollback()
            raise HTTPException(status_code=404, detail="no such runner")
        s.commit()
    run_token.forget(done.token_ids)
    model_key.forget_run_keys(done.run_ids)
    if not done.already or done.run_ids:
        _audit(action="factory.runner_revoked", actor=user.email, actor_id=user.id,
               workspace_id=done.workspace_id, target=f"runner:{done.runner_id}",
               ip=client_ip(request), detail={"run_ids": list(done.run_ids)})
    return Response(status_code=204)


@router.post("/revoke", status_code=204)
def revoke_itself(request: Request, runner: svc.RunnerRef = Depends(current_runner)) -> Response:
    """The runner behind the token revokes itself (`celmis runner logout`):
    it can claim nothing more and the runs it holds are cancelled. A token
    already revoked is 401, like every other route."""
    with _session() as s:
        done = svc.revoke_itself(s, runner)
        s.commit()
    run_token.forget(done.token_ids)
    model_key.forget_run_keys(done.run_ids)
    _audit(action="factory.runner_revoked", actor=f"runner:{runner.id}", actor_id=None,
           workspace_id=done.workspace_id, target=f"runner:{done.runner_id}",
           ip=client_ip(request), detail={"run_ids": list(done.run_ids), "by": "itself"})
    return Response(status_code=204)


@router.get("/whoami")
def whoami(runner: svc.RunnerRef = Depends(current_runner),
           protocol: int = Depends(protocol_spoken)) -> JSONResponse:
    """The runner behind the token, changing nothing (`celmis runner doctor`,
    the desktop app's "connected"): 401 for a token that is no live runner's,
    426 for a protocol this instance does not speak. ``repo_slugs`` are the
    ids claims carry; ``repo_names`` the same repositories as people know them
    (``owner/name``, the slug where none is known), in the same order."""
    from src.api.auto_review import get_auto_review_store

    low, high = PROTOCOL_SUPPORTED
    slugs = list(runner.repo_slugs)
    names = {c.repo_slug: c.full_name
             for c in get_auto_review_store().list_for_workspace(runner.workspace_id)
             if c.full_name}
    return JSONResponse(content={
        "runner_id": runner.id, "workspace_id": runner.workspace_id,
        "placement": runner.placement, "repo_slugs": slugs,
        "repo_names": [names.get(x, x) for x in slugs],
        "protocol": {"spoken": protocol, "min": low, "max": high}}, headers=_NO_STORE)


#: How many tasks ``GET /runner/tasks`` lists, and how many of the newest it reads.
TASKS_LISTED = 50
_TASKS_READ = 500
#: The page's attention words as a runner's list says them.
_TASK_ATTENTION = {"needs_you": "needs_you", "failed": "needs_you", "waiting": "waiting",
                   "running": "running", "queued": "running", "done": "done"}


@router.get("/tasks")
def runner_tasks(request: Request, runner: svc.RunnerRef = Depends(current_runner),
                 protocol: int = Depends(protocol_spoken)) -> JSONResponse:
    """The tasks of the repositories this runner serves that need a person or
    run on this machine, newest first, at most :data:`TASKS_LISTED`
    (``celmis runner tasks``): id, title, status, attention, reason,
    placement, money spent and the page's address; nothing else of the task.
    Read-only, as whoami: no heartbeat, no claim."""
    import sqlalchemy as sa

    from src.api.routers.factory import attention_word
    from src.config import get_settings
    from src.db.models import FactoryRun, FactoryTask
    from src.ee.factory.pipeline import placement_of

    serves = set(runner.repo_slugs)
    base = ((get_settings().public_base_url or "").strip().rstrip("/")
            or str(request.base_url).rstrip("/"))
    out: list[dict] = []
    with _session() as s:
        tasks = [t for t in s.scalars(sa.select(FactoryTask).where(
            FactoryTask.workspace_id == runner.workspace_id)
            .order_by(FactoryTask.updated_at.desc()).limit(_TASKS_READ))
            if serves & set(t.repo_slugs or [])]
        runs: dict[str, list] = {}
        ids = [t.id for t in tasks]
        if ids:
            for r in s.scalars(sa.select(FactoryRun).where(FactoryRun.task_id.in_(ids))):
                runs.setdefault(r.task_id, []).append(r)
        for t in tasks:
            own = sorted(runs.get(t.id, []), key=lambda r: (str(r.created_at), r.attempt))
            newest = own[-1] if own else None
            word = _TASK_ATTENTION.get(attention_word(
                t.status, newest.status if newest else None, t.status_reason or ""), "waiting")
            here = any(r.runner_id == runner.id for r in own)
            if word != "needs_you" and not here:
                continue
            out.append({
                "id": t.id, "title": t.title, "status": t.status, "attention": word,
                "status_reason": t.status_reason or "",
                # Where the task works, as chosen ("Start on my machine"); not
                # its last run's, which is the server's checks of a local one.
                "placement": "local" if placement_of(s, t) is not None else "server",
                "spent_usd": round(sum(float(r.spent_usd or 0) for r in own
                                       if r.model_source != "subscription"), 4),
                "url": f"{base}/factory/{t.id}"})
            if len(out) >= TASKS_LISTED:
                break
    return JSONResponse(content={"tasks": out}, headers=_NO_STORE)


# ─── a runner: claim, its own heartbeat ──────────────────────────────


@router.post("/claim", response_model=None)
async def claim_run(
    payload: ClaimIn,
    request: Request,
    wait: int = Query(CLAIM_WAIT_SECONDS, ge=0, le=CLAIM_WAIT_SECONDS),
    runner: svc.RunnerRef = Depends(current_runner),
    protocol: int = Depends(protocol_spoken),
) -> Response:
    """At most one run for this runner, with its lease and MCP token; 204
    when there was none to take within ``wait`` seconds.

    A runner that went away stops the wait: nothing is taken for a client
    that is no longer listening. If the answer is lost anyway (the
    connection drops while it travels), the runner retries with the same
    ``nonce`` and gets the same run again under a new lease
    (``runner_service.redeliver``), within one lease of the original claim;
    a claim with another nonce
    gets nothing while the runner holds a run, and a runner that never
    comes back loses it to the lease sweeper."""

    def attempt():  # noqa: ANN202
        with _session() as s:
            claim = svc.try_claim(s, runner, list(payload.engines), nonce=payload.nonce,
                                  protocol=protocol,
                                  stages=[st.value for st in payload.stages])
            return None if claim is None else claim_json(claim, protocol)

    deadline = time.monotonic() + wait
    while True:
        if await request.is_disconnected():
            return Response(status_code=204)
        try:
            claim = await asyncio.to_thread(attempt)
        except svc.Refused as exc:
            raise _http(exc) from None
        if claim is not None:
            return JSONResponse(content=claim, headers=_NO_STORE)
        left = deadline - time.monotonic()
        if left <= 0:
            return Response(status_code=204)
        await asyncio.sleep(min(POLL_SECONDS, left))


@router.post("/heartbeat", status_code=204)
def runner_heartbeat(payload: RunnerHeartbeat | None = None,
                     runner: svc.RunnerRef = Depends(current_runner)) -> Response:
    with _session() as s:
        svc.runner_seen(s, runner)
        s.commit()
        if payload is not None and payload.holding is not None:
            svc.release_unheld(s, runner, list(payload.holding))
    return Response(status_code=204)


# ─── a runner, on one run ────────────────────────────────────────────


@router.post("/runs/{run_id}/heartbeat", response_model=Control)
def run_heartbeat(run_id: str, payload: Heartbeat,
                  runner: svc.RunnerRef = Depends(current_runner)) -> Control:
    with _session() as s:
        try:
            return svc.heartbeat(s, runner, run_id, payload.lease)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None


@router.post("/runs/{run_id}/events", response_model=EventAck)
def run_events(run_id: str, payload: EventBatch,
               runner: svc.RunnerRef = Depends(current_runner)) -> EventAck:
    with _session() as s:
        try:
            return svc.store_events(s, runner, run_id, payload)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None


@router.post("/runs/{run_id}/result")
def run_result(run_id: str, payload: Result,
               runner: svc.RunnerRef = Depends(current_runner)) -> dict:
    with _session() as s:
        try:
            status = svc.store_result(s, runner, run_id, payload)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None
    return {"run_id": run_id, "status": status.value}


# ─── a server run's data plane ───────────────────────────────────────


def _lease(lease: str | None = Header(default=None, alias=LEASE_HEADER)) -> str | None:
    return lease


@router.get("/runs/{run_id}/bundles/{slug}")
def run_bundle(run_id: str, slug: str, lease: str | None = Depends(_lease),
               runner: svc.RunnerRef = Depends(current_runner)) -> FileResponse:
    """The `git bundle` of one repository of the run, streamed, to the runner
    holding the run's lease."""
    with _session() as s:
        try:
            found = svc.bundle_file(s, runner, run_id, lease, slug)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None
    return FileResponse(found, media_type="application/octet-stream", headers=_NO_STORE)


async def _body(request: Request, limit: int) -> bytes:
    """The request body, refused with 413 as soon as it passes ``limit``."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=f"at most {limit} bytes")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(status_code=413, detail=f"at most {limit} bytes")
    return bytes(data)


async def _upload(request: Request, runner: svc.RunnerRef, run_id: str, lease: str | None,
                  limit: int, store, patch_slug: str | None = None) -> JSONResponse:  # noqa: ANN001
    def check() -> None:
        with _session() as s:
            svc.check_upload(s, runner, run_id, lease, patch_slug=patch_slug)

    def keep(data: bytes) -> str:
        with _session() as s:
            return store(s, data)

    try:
        await asyncio.to_thread(check)
        data = await _body(request, limit)
        digest = await asyncio.to_thread(keep, data)
    except svc.Refused as exc:
        raise _http(exc) from None
    return JSONResponse(content={"sha256": digest, "bytes": len(data)}, headers=_NO_STORE)


@router.put("/runs/{run_id}/patches/{slug}")
async def run_patch(run_id: str, slug: str, request: Request,
                    lease: str | None = Depends(_lease),
                    runner: svc.RunnerRef = Depends(current_runner)) -> JSONResponse:
    """The `git format-patch` series the runner made on ``slug``; the
    result's ``PatchFile`` names it by the sha256 this answers."""
    return await _upload(
        request, runner, run_id, lease, svc.MAX_PATCH_BYTES,
        lambda s, data: svc.store_patch(s, runner, run_id, lease, slug, data), patch_slug=slug)


@router.put("/runs/{run_id}/transcript")
async def put_transcript(run_id: str, request: Request, lease: str | None = Depends(_lease),
                         runner: svc.RunnerRef = Depends(current_runner)) -> JSONResponse:
    """The engine's transcript, kept for resume (the SessionStore of §17.4
    item 6); each upload replaces the one before."""
    return await _upload(
        request, runner, run_id, lease, svc.MAX_TRANSCRIPT_BYTES,
        lambda s, data: svc.store_transcript(s, runner, run_id, lease, data))


@router.get("/runs/{run_id}/transcript")
def get_transcript(run_id: str, lease: str | None = Depends(_lease),
                   runner: svc.RunnerRef = Depends(current_runner)) -> Response:
    with _session() as s:
        try:
            data = svc.read_transcript(s, runner, run_id, lease)
        except svc.Refused as exc:
            s.rollback()
            raise _http(exc) from None
    return Response(content=data, media_type="application/octet-stream", headers=_NO_STORE)


__all__ = ["POLL_SECONDS", "current_runner", "router"]
