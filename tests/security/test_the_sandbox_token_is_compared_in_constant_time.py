"""Code under test runs INSIDE the sandbox and can reach its port, so the token
that guards `/run` must not be compared with `!=`, which stops at the first
differing byte and leaks the token through response time."""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[2] / "src" / "sandbox" / "server.py"


@pytest.fixture
def server(monkeypatch):
    spec = importlib.util.spec_from_file_location("sandbox_server_token", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TOKEN", "right-token")
    monkeypatch.setattr(module, "_run", lambda job: {"ran": True})
    return module


class _Headers(dict):
    def get(self, key, default=None):
        return super().get(key, default)


def _post(server, token: str | None) -> tuple[int, dict]:
    import json

    body = json.dumps({}).encode() + b"\n"
    handler = object.__new__(server._Handler)
    handler.path = "/run"
    handler.headers = _Headers({"Content-Length": str(len(body))})
    if token is not None:
        handler.headers["X-Sandbox-Token"] = token
    handler.rfile = io.BytesIO(body)
    sent: list = []
    handler._reply = lambda code, payload: sent.append((code, payload))
    handler.do_POST()
    return sent[-1]


def test_the_source_compares_with_compare_digest_and_not_with_an_operator():
    src = SERVER.read_text()
    assert "hmac.compare_digest(" in src
    assert 'get("X-Sandbox-Token") !=' not in src


@pytest.mark.parametrize("token", [None, "", "wrong", "right-toke", "right-token-", "правильно"])
def test_a_wrong_or_missing_token_is_forbidden(server, token):
    assert _post(server, token)[0] == 403


def test_the_right_token_is_let_in(server):
    assert _post(server, "right-token") == (200, {"ran": True})
