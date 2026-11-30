"""Encrypt the webhook address and headers of notification channels at rest

For Slack, Discord and Google Chat the webhook address IS the credential, and a
generic channel often carries an ``Authorization`` header for a third party.
Both sat in Postgres as plain text while LLM and git keys were Fernet-encrypted.
They are now sealed the same way, under the same master key
(``CREDENTIAL_MASTER_KEY`` or the credential store's key file;
``src/credentials/field_cipher.py``):

* ``webhook_url``  ->  ``enc:v1:<token>``
* ``config.headers`` -> ``config.headers_sealed`` = ``enc:v1:<token>`` of the
  headers as JSON; the plain ``headers`` key is removed.

The application seals on every write and still reads a row that has not been
sealed yet, so this backfill is what closes the gap for rows written before it,
not what makes them readable. It looks for the key and never creates one: with
no key available here the rows are left as they are (and a warning is logged)
rather than encrypted under a key nobody else has. Already-sealed values are
left alone, so it can run again.

The downgrade opens the values again, so a build without sealing can read the
table; it refuses to run when sealed values exist and the key does not.

Revision ID: c4d9a7e1b3f6
Revises: e2b7d4f9a6c3
"""

from __future__ import annotations

import json
import logging

import sqlalchemy as sa
from cryptography.fernet import Fernet

from alembic import op

revision = "c4d9a7e1b3f6"
down_revision = "e2b7d4f9a6c3"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

# The stored format. Frozen here on purpose: a migration must not change
# meaning when the application's helper does.
PREFIX = "enc:v1:"
HEADERS_SEALED = "headers_sealed"


def _key() -> bytes | None:
    try:
        from src.credentials.field_cipher import existing_master_key

        return existing_master_key()
    except Exception as exc:  # noqa: BLE001
        logger.warning("notification_channels: cannot look up the master key (%s)",
                       type(exc).__name__)
        return None


def _rows(bind):
    if not sa.inspect(bind).has_table("notification_channels"):
        return []
    return bind.execute(
        sa.text("SELECT id, webhook_url, config FROM notification_channels")
    ).mappings().all()


def _config(raw) -> dict:
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    return dict(raw or {})


def _write(bind, row_id: str, url: str, config: dict) -> None:
    # The cast is what Postgres needs to take the text as JSONB; any other
    # engine (the tests use SQLite) stores the JSON text as it is.
    value = "CAST(:config AS JSONB)" if bind.dialect.name == "postgresql" else ":config"
    bind.execute(
        sa.text(f"UPDATE notification_channels SET webhook_url = :url, config = {value} "
                "WHERE id = :id"),
        {"url": url, "config": json.dumps(config), "id": row_id},
    )


def upgrade() -> None:
    bind = op.get_bind()
    rows = _rows(bind)
    if not rows:
        return
    key = _key()
    if key is None:
        logger.warning(
            "notification_channels: no credential master key here; %d channel row(s) "
            "left as plain text until they are saved again", len(rows))
        return
    fernet = Fernet(key)

    def seal(text: str) -> str:
        return PREFIX + fernet.encrypt(text.encode("utf-8")).decode("ascii")

    for row in rows:
        url = row["webhook_url"] or ""
        config = _config(row["config"])
        new_url = url if url.startswith(PREFIX) or not url else seal(url)
        headers = config.pop("headers", None)
        if headers:
            config[HEADERS_SEALED] = seal(json.dumps(headers))
        if new_url != url or headers:
            _write(bind, row["id"], new_url, config)


def downgrade() -> None:
    bind = op.get_bind()
    rows = _rows(bind)
    key = _key()
    fernet = Fernet(key) if key else None

    def sealed(value) -> bool:
        return isinstance(value, str) and value.startswith(PREFIX)

    def open_(value: str) -> str:
        if fernet is None:
            raise RuntimeError(
                "notification_channels hold encrypted values and the credential master "
                "key is not available here; set CREDENTIAL_MASTER_KEY to downgrade")
        return fernet.decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")

    for row in rows:
        url = row["webhook_url"] or ""
        config = _config(row["config"])
        token = config.pop(HEADERS_SEALED, None)
        if not (sealed(url) or token):
            continue
        if sealed(url):
            url = open_(url)
        if token:
            config["headers"] = json.loads(open_(token))
        _write(bind, row["id"], url, config)
