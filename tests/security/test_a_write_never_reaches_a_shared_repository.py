"""A token that can write reads a share, and a write never reaches it.

A share is consent to READ. Until now a token that could write read no share, which kept
the two apart by leaving the reading out. That left a person who signed in with the
defaults of the browser (which tick `write:docs`) without every repository shared with their
workspace. Now every token of a person reads the shares, and the boundary is where it was
always meant to be: every verb that changes anything resolves the repository from the
workspace's OWN registry, and a repository another workspace shares is not in it.

What this pins, through the HTTP server's own call path (scope gate, guard, envelope):

* a token with write scopes reads the share through the code-reading tools and
  `list_accessible_repos`;
* every write path (docs import, doc generation, auto-review switch, dependency audit,
  indexing, PR review, the cross-repository migration) answers a shared repository with
  the plain "shared repositories are read-only" sentence and changes nothing;
* a name that is no repository of the caller's and no share answers as it always did, so
  the sentence discloses nothing the reader does not see in their own listing;
* `search_code` and `ask_code` on a shared repository give the same access decision as
  the code-reading tools: shares only with live consent.
"""

from __future__ import annotations

import asyncio
import json

import mcp.types as types
import pytest

from tests.security.mcp_world import FOREIGN, SHARED, SHARED_MARKER
from tests.security.share_world import end_share, make_share

READ_ONLY = "shared repositories are read-only"


@pytest.fixture(autouse=True)
def _async_database(mcp_world, monkeypatch):
    """The verbs open an async session on the world's database."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from src.db import session as session_mod
    from src.mcp_server import http_app
    from tests.security.mcp_world import _sqlite_booleans

    url = f"sqlite+aiosqlite:///{mcp_world.engine.url.database}"
    engine = create_async_engine(url)
    event.listen(engine.sync_engine, "connect", _sqlite_booleans)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(http_app, "_SYNC_ENGINE", mcp_world.engine, raising=False)
    monkeypatch.setattr(session_mod, "_engine", engine)
    monkeypatch.setattr(session_mod, "_session_factory",
                        async_sessionmaker(engine, expire_on_commit=False))


@pytest.fixture(autouse=True)
def _no_call_in_flight():
    from src.mcp_server import callctx

    callctx.reset()
    yield
    callctx.reset()


def _call(world, bearer: str, tool: str, **arguments):
    """Call a tool of the full HTTP server as ``bearer``; returns (result, text)."""
    from src.mcp_server import http_app

    world.as_(bearer)
    mcp = http_app._build_mcp()
    handler = mcp._mcp_server.request_handlers[types.CallToolRequest]
    req = types.CallToolRequest(method="tools/call", params=types.CallToolRequestParams(
        name=tool, arguments=arguments))
    result = asyncio.run(handler(req)).root
    return result, "".join(c.text for c in result.content if hasattr(c, "text"))


def _writer(world, who: str = "owner") -> str:
    """A self token that can write (every write scope), the person's own access."""
    bearer, view = world.self_token(who, write=True)
    assert view.allow_write and "write:docs" in view.scopes
    return bearer


def _refused(text: str) -> dict:
    body = json.loads(text)
    assert body.get("ok") is False, text
    assert READ_ONLY in body["error"].lower(), body
    return body


# ─── a token that can write reads the share ──────────────────────────


def test_a_token_that_can_write_lists_the_share_with_the_repositories_it_may_read(mcp_world):
    make_share(mcp_world)
    result, text = _call(mcp_world, _writer(mcp_world), "list_accessible_repos")
    assert not result.isError, text
    assert SHARED in text and FOREIGN not in text


def test_a_token_that_can_write_reads_the_shared_code_through_the_code_tools(mcp_world):
    make_share(mcp_world)
    bearer = _writer(mcp_world)
    _, repos = _call(mcp_world, bearer, "repos")
    assert SHARED in repos
    _, found = _call(mcp_world, bearer, "grep", pattern=SHARED_MARKER, repo=SHARED)
    assert SHARED_MARKER in found, found
    result, body = _call(mcp_world, bearer, "read_symbol", name="handler", repo=SHARED)
    assert not result.isError and "handler" in body, body


