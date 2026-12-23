"""A chat webhook's URL is its credential, and the log masked only one kind.

`redact_text` caught Google Chat's ``key=``/``token=`` query, because those
are named like secrets. Slack (``/services/T../B../<secret>``), Discord
(``/api/webhooks/<id>/<token>``) and Teams / Power Automate keep the secret in
the path or in a ``sig=``, and went through untouched. `dispatch.notify` logged
``err=<exception>`` on a failed send, and an httpx error names the request URL,
so one 404 from Slack put another tenant's webhook into /api/ops/logs.

Now the redaction is built from the list of webhook hosts the product posts to,
and the failure line carries the exception type and the HTTP status only.
"""

from __future__ import annotations

import json
import logging
from urllib.parse import quote

import httpx
import pytest

from src.notifications import dispatch
from src.ops import logbuf
from src.security.log_filter import redact_text
from src.security.tenant_url import OFFICIAL_WEBHOOK_HOSTS, SECRET_URL_HOSTS

SECRET = "Zq8vN3kLp0Rt5wXy7mB2cD4e"

SHAPES = {
    "slack": f"https://hooks.slack.com/services/T0ABCDEF1/B0ABCDEF2/{SECRET}",
    "slack-workflow": f"https://hooks.slack.com/workflows/T0ABCDEF1/A0ABC/123/{SECRET}",
    "discord": f"https://discord.com/api/webhooks/123456789012345678/{SECRET}",
    "discordapp": f"https://discordapp.com/api/webhooks/123456789012345678/{SECRET}",
    "discord-canary": f"https://canary.discord.com/api/webhooks/123456789012345678/{SECRET}",
    "google-chat": (
        "https://chat.googleapis.com/v1/spaces/AAAAxyz/messages"
        f"?key=AIzaSyDdI0hCZtE6vySjMm-WEfRq3CPzqKqqsHI&token={SECRET}"
    ),
    "teams": (
        "https://contoso.webhook.office.com/webhookb2/"
        "0b7c2d4e-1111-2222-3333-444455556666@aaaabbbb-cccc-dddd-eeee-ffff00001111/"
        f"IncomingWebhook/{SECRET}/9f8e7d6c-5555-6666-7777-888899990000"
    ),
    "teams-legacy": (
        "https://outlook.office.com/webhook/"
        f"0b7c2d4e-1111@aaaabbbb-cccc/IncomingWebhook/{SECRET}/9f8e7d6c"
    ),
    "power-automate": (
        "https://prod-27.westeurope.logic.azure.com:443/workflows/abc123/"
        "triggers/manual/paths/invoke?api-version=2016-06-01&sp=%2Ftriggers"
        f"%2Fmanual%2Frun&sv=1.0&sig={SECRET}"
    ),
    "power-platform": (
        "https://default1234.56.environment.api.powerplatform.com:443/"
        "powerautomate/automations/direct/workflows/abc/triggers/manual/"
        f"paths/invoke?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig={SECRET}"
    ),
}


@pytest.mark.parametrize(
    "host",
    sorted({h for hosts in OFFICIAL_WEBHOOK_HOSTS.values() for h in hosts} | set(SECRET_URL_HOSTS)),
)
def test_every_webhook_host_the_product_knows_is_masked_in_the_log(host: str) -> None:
    for url in (
        f"https://{host}/a/b/{SECRET}",
        f"https://team-1.{host}/a/{SECRET}",
        f"https://{host}:443/x?sig={SECRET}",
    ):
        out = redact_text(f"send failed for url '{url}'")
        assert SECRET not in out, url
        assert host in out and "send failed for url" in out


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_each_webhook_shape_is_masked_however_it_is_written(name: str) -> None:
    url = SHAPES[name]
    for text in (
        f"Client error '404 Not Found' for url '{url}'",
        json.dumps({"url": url}).replace("/", "\\/"),  # a URL inside JSON
        f"GET /api/x?next={quote(url, safe='')} 200",  # a URL inside a query
        f"{url.split('://', 1)[1]} answered 404",  # no scheme
    ):
        assert SECRET not in redact_text(text), text


def test_the_rest_of_the_line_and_other_urls_are_left_alone() -> None:
    line = (
        "notif_send_failed channel=ops kind=slack err=HTTPStatusError status=404 "
        "see https://example.com/docs/a and https://hooks.slack.com.example.org/x"
    )
    assert redact_text(line) == line


@pytest.fixture
def buffer(monkeypatch):
    from src.security.log_filter import install_log_redaction

    root = logging.getLogger()
    before = list(root.handlers)
    for h in before:
        root.removeHandler(h)
    install_log_redaction()
    monkeypatch.setattr(logbuf, "_installed", False)
    logbuf._buf.clear()
    logbuf.install()
    yield
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in before:
        root.addHandler(h)
    for name in logbuf._EXTRA_LOGGERS:
        lg = logging.getLogger(name)
        for h in list(lg.handlers):
            if isinstance(h, logbuf.RingBufferHandler):
                lg.removeHandler(h)
    logbuf._buf.clear()


def _channel(name: str) -> dict:
    kind = (
        name
        if name in OFFICIAL_WEBHOOK_HOSTS
        else {
            "slack-workflow": "slack",
            "discordapp": "discord",
            "discord-canary": "discord",
            "google-chat": "google_chat",
        }.get(name, "webhook")
    )
    return {"name": f"room-{name}", "kind": kind, "webhook_url": SHAPES[name], "config": {}}


def _failing_post(url, payload, headers=None):
    request = httpx.Request("POST", url)
    response = httpx.Response(404, request=request)
    response.raise_for_status()


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_a_failed_send_leaves_the_webhook_out_of_the_ops_log(
    buffer, monkeypatch, name: str
) -> None:
    channel = _channel(name)
    monkeypatch.setattr(dispatch, "_matching_bindings", lambda **_: [channel])
    monkeypatch.setattr(dispatch, "_post_json", _failing_post)

    delivered = dispatch.notify(
        workspace_id="w1", event="review.completed", repo_slug="acme/api", title="t", body_md="b"
    )

    assert delivered == 0
    entries = [e for e in logbuf.tail(limit=50) if "notif_send_failed" in e["message"]]
    assert entries, logbuf.tail(limit=50)
    message = entries[-1]["message"]
    assert f"channel=room-{name}" in message
    assert "err=HTTPStatusError status=404" in message
    assert SECRET not in str(logbuf.tail(limit=50))


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_a_webhook_logged_anywhere_else_is_masked_in_the_ring_buffer(buffer, name: str) -> None:
    logging.getLogger("src.somewhere").warning("post failed: %s", SHAPES[name])
    try:
        raise RuntimeError(f"for url '{SHAPES[name]}'")
    except RuntimeError:
        logging.getLogger("src.somewhere").exception("post crashed")
    text = str(logbuf.tail(limit=50))
    assert "post failed" in text and "post crashed" in text
    assert SECRET not in text
