"""Web Push — telling someone their agent finished while the app is closed.

This is the only notification channel that works for the way the product is
actually used: start a session from a phone, lock the phone, walk away. A tab
cannot survive that — iOS suspends backgrounded pages and eventually discards
them, so no amount of stream-reconnect logic gets a result in front of anyone
who has put the phone in their pocket. A push subscription is held by the
browser's push service, not by the page.

OFF unless VAPID keys are configured; every call becomes a no-op, so a
deployment that never sets them behaves exactly as before.

Two hard requirements the caller cannot work around:
  * a secure context — service workers and the Push API are HTTPS-only
    (localhost excepted), so on a plain-HTTP deployment subscriptions will
    never be created in the first place;
  * on iOS, the site must be installed to the Home Screen. Safari refuses
    Notification.requestPermission() to a browser tab.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
from datetime import UTC
from typing import Any

logger = logging.getLogger(__name__)

# The push services reject anything larger; the payload is a short notification,
# not a transport.
_MAX_PAYLOAD_BYTES = 3800
_TTL_SECONDS = 12 * 60 * 60


#: The browsers' push services. A subscription endpoint is a URL the browser
#: hands to the page and the page hands to us, so to the API it is a URL any
#: signed-in person typed: it is accepted only on these hosts (or a subdomain).
PUSH_SERVICE_HOSTS: tuple[str, ...] = (
    "fcm.googleapis.com",                  # Chrome, Edge on Android, Opera, Samsung
    "android.googleapis.com",              # older Chrome subscriptions
    "updates.push.services.mozilla.com",   # Firefox
    "push.services.mozilla.com",
    "notify.windows.com",                  # Edge on Windows (wns2-*.notify.windows.com)
    "push.apple.com",                      # Safari (web.push.apple.com)
)


#: The whole authority of an endpoint, as typed: a host name and an optional
#: port. Anything else there (a backslash, ``%``, ``@``, brackets, whitespace)
#: is where URL parsers disagree about which host is meant.
_AUTHORITY = re.compile(r"[A-Za-z0-9.\-]+(?::[0-9]{1,5})?")


def _is_push_host(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in PUSH_SERVICE_HOSTS)


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _connect_target(url: str) -> tuple[str, str, int]:
    """(scheme, host, port) the way urllib3, which actually dials, reads ``url``."""
    from urllib3.util import parse_url

    parsed = parse_url(url)
    return ((parsed.scheme or "").lower(), (parsed.host or "").lower(), parsed.port or 443)


def endpoint_problem(endpoint: object) -> str | None:
    """Why ``endpoint`` is not a push service's address, or None.

    pywebpush POSTs to it with `requests`, outside the egress transport, and
    followed redirects, so an endpoint of any shape was a request from the API
    container to any host, internal ones and the cloud metadata address
    included, with the answer's class reported back.

    Checking one parser's idea of the host is not enough: for
    ``https://169.254.169.254\\.fcm.googleapis.com/`` `urllib.parse` sees a
    host ending in ``.fcm.googleapis.com`` while urllib3 stops the authority at
    the backslash and dials 169.254.169.254. So the authority is held to host
    name characters, and the host is read the way `urllib.parse`, urllib3 and a
    prepared `requests` request read it; all three must agree and be on the list.
    """
    from urllib.parse import urlsplit

    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 2000:
        return "a push endpoint is a URL of at most 2000 characters"
    if not endpoint.isascii() or any(c <= " " or c in "\\\x7f" for c in endpoint):
        # urllib.parse silently drops tab and newline; others keep them.
        return "a push endpoint must be a valid URL"
    scheme, sep, rest = endpoint.partition("://")
    if not sep or scheme.lower() != "https":
        return "a push endpoint must use https"
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if not _AUTHORITY.fullmatch(authority):
        return "a push endpoint must be a push service's own address"
    host, _, port = authority.partition(":")
    host = host.lower()
    if port and int(port) != 443:
        return "a push endpoint must be a push service's own address"
    if _is_ip_literal(host) or any(not label for label in host.split(".")):
        return "a push endpoint must be a push service's own address"
    if not _is_push_host(host):
        return "a push endpoint must belong to a browser push service"

    try:
        import requests

        parts = urlsplit(endpoint)
        seen = {
            ("https", (parts.hostname or "").lower(), parts.port or 443),
            _connect_target(endpoint),
            _connect_target(requests.Request("POST", endpoint).prepare().url or ""),
        }
    except Exception:  # noqa: BLE001 — any parser refusing it is a refusal
        return "a push endpoint must be a valid URL"
    if seen != {("https", host, 443)}:
        return "a push endpoint must be a push service's own address"
    return None


def _session():
    """A requests session that never follows a redirect and only connects to a
    push service: a push service answers a delivery itself, and a 3xx is a
    failure, not directions. The prepared URL is checked again as urllib3 will
    dial it, so whatever reaches the wire is held to the same list."""
    import requests

    class _PushServicesOnly(requests.Session):
        def request(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            kwargs["allow_redirects"] = False
            return super().request(*args, **kwargs)

        def send(self, request, **kwargs):  # noqa: ANN001, ANN003, ANN202
            scheme, host, port = _connect_target(request.url or "")
            if scheme != "https" or port != 443 or _is_ip_literal(host) or not _is_push_host(host):
                raise requests.exceptions.InvalidURL(
                    "refusing to send a push to a host that is not a push service"
                )
            kwargs["allow_redirects"] = False
            return super().send(request, **kwargs)

    return _PushServicesOnly()


def vapid_public_key() -> str:
    return (os.environ.get("VAPID_PUBLIC_KEY") or "").strip()


def _private_key() -> str:
    return (os.environ.get("VAPID_PRIVATE_KEY") or "").strip()


def _subject() -> str:
    """`mailto:` or `https:` identifying the sender — required by RFC 8292.

    Push services reject a token without it, and some of them (Apple in
    particular) reject one whose scheme they do not recognise.
    """
    subject = (os.environ.get("VAPID_SUBJECT") or "").strip()
    if subject and not subject.startswith(("mailto:", "http://", "https://")):
        subject = f"mailto:{subject}"
    return subject or "mailto:ops@celmis.local"


def is_enabled() -> bool:
    return bool(vapid_public_key() and _private_key())


def status() -> dict[str, Any]:
    """Secret-free summary for the settings UI and /api/ops/diag."""
    return {
        "enabled": is_enabled(),
        "public_key": vapid_public_key(),
        "subject_set": bool((os.environ.get("VAPID_SUBJECT") or "").strip()),
    }


def _payload(title: str, body: str, url: str, tag: str) -> str:
    text = json.dumps(
        {"title": title[:120], "body": body[:400], "url": url, "tag": tag},
        ensure_ascii=False,
    )
    if len(text.encode()) > _MAX_PAYLOAD_BYTES:  # pragma: no cover — defensive
        text = json.dumps({"title": title[:120], "body": "", "url": url, "tag": tag})
    return text


def send_to_user(user_id: str, *, title: str, body: str, url: str,
                 tag: str = "celmis") -> dict[str, int]:
    """Deliver to every device this user registered. Never raises.

    Returns ``{sent, expired, failed}``. Blocking (pywebpush is sync) — call it
    from a thread, not from the event loop.

    A push service answering 404/410 means the subscription is dead for good:
    the row is deleted rather than retried, because a stale endpoint otherwise
    fails on every future notification forever.
    """
    counts = {"sent": 0, "expired": 0, "failed": 0}
    if not is_enabled():
        return counts

    try:
        from pywebpush import WebPushException, webpush
    except ImportError:  # pragma: no cover — depends on the install
        logger.warning("webpush_library_missing")
        return counts

    from sqlalchemy import create_engine, delete, select, update
    from sqlalchemy.orm import Session

    from src.db.models import PushSubscription
    from src.db.session import get_database_url

    engine = create_engine(
        get_database_url().replace("postgresql+asyncpg://", "postgresql+psycopg://"),
        pool_pre_ping=True,
    )
    data = _payload(title, body, url, tag)
    dead: list[str] = []
    try:
        with Session(engine) as session:
            subs = list(session.scalars(
                select(PushSubscription).where(PushSubscription.user_id == user_id)
            ).all())
            http = _session()
            for sub in subs:
                if endpoint_problem(sub.endpoint):
                    # Stored before endpoints were checked: never called, and
                    # removed like a subscription the service has dropped.
                    dead.append(sub.id)
                    counts["expired"] += 1
                    continue
                try:
                    webpush(
                        subscription_info={
                            "endpoint": sub.endpoint,
                            "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                        },
                        data=data,
                        vapid_private_key=_private_key(),
                        vapid_claims={"sub": _subject()},
                        ttl=_TTL_SECONDS,
                        requests_session=http,
                    )
                    counts["sent"] += 1
                except WebPushException as exc:
                    code = getattr(getattr(exc, "response", None), "status_code", None)
                    if code in (404, 410):
                        dead.append(sub.id)
                        counts["expired"] += 1
                    else:
                        counts["failed"] += 1
                        # The endpoint contains a device-identifying token —
                        # log the status, never the URL.
                        logger.warning("webpush_failed user=%s status=%s", user_id, code)
                except Exception as exc:  # noqa: BLE001
                    counts["failed"] += 1
                    logger.warning("webpush_error user=%s err=%s", user_id, str(exc)[:200])

            if dead:
                session.execute(
                    delete(PushSubscription).where(PushSubscription.id.in_(dead))
                )
            if counts["sent"]:
                from datetime import datetime
                session.execute(
                    update(PushSubscription)
                    .where(PushSubscription.user_id == user_id,
                           PushSubscription.id.notin_(dead or [""]))
                    .values(last_sent_at=datetime.now(UTC))
                )
            session.commit()
    except Exception as exc:  # noqa: BLE001 — a notification must never break a run
        logger.warning("webpush_dispatch_failed user=%s err=%s", user_id, str(exc)[:200])
    finally:
        engine.dispose()

    logger.info("webpush_sent user=%s sent=%d expired=%d failed=%d",
                user_id, counts["sent"], counts["expired"], counts["failed"])
    return counts


__all__ = ["is_enabled", "status", "vapid_public_key", "send_to_user"]
