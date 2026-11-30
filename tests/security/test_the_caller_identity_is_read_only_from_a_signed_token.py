"""L-01: the identity of an MCP caller (``sub``, workspace, grant) is read from a
token whose signature is checked again where it is read, never from a payload
decoded without a check. A token of the previous secret of a key rotation still
reads; a forged one, or one of an unknown secret, reads as nobody."""

from __future__ import annotations

import time

import jwt
import pytest

SECRET = "current-secret-long-enough-for-hs256-aaaaaaaaaaaa"
PREVIOUS = "previous-secret-long-enough-for-hs256-bbbbbbbbbbbb"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MCP_JWT_SECRET", SECRET)
    monkeypatch.delenv("MCP_JWT_SECRET_PREVIOUS", raising=False)
    monkeypatch.delenv("CELMIS_JWT_SECRET_PREVIOUS", raising=False)


def _token(secret: str, **extra) -> str:
    from src.mcp_server.auth import JwtConfig

    cfg = JwtConfig.from_env()
    now = int(time.time())
    payload = {"sub": "user-1", "scope": "read:graph", "iss": cfg.issuer,
               "aud": cfg.audience, "iat": now, "exp": now + 600, **extra}
    return jwt.encode(payload, secret, algorithm=cfg.algorithm)


def test_a_token_of_the_current_secret_reads():
    from src.mcp_server.identity import _decode_token

    sub, scopes, payload = _decode_token(_token(SECRET))
    assert sub == "user-1" and scopes == ["read:graph"] and payload["sub"] == "user-1"


def test_a_token_of_the_previous_secret_reads_during_a_rotation(monkeypatch):
    from src.mcp_server.identity import _decode_token

    monkeypatch.setenv("MCP_JWT_SECRET_PREVIOUS", PREVIOUS)
    assert _decode_token(_token(PREVIOUS))[0] == "user-1"


@pytest.mark.parametrize("forged", [
    "unknown-secret-long-enough-for-hs256-cccccccccccc",
    PREVIOUS,  # no rotation configured: the old secret is just another secret
])
def test_a_token_no_configured_secret_signed_reads_as_nobody(forged):
    from src.mcp_server.identity import _decode_token

    assert _decode_token(_token(forged)) == (None, [], {})


def test_an_unsigned_token_reads_as_nobody():
    from src.mcp_server.identity import _decode_token

    raw = jwt.encode({"sub": "user-1"}, key=None, algorithm="none")
    assert _decode_token(raw) == (None, [], {})
