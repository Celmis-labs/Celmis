"""Five small leaks, one test file.

* A failed background job stored its traceback in `sync_jobs.last_error`, and
  `GET /api/jobs` served it, with the job payload, to any member (viewer
  included).
* The alert-ingest secret and the invite token sit in URL paths that uvicorn's
  access log wrote out in full.
* Private `/api/` answers carried no `Cache-Control`.
* `GET /api/vector-store` handed every member the store's internal address.
"""

from __future__ import annotations

import io
import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

# ─── the job row keeps a type and a short message, not a traceback ───


def test_a_failed_job_stores_type_and_short_message_only() -> None:
    from src.sync.worker import failure_summary

    try:
        raise RuntimeError("clone failed\nfatal: could not read from /srv/data/repos/x")
    except RuntimeError as exc:
        got = failure_summary(exc)
    assert got.startswith("RuntimeError: clone failed")
    assert "\n" not in got and "Traceback" not in got and 'File "' not in got


def test_a_failed_job_redacts_a_token_in_a_clone_url() -> None:
    from src.sync.worker import failure_summary

    secret = "ghs_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    got = failure_summary(RuntimeError(
        f"git clone https://x-access-token:{secret}@github.com/acme/app.git failed"))
    assert secret not in got and "x-access-token:" not in got


def test_a_long_message_is_cut_and_an_empty_one_still_names_the_type() -> None:
    from src.sync.worker import failure_summary

    assert len(failure_summary(ValueError("x" * 5000))) < 340
    assert failure_summary(KeyError()) == "KeyError"
    assert failure_summary(TimeoutError()) == "TimeoutError"


# ─── GET /api/jobs: details for workspace admins only ────────────────

ROW = {"id": "j1", "kind": "index", "status": "dead", "attempts": 5,
       "last_error": "RuntimeError: boom at /srv/x", "payload": {"repo": "acme/app"},
       "workspace_id": "ws1", "next_run_at": None}


def _list_jobs(monkeypatch, *, admin: bool):
    from src.api.routers import jobs

    monkeypatch.setattr(jobs.jq, "list_jobs", lambda **kw: [dict(ROW)])
    monkeypatch.setattr(jobs, "is_workspace_admin", lambda user, ws: admin)
    user = SimpleNamespace(is_admin=False, id="u1", email="u@example.com")
    return jobs.list_jobs(status=None, kind=None, limit=10, user=user, workspace_id="ws1")


def test_a_member_sees_the_job_but_not_its_error_or_payload(monkeypatch) -> None:
    [row] = _list_jobs(monkeypatch, admin=False)
    assert (row["id"], row["kind"], row["status"], row["attempts"]) == ("j1", "index", "dead", 5)
    assert row["last_error"] is None
    assert row["payload"] == {}
    assert "boom" not in repr(row) and "acme/app" not in repr(row)


def test_a_workspace_admin_still_sees_everything(monkeypatch) -> None:
    [row] = _list_jobs(monkeypatch, admin=True)
    assert row["last_error"] == ROW["last_error"] and row["payload"] == ROW["payload"]


# ─── alert ingest: header form, path form kept ───────────────────────


@pytest.fixture
def alerts_client(monkeypatch):
    from src.api.routers import alerts
    from src.db.session import get_async_session

    added: list = []

    class _Session:
        def add(self, row) -> None:
            added.append(row)

        async def commit(self) -> None: ...

    async def _session():
        yield _Session()

    async def _no_dispatch(*a, **kw) -> None: ...

    monkeypatch.setattr(alerts, "_load_secret", lambda ws: "s3cret-value" if ws == "ws1" else None)
    monkeypatch.setattr(alerts, "_dispatch_alerts", _no_dispatch)
    app = FastAPI()
    app.include_router(alerts.router)
    app.dependency_overrides[get_async_session] = _session
    return TestClient(app), added


BODY = {"title": "disk full", "body": "94%", "severity": "critical"}


def test_the_token_in_a_header_is_accepted(alerts_client) -> None:
    client, added = alerts_client
    r = client.post("/webhook/alerts", json=BODY, headers={"X-Celmis-Ingest-Token": "ws1.s3cret-value"})
    assert r.status_code == 202 and r.json()["created"] == 1 and len(added) == 1


def test_a_bearer_token_is_accepted_too(alerts_client) -> None:
    client, _ = alerts_client
    r = client.post("/webhook/alerts", json=BODY, headers={"Authorization": "Bearer ws1.s3cret-value"})
    assert r.status_code == 202


