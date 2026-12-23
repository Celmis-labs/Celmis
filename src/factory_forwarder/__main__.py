"""``python -m src.factory_forwarder``: serve the forwarder with uvicorn.

    FACTORY_FORWARDER_UPSTREAM        the LiteLLM proxy, e.g. http://litellm:4000 (required)
    FACTORY_FORWARDER_PORT            where it listens (4100)
    FACTORY_FORWARDER_MAX_BODY_BYTES  the largest request body (32 MiB)
    FACTORY_FORWARDER_READ_TIMEOUT    seconds between two chunks of an answer (600)

No access log (uvicorn's would add the client address and the path, and a
query could one day carry something it should not): the app writes one line
per request of its own, without headers, keys or bodies.
"""

from __future__ import annotations

import logging
import os
import sys

from src.factory_forwarder.app import DEFAULT_MAX_BODY, DEFAULT_READ_TIMEOUT, create_app


def _number(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    value = float(raw)
    if not value > 0:
        raise ValueError(f"{name} must be above zero")
    return value


def main() -> int:
    import uvicorn

    upstream = (os.environ.get("FACTORY_FORWARDER_UPSTREAM") or "").strip()
    if not upstream:
        print("factory-forwarder: FACTORY_FORWARDER_UPSTREAM is required (the LiteLLM proxy, "
              "e.g. http://litellm:4000)", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = create_app(upstream,
                     max_body=int(_number("FACTORY_FORWARDER_MAX_BODY_BYTES", DEFAULT_MAX_BODY)),
                     read_timeout=_number("FACTORY_FORWARDER_READ_TIMEOUT", DEFAULT_READ_TIMEOUT))
    uvicorn.run(app, host="0.0.0.0", port=int(_number("FACTORY_FORWARDER_PORT", 4100)),  # noqa: S104 — its networks are the boundary
                access_log=False, server_header=False, date_header=False, proxy_headers=False,
                log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
