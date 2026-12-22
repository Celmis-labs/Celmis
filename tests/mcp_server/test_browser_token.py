"""Getting an MCP token without a shell on the server.

Until this existed the only way was `analyzer mcp issue-token`, which needs
MCP_JWT_SECRET and SSH. Connecting an editor to Celmis is something a developer
does on their own laptop, so "ask an administrator to SSH in" was not an
instruction — it was a description of a gap with a page around it.

The OAuth flow that .well-known/oauth-authorization-server advertises has not
shipped; that endpoint says so itself. This is the bridge until it does.

What the tests are actually about is the scope ceiling. An MCP client is
software on a laptop driven by a language model, and a token minted from a
browser click must not be able to write a review policy or register a
repository. The way to guarantee that is to never let the caller name the
scope — so most of this file is about the ways a caller might try.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
ROUTER = (SRC / "api" / "routers" / "mcp_access.py").read_text(encoding="utf-8")


def test_the_token_is_read_only():
    from src.api.routers.mcp_access import _TOKEN_SCOPES

    assert _TOKEN_SCOPES, "a token with no scopes can do nothing at all"
    for scope in _TOKEN_SCOPES:
        assert scope.startswith("read:"), (
            f"{scope} is not read-only; a browser-issued token must not be "
            "able to change anything"
        )


def _user(uid="u1", is_admin=False):
    from types import SimpleNamespace

    return SimpleNamespace(id=uid, email=f"{uid}@x.test", is_admin=is_admin)


def _grant(monkeypatch, role, requested, *, is_admin=False):
    from src.api import deps
    from src.api.routers.mcp_access import _granted_scopes

    monkeypatch.setattr(deps, "workspace_role", lambda uid, ws: role)
    return _granted_scopes(_user(is_admin=is_admin), "ws-1", requested)


def test_no_request_means_the_read_only_default(monkeypatch):
    """The default never changes: a click with no scopes named is read-only,
    whatever the caller's role."""
    from src.api.routers.mcp_access import _TOKEN_SCOPES

    assert _grant(monkeypatch, "owner", None) == list(_TOKEN_SCOPES)
    assert _grant(monkeypatch, "owner", []) == list(_TOKEN_SCOPES)


def test_a_write_scope_is_issued_only_when_asked_for_and_allowed(monkeypatch):
    from src.api.routers.mcp_access import _TOKEN_SCOPES

    got = _grant(monkeypatch, "admin", ["write:config"])
    assert got == [*_TOKEN_SCOPES, "write:config"]
    got = _grant(monkeypatch, "owner", ["write:repos", "write:config"])
    assert {"write:repos", "write:config"} <= set(got)
    # editors may have the review scope, not the workspace-configuration ones
    assert "write:reviews" in _grant(monkeypatch, "editor", ["write:reviews"])


@pytest.mark.parametrize("role", ["member", "viewer", None])
def test_a_role_that_cannot_use_a_scope_is_refused(monkeypatch, role):
    from fastapi import HTTPException

    for scope in ("write:config", "write:repos", "write:reviews"):
        with pytest.raises(HTTPException) as exc:
            _grant(monkeypatch, role, [scope])
        assert exc.value.status_code == 403
        assert scope in exc.value.detail


def test_an_editor_cannot_ask_for_workspace_configuration(monkeypatch):
    from fastapi import HTTPException

    for scope in ("write:config", "write:repos"):
        with pytest.raises(HTTPException) as exc:
            _grant(monkeypatch, "editor", [scope])
        assert exc.value.status_code == 403


def test_an_unknown_scope_is_refused_not_ignored(monkeypatch):
    """`admin` is the wildcard scope: it must never be one a click can name."""
    from fastapi import HTTPException

    for scope in ("admin", "write:groups", "write:everything", "read:secrets"):
        with pytest.raises(HTTPException) as exc:
            _grant(monkeypatch, "owner", [scope])
        assert exc.value.status_code == 422


def test_a_global_admin_may_ask_for_any_requestable_scope(monkeypatch):
    got = _grant(monkeypatch, None, ["write:config", "write:repos"], is_admin=True)
    assert {"write:config", "write:repos"} <= set(got)


def test_the_issue_call_passes_what_was_granted_not_the_request():
    """Write permission is derived from the checked list, never from payload.scopes."""
    assert "wants_write = any(sc.startswith(\"write:\") for sc in granted)" in ROUTER
    assert "allow_write=wants_write" in ROUTER
    assert "scopes=payload" not in ROUTER
    assert "allow_write=payload" not in ROUTER


def test_the_default_constant_stays_read_only():
    from src.api.routers.mcp_access import _TOKEN_SCOPES, WRITE_SCOPES

    assert not set(WRITE_SCOPES) & set(_TOKEN_SCOPES)