@pytest.mark.parametrize("headers", [
    {}, {"X-Celmis-Ingest-Token": "ws1.wrong"}, {"X-Celmis-Ingest-Token": "ws9.s3cret-value"},
    {"X-Celmis-Ingest-Token": "nodot"}, {"Authorization": "Basic ws1.s3cret-value"},
])
def test_a_missing_or_wrong_header_token_is_a_404(alerts_client, headers) -> None:
    client, added = alerts_client
    assert client.post("/webhook/alerts", json=BODY, headers=headers).status_code == 404
    assert added == []


def test_the_path_form_keeps_working(alerts_client) -> None:
    client, added = alerts_client
    assert client.post("/webhook/alerts/ws1.s3cret-value", json=BODY).status_code == 202
    assert len(added) == 1
    assert client.post("/webhook/alerts/ws1.wrong", json=BODY).status_code == 404


# ─── the access log masks credentials in paths ───────────────────────

LINE_ARGS = ("10.0.0.1:5000", "POST", "/webhook/alerts/ws1.s3cret-value", "1.1", 202)


def _access_line(path: str) -> str:
    """One line as uvicorn formats it, through the real logger and the filter."""
    from src.security.access_log_filter import install_access_log_masking

    install_access_log_masking()
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("uvicorn.access")
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        logger.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1:5000", "GET", path, "1.1", 200)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
    return buf.getvalue()


@pytest.mark.parametrize("path, secret", [
    ("/webhook/alerts/ws1.s3cret-value", "s3cret-value"),
    ("/backend/webhook/alerts/ws1.s3cret-value?x=1", "s3cret-value"),
    ("/api/invites/preview/inv_TOKEN-abc123", "inv_TOKEN-abc123"),
    ("/api/onec/external/ticket-xyz", "ticket-xyz"),
])
def test_the_access_log_masks_the_credential_segment(path, secret) -> None:
    line = _access_line(path)
    assert secret not in line
    assert "[redacted]" in line and "200" in line


def test_other_paths_are_logged_as_they_were() -> None:
    assert "/api/repos/acme-app?limit=5" in _access_line("/api/repos/acme-app?limit=5")
    assert "/api/invites/abc/revoke" in _access_line("/api/invites/abc/revoke")


def test_the_app_installs_the_masking_and_the_no_store_middleware() -> None:
    from src.api.cache_headers import NoStoreMiddleware
    from src.api.main import app

    assert any(m.cls is NoStoreMiddleware for m in app.user_middleware)
    logger = logging.getLogger("uvicorn.access")
    assert any(type(f).__name__ == "SecretPathFilter" for f in logger.filters)


# ─── Cache-Control: no-store on private API answers ──────────────────


def _store_app() -> TestClient:
    from src.api.cache_headers import NoStoreMiddleware

    async def plain(request):
        return JSONResponse({"ok": True})

    async def own_policy(request):
        return JSONResponse({"ok": True}, headers={"Cache-Control": "public, max-age=60"})

    async def error(request):
        return JSONResponse({"detail": "no"}, status_code=403)

    app = Starlette(routes=[
        Route("/api/me", plain), Route("/api/pinned", own_policy), Route("/api/denied", error),
        Route("/healthz", plain), Route("/apiary", plain),
    ])
    app.add_middleware(NoStoreMiddleware)
    return TestClient(app)


def test_an_api_answer_without_a_policy_gets_no_store() -> None:
    client = _store_app()
    assert client.get("/api/me").headers["cache-control"] == "no-store"
    assert client.get("/api/denied").headers["cache-control"] == "no-store"


def test_an_answer_that_chose_its_own_policy_keeps_it() -> None:
    assert _store_app().get("/api/pinned").headers["cache-control"] == "public, max-age=60"


def test_paths_outside_api_are_left_alone() -> None:
    client = _store_app()
    assert "cache-control" not in client.get("/healthz").headers
    assert "cache-control" not in client.get("/apiary").headers


# ─── GET /api/vector-store: the address is for admins ────────────────


@pytest.mark.parametrize("is_admin, shown", [(True, "http://qdrant:6333"), (False, "")])
def test_the_vector_store_address_is_shown_to_admins_only(monkeypatch, is_admin, shown) -> None:
    from src.api.routers import vector_store
    from src.retrieval import vector_store as vs

    monkeypatch.setattr(vs, "load_store_config", lambda: {
        "type": "qdrant", "url": "http://qdrant:6333", "api_key_set": False, "source": "env"})
    out = vector_store.get_config(user=SimpleNamespace(is_admin=is_admin))
    assert out.url == shown
    assert out.type == "qdrant" and out.source == "env"
