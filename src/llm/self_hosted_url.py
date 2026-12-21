"""Where a self-hosted (OpenAI-compatible) LLM profile may send a call.

The base URL is typed by a workspace administrator, and every account
administers a workspace of its own. The call is made by the litellm SDK inside
the API process, outside the egress transport (deployment.STRICT_EGRESS_CAVEAT),
next to postgres, qdrant, litellm and the sandbox. Unchecked, the URL was a
POST with a JSON body to any address: the compose services by name, the cloud
metadata address, a LAN host, and with a query string any path on them.

The rules, applied when the profile is saved and again (cached for a minute)
before every call:

  * http or https, a host, no query string, no fragment;
  * the host must resolve, and no address may be link-local (169.254.169.254),
    multicast or unspecified, for anybody;
  * public addresses are accepted;
  * a host the operator lists in ``LOCAL_LLM_ALLOWED_HOSTS`` (exact host or a
    subdomain) may resolve to a private, loopback or CGNAT address;
  * any other private address is accepted only on a single-tenant install
    whose operator opened the LAN with ``EGRESS_ALLOW_PRIVATE_NETWORK`` — the
    switch the connection test and local embeddings already need — and never
    for the names of this stack's own services.

The SDK's own DNS lookup cannot be pinned from here, the same residual risk
litellm_proxy states for the workspace proxy.
"""

from __future__ import annotations

import socket
import threading
import time
from urllib.parse import urlsplit

#: This stack's own compose services. A model server is never one of them, and
#: each answers unauthenticated requests from the API's network.
_OWN_SERVICES = frozenset({
    "postgres", "celmis-postgres", "qdrant", "celmis-qdrant", "litellm", "celmis-litellm",
    "litellm-init", "sandbox", "celmis-sandbox", "api", "celmis-api", "web", "celmis-web",
    "caddy",
})

_CALL_CHECK_TTL = 60.0
_CHECKED: dict[str, float] = {}
_LOCK = threading.Lock()


class UnsafeSelfHostedURL(ValueError):
    """The base URL may not be called. The message names the host, never a key."""


def _resolve(host: str, port: int) -> list[str]:
    """Every address ``host`` resolves to. Patched in tests."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _allowlisted(host: str) -> bool:
    from src.config import get_settings
    from src.security.egress import host_is_allowed

    hosts = list(getattr(get_settings(), "local_llm_allowed_hosts", None) or [])
    return bool(hosts) and host_is_allowed(host, hosts, allow_private_network=False)


def _lan_open(host: str) -> bool:
    from src.config import get_settings
    from src.deployment import is_multi_tenant

    if is_multi_tenant() or host in _OWN_SERVICES:
        return False
    return bool(getattr(get_settings(), "egress_allow_private_network", False))


def check(raw_url: str) -> str:
    """Raise :class:`UnsafeSelfHostedURL` unless ``raw_url`` may be called."""
    from src.llm.litellm_proxy import address_is_blocked

    text = (raw_url or "").strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as exc:
        raise UnsafeSelfHostedURL("the self-hosted base URL is not a valid URL") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise UnsafeSelfHostedURL("the self-hosted base URL must start with http:// or https://")
    if parts.query or "?" in text:
        raise UnsafeSelfHostedURL("the self-hosted base URL must not contain a query string")
    if parts.fragment or "#" in text:
        raise UnsafeSelfHostedURL("the self-hosted base URL must not contain a fragment")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeSelfHostedURL("the self-hosted base URL has no host")
    port = port or (443 if parts.scheme.lower() == "https" else 80)
    try:
        addresses = _resolve(host, port)
    except (OSError, UnicodeError) as exc:
        raise UnsafeSelfHostedURL(f"the self-hosted LLM host '{host}' does not resolve") from exc
    if not addresses:
        raise UnsafeSelfHostedURL(f"the self-hosted LLM host '{host}' does not resolve")
    if any(address_is_blocked(a, allowlisted=True) for a in addresses):
        raise UnsafeSelfHostedURL(
            f"the self-hosted LLM host '{host}' resolves to a link-local, multicast or "
            "unspecified address, which is never called")
    private = [a for a in addresses if address_is_blocked(a, allowlisted=False)]
    if private and not (_allowlisted(host) or _lan_open(host)):
        raise UnsafeSelfHostedURL(
            f"the self-hosted LLM host '{host}' resolves to a private address "
            f"({', '.join(private[:3])}); the server operator lists such a host in "
            "LOCAL_LLM_ALLOWED_HOSTS")
    return text


def ensure_call_target(api_base: str) -> str:
    """:func:`check`, at most once a minute per base URL, before an SDK call."""
    now = time.monotonic()
    with _LOCK:
        ok_at = _CHECKED.get(api_base)
    if ok_at is not None and now - ok_at < _CALL_CHECK_TTL:
        return api_base
    check(api_base)
    with _LOCK:
        _CHECKED[api_base] = now
    return api_base


def reset_cache() -> None:
    with _LOCK:
        _CHECKED.clear()


__all__ = ["UnsafeSelfHostedURL", "check", "ensure_call_target", "reset_cache"]
