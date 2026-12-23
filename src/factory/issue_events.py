"""Issue events from the review webhook receiver, offered to the factory.

GitHub and GitLab deliver issue events (an issue labelled, assigned, a comment
on it) to the same receiver as pull request events (src/review/webhook.py),
with the same per-workspace secret. The receiver verifies them as it verifies
everything else and then OFFERS them here; whoever registered a handler (the
Software Factory, src/ee/factory/tracker_webhooks.py, when it is licensed)
decides what they mean. With no handler an offer is dropped: the community
edition has no factory.

The handler runs off the event loop, after the receiver has answered, and an
error in it never reaches the receiver. It is given the raw headers and body
and the secret they were verified with, so it verifies them again through the
tracker adapter rather than trusting a parse made here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

#: (provider, workspace_id, headers, body, secret) -> None. Runs in a thread.
Handler = Callable[[str, str, dict[str, str], bytes, str], None]

_HANDLER: Handler | None = None
#: Running offers, kept so the loop does not drop them half way.
_PENDING: set[asyncio.Future] = set()


def set_handler(handler: Handler | None) -> Handler | None:
    """Install ``handler`` (None removes it); returns the previous one."""
    global _HANDLER
    previous, _HANDLER = _HANDLER, handler
    return previous


def wants(workspace_id: str | None) -> bool:
    """Whether an offer would go anywhere: a handler, and a workspace (the
    legacy un-suffixed webhook URL names none, and the factory is per workspace)."""
    return _HANDLER is not None and bool(workspace_id)


def _run(handler: Handler, provider: str, workspace_id: str, headers: dict[str, str],
         body: bytes, secret: str) -> None:
    try:
        handler(provider, workspace_id, headers, body, secret)
    except Exception as exc:  # noqa: BLE001 — never the receiver's problem
        logger.warning("issue_event_handler_failed provider=%s ws=%s err=%s", provider,
                       workspace_id, type(exc).__name__)


def offer(provider: str, workspace_id: str | None, headers: dict[str, str], body: bytes,
          secret: str) -> bool:
    """Hand a verified issue delivery to the handler, in the background. True
    when it was handed over."""
    handler = _HANDLER
    if handler is None or not workspace_id:
        return False
    future = asyncio.ensure_future(asyncio.to_thread(
        _run, handler, provider, workspace_id, dict(headers), bytes(body), secret))
    _PENDING.add(future)
    future.add_done_callback(_PENDING.discard)
    return True


__all__ = ["Handler", "offer", "set_handler", "wants"]
