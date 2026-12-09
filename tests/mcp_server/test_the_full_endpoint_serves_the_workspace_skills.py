"""`skills` and `brief` are served on `/mcp/` as well as on `/mcp/dev/`.

The settings page shows `/mcp/` as the address to connect. A person who
connected it and signed in through the browser got the read scopes, and no
`skills` tool: their agent said the workspace had no skills, although the
packs were there. Now the full endpoint serves both tools under `read:code`, as it
serves `howto` and the rest of the code-reading tools. A browser sign-in holds
`read:graph`, which includes `read:code`, and a developer-profile token holds
`read:code` itself, so both reach them.
"""

from __future__ import annotations

import asyncio
import secrets

import pytest


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch):
    monkeypatch.setenv("MCP_JWT_SECRET", secrets.token_urlsafe(48))


def _full():
    from src.mcp_server.http_app import _build_mcp

    return _build_mcp()


def test_the_full_endpoint_serves_skills_and_brief_under_the_code_scope():
    from src.mcp_server import http_app

    tools = _full()._tool_manager._tools
    assert {"skills", "brief"} <= set(tools)
    assert http_app._TOOL_SCOPES["skills"] == http_app._TOOL_SCOPES["brief"] == "read:code"
    assert tools["skills"].annotations.readOnlyHint is True


def test_a_browser_sign_in_may_call_them_and_a_token_without_the_scope_may_not(monkeypatch):
    import mcp.server.auth.middleware.auth_context as ac
    from mcp.server.auth.provider import AccessToken

    from src.mcp_server import guard
    from src.mcp_server.scopes import ScopeError

    # the fake tokens name no person; the refusal of such tokens comes first
    # and is set aside, so what is left to see is the scope
    monkeypatch.setattr(guard, "refuse_if_refused", lambda: None)
    skills = _full()._tool_manager._tools["skills"].fn
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:reviews"]))
    with pytest.raises(ScopeError):
        asyncio.run(skills())

    # the scopes a sign-in through the browser grants on /mcp/ (`read:graph` includes
    # `read:code`: the verifier adds it, so the token the tool sees carries both)
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:groups", "read:graph", "read:code", "read:reviews"]))
    assert isinstance(asyncio.run(skills()), str)

    # a developer-profile token holds `read:code` and nothing else
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:code"]))
    assert isinstance(asyncio.run(skills()), str)


def test_the_developer_profile_asks_for_the_same_scope_and_a_graph_token_satisfies_it(monkeypatch):
    """The one scope opens the two tools on /mcp/ and on /mcp/dev/ alike: a token
    without it is refused on both, and `read:graph` includes it."""
    import mcp.server.auth.middleware.auth_context as ac
    from mcp.server.auth.provider import AccessToken
    from mcp.server.fastmcp.exceptions import ToolError

    from src.mcp_server import guard
    from src.mcp_server.dev_profile import tools_skills

    monkeypatch.setattr(guard, "refuse_if_refused", lambda: None)
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:reviews"]))
    with pytest.raises(ToolError, match="read:code"):
        asyncio.run(tools_skills.skills())
    with pytest.raises(ToolError, match="read:code"):
        asyncio.run(tools_skills.brief("a task"))
    with pytest.raises(ToolError, match="read:code"):
        asyncio.run(tools_skills.brief_on_full("a task"))
    # `read:graph` includes `read:code`
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:graph"]))
    assert isinstance(asyncio.run(tools_skills.skills()), str)