def test_the_token_is_bound_to_the_caller_and_their_workspace():
    """Issued against the user's own identity, so what the MCP server answers
    is already filtered by what that user can see — and against the workspace
    they were looking at rather than whichever one would be the default."""
    assert "user_id=user.id" in ROUTER
    assert "workspace_id=workspace_id" in ROUTER
    assert "Depends(current_workspace_id)" in ROUTER
    assert "Depends(get_current_user)" in ROUTER


def test_a_missing_secret_says_what_to_set():
    """MCP_JWT_SECRET is the one prerequisite an operator has to configure.
    Naming it is the difference between a five-minute fix and a support
    thread — a 500 with a stack trace is neither."""
    assert "503" in ROUTER
    assert "MCP_JWT_SECRET" in ROUTER


def test_the_url_carries_the_trailing_slash():
    """Without it Starlette answers 307, and a redirected POST is not something
    the MCP streamable-HTTP client is guaranteed to follow. This is the single
    most common reason a correct-looking config does not connect."""
    assert re.search(r'f"\{base\}/mcp/"', ROUTER), (
        "the advertised URL lost its trailing slash"
    )
    # one address for every token: the legacy `/mcp/dev/` alias is no longer handed out
    assert not re.search(r'f"\{base\}/mcp/dev/"', ROUTER), (
        "the router advertises the legacy dev address again"
    )


def test_the_token_lives_long_enough_to_be_worth_pasting():
    """It goes into a config file that is edited rarely. An hour-long token
    would make the feature useless; an eternal one would make a leak
    permanent."""
    from src.api.routers.mcp_access import _TOKEN_TTL_SECONDS

    assert 7 * 24 * 3600 <= _TOKEN_TTL_SECONDS <= 90 * 24 * 3600


def test_the_route_is_registered():
    """A router nobody includes is a 404 with tests passing."""
    main = (SRC / "api" / "main.py").read_text(encoding="utf-8")
    assert "mcp_access" in main


def test_the_issued_token_actually_verifies(monkeypatch):
    """End to end through the real signer and the real verifier: a token this
    endpoint mints must be one the MCP server accepts, with the scopes it
    claims and no others."""
    import jwt as pyjwt

    secret = "test-secret-long-enough-for-hs256-aaaaaaaaaaaa"
    monkeypatch.setenv("MCP_JWT_SECRET", secret)
    from src.api.routers.mcp_access import _TOKEN_SCOPES, _TOKEN_TTL_SECONDS
    from src.mcp_server.auth import JwtConfig, issue_token

    token = issue_token(
        JwtConfig.from_env(), subject="user-42", scopes=list(_TOKEN_SCOPES),
        client_id="celmis-mcp-client", expires_in=_TOKEN_TTL_SECONDS,
        extra_claims={"workspace_id": "ws-9"},
    )
    claims = pyjwt.decode(token, secret, algorithms=["HS256"],
                          options={"verify_aud": False})
    assert claims["sub"] == "user-42"
    assert claims["workspace_id"] == "ws-9"
    granted = str(claims.get("scope", "")).split()
    assert set(granted) == set(_TOKEN_SCOPES)
    assert not any(s.startswith("write:") for s in granted)


# ─── the page ────────────────────────────────────────────────────────

WEB = ROOT / "web"
PAGE = (WEB / "app" / "(app)" / "settings" / "mcp" / "page.tsx").read_text(encoding="utf-8")


def test_the_page_gives_both_halves():
    """The config is the part somebody has to understand; the token is the part
    they have to copy. A page with one and not the other is a riddle."""
    assert "/api/mcp/token" in PAGE, "the page cannot issue a token"
    assert "mcpServers" in PAGE, "no config to paste"
    assert "claude mcp add" in PAGE, "no Claude Code path"


def test_the_page_says_how_to_tell_it_worked():
    """Every setup guide ends at "now it is configured" and leaves the reader
    with no way to know.

    The redesign moved the token route's steps into a dialog on this page, and
    its last section, "Check that it worked", is the old fourth step: the
    heading, what to look for and questions to try, then what to do when it
    does not connect."""
    assert "mcp.editor.useVerify" in PAGE, "no check-it-worked step"
    assert "mcp.verifyBody" in PAGE, "the step does not say what to look for"
    assert "mcp.verifyExample" in PAGE, "no question to try"
    assert "mcp.troubleTitle" in PAGE


#: Where the page's copy buttons live since the redesign: the page and its
#: token table, and the "Connect an editor" dialog with its instructions.
_COPY_SOURCES = [
    WEB / "app" / "(app)" / "settings" / "mcp" / "page.tsx",
    WEB / "app" / "(app)" / "settings" / "mcp" / "_components" / "tokens-table.tsx",
    WEB / "components" / "connected-apps.tsx",
    WEB / "components" / "mcp-connect-instructions.tsx",
]


