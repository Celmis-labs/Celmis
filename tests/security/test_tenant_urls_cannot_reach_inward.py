"""A URL a workspace member typed in must not make the server call inward.

Two features POST to such a URL: a notification channel (``webhook_url``, with
headers from ``config.headers``) and a review policy's MCP source. Both used
to go out through a bare ``httpx.Client``, so a member could aim the API server
at the compose network (``postgres``, ``qdrant``), at loopback, or at the cloud
metadata address 169.254.169.254.

Held now by ``src.security.tenant_url``: https only, every resolved address
public, the connection pinned to the address that was checked, no redirects,
and for the chat providers only their own hosts - at save time AND on every
send.
"""

from __future__ import annotations

import asyncio
import ipaddress

import pytest
from fastapi import HTTPException

from src.security import tenant_url
from src.security.tenant_url import UnsafeTenantURL, vet_url

PUBLIC = "93.184.216.34"

INWARD = [
    "http://example.com/hook",                      # not https
    "ftp://example.com/hook",
    "https://user:pw@example.com/hook",             # userinfo
    "https://example.com/ho ok",                    # whitespace
    "https://example.com/hook\r\nX: y",             # control characters
    "https://postgres/",                            # compose service names
    "https://qdrant:6333/",
    "https://litellm:4000/v1",
    "https://localhost/",
    "https://app.localhost/",
    "https://db.internal/",
    "https://127.0.0.1/",
    "https://127.0.0.1:6333/collections",
    "https://[::1]/",
    "https://0.0.0.0/",
    "https://169.254.169.254/latest/meta-data/",    # cloud metadata
    "https://[fe80::1]/",
    "https://10.0.0.5/",
    "https://172.17.0.2/",
    "https://192.168.1.1/",
    "https://100.64.0.1/",                          # CGNAT
    "https://[fd00::1]/",                           # ULA
    "https://[::ffff:127.0.0.1]/",                  # IPv4 inside IPv6
    "https://2130706433/",                          # 127.0.0.1 as one number
    "https://127.1/",
    "https://0x7f.0.0.1/",
    "",
]


_REAL_RESOLVE = tenant_url._resolve


