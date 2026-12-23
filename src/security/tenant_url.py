"""URLs a tenant typed in: check them before saving, check them again before
every request, and connect to the address that was checked.

Two features send a request to an address a workspace member wrote into the
UI: a notification channel's webhook URL and a review policy's MCP source.
The egress allowlist cannot guard them (there is no operator-owned host to
allow), so for a long time both built a bare ``httpx.Client`` and were listed
in ``deployment.UNGUARDED_HTTP_SITES``. A member could then make the API
server POST to the compose network (``postgres``, ``qdrant``, ``litellm``), to
loopback, or to the cloud metadata address 169.254.169.254, with headers of
their choosing.

This module adds no new rules. It joins the pieces the LiteLLM-proxy and
GitLab features already trust: :func:`src.llm.litellm_proxy.address_is_blocked`
decides which addresses are off limits (loopback, RFC1918, link-local, ULA,
CGNAT, IPv4 embedded in IPv6, ...), and :func:`src.http.build_client` with
``pinned_addresses`` makes the connection go to the address that was checked,
so a second DNS answer cannot move it (rebinding). What is specific to a
tenant-typed URL:

* https only, no ``user:password@``, no whitespace or control characters;
* a bare name with no dot (a compose service name) and the usual
  internal-only suffixes are refused before anything is resolved;
* every address the host resolves to must be public;
* except for a host the OPERATOR listed in ``CELMIS_TENANT_URL_ALLOWED_HOSTS``
  (exact names, env only): it may be a bare or internal name and may resolve
  to a private address (RFC1918, ULA, CGNAT, loopback); link-local, multicast
  and unspecified addresses (the cloud metadata address) stay refused for it,
  and https, no userinfo, no redirects and the chat-provider host rule all
  still apply;
* no redirects: one that points inward is the same hole one hop later;
* for the chat providers, only the provider's own hosts.

Messages name the host, never the whole URL: for a chat webhook the URL is the
credential.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

#: Which hosts a chat channel kind may post to. A Slack-compatible server of
#: someone's own (Mattermost, ...) is a ``webhook`` channel, whose URL is only
#: held to the public-address rules above.
OFFICIAL_WEBHOOK_HOSTS: dict[str, tuple[str, ...]] = {
    "slack": ("hooks.slack.com",),
    "discord": ("discord.com", "discordapp.com"),
    "google_chat": ("chat.googleapis.com",),
}

#: Hosts whose webhook URLs carry their secret in the path or query, so the
#: whole URL is the credential. That is every host above, plus Microsoft's:
#: Teams incoming webhooks and the Power Automate / Logic Apps workflows that
#: replace them. Those have no channel kind of their own and arrive as a
#: ``webhook`` channel. A name here covers its subdomains. The log redaction
#: (:mod:`src.security.log_filter`) is built from this list, so a host added to
#: ``OFFICIAL_WEBHOOK_HOSTS`` is masked in the log without anyone remembering to.
SECRET_URL_HOSTS: tuple[str, ...] = (
    *dict.fromkeys(h for hosts in OFFICIAL_WEBHOOK_HOSTS.values() for h in hosts),
    "webhook.office.com",  # <tenant>.webhook.office.com/webhookb2/...
    "outlook.office.com",  # the older outlook.office.com/webhook/...
    "outlook.office365.com",
    "logic.azure.com",  # prod-NN.<region>.logic.azure.com/workflows/...?sig=
    "api.powerplatform.com",  # <env>.environment.api.powerplatform.com/powerautomate/...
)

_MAX_URL = 2048

#: Names that only make sense inside somebody's network. Resolution would
#: refuse most of them too; refusing by name first means the lookup (a packet
#: to whatever resolver the container uses) is not made at all.
_INTERNAL_SUFFIXES = (
    ".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet",
    ".corp", ".svc", ".cluster.local",
)


class UnsafeTenantURL(ValueError):
    """The URL may not be saved or requested. The message is safe to show to
    the person who typed it: it names the host, never the path or query."""


@dataclass(frozen=True)
class VettedURL:
    """A URL whose host was resolved and found public, with the addresses."""

    url: str
    host: str
    port: int
    addresses: tuple[str, ...]


def _resolve(host: str, port: int) -> list[str]:
    """Every address ``host`` resolves to. Patched in tests."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _parse(raw: object, what: str) -> tuple[str, str, int]:
    """``(url, host, port)`` for a syntactically acceptable https URL.

    No network access. Raises :class:`UnsafeTenantURL`.
    """
    if not isinstance(raw, str):
        raise UnsafeTenantURL(f"{what} must be a string")
    url = raw.strip()
    if not url:
        raise UnsafeTenantURL(f"{what} is empty")
    if len(url) > _MAX_URL:
        raise UnsafeTenantURL(f"{what} is too long")
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in url) or "\\" in url:
        raise UnsafeTenantURL(f"{what} contains whitespace or control characters")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeTenantURL(f"{what} is not a valid URL") from exc
    if parts.scheme.lower() != "https":
        raise UnsafeTenantURL(f"{what} must use https://")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise UnsafeTenantURL(f"{what} must not contain user:password@")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeTenantURL(f"{what} has no host")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeTenantURL(f"{what} has an invalid host name") from exc
    return url, host, port or 443