def test_copying_reports_failure():
    """navigator.clipboard is unavailable over plain HTTP on some browsers, and
    this install runs on http://. A copy button that silently does nothing, on
    the one page whose whole job is "copy this", is worse than no button.

    The page no longer has a copy handler of its own: every value to copy is a
    CodeBlock, whose button says "Could not copy. Select the text and copy it
    by hand." when copyText reports that the clipboard refused. So the guard
    is the whole chain: nothing on the page copies around CodeBlock, CodeBlock
    shows the failure when copyText returns false, and copyText catches the
    refusal and returns false instead of throwing."""
    assert "CodeBlock" in PAGE, "the page has no copy button at all"
    for path in _COPY_SOURCES:
        src = path.read_text(encoding="utf-8")
        assert "navigator.clipboard" not in src, (
            f"{path.relative_to(WEB)} copies without CodeBlock, so a refused "
            "copy says nothing")

    block = (WEB / "components" / "ui" / "code-block.tsx").read_text(encoding="utf-8")
    assert re.search(r"if \(!\(await copyText\(code\)\)\)\s*\{\s*setFailed\(true\)", block), (
        "CodeBlock does not notice a copy that failed")
    assert 'failed && !copied' in block and 't("ui.forms.code.failed")' in block, (
        "CodeBlock does not tell the person the copy failed")

    copy = (WEB / "components" / "ui" / "copy-text.ts").read_text(encoding="utf-8")
    assert "catch" in copy and "return false" in copy, (
        "copyText throws or claims success when the clipboard refuses")


def test_the_tab_is_reachable():
    tabs = (WEB / "components" / "section-tabs.tsx").read_text(encoding="utf-8")
    assert '"/settings/mcp"' in tabs, "the page exists and nothing links to it"


@pytest.mark.parametrize("locale", sorted(
    p.stem for p in (WEB / "lib" / "i18n" / "messages").glob("*.json")))
def test_every_locale_has_the_page_strings(locale):
    import json

    messages = WEB / "lib" / "i18n" / "messages"
    en = json.loads((messages / "en.json").read_text(encoding="utf-8"))
    data = json.loads((messages / f"{locale}.json").read_text(encoding="utf-8"))
    keys = [k for k in en if k.startswith("mcp.")]
    assert keys, "the page has no strings"
    missing = [k for k in keys if k not in data]
    assert not missing, f"{locale} is missing {missing}"


def test_the_endpoint_mints_a_self_token_with_the_granted_write_flag(monkeypatch):
    """End to end through the route: a self token carries the wildcard ceiling,
    write is on only when a write scope was granted, and a role that may not
    gets a 403 instead of a token."""
    from types import SimpleNamespace

    from fastapi import HTTPException

    from src.api import deps
    from src.api.routers.mcp_access import McpTokenIn, issue_mcp_token
    from src.config import get_settings
    from src.mcp_server import token_store

    monkeypatch.setenv("CELMIS_MCP_SELF_SERVICE", "on")
    get_settings.cache_clear()
    seen: list[dict] = []

    def fake_mint(**kw):
        from datetime import UTC, datetime, timedelta

        seen.append(kw)
        scopes = ["read:repos", *(["write:config"] if kw["allow_write"] else [])]
        view = SimpleNamespace(id="t1", scopes=scopes,
                               expires_at=datetime.now(UTC) + timedelta(days=1))
        return "tok", view

    monkeypatch.setattr(token_store, "mint", fake_mint)
    monkeypatch.setattr(token_store, "self_service_enabled", lambda: True)
    monkeypatch.setattr(deps, "workspace_role", lambda uid, ws: "admin")
    user = _user()
    try:
        out = issue_mcp_token(McpTokenIn(scopes=["write:config"]), user, "ws-1")
        assert seen[-1]["kind"] == "self"
        assert seen[-1]["patterns"] == ["*"]
        assert seen[-1]["allow_write"] is True
        assert seen[-1]["user_id"] == "u1"
        assert out.url.endswith("/mcp/")

        plain = issue_mcp_token(None, user, "ws-1")
        assert seen[-1]["allow_write"] is False
        # a read-only token connects to the same address: `/mcp/` serves the code tools too
        assert plain.url.endswith("/mcp/") and "/mcp/dev" not in plain.url

        monkeypatch.setattr(deps, "workspace_role", lambda uid, ws: "member")
        with pytest.raises(HTTPException) as exc:
            issue_mcp_token(McpTokenIn(scopes=["write:config"]), user, "ws-1")
        assert exc.value.status_code == 403
    finally:
        get_settings.cache_clear()
