"""A project token was recognised by the text of `client_id`.

A self-service token's `client_id` claim is the label its holder typed, free
text up to 64 characters. `mcp-project:<row id>` there made the verified JWT
of one person, in one workspace, resolve as somebody's project token: that
workspace became the caller's, and the calls were logged as the project's.

Now the bearer decides: only an opaque `cmcp_` token reaches the verifier path
that names a project token, and a label spelled like one is not signed into
`client_id` at all.
"""

from __future__ import annotations

import types

import jwt as pyjwt
import pytest

SPOOF = "mcp-project:fb500fe4-0000-4000-8000-000000000001"


@pytest.fixture
def bearer(monkeypatch):
    import mcp.server.auth.middleware.auth_context as ctx

    from src.mcp_server import project_tokens as pt

    state = types.SimpleNamespace(token=None, client_id=None, looked_up=[])
    monkeypatch.setattr(ctx, "get_access_token", lambda: types.SimpleNamespace(
        token=state.token, client_id=state.client_id, scopes=["read:code"]))

    def lookup(token_id):
        state.looked_up.append(token_id)
        return None

    monkeypatch.setattr(pt, "lookup_id", lookup)
    return state


def test_a_persons_jwt_with_a_project_label_is_not_a_project_token(bearer) -> None:
    from src.mcp_server import project_tokens as pt
    from src.mcp_server.identity import resolve_caller

    bearer.token, bearer.client_id = "eyJhbGciOiJIUzI1NiJ9.e30.sig", SPOOF
    assert pt.current_view() is None
    assert resolve_caller().kind != "project"
    assert bearer.looked_up == [], "a person's token was looked up as a project token"


def test_an_opaque_project_bearer_is_still_one(bearer) -> None:
    from src.mcp_server import project_tokens as pt

    bearer.token, bearer.client_id = f"{pt.PREFIX}abcdef", SPOOF
    pt.current_view()
    assert bearer.looked_up == [SPOOF[len(pt.CLIENT_PREFIX):]]


@pytest.mark.parametrize("label", [SPOOF, "MCP-PROJECT:x", "  mcp-project:x"])
def test_a_label_spelled_like_a_project_token_is_not_signed_into_client_id(monkeypatch, label) -> None:
    from datetime import UTC, datetime, timedelta

    from src.mcp_server import token_store

    monkeypatch.setenv("MCP_JWT_SECRET", "x" * 48)
    row = types.SimpleNamespace(
        expires_at=datetime.now(UTC) + timedelta(hours=1), kind="self", user_id="u-eve",
        scopes=["read:code"], label=label, workspace_id="wsid-b", id="row-1")
    claims = pyjwt.decode(token_store.sign(row), options={"verify_signature": False})
    assert not claims["client_id"].lower().startswith("mcp-project:")


def test_an_ordinary_label_still_names_the_client(monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from src.mcp_server import token_store

    monkeypatch.setenv("MCP_JWT_SECRET", "x" * 48)
    row = types.SimpleNamespace(
        expires_at=datetime.now(UTC) + timedelta(hours=1), kind="self", user_id="u-eve",
        scopes=["read:code"], label="laptop", workspace_id="wsid-b", id="row-1")
    claims = pyjwt.decode(token_store.sign(row), options={"verify_signature": False})
    assert claims["client_id"] == "laptop"
