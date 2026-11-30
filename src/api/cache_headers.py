"""``Cache-Control: no-store`` on API responses that did not say otherwise.

Everything under ``/api/`` answers a signed-in caller (or a token holder) with
data that is theirs: the profile, repositories, review findings, keys' metadata.
Nothing in those responses told a shared cache not to keep them. Today nothing
caches them, but only because of how the CDN in front is configured; one
"cache everything" rule on a path prefix there, or a corporate proxy in the
middle, would serve one person's answer to the next. The application should
say it itself.

Only responses WITHOUT a ``Cache-Control`` header are touched: a route that
chose a policy (``/api/capabilities`` already sends ``no-store``; an OAuth
token response adds ``Pragma``) keeps its own.

Pure ASGI rather than ``BaseHTTPMiddleware`` so streaming responses (SSE,
file downloads) are passed through untouched apart from the one header.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: Paths whose responses are private by default.
PRIVATE_PREFIXES = ("/api/",)

_HEADER = b"cache-control"
_VALUE = b"no-store"


class NoStoreMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith(PRIVATE_PREFIXES):
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                if not any(k.lower() == _HEADER for k, _ in headers):
                    headers.append((b"Cache-Control", _VALUE))
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)
