"""A Web Push endpoint is a URL a signed-in person hands the API.

`POST /api/push/subscribe` stored any string of 8 to 2000 characters, and the
sender POSTed to it with `requests`, outside the egress transport, following
redirects. So an endpoint of `http://qdrant:6333/...`, of the metadata address,
or of a public host answering 302 to either, was a request from the API
container wherever its author chose, and /api/push/test said how it went.
"""

from __future__ import annotations

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.notifications import webpush

REAL = [
    "https://fcm.googleapis.com/fcm/send/abc123",
    "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
    "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA",
    "https://web.push.apple.com/QGz8",
]
INWARD = [
    "http://qdrant:6333/collections/x/points/scroll",
    "http://169.254.169.254/latest/meta-data/",
    "https://attacker.example/push",
    "https://fcm.googleapis.com.attacker.example/x",
    "https://user:pw@fcm.googleapis.com/x",
    "https://fcm.googleapis.com:8443/x",
    "http://fcm.googleapis.com/fcm/send/abc",
]
#: Addresses whose host `urllib.parse` and urllib3 (which dials) can read
#: differently, or that are an IP literal rather than a push service's name.
#: The first two passed the old suffix check on urlsplit's host and dialled
#: 169.254.169.254 and qdrant.
DISAGREEING = [
    "https://169.254.169.254\\.fcm.googleapis.com/x",
    "https://qdrant\\.push.apple.com/x",
    "https://169.254.169.254%5C.fcm.googleapis.com/x",
    "https://169.254.169.254%5c.push.apple.com/x",
    "https://169.254.169.254@fcm.googleapis.com/x",
    "https://fcm.googleapis.com@169.254.169.254/x",
    "https://169.254.169.254/fcm.googleapis.com",
    "https://[::ffff:a9fe:a9fe]/x",
    "https://127.0.0.1:443/x",
    "https://evil\t.fcm.googleapis.com/x",
    "https://169.254.169.254\n.fcm.googleapis.com/x",
    "https://fcm.googleapis.com/fcm/send/abc\r\n",
    "https://fcm.googleapis.com\u3002attacker.example/x",
    "https://..fcm.googleapis.com/x",
]


@pytest.mark.parametrize("url", REAL)
def test_the_browsers_push_services_are_accepted(url) -> None:
    assert webpush.endpoint_problem(url) is None


@pytest.mark.parametrize("url", INWARD)
def test_anything_else_is_refused(url) -> None:
    assert webpush.endpoint_problem(url)


@pytest.mark.parametrize("url", DISAGREEING)
def test_a_host_the_url_parsers_read_differently_is_refused(url) -> None:
    assert webpush.endpoint_problem(url)


@pytest.mark.parametrize("url", REAL)
def test_an_accepted_endpoint_is_dialled_at_the_host_that_was_checked(url) -> None:
    """The host urllib3 will connect to is the push service's own."""
    import requests
    from urllib3.util import parse_url

    host = parse_url(requests.Request("POST", url).prepare().url).host
    assert webpush._is_push_host(host)


def test_subscribe_refuses_it_before_storing_anything(monkeypatch) -> None:
    from src.api.routers import push

    monkeypatch.setattr(webpush, "is_enabled", lambda: True)

    class _NoSession:
        def __getattr__(self, name):
            raise AssertionError(f"the database was touched ({name})")

    payload = push.SubscribeIn.model_validate(
        {"endpoint": INWARD[0], "keys": {"p256dh": "BPk3", "auth": "cXf9"}})
    with pytest.raises(HTTPException) as err:
        asyncio.run(push.subscribe(payload, SimpleNamespace(headers={}),
                                   SimpleNamespace(id="u1", email="u@x"), _NoSession(), "ws"))
    assert err.value.status_code == 422


class _RecordingAdapter:
    """Stands in for the network: records each request and answers 302."""

    def __init__(self) -> None:
        self.hits: list[str] = []

    def send(self, request, **_kw):
        import requests

        self.hits.append(request.url)
        resp = requests.Response()
        resp.status_code = 302
        resp.headers["Location"] = "https://169.254.169.254/latest/meta-data/"
        resp.url = request.url
        resp.request = request
        return resp

    def close(self) -> None:
        pass


def test_the_sender_does_not_follow_a_redirect() -> None:
    http = webpush._session()
    adapter = _RecordingAdapter()
    http.mount("https://", adapter)
    resp = http.post("https://fcm.googleapis.com/fcm/send/abc", data=b"x", timeout=5)
    assert resp.status_code == 302
    assert adapter.hits == ["https://fcm.googleapis.com/fcm/send/abc"]


@pytest.mark.parametrize("url", [*DISAGREEING[:2], "https://attacker.example/push"])
def test_the_sender_will_not_dial_anything_but_a_push_service(url) -> None:
    """Even a URL handed straight to the session is checked as urllib3 reads it."""
    import requests

    http = webpush._session()
    adapter = _RecordingAdapter()
    http.mount("https://", adapter)
    with pytest.raises(requests.exceptions.InvalidURL):
        http.post(url, data=b"x", timeout=5)
    assert adapter.hits == []


def test_the_sender_will_not_dial_a_local_server() -> None:
    hits: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            hits.append(self.path)
            self.send_response(201)
            self.end_headers()

        def log_message(self, *_a):
            pass

    import requests

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(requests.exceptions.InvalidURL):
            webpush._session().post(
                f"http://127.0.0.1:{server.server_port}/push", data=b"x", timeout=5
            )
    finally:
        server.shutdown()
        server.server_close()
    assert hits == []


def test_a_stored_endpoint_from_before_the_check_is_dropped_not_called(monkeypatch) -> None:
    """Rows stored earlier are never sent to; they are deleted like dead ones."""
    import sqlalchemy
    import sqlalchemy.orm

    monkeypatch.setenv("VAPID_PUBLIC_KEY", "BPublicKeyBase64Url")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "cHJpdmF0ZQ")
    sent: list[str] = []
    monkeypatch.setattr("pywebpush.webpush", lambda **kw: sent.append(kw["subscription_info"]["endpoint"]))
    rows = [
        SimpleNamespace(id="s1", endpoint=INWARD[1], p256dh="a", auth="b"),
        SimpleNamespace(id="s2", endpoint=REAL[0], p256dh="a", auth="b"),
        SimpleNamespace(id="s3", endpoint=DISAGREEING[0], p256dh="a", auth="b"),
    ]
    executed: list = []

    class _Session:
        def __init__(self, *_a, **_k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def scalars(self, _stmt):
            return SimpleNamespace(all=lambda: rows)

        def execute(self, stmt):
            executed.append(stmt)

        def commit(self):
            pass

    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_k: SimpleNamespace(dispose=lambda: None))
    monkeypatch.setattr(sqlalchemy.orm, "Session", _Session)
    monkeypatch.setattr("src.db.session.get_database_url", lambda: "postgresql+asyncpg://x/y")
    counts = webpush.send_to_user("u1", title="t", body="b", url="/x")
    assert sent == [REAL[0]]
    assert counts["sent"] == 1 and counts["expired"] == 2
