"""Download of the Celmis code plugin, built for this server's own address.

    GET /client-plugins/{client}.zip            client: codex | cursor | agent-plugins
    GET /client-plugins/{client}.zip?layout=plugin

Behind the bundled proxy this is ``/backend/client-plugins/codex.zip``.

The packages carry the server's public address in ``mcp.json`` (a client that reads
the Agent Plugins standard allows no variable there) and nothing else that is
private: the skills, the hook script and the manifests, all of which are public in
the repository. No token is read or written, so the route needs no sign-in, and the
first thing the client does with the package is to sign in to the server itself.

``layout`` is ``marketplace`` (the default for Codex and Cursor: a marketplace folder
holding the plugin, which is what ``codex plugin marketplace add <folder>`` and a
Cursor marketplace import take) or ``plugin`` (the plugin folder alone, which is the
only layout of ``agent-plugins``).

The address comes from :func:`src.mcp_server.public_url.base_from_request`, the one
every discovery document uses, so it is the address the client reached us by when
the operator declared it (``PUBLIC_BASE_URL``, ``MCP_OAUTH_ISSUER``). Only then is
the answer cacheable by a shared cache; an address merely reflected from the
request's own headers is ``no-store``, so one caller's host can never be served to
another.
"""

from __future__ import annotations

import functools
import os

from fastapi import APIRouter, HTTPException, Query, Request, Response

from src.client_plugins import builder
from src.mcp_server import public_url

router = APIRouter(tags=["client-plugins"])

_LAYOUTS = ("marketplace", "plugin")
_VARY = "Host, X-Forwarded-Host, X-Forwarded-Proto, X-Forwarded-Prefix"


@functools.lru_cache(maxsize=32)
def _zip(client: str, base: str, marketplace: bool) -> tuple[bytes, str]:
    """The zip and its ETag. Bounded: ``base`` is derived from the request."""
    data = builder.build_zip(client, base, marketplace=marketplace)
    return data, builder.etag(data)


def _base_is_declared() -> bool:
    """True when the operator named this server's public address."""
    return bool(public_url.configured_public_base() or os.environ.get("MCP_OAUTH_ISSUER", "").strip())


@router.get("/client-plugins/{client}.zip")
def download(request: Request, client: str,
             layout: str = Query(default="marketplace")) -> Response:
    if client not in builder.CLIENTS:
        raise HTTPException(status_code=404, detail=f"no package for {client!r}; one of "
                                                     + ", ".join(builder.CLIENTS))
    if layout not in _LAYOUTS:
        raise HTTPException(status_code=400, detail="layout is 'marketplace' or 'plugin'")
    marketplace = layout == "marketplace" and client != "agent-plugins"
    base = public_url.base_from_request(request)
    try:
        data, tag = _zip(client, base, marketplace)
    except builder.PackageError as exc:
        # The address is not https, or the built-in skills are missing in this image.
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    cache = "public, max-age=300" if _base_is_declared() else "no-store"
    headers = {"ETag": tag, "Cache-Control": cache, "Vary": _VARY}
    offered = {t.strip().removeprefix("W/") for t in request.headers.get("if-none-match", "").split(",")}
    if tag in offered:
        return Response(status_code=304, headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="celmis-code-{client}.zip"'
    return Response(content=data, media_type="application/zip", headers=headers)