def test_the_same_token_reads_nothing_of_a_repository_nobody_shared(mcp_world):
    make_share(mcp_world)
    _, repos = _call(mcp_world, _writer(mcp_world), "repos")
    assert FOREIGN not in repos


def test_a_share_that_ended_is_not_read_by_a_token_that_can_write(mcp_world):
    s1 = make_share(mcp_world)
    bearer = _writer(mcp_world)
    assert SHARED in _call(mcp_world, bearer, "repos")[1]
    end_share(mcp_world, s1)
    assert SHARED not in _call(mcp_world, bearer, "repos")[1]


# ─── and nothing that writes reaches it ──────────────────────────────


def test_import_repo_docs_refuses_a_shared_repository(mcp_world):
    make_share(mcp_world)
    result, text = _call(mcp_world, _writer(mcp_world), "import_repo_docs", repo=SHARED)
    _refused(text)
    assert not result.isError


@pytest.mark.parametrize("tool,arguments", [
    ("generate_docs", {"repo_slugs": [SHARED]}),
    ("set_auto_review", {"repo_slugs": [SHARED], "enabled": True}),
    ("start_dep_audit", {"repo_slugs": [SHARED]}),
    ("review_pr", {"repo_slug": SHARED, "number": 1}),
])
def test_every_write_tool_that_names_a_repository_refuses_a_shared_one(mcp_world, tool, arguments):
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), tool, **arguments)
    _refused(text)


def test_indexing_a_shared_repository_is_refused_and_starts_nothing(mcp_world):
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), "index_repo", repo_slugs=[SHARED])
    _refused(text)


def test_the_sentence_is_said_only_to_somebody_who_reads_the_share(mcp_world):
    """Nobody shared FOREIGN with the caller, so it answers as a repository that is not
    there; a sentence about "shared repositories" would tell them it exists."""
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), "import_repo_docs", repo=FOREIGN)
    body = json.loads(text)
    assert body["ok"] is False
    assert "shared" not in body["error"].lower(), body
    assert "Not registered in this workspace" in body["error"]


def test_a_token_that_cannot_write_is_stopped_before_any_of_it(mcp_world):
    make_share(mcp_world)
    bearer, _ = mcp_world.self_token("owner")  # read-only
    result, text = _call(mcp_world, bearer, "import_repo_docs", repo=SHARED)
    assert result.isError and "Required scope" in text, text


def test_migrate_consumers_never_changes_a_repository_read_through_a_share(mcp_world, monkeypatch):
    """The one write verb that looks repositories up by the caller's READ access, not by the
    workspace registry. The share is read, so it is in that list: it is skipped by name,
    and its callers are not even looked up."""
    from src.mcp_server import http_app

    make_share(mcp_world)

    def _never(*_a, **_k):
        raise AssertionError("a shared repository must not be read for a migration")

    monkeypatch.setattr(http_app, "_project_repo_slugs", lambda _pid: [SHARED])
    monkeypatch.setattr(http_app, "_legacy_callers", _never)
    result, text = _call(mcp_world, _writer(mcp_world), "migrate_consumers",
                         project_id="p", symbol="helper", old_text="a", new_text="b")
    assert not result.isError, text
    rows = json.loads(text)["results"]
    assert [r["status"] for r in rows] == ["skipped"], rows
    assert READ_ONLY in rows[0]["reason"].lower()


# ─── an existing developer token works on the one endpoint ───────────


DEV_TOOLS = {"repos", "find", "outline", "read_symbol", "refs", "grep", "map", "ask",
             "inspect_external", "docs", "howto", "skills", "brief"}


def _dev_pat(world):
    """What was issued before `/mcp/` served the code tools: a personal access token of
    the `dev` profile, scope `read:code` and nothing else."""
    from tests.security.mcp_world import WILD

    bearer, view = world.issue("mn", [WILD], kind="pat", profile="dev")
    assert list(view.scopes) == ["read:code"], view.scopes
    return bearer


