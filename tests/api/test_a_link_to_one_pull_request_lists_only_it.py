"""A link to one pull request lists that pull request and no other.

The command palette's pull-request row opens /pull-requests narrowed to the
pull request it names (web/lib/pr-list-link.ts). The search field alone
cannot do that: `q=#42` also matches every PR with "42" in its title or its
author. `number=42` matches the number and nothing else.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.deps import current_workspace_id, get_current_user
from src.api.routers import pull_requests as prs_router
from src.db.models import ReviewIssue, ReviewPullRequest
from src.db.session import get_async_session
from tests.api.test_issues_and_pull_requests_are_scoped import (
    _jsonb_as_json_on_sqlite,  # noqa: F401 — registers the JSONB→JSON compile
)

WS = "ws-1"
NOW = datetime.now(UTC)


@asynccontextmanager
async def api(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(ReviewIssue.__table__.create)
        await conn.run_sync(ReviewPullRequest.__table__.create)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        for pid, repo, number, title, author in [
            ("p42", "acme/api", 42, "Add cache", "dana"),
            ("p142", "acme/api", 142, "Bump to 4.2", "dana"),
            ("p7", "acme/api", 7, "Fix bug 42", "dana"),
            ("p8", "acme/api", 8, "Docs", "user42"),
            ("w42", "acme/web", 42, "Other repository", "dana"),
        ]:
            s.add(ReviewPullRequest(
                id=pid, workspace_id=WS, provider="github", repo=repo, number=number,
                title=title, author=author, state="open", reviews_count=1,
                opened_at=NOW, updated_at=NOW))
        await s.commit()

    async def _scope(*_a, **_k):
        return {("github", "acme/api"), ("github", "acme/web")}

    monkeypatch.setattr(prs_router, "_readable_pr_scope", _scope)
    app = FastAPI()
    app.include_router(prs_router.router)

    async def _session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_async_session] = _session
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id="u-1", email="u@test", is_admin=False)
    app.dependency_overrides[current_workspace_id] = lambda: WS
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
    await engine.dispose()


def ids(body: dict) -> list[str]:
    return sorted(i["id"] for i in body["items"])


async def test_the_number_alone_lists_that_pull_request(monkeypatch):
    async with api(monkeypatch) as c:
        body = (await c.get("/api/pull-requests",
                            params={"repo": "acme/api", "number": 42})).json()
        assert ids(body) == ["p42"]
        assert body["total"] == 1


async def test_the_search_field_still_finds_the_number_in_titles(monkeypatch):
    # What the link used to send: #42 and every PR mentioning 42.
    async with api(monkeypatch) as c:
        body = (await c.get("/api/pull-requests",
                            params={"repo": "acme/api", "q": "#42"})).json()
        assert ids(body) == ["p42", "p7", "p8"]


async def test_the_number_with_the_search_text_is_still_that_one(monkeypatch):
    async with api(monkeypatch) as c:
        body = (await c.get("/api/pull-requests",
                            params={"repo": "acme/api", "q": "#42", "number": 42})).json()
        assert ids(body) == ["p42"]


async def test_the_number_without_a_repository_is_that_number_in_each(monkeypatch):
    async with api(monkeypatch) as c:
        body = (await c.get("/api/pull-requests", params={"number": 42})).json()
        assert ids(body) == ["p42", "w42"]


async def test_a_number_that_is_not_one_is_refused(monkeypatch):
    async with api(monkeypatch) as c:
        assert (await c.get("/api/pull-requests", params={"number": 0})).status_code == 422
        assert (await c.get("/api/pull-requests", params={"number": "x"})).status_code == 422


async def test_the_awaiting_list_is_narrowed_by_the_number_too(monkeypatch):
    def item(number: int) -> SimpleNamespace:
        return SimpleNamespace(
            row_id=None, provider="github", repo="acme/api", slug="acme-api",
            number=number, title=f"Waiting {number}", author="dana", url="",
            base="main", created_at=NOW.isoformat(), updated_at=NOW.isoformat())

    async def _awaiting(*_a, **_k):
        return SimpleNamespace(items=[item(42), item(142), item(7)])

    monkeypatch.setattr(prs_router, "_awaiting", _awaiting)
    async with api(monkeypatch) as c:
        body = (await c.get("/api/pull-requests",
                            params={"bucket": "awaiting", "number": 42})).json()
        assert [i["number"] for i in body["items"]] == [42]
