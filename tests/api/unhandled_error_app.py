"""A tiny app for tests/api/test_an_unhandled_error_keeps_the_connection_open.py.

Not a test module. Run by uvicorn in a child process. ``UNHANDLED_GUARD=1``
installs ``src.api.server_errors.UnhandledErrorMiddleware`` as ``build_app``
does (outermost); without it the app is what Starlette gives by default, which
is how the connection drop is shown to be real.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware

app = FastAPI()


class _PassThrough(BaseHTTPMiddleware):
    """Stands for the app's BaseHTTPMiddleware ones (rate limit, metrics)."""

    async def dispatch(self, request, call_next):  # noqa: ANN001, ANN201
        return await call_next(request)


app.add_middleware(_PassThrough)
if os.environ.get("UNHANDLED_GUARD") == "1":
    from src.api.server_errors import UnhandledErrorMiddleware

    app.add_middleware(UnhandledErrorMiddleware)


@app.post("/boom")
def boom() -> dict:
    raise RuntimeError("not an HTTP error: nothing handles this")


@app.post("/ok")
def ok() -> dict:
    return {"ok": True}