def _refuse_private_name(host: str, what: str) -> None:
    """Refuse a bare name (a compose service) or an internal-only suffix.

    Before resolution, so no lookup is made at all. Skipped for a host the
    operator listed.
    """
    if _is_ip_literal(host):
        return
    if "." not in host:
        raise UnsafeTenantURL(
            f"{what}: '{host}' is a bare name, not a public host "
            "(a service name inside a private network is not reachable from here)"
        )
    if any(host.endswith(s) for s in _INTERNAL_SUFFIXES):
        raise UnsafeTenantURL(f"{what}: '{host}' is a private-network name")


def operator_allows_private(host: str) -> bool:
    """``CELMIS_TENANT_URL_ALLOWED_HOSTS``: may this exact host resolve to a
    private address? Set by the server operator in the environment only."""
    from src.config import get_settings

    listed = getattr(get_settings(), "celmis_tenant_url_allowed_hosts", None) or []
    return host.lower().rstrip(".") in {h.strip().lower().rstrip(".") for h in listed if h}


def _require_listed(host: str, allowed_hosts: Iterable[str] | None, what: str) -> None:
    if allowed_hosts is None:
        return
    from src.security.egress import host_is_allowed

    hosts = list(allowed_hosts)
    if not host_is_allowed(host, hosts, allow_private_network=False):
        raise UnsafeTenantURL(
            f"{what}: '{host}' is not one of the hosts this channel type posts to "
            f"({', '.join(sorted(hosts))})"
        )


def require_host(raw: object, allowed_hosts: Iterable[str] | None, *,
                 what: str = "the URL") -> None:
    """Refuse a URL whose host is not on ``allowed_hosts`` (None = any host).

    Syntax and the host list only — no DNS, no private-name check. For callers
    that vet the address later, in the request that will use the answer.
    """
    _, host, _ = _parse(raw, what)
    _require_listed(host, allowed_hosts, what)


def vet_url(raw: object, *, allowed_hosts: Iterable[str] | None = None,
            what: str = "the URL") -> VettedURL:
    """THE check: parse, match the host list, resolve, refuse non-public.

    Blocking (DNS). Raises :class:`UnsafeTenantURL`. Call it at save time for
    the early, readable refusal, and again right before the request — the
    stored value may be old and a name can start pointing somewhere else.
    """
    from src.llm.litellm_proxy import address_is_blocked

    url, host, port = _parse(raw, what)
    _require_listed(host, allowed_hosts, what)
    operator_listed = operator_allows_private(host)
    if not operator_listed:
        _refuse_private_name(host, what)
    try:
        addresses = _resolve(host, port)
    except (OSError, UnicodeError) as exc:
        raise UnsafeTenantURL(f"{what}: host '{host}' does not resolve") from exc
    if not addresses:
        raise UnsafeTenantURL(f"{what}: host '{host}' does not resolve")
    blocked = [a for a in addresses if address_is_blocked(a, allowlisted=operator_listed)]
    if blocked:
        raise UnsafeTenantURL(
            f"{what}: host '{host}' resolves to a non-public address "
            f"({', '.join(blocked[:3])})"
        )

    def _is_v6(a: str) -> bool:
        return ":" in a

    return VettedURL(url=url, host=host, port=port,
                     addresses=tuple(sorted(addresses, key=_is_v6)))


def vetted_client(
    target: VettedURL,
    *,
    timeout: float | httpx.Timeout | None = None,
    headers: Mapping[str, str] | None = None,
) -> httpx.Client:
    """A guarded client that connects ``target.host`` to the address that was
    checked, and follows no redirect.

    ``extra_allowed_hosts`` names the host here although it came from a
    tenant. That is safe only because of how it got here: :func:`vet_url`
    resolved it, refused every non-public address, and the pin below sends the
    connection to one of those addresses — the allowlist entry is the
    *result* of the check, not a substitute for it.
    """
    from src.http import build_client

    return build_client(
        timeout=httpx.Timeout(10.0, connect=5.0) if timeout is None else timeout,
        headers=headers,
        follow_redirects=False,
        extra_allowed_hosts=(target.host,),
        pinned_addresses={target.host: target.addresses[0]},
    )


def post_json(
    raw_url: object,
    payload: Any,
    *,
    headers: Mapping[str, str] | None = None,
    allowed_hosts: Iterable[str] | None = None,
    what: str = "the URL",
) -> None:
    """Vet ``raw_url`` and POST ``payload`` to it. Raises
    :class:`UnsafeTenantURL` before any request is made, or
    :class:`httpx.HTTPError` for a failed request (a 3xx counts: redirects are
    not followed)."""
    target = vet_url(raw_url, allowed_hosts=allowed_hosts, what=what)
    with vetted_client(target, headers=headers) as http:
        response = http.post(target.url, json=payload)
        response.raise_for_status()
