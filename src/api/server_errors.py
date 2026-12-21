"""An unexpected exception is a JSON 500 on a connection that stays open.

Before this, an exception no handler took ended like this. Starlette's
``ServerErrorMiddleware`` sent a plain-text ``500 Internal Server Error`` and
then raised the exception again, as it always does, so the server can log it.
uvicorn caught it after the response had started, and in that case it closes
the transport (``RequestResponseCycle.run_asgi``: ``if not
self.response_started: send_500 … else: self.transport.close()``). The 500
carried no ``Connection: close``, so a proxy that keeps connections alive
(caddy, in front of the API) put the connection back in its pool. The next
request on it met a closed socket. For a GET the proxy retries on a fresh
connection and nobody notices. A POST is not retried, so it got ``502`` with
an empty body ("connection reset by peer"). This was seen 4 of 4 times on a
stand, after ``POST /api/factory/tasks`` failed on a NUL byte.

This middleware sits outside every other one the app adds (it is registered
last). It logs the exception with its traceback, answers ``500
{"detail": "Internal Server Error"}`` as JSON, and returns normally, so uvicorn
sees a complete response and keeps the connection. If the response had already
started (a stream that broke midway), the exception is raised again: the
response is incomplete, and closing the connection is then the right thing.

Pure ASGI, not ``BaseHTTPMiddleware``, so streaming responses pass through
untouched.
"""

from __future__ import annotations

import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.security.access_log_filter import mask_secret_paths

logger = logging.getLogger(__name__)


class UnhandledErrorMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if started:
                # uvicorn logs it and closes the connection.
                raise
            # The path, not the query string: a query can carry a token. Some
            # paths carry one too (an invite, an alert webhook), and they are
            # masked as the access log masks them.
            logger.exception("unhandled_error method=%s path=%s",
                             scope.get("method"), mask_secret_paths(scope.get("path") or ""))
            response = JSONResponse({"detail": "Internal Server Error"}, status_code=500)
            await response(scope, receive, send)
