"""Encrypt single database fields with the credential store's master key.

The credential store keeps git tokens and LLM keys Fernet-encrypted under
``CREDENTIAL_MASTER_KEY`` (or the key file beside its database). A few other
columns are credentials too and used to sit in Postgres as plain text — the
webhook address of a chat channel IS the secret that lets anyone write to the
room, and a channel may carry an ``Authorization`` header for a third-party
service. This module encrypts such a field with the SAME key, so one backup
and one rotation story covers all of them.

A sealed value is ``enc:v1:<fernet token>``. The prefix is what lets rows
written before this existed stay readable: a value without it is legacy
plain text and is returned as it is. Migration ``c4d9a7e1b3f6`` seals such
rows; one it could not reach is sealed when its value is next changed.

The key is looked up the way the credential store looks it up, so both always
agree: the environment first, then the key file; a missing key is created on
first WRITE only. :func:`existing_master_key` never creates one — a migration
that ran in a place without the key must leave rows alone, not invent a key
nobody else has.
"""

from __future__ import annotations

import functools
import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

PREFIX = "enc:v1:"


class UnreadableSecret(Exception):
    """A sealed value that the current key cannot open (wrong or lost key)."""


def is_sealed(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _key_file() -> Path:
    from src.config import get_settings

    return get_settings().workspace_dir / "secrets" / ".master.key"


def existing_master_key() -> bytes | None:
    """The master key if one exists already (env or key file), else ``None``.

    Never creates one, and never raises: a malformed key is "no key" here.
    """
    env_key = os.environ.get("CREDENTIAL_MASTER_KEY", "").strip()
    try:
        if env_key:
            Fernet(env_key.encode())
            return env_key.encode()
        path = _key_file()
        if path.exists():
            key = path.read_bytes().strip()
            Fernet(key)
            return key
    except Exception as exc:  # noqa: BLE001
        logger.error("master_key_unusable err=%s", type(exc).__name__)
    return None


@functools.lru_cache(maxsize=4)
def _fernet_for(key: bytes) -> Fernet:
    return Fernet(key)


def _fernet(*, create: bool) -> Fernet:
    key = existing_master_key()
    if key is None:
        if not create:
            raise UnreadableSecret("no credential master key")
        from src.credentials.store import get_or_create_master_key

        key = get_or_create_master_key(_key_file())
    return _fernet_for(key)


def seal(plain: str) -> str:
    """``plain`` encrypted under the master key (already-sealed values pass through)."""
    if is_sealed(plain):
        return plain
    token = _fernet(create=True).encrypt(plain.encode("utf-8")).decode("ascii")
    return PREFIX + token


def unseal(stored: str) -> str:
    """The text behind a sealed value; legacy plain text is returned unchanged.

    Raises :class:`UnreadableSecret` when the value is sealed and the key
    cannot open it.
    """
    if not is_sealed(stored):
        return stored
    try:
        return _fernet(create=False).decrypt(stored[len(PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise UnreadableSecret("sealed value does not open with the current key") from exc