def _fake_resolve(host: str, port: int) -> list[str]:
    """A literal address resolves to itself, as it does for real; any name
    resolves to a public address."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return [PUBLIC]
    return [host]


@pytest.fixture(autouse=True)
def _no_real_dns(monkeypatch):
    monkeypatch.setattr(tenant_url, "_resolve", _fake_resolve)


@pytest.mark.parametrize("url", INWARD)
def test_an_inward_or_malformed_url_is_refused(monkeypatch, url: str) -> None:
    # The odd spellings of 127.0.0.1 (a number, a short form, hex) are resolved
    # by the system resolver without any network traffic; use the real one.
    monkeypatch.setattr(tenant_url, "_resolve", _REAL_RESOLVE)
    with pytest.raises(UnsafeTenantURL):
        vet_url(url)


@pytest.mark.parametrize("resolved", [
    ["10.1.2.3"], ["127.0.0.1"], ["169.254.169.254"], ["::1"], ["fd12::1"],
    ["100.64.9.9"], [PUBLIC, "10.0.0.7"],           # one private answer is enough
])
def test_a_public_looking_name_that_resolves_inward_is_refused(monkeypatch, resolved) -> None:
    monkeypatch.setattr(tenant_url, "_resolve", lambda host, port: resolved)
    with pytest.raises(UnsafeTenantURL, match="non-public"):
        vet_url("https://hooks.example.com/x")


def test_a_name_that_does_not_resolve_is_refused(monkeypatch) -> None:
    def boom(host, port):
        raise OSError("nope")
    monkeypatch.setattr(tenant_url, "_resolve", boom)
    with pytest.raises(UnsafeTenantURL, match="does not resolve"):
        vet_url("https://hooks.example.com/x")


def test_a_public_https_url_passes_and_carries_the_checked_addresses() -> None:
    got = vet_url("https://hooks.example.com:8443/x?y=1")
    assert (got.host, got.port, got.addresses) == ("hooks.example.com", 8443, (PUBLIC,))
    assert got.url == "https://hooks.example.com:8443/x?y=1"


def test_the_refusal_never_echoes_the_path_or_query() -> None:
    """For a chat webhook the URL IS the credential."""
    with pytest.raises(UnsafeTenantURL) as exc:
        vet_url("https://postgres/T000/B000/SECRETSECRET?token=abc")
    assert "SECRETSECRET" not in str(exc.value) and "abc" not in str(exc.value)


# ─── the chat providers keep to their own hosts ──────────────────────


@pytest.mark.parametrize("kind, url", [
    ("slack", "https://hooks.slack.com/services/T/B/x"),
    ("discord", "https://discord.com/api/webhooks/1/x"),
    ("discord", "https://discordapp.com/api/webhooks/1/x"),
    ("discord", "https://canary.discord.com/api/webhooks/1/x"),
    ("google_chat", "https://chat.googleapis.com/v1/spaces/x/messages?key=k&token=t"),
])
def test_a_provider_url_on_the_providers_host_passes(kind, url) -> None:
    vet_url(url, allowed_hosts=tenant_url.OFFICIAL_WEBHOOK_HOSTS[kind])


@pytest.mark.parametrize("kind, url", [
    ("slack", "https://evil.example.com/services/T/B/x"),
    ("slack", "https://hooks.slack.com.evil.example.com/x"),
    ("slack", "https://evilhooks.slack.com/x"),
    ("slack", "https://evil.example.com/hooks.slack.com"),
    ("discord", "https://notdiscord.com/api/webhooks/1/x"),
    ("google_chat", "https://chat.googleapis.com.evil.example.com/v1"),
    ("slack", "https://chat.googleapis.com/v1/spaces/x"),
])
def test_a_provider_kind_on_another_host_is_refused(kind, url) -> None:
    with pytest.raises(UnsafeTenantURL, match="not one of the hosts"):
        vet_url(url, allowed_hosts=tenant_url.OFFICIAL_WEBHOOK_HOSTS[kind])


def test_a_webhook_kind_may_use_any_public_host() -> None:
    vet_url("https://mm.example.com/hooks/abc", allowed_hosts=None)


# ─── the request goes to the address that was checked ────────────────


class _Spy:
    """Stands in for ``src.http.build_client``: records what it was asked for."""

    def __init__(self) -> None:
        self.kwargs: dict = {}

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        raise RuntimeError("stop before any request")


def test_the_connection_is_pinned_and_redirects_are_off(monkeypatch) -> None:
    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    with pytest.raises(RuntimeError, match="stop before"):
        tenant_url.post_json("https://hooks.example.com/x", {"a": 1},
                             headers={"Authorization": "t"})
    assert spy.kwargs["pinned_addresses"] == {"hooks.example.com": PUBLIC}
    assert spy.kwargs["follow_redirects"] is False
    assert spy.kwargs["headers"] == {"Authorization": "t"}


def test_ipv4_is_preferred_when_a_name_has_both(monkeypatch) -> None:
    monkeypatch.setattr(tenant_url, "_resolve", lambda h, p: ["2606:4700::1", PUBLIC])
    assert vet_url("https://hooks.example.com/").addresses[0] == PUBLIC


def test_dns_rebinding_between_save_and_send_is_caught(monkeypatch) -> None:
    """Saved while the name pointed at a public address; by the time a message
    is sent it points at the metadata address. The send re-resolves."""
    vet_url("https://hooks.example.com/x")                       # save: fine
    monkeypatch.setattr(tenant_url, "_resolve", lambda h, p: ["169.254.169.254"])
    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    with pytest.raises(UnsafeTenantURL):
        tenant_url.post_json("https://hooks.example.com/x", {})   # send
    assert spy.kwargs == {}, "a client was built for a refused address"


# ─── notification dispatch ───────────────────────────────────────────


def _chan(kind: str, url: str) -> dict:
    return {"kind": kind, "webhook_url": url, "name": "c", "config": {}}


def _send(chan: dict) -> None:
    from src.notifications.dispatch import _send as send
    send(chan, title="t", body_md="b", severity="info", link_url=None, extra=None)


@pytest.mark.parametrize("kind, url", [
    ("webhook", "https://postgres/"),
    ("webhook", "https://169.254.169.254/latest/meta-data/"),
    ("webhook", "http://example.com/hook"),
    ("slack", "https://evil.example.com/services/T/B/x"),
    ("discord", "https://hooks.slack.com/x"),
    ("google_chat", "https://127.0.0.1/v1/spaces/x"),
])
def test_dispatch_refuses_before_any_request(monkeypatch, kind, url) -> None:
    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    with pytest.raises(UnsafeTenantURL):
        _send(_chan(kind, url))
    assert spy.kwargs == {}


def test_dispatch_sends_a_good_channel_through_the_pinned_client(monkeypatch) -> None:
    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    with pytest.raises(RuntimeError, match="stop before"):
        _send(_chan("slack", "https://hooks.slack.com/services/T/B/x"))
    assert spy.kwargs["pinned_addresses"] == {"hooks.slack.com": PUBLIC}


def test_notify_swallows_a_refusal_like_any_failed_delivery(monkeypatch) -> None:
    """`notify` is called by the review agent and must never raise."""
    from src.notifications import dispatch

    monkeypatch.setattr(dispatch, "_matching_bindings", lambda **kw: [
        _chan("webhook", "https://postgres/")])
    assert dispatch.notify(workspace_id="w", event="e", repo_slug=None,
                           title="t", body_md="b") == 0


# ─── saving a channel ────────────────────────────────────────────────


class _Session:
    def __init__(self) -> None:
        self.added: list = []

    def add(self, row) -> None:
        self.added.append(row)

    async def commit(self) -> None: ...

    async def refresh(self, row) -> None: ...


def _create(kind: str, url: str, session: _Session):
    from src.api.routers import intel

    class _U:
        email = "admin@example.com"
        id = "u1"

    payload = intel.ChannelIn(name="n", kind=kind, webhook_url=url)
    return asyncio.run(intel.create_channel(payload, session, _U(), "ws1"))


@pytest.mark.parametrize("kind, url", [
    ("webhook", "https://qdrant:6333/collections"),
    ("webhook", "https://169.254.169.254/latest/meta-data/"),
    ("webhook", "http://example.com/hook"),
    ("slack", "https://evil.example.com/services/T/B/x"),
])
def test_saving_an_inward_channel_is_a_422_and_stores_nothing(kind, url) -> None:
    session = _Session()
    with pytest.raises(HTTPException) as exc:
        _create(kind, url, session)
    assert exc.value.status_code == 422
    assert session.added == []


def test_saving_a_good_channel_still_works() -> None:
    session = _Session()
    out = _create("slack", "https://hooks.slack.com/services/T000/B000/XXXXXXXX", session)
    assert len(session.added) == 1 and out.kind == "slack"


# ─── MCP sources of a review policy ──────────────────────────────────


def test_an_inward_mcp_source_is_a_422_that_names_the_source() -> None:
    from src.api.routers.review_policies import _mcp_sources_from_payload

    with pytest.raises(HTTPException) as exc:
        _mcp_sources_from_payload([
            {"name": "ok", "url": "https://mcp.example.com/rpc"},
            {"name": "sneaky", "url": "https://litellm:4000/"},
        ])
    assert exc.value.status_code == 422
    assert "sneaky" in exc.value.detail and "litellm" in exc.value.detail


def test_good_mcp_sources_keep_their_shape() -> None:
    from src.api.routers.review_policies import _mcp_sources_from_payload

    got = _mcp_sources_from_payload([
        {"name": "sentry", "url": "https://mcp.example.com/rpc", "auth_type": "bearer",
         "api_key_ref": "mcp:k", "allowed_tools": ["get_issue"], "trigger_patterns": ["x"]},
        {"name": "", "url": "https://mcp.example.com/other"},     # dropped, as before
        {"name": "nourl"},                                         # dropped, as before
    ])
    assert got == [{
        "name": "sentry", "url": "https://mcp.example.com/rpc", "auth_type": "bearer",
        "api_key_ref": "mcp:k", "allowed_tools": ["get_issue"], "trigger_patterns": ["x"],
    }]
    assert _mcp_sources_from_payload(None) == []


def test_the_mcp_client_refuses_a_stored_inward_url_without_a_request(monkeypatch) -> None:
    """A row saved before the check existed is held to it when it is called."""
    from src.mcp_client import registry

    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    src = registry.MCPSourceSpec(name="old", url="https://169.254.169.254/latest/")
    assert registry._call_source(src, "text", workspace_id="w") == ""
    assert spy.kwargs == {}


def test_the_mcp_client_pins_a_good_source(monkeypatch) -> None:
    from src.mcp_client import registry

    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    src = registry.MCPSourceSpec(name="ok", url="https://mcp.example.com/rpc")
    with pytest.raises(RuntimeError, match="stop before"):
        registry._call_source(src, "text", workspace_id="w")
    assert spy.kwargs["pinned_addresses"] == {"mcp.example.com": PUBLIC}
    assert spy.kwargs["follow_redirects"] is False


# ─── the operator's escape hatch: CELMIS_TENANT_URL_ALLOWED_HOSTS ────


@pytest.fixture
def operator_hosts(monkeypatch):
    from src.config import get_settings

    def _set(value: str) -> None:
        monkeypatch.setenv("CELMIS_TENANT_URL_ALLOWED_HOSTS", value)
        get_settings.cache_clear()

    yield _set
    monkeypatch.delenv("CELMIS_TENANT_URL_ALLOWED_HOSTS", raising=False)
    get_settings.cache_clear()


@pytest.mark.parametrize("value", [
    "mm.corp.example,other.example.com", '["mm.corp.example"]'])
def test_a_host_the_operator_listed_may_resolve_to_a_private_address(
        monkeypatch, operator_hosts, value) -> None:
    operator_hosts(value)
    monkeypatch.setattr(tenant_url, "_resolve", lambda h, p: ["10.1.2.3"])
    got = vet_url("https://mm.corp.example/hooks/x")
    assert got.addresses == ("10.1.2.3",)
    # a bare compose name is fine when the operator names it
    operator_hosts("mattermost")
    assert vet_url("https://mattermost/hooks/x").addresses == ("10.1.2.3",)
    # and the send is still pinned to that address, without redirects
    spy = _Spy()
    monkeypatch.setattr("src.http.build_client", spy)
    with pytest.raises(RuntimeError, match="stop before"):
        tenant_url.post_json("https://mattermost/hooks/x", {})
    assert spy.kwargs["pinned_addresses"] == {"mattermost": "10.1.2.3"}
    assert spy.kwargs["follow_redirects"] is False


def test_the_listing_is_exact_and_https_and_the_provider_rule_still_apply(
        monkeypatch, operator_hosts) -> None:
    operator_hosts("mm.corp.example")
    monkeypatch.setattr(tenant_url, "_resolve", lambda h, p: ["10.1.2.3"])
    with pytest.raises(UnsafeTenantURL):                    # a subdomain is not listed
        vet_url("https://evil.mm.corp.example/x")
    with pytest.raises(UnsafeTenantURL):                    # an unlisted host
        vet_url("https://other.corp.example/x")
    with pytest.raises(UnsafeTenantURL, match="https"):     # http is never allowed
        vet_url("http://mm.corp.example/x")
    with pytest.raises(UnsafeTenantURL, match="not one of the hosts"):   # kind=slack
        vet_url("https://mm.corp.example/x",
                allowed_hosts=tenant_url.OFFICIAL_WEBHOOK_HOSTS["slack"])


@pytest.mark.parametrize("resolved", [
    ["169.254.169.254"], ["fe80::1"], ["0.0.0.0"], [PUBLIC, "169.254.169.254"]])
def test_metadata_and_link_local_stay_refused_even_for_a_listed_host(
        monkeypatch, operator_hosts, resolved) -> None:
    operator_hosts("mm.corp.example,169.254.169.254")
    monkeypatch.setattr(tenant_url, "_resolve", lambda h, p: resolved)
    with pytest.raises(UnsafeTenantURL, match="non-public"):
        vet_url("https://mm.corp.example/x")
    with pytest.raises(UnsafeTenantURL, match="non-public"):
        vet_url("https://169.254.169.254/latest/meta-data/")
