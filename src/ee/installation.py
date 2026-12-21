# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""This installation's id, and the trials it has used.

A trial licence key (src/ee/license.py, "A TRIAL KEY") is issued for ONE
installation and only once per installation. Both facts live in Postgres,
in two tables the migration ``b8e4f1a6c2d7`` creates:

    installation     one row: id (a UUID, created once), created_at
    license_trials   jti, installation_id, accepted_at, tasks_used

:func:`installation_id` reads the id, creating it when the row is missing
(the migration already creates it; this covers a database built another
way). It is shown to a global admin on /admin/health, so a trial can be
issued for it.

:func:`admit_trial` is the one-trial rule: a trial whose ``jti`` is already
recorded for this installation is accepted again (the same key re-entered,
or read again at start-up); the FIRST trial is recorded and accepted; any
other trial on an installation that already recorded one is refused. Removing
a key never removes its row.

Both go through the process-wide synchronous engine (src/llm/budget.py), so
they block: the API calls them off the event loop. A database that cannot be
read fails CLOSED for a trial — it is refused, with a reason — and never
stops the process or touches a paid key, which needs neither table.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select

from src.db.models import Installation, LicenseTrial
from src.ee.license import TRIAL_ALREADY_USED, License, LicenseError

logger = logging.getLogger(__name__)

#: `LicenseError` reason when the ledger could not be read or written.
LEDGER_UNREADABLE = "the trial ledger could not be read"


def _engine() -> Any:
    """The synchronous engine. A function, so tests point it at a temp database."""
    from src.llm.budget import _engine as engine

    return engine()


def _first_id(conn: Any) -> str | None:
    table = Installation.__table__
    row = conn.execute(
        select(table.c.id).order_by(table.c.created_at, table.c.id).limit(1)
    ).first()
    return row[0] if row else None


def installation_id() -> str:
    """This installation's id, created once when there is none. Raises when
    the database cannot be reached (the caller decides what that means)."""
    engine = _engine()
    with engine.connect() as conn:
        found = _first_id(conn)
    if found:
        return found
    with engine.begin() as conn:
        if _first_id(conn) is None:
            conn.execute(insert(Installation.__table__).values(
                id=str(uuid.uuid4()), created_at=datetime.now(UTC)))
            logger.info("installation_id_created")
    # Read back rather than return what was written: two processes creating
    # at once both end on the same (the oldest) row.
    with engine.connect() as conn:
        found = _first_id(conn)
    if not found:  # pragma: no cover — written just above
        raise RuntimeError("installation id missing after it was written")
    return found


def try_installation_id() -> str | None:
    """:func:`installation_id`, or None when the database cannot be read."""
    try:
        return installation_id()
    except Exception as exc:  # noqa: BLE001 — shown as "unknown", never a 500
        logger.warning("installation_id_unreadable err=%s", type(exc).__name__)
        return None


def admit_trial(lic: License) -> None:
    """May the trial `lic` be in force here? Records it the first time.

    Raises LicenseError — "a trial was already used on this installation"
    when another trial was recorded for this installation, or
    :data:`LEDGER_UNREADABLE` when the ledger cannot be read or written."""
    if not lic.trial or not lic.installation_id:
        raise LicenseError("not a trial key")
    table = LicenseTrial.__table__
    try:
        with _engine().begin() as conn:
            rows = conn.execute(
                select(table.c.jti).where(table.c.installation_id == lic.installation_id)
            ).all()
            used = {r[0] for r in rows}
            if lic.key_id in used:
                return
            if used:
                raise LicenseError(TRIAL_ALREADY_USED)
            if conn.execute(select(table.c.jti).where(table.c.jti == lic.key_id)).first():
                # Recorded under another installation id: still used.
                raise LicenseError(TRIAL_ALREADY_USED)
            conn.execute(insert(table).values(
                jti=lic.key_id, installation_id=lic.installation_id,
                accepted_at=datetime.now(UTC), tasks_used=0))
    except LicenseError:
        raise
    except Exception as exc:  # noqa: BLE001 — fails closed: the trial is refused
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        raise LicenseError(LEDGER_UNREADABLE) from None
    logger.info("license_trial_recorded key=%s", lic.key_id)


def trials_used() -> list[str]:
    """The trial ids recorded for this installation (for tests and support)."""
    table = LicenseTrial.__table__
    inst = installation_id()
    with _engine().connect() as conn:
        rows = conn.execute(
            select(table.c.jti).where(table.c.installation_id == inst)
            .order_by(table.c.accepted_at)
        ).all()
    return [r[0] for r in rows]


__all__ = ["LEDGER_UNREADABLE", "admit_trial", "installation_id", "trials_used",
           "try_installation_id"]
