# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Where the licence keys entered in the UI are kept.

The encrypted credential store (``src/credentials``), under a slot of its
own that no workspace and no user can name:

    user_id  "__installation__"    provider  "__celmis_license__"

So it is installation-wide (not per workspace), encrypted at rest with the
same master key as the git and LLM tokens, and it lives in the workspace
volume — it survives a restart and a container rebuild exactly as those do.

The slot holds the SET of keys, one token per line — so a slot written when
it held a single licence reads back as a set of one, unchanged.

A licence is not a password: holding one grants nothing a signature check
did not. It is still kept out of logs and API responses, because it names a
customer. Only :func:`read_token` ever returns it, and only to the verifier.

The environment outranks this slot (``src/ee/license.py``,
:func:`~src.ee.license.load`): an operator who sets
``CELMIS_LICENSE_KEY`` or ``CELMIS_LICENSE_FILE`` manages the licence, and
the UI refuses to save over it rather than store something that would be
silently shadowed.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from src.ee.license import split_tokens

logger = logging.getLogger(__name__)

PROVIDER = "__celmis_license__"
SLOT = "__installation__"
LABEL = "default"


def get_store() -> Any:
    """The credential store. A function, so tests point it at a temp store."""
    from src.credentials import get_credential_store

    return get_credential_store()


class StoreUnreadable(Exception):
    """The store could not be read (a changed master key, a locked file, a
    database not up yet). Carries the exception type only — never a value."""


def read_token() -> str | None:
    """The stored token, or None when nothing is stored.

    Raises :class:`StoreUnreadable` when the store cannot be read, so the
    caller can tell "no licence was entered" from "one may be there but could
    not be read" — the second is reported on /admin/health, not shown as a
    plain community installation."""
    try:
        stored = get_store().load(PROVIDER, user_id=SLOT, account_label=LABEL,
                                  update_last_used=False)
    except Exception as exc:  # noqa: BLE001 — any store failure means the same thing here
        logger.warning("license_store_unreadable err=%s", type(exc).__name__)
        raise StoreUnreadable(type(exc).__name__) from None
    if stored is None:
        return None
    return (stored.secret or "").strip() or None


def read_tokens() -> list[str]:
    """The stored keys, in the order they were added (may raise
    :class:`StoreUnreadable`, as :func:`read_token`)."""
    return split_tokens(read_token())


def save_tokens(tokens: Sequence[str], *, metadata: dict[str, object]) -> None:
    """Store the set `tokens` (replacing what was stored); an empty set
    removes the slot. `metadata` is the summaries only — never a token."""
    tokens = [t.strip() for t in tokens if t.strip()]
    if not tokens:
        delete_token()
        return
    get_store().save(PROVIDER, "\n".join(tokens), metadata=metadata,
                     user_id=SLOT, account_label=LABEL)


def save_token(token: str, *, metadata: dict[str, object]) -> None:
    """Store `token` as the whole set. `metadata` is the summary only — never the token."""
    save_tokens([token], metadata=metadata)


def delete_token() -> bool:
    """Remove every stored key. True when there was a slot."""
    return bool(get_store().delete(PROVIDER, user_id=SLOT, account_label=LABEL))


__all__ = ["LABEL", "PROVIDER", "SLOT", "StoreUnreadable", "delete_token", "get_store", "read_token",
           "read_tokens", "save_token", "save_tokens"]