def test_an_existing_read_code_token_lists_the_code_tools_on_the_one_endpoint(mcp_world):
    from src.mcp_server import http_app

    mcp_world.as_(_dev_pat(mcp_world))
    mcp = http_app._build_mcp()
    handler = mcp._mcp_server.request_handlers[types.ListToolsRequest]
    listed = asyncio.run(handler(types.ListToolsRequest(method="tools/list"))).root.tools
    assert {t.name for t in listed} == DEV_TOOLS


def test_an_existing_read_code_token_reads_through_the_one_endpoint(mcp_world):
    from tests.security.mcp_world import WILD

    bearer = _dev_pat(mcp_world)
    result, text = _call(mcp_world, bearer, "repos")
    assert not result.isError and WILD in text, text
    assert FOREIGN not in text


def test_an_existing_read_code_token_is_still_stopped_at_every_other_tool(mcp_world):
    bearer = _dev_pat(mcp_world)
    for tool, arguments in (("list_projects", {}), ("get_my_access", {"repo_slug": "x"}),
                            ("import_repo_docs", {"repo": SHARED})):
        result, text = _call(mcp_world, bearer, tool, **arguments)
        assert result.isError and "Required scope" in text, (tool, text)


def test_an_existing_read_code_token_reads_a_share_on_the_one_endpoint(mcp_world):
    make_share(mcp_world)
    result, text = _call(mcp_world, _dev_pat(mcp_world), "repos")
    assert SHARED in text, text


# ─── search_code / ask_code on a shared repository ───────────────────


def test_search_code_finds_in_a_shared_repository_the_way_find_does(mcp_world):
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), "search_code",
                    kind="search", query="handler", repo_slug=SHARED)
    body = json.loads(text)
    assert body["ok"] is True and body["shared"] is True and body["read_only"] is True, body
    assert body["answered_by"] == "find" and "handler" in body["result"]


def test_search_code_usages_on_a_shared_repository_is_refs(mcp_world):
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), "search_code",
                    kind="usages", query="helper", repo_slug=SHARED)
    body = json.loads(text)
    assert body["ok"] is True and body["answered_by"] == "refs", body


@pytest.mark.parametrize("kind", ["owner", "architecture"])
def test_search_code_owner_and_architecture_name_the_tools_that_read_a_share(mcp_world, kind):
    make_share(mcp_world)
    _, text = _call(mcp_world, _writer(mcp_world), "search_code",
                    kind=kind, repo_slug=SHARED, path="src/app.py")
    body = json.loads(text)
    assert body["ok"] is False
    for tool in ("find", "read_symbol", "refs"):
        assert tool in body["error"], body


def test_search_code_on_a_share_is_refused_when_the_share_is_not_live(mcp_world):
    s1 = make_share(mcp_world)
    bearer = _writer(mcp_world)
    end_share(mcp_world, s1)
    _, text = _call(mcp_world, bearer, "search_code", kind="search", query="handler",
                    repo_slug=SHARED)
    body = json.loads(text)
    assert body["ok"] is False and "Not registered in this workspace" in body["error"], body


def test_ask_code_on_a_share_whose_owner_did_not_allow_questions_points_to_the_other_tools(mcp_world):
    make_share(mcp_world, allow_ask=False)
    _, text = _call(mcp_world, _writer(mcp_world), "ask_code",
                    question="what does handler do?", repo_slugs=[SHARED])
    body = json.loads(text)
    assert body["ok"] is False
    assert "not allowed questions" in body["error"] or "has not allowed" in body["error"], body
    assert "find" in body["error"] and "read_symbol" in body["error"]
    assert "Not registered" not in body["error"]


def test_ask_code_on_a_repository_nobody_shared_still_says_it_is_not_there(mcp_world):
    make_share(mcp_world, allow_ask=False)
    _, text = _call(mcp_world, _writer(mcp_world), "ask_code",
                    question="what does it do?", repo_slugs=[FOREIGN])
    body = json.loads(text)
    assert body["ok"] is False and "Not registered in this workspace" in body["error"], body
