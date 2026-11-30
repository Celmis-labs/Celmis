"""Keep secrets that live in a URL path out of uvicorn's access log.

Three routes carry their credential in the path:

    POST /webhook/alerts/{workspace_id}.{secret}   alert ingest (a standing
                                                    write credential)
    GET  /api/invites/preview/{token}              workspace invite token
    POST /api/onec/external/{ticket}               one-time upload link

uvicorn writes every request line to ``uvicorn.access``, so each of them ended
up in the container log (and in whatever ships it). The alert route has a
header form now, but the path form still works for senders configured long
ago, and the invite link is a URL by nature: the path stays, the log is what
changes.

The filter sits on the ``uvicorn.access`` LOGGER, not on a handler: the record
is rewritten once, before any handler formats it, so every sink sees the masked
line. It works on the ``%`` arguments (uvicorn passes the path as an argument)
and on the message, so a different server that pre-formats the line is covered
too. Proxy prefixes (``/backend/webhook/alerts/...``) are matched as well.
"""

from __future__ import annotations

import logging
import re
from typing import Any

#: Prefixes after which one path segment is a credential.
SECRET_PATH_PREFIXES = (
    "/webhook/alerts/",
    "/api/invites/preview/",
    "/api/onec/external/",
)

MASK = "[redacted]"

_SECRET_SEGMENT = re.compile(
    "(" + "|".join(re.escape(p) for p in SECRET_PATH_PREFIXES) + r")[^/?#\s\"']+"
)

_INSTALLED_ATTR = "_celmis_access_log_masked"


def mask_secret_paths(text: str) -> str:
    """``text`` with the credential segment of each secret-bearing path masked."""
    return _SECRET_SEGMENT.sub(lambda m: m.group(1) + MASK, text)


class SecretPathFilter(logging.Filter):
    """Mask credential path segments in a log record, in place."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            if isinstance(record.msg, str):
                record.msg = mask_secret_paths(record.msg)
            args: Any = record.args
            if isinstance(args, tuple):
                record.args = tuple(
                    mask_secret_paths(a) if isinstance(a, str) else a for a in args
                )
            elif isinstance(args, dict):
                record.args = {
                    k: mask_secret_paths(v) if isinstance(v, str) else v
                    for k, v in args.items()
                }
        except Exception:  # noqa: BLE001
            # Fail closed, as the redaction filter does: a line that could not
            # be cleaned is dropped to its shape, not printed as it was.
            record.msg = "[access log line dropped: masking failed]"
            record.args = None
        return True


def install_access_log_masking() -> bool:
    """Attach the filter to ``uvicorn.access`` once. True when newly attached.

    Idempotent; called at import of the app and again at startup, like
    :func:`src.security.log_filter.install_log_redaction`.
    """
    logger = logging.getLogger("uvicorn.access")
    if getattr(logger, _INSTALLED_ATTR, False):
        return False
    logger.addFilter(SecretPathFilter())
    setattr(logger, _INSTALLED_ATTR, True)
    return True


__all__ = [
    "MASK", "SECRET_PATH_PREFIXES", "SecretPathFilter",
    "install_access_log_masking", "mask_secret_paths",
]
