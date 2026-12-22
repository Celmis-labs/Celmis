"""An exception nothing handles is a JSON 500, and the connection stays usable.

THE DEFECT, seen on a stand behind caddy: after ``POST /api/factory/tasks`` ended
in an unhandled exception (a bare 500), the next POST got ``502`` with an empty
body, 4 times of 4; caddy logged "connection reset by peer". Starlette's
``ServerErrorMiddleware`` sends its 500 and raises the exception again, and
uvicorn closes the transport when an exception reaches it after the response
started. The 500 said nothing about closing, so the proxy reused the connection;
a GET is retried by the proxy, a POST is not.

Against a real uvicorn in a child process on a free port, over one raw keep-alive
socket: the second request must be answered on the same connection.
``src.api.server_errors`` is the fix; the unguarded case shows the drop is real.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(request):
    guarded = request.param
    port = _free_port()
    env = {**os.environ, "UNHANDLED_GUARD": "1" if guarded else "0"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "tests.api.unhandled_error_app:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "critical"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    pytest.fail("uvicorn did not start")
                time.sleep(0.1)
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _post(sock: socket.socket, path: str) -> None:
    sock.sendall(f"POST {path} HTTP/1.1\r\nHost: t\r\nContent-Type: application/json\r\n"
                 f"Content-Length: 2\r\n\r\n{{}}".encode())


def _response(sock: socket.socket) -> tuple[int, dict[str, str], bytes] | None:
    """One response read off the socket, or None when the server closed it."""
    data = b""
    try:
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                return None
            data += chunk
        head, body = data.split(b"\r\n\r\n", 1)
        lines = head.decode().split("\r\n")
        headers = {k.strip().lower(): v.strip()
                   for k, v in (line.split(":", 1) for line in lines[1:])}
        while len(body) < int(headers.get("content-length", "0")):
            chunk = sock.recv(65536)
            if not chunk:
                return None
            body += chunk
    except (ConnectionResetError, BrokenPipeError):
        return None
    return int(lines[0].split()[1]), headers, body


def _second_request_on_the_same_connection(port: int):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        _post(sock, "/boom")
        first = _response(sock)
        time.sleep(0.3)  # time for a server that closes to have closed
        try:
            _post(sock, "/ok")
        except (ConnectionResetError, BrokenPipeError):
            return first, None
        return first, _response(sock)


@pytest.mark.parametrize("server", [True], indirect=True)
def test_an_unhandled_error_is_a_json_500_and_the_next_request_is_answered(server):
    first, second = _second_request_on_the_same_connection(server)

    assert first is not None
    status, headers, body = first
    assert status == 500 and headers["content-type"] == "application/json"
    assert json.loads(body) == {"detail": "Internal Server Error"}
    assert "not an HTTP error" not in body.decode()
    assert headers.get("connection", "").lower() != "close"

    assert second is not None, "the server closed the connection after the 500"
    assert second[0] == 200 and json.loads(second[2]) == {"ok": True}


@pytest.mark.parametrize("server", [False], indirect=True)
def test_without_the_guard_the_connection_is_dropped_after_the_500(server):
    """What the proxy met: a plain-text 500, then a closed socket."""
    first, second = _second_request_on_the_same_connection(server)

    assert first is not None and first[0] == 500
    assert first[1]["content-type"].startswith("text/plain")
    assert second is None


def test_the_app_installs_the_guard_outside_every_other_middleware(monkeypatch):
    """Outermost but for the sandbox network guard, which must answer before
    anything else runs (tests/security/test_the_sandbox_cannot_call_the_api.py)."""
    from src.api.main import app, build_app
    from src.api.sandbox_guard import SandboxNetworkGuard
    from src.api.server_errors import UnhandledErrorMiddleware

    assert app.user_middleware[0].cls is UnhandledErrorMiddleware

    monkeypatch.setenv("SANDBOX_NET_SUBNET", "172.30.0.0/24")
    guarded = [m.cls for m in build_app().user_middleware]
    assert guarded[:2] == [SandboxNetworkGuard, UnhandledErrorMiddleware], guarded


def test_the_log_of_an_unhandled_error_masks_a_credential_in_the_path(caplog):
    """An invite token or an alert webhook secret sits in the path; the error
    log masks it as the access log does, and keeps the rest of the path."""
    import asyncio

    from src.api.server_errors import UnhandledErrorMiddleware

    async def broken(scope, receive, send):  # noqa: ANN001, ANN202
        raise RuntimeError("boom")

    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    guard = UnhandledErrorMiddleware(broken)
    for path, secret in (("/api/invites/preview/tok-SECRET-1", "tok-SECRET-1"),
                         ("/webhook/alerts/ws-1.SECRET2", "ws-1.SECRET2")):
        caplog.clear()
        sent.clear()
        scope = {"type": "http", "method": "GET", "path": path, "headers": [],
                 "query_string": b""}
        with caplog.at_level("ERROR", logger="src.api.server_errors"):
            asyncio.run(guard(scope, receive, send))
        assert sent[0]["status"] == 500
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert "unhandled_error" in text and secret not in text, text
        assert "[redacted]" in text
