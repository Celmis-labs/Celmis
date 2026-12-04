"""`skills` and `brief` are served on `/mcp/` as well as on `/mcp/dev/`.

The settings page shows `/mcp/` as the address to connect. A person who
connected it and signed in through the browser got the read scopes, and no
`skills` tool: their agent said the workspace had no skills, although the
packs were there. Now the full endpoint serves both tools under `read:graph`,
the scope a browser sign-in grants, as it serves `howto`.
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


def test_the_full_endpoint_serves_skills_and_brief_under_the_graph_scope():
    from src.mcp_server import http_app

    tools = _full()._tool_manager._tools
    assert {"skills", "brief"} <= set(tools)
    assert http_app._TOOL_SCOPES["skills"] == http_app._TOOL_SCOPES["brief"] == "read:graph"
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

    # the scopes a sign-in through the browser grants on /mcp/
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:groups", "read:graph", "read:reviews"]))
    assert isinstance(asyncio.run(skills()), str)


def test_the_developer_profile_still_asks_for_its_own_scope(monkeypatch):
    """The graph scope opens the two tools on /mcp/ only: on /mcp/dev/ they still
    need `read:code`, as every tool of that profile does."""
    import mcp.server.auth.middleware.auth_context as ac
    from mcp.server.auth.provider import AccessToken
    from mcp.server.fastmcp.exceptions import ToolError

    from src.mcp_server.dev_profile import tools_skills

    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:graph"]))
    with pytest.raises(ToolError, match="read:code"):
        asyncio.run(tools_skills.skills())
    with pytest.raises(ToolError, match="read:code"):
        asyncio.run(tools_skills.brief("a task"))
    # and the full endpoint's own pair refuses a token without its scope
    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=["read:reviews"]))
    with pytest.raises(ToolError, match="read:graph"):
        asyncio.run(tools_skills.brief_on_full("a task"))
