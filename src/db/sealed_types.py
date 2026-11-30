"""Column types that keep their value encrypted in the database.

``SealedText`` and ``SealedChannelConfig`` seal on the way in and open on the
way out, so the code that uses a row sees plain values and only the stored
form is ciphertext (``src/credentials/field_cipher.py``: the credential store's
master key, ``enc:v1:`` prefix). A row written before the types existed holds
plain text; it reads back unchanged and is sealed by its next write or by the
migration that backfills the table.

A value the current key cannot open (key lost or replaced) reads as empty, with
an error in the log, rather than failing every query that touches the table:
the one affected channel stops working and says so, the rest of the page loads.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator

logger = logging.getLogger(__name__)

#: Where `SealedChannelConfig` keeps the encrypted headers.
SEALED_HEADERS_KEY = "headers_sealed"


class SealedText(TypeDecorator):
    """A text column stored as ``enc:v1:<ciphertext>``."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        from src.credentials import field_cipher

        return field_cipher.seal(value)

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        from src.credentials import field_cipher

        try:
            return field_cipher.unseal(value)
        except field_cipher.UnreadableSecret as exc:
            logger.error("sealed_text_unreadable err=%s", exc)
            return ""


class SealedChannelConfig(TypeDecorator):
    """A notification channel's ``config``: ``headers`` are stored encrypted.

    In the database ``{"headers": {...}}`` becomes
    ``{"headers_sealed": "enc:v1:..."}``; every other key stays as it was.
    Loaded back, the headers are in ``headers`` again.
    """

    impl = JSONB
    cache_ok = True

    def process_bind_param(self, value: dict | None, dialect: Any) -> dict | None:
        if value is None:
            return None
        from src.credentials import field_cipher

        stored = {k: v for k, v in dict(value).items()
                  if k not in ("headers", SEALED_HEADERS_KEY)}
        headers = value.get("headers")
        if headers:
            stored[SEALED_HEADERS_KEY] = field_cipher.seal(json.dumps(headers))
        return stored

    def process_result_value(self, value: dict | None, dialect: Any) -> dict | None:
        if value is None:
            return None
        config = dict(value)
        sealed = config.pop(SEALED_HEADERS_KEY, None)
        if sealed:
            from src.credentials import field_cipher

            try:
                config["headers"] = json.loads(field_cipher.unseal(sealed))
            except (field_cipher.UnreadableSecret, ValueError) as exc:
                logger.error("sealed_headers_unreadable err=%s", type(exc).__name__)
        return config
