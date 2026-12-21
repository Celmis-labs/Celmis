# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""This installation's id, and the trials it has used.

A trial licence key (src/ee/license.py, "A TRIAL KEY") is issued for ONE
installation and only once per installation. Both facts live in Postgres,
in two tables the migration ``b8e4f1a6c2d7`` creates:

    installation     one row: id (a UUID, created once), created_at,
                     clock_high_water (the latest time the trial check saw)
    license_trials   jti, installation_id (unique), accepted_at, tasks_used

:func:`installation_id` reads the id, creating it when the row is missing
(the migration already creates it; this covers a database built another
way). It is shown to a global admin on /admin/health, so a trial can be
issued for it.

:func:`admit_trial` is the one-trial rule: a trial whose ``jti`` is already
recorded for this installation is accepted again (the same key re-entered,
or read again at start-up); the FIRST trial is recorded and accepted; any
other trial on an installation that already recorded one is refused. Removing
a key never removes its row. The unique index on ``installation_id`` holds
the rule when two processes admit two trials at the same moment: the second
insert fails, and that is read as "already used".

THE CLOCK
---------
A trial ends at the ``exp`` signed into it, read against this machine's
clock, so setting the clock back would stretch it. :func:`observe_clock`
keeps the latest time seen (``installation.clock_high_water``, and every
``accepted_at``): a clock more than :data:`CLOCK_TOLERANCE` (a day) behind it
turns trial access off, with :data:`~src.ee.license.TRIAL_CLOCK_BEHIND`. The
mark moves forward each time a trial is admitted, which is at start-up and on
every change in the UI; TODO(factory pipeline): call :func:`observe_clock`
when a trial task starts, so a long-running process moves it too.

WHAT "ONE PER INSTALLATION" CAN AND CANNOT MEAN
-----------------------------------------------
Everything here lives in the installation's own database, and the check is
offline. So a COPY of the database (a second server restored from a dump)
carries the same installation id and the same record, and the same trial
key works on the copy too; restoring a backup taken before the trial was
accepted forgets the record. Nothing offline can tell a copy from the
original. What the key itself carries — the installation id, at most 14
days, only ``factory`` — is what holds regardless.

Everything goes through the process-wide synchronous engine
(src/llm/budget.py), so it blocks: the API calls it off the event loop. A
database that cannot be read fails CLOSED for a trial — it is refused, with
a reason — and never stops the process or touches a paid key, which needs
neither table.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from src.db.models import Installation, LicenseTrial
from src.ee.license import TRIAL_ALREADY_USED, TRIAL_CLOCK_BEHIND, License, LicenseError

logger = logging.getLogger(__name__)

#: `LicenseError` reason when the ledger could not be read or written.
LEDGER_UNREADABLE = "the trial ledger could not be read"
#: How far behind the latest time seen the clock may be before trial access
#: is turned off. Covers a clock corrected by NTP or a time-zone mistake.
CLOCK_TOLERANCE = timedelta(days=1)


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


def _now() -> datetime:
    """The clock. A function, so tests set it back."""
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; everything here is written in UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _high_water(conn: Any) -> datetime | None:
    """The latest time recorded: the mark, or a trial's acceptance."""
    inst, trials = Installation.__table__, LicenseTrial.__table__
    seen = [conn.execute(select(func.max(inst.c.clock_high_water))).scalar(),
            conn.execute(select(func.max(trials.c.accepted_at))).scalar()]
    values = [_aware(v) for v in seen if isinstance(v, datetime)]
    return max(values) if values else None


def _check_clock(conn: Any, now: datetime) -> None:
    mark = _high_water(conn)
    if mark is not None and now < mark - CLOCK_TOLERANCE:
        logger.warning("license_trial_clock_behind now=%s high_water=%s",
                       now.isoformat(), mark.isoformat())
        raise LicenseError(TRIAL_CLOCK_BEHIND)


def _advance_clock(conn: Any, now: datetime) -> None:
    table = Installation.__table__
    conn.execute(update(table)
                 .where(or_(table.c.clock_high_water.is_(None),
                            table.c.clock_high_water < now))
                 .values(clock_high_water=now))


def observe_clock() -> None:
    """Refuse trial access while the clock is more than a day behind the
    latest time seen; otherwise move that mark forward to now. Raises
    LicenseError (:data:`TRIAL_CLOCK_BEHIND`, or :data:`LEDGER_UNREADABLE`)."""
    now = _now()
    try:
        with _engine().begin() as conn:
            _check_clock(conn, now)
            _advance_clock(conn, now)
    except LicenseError:
        raise
    except Exception as exc:  # noqa: BLE001 — fails closed: the trial is refused
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        raise LicenseError(LEDGER_UNREADABLE) from None


def _recorded(conn: Any, inst: str, jti: str) -> tuple[set[str], bool]:
    """The trial ids recorded for installation `inst`, and whether `jti` is
    recorded at all (under any installation id)."""
    table = LicenseTrial.__table__
    rows = conn.execute(select(table.c.jti).where(table.c.installation_id == inst)).all()
    anywhere = conn.execute(select(table.c.jti).where(table.c.jti == jti)).first() is not None
    return {r[0] for r in rows}, anywhere


def admit_trial(lic: License, *, record: bool = True) -> None:
    """May the trial `lic` be in force here? Records it the first time.

    With ``record=False`` only asks: the licence router asks before it saves
    the key and records only once the key is saved, so a failed save does
    not use up the installation's trial.

    Raises LicenseError — :data:`TRIAL_ALREADY_USED` when another trial was
    recorded for this installation (also when another process recorded one
    a moment ago), :data:`TRIAL_CLOCK_BEHIND` when the clock was set back,
    or :data:`LEDGER_UNREADABLE` when the ledger cannot be read or written."""
    if not lic.trial or not lic.installation_id:
        raise LicenseError("not a trial key")
    table = LicenseTrial.__table__
    now = _now()
    inserted = False
    try:
        with _engine().begin() as conn:
            _check_clock(conn, now)
            used, anywhere = _recorded(conn, lic.installation_id, lic.key_id)
            if lic.key_id not in used:
                if used or anywhere:
                    # Another trial here; or this one, recorded under another
                    # installation id: still used.
                    raise LicenseError(TRIAL_ALREADY_USED)
                if record:
                    conn.execute(insert(table).values(
                        jti=lic.key_id, installation_id=lic.installation_id,
                        accepted_at=now, tasks_used=0))
                    inserted = True
            if record:
                _advance_clock(conn, now)
    except LicenseError:
        raise
    except IntegrityError:
        # Another process recorded a trial for this installation (or this
        # same one) between the read and the write: the unique index decided.
        _after_a_race(lic)
        return
    except Exception as exc:  # noqa: BLE001 — fails closed: the trial is refused
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        raise LicenseError(LEDGER_UNREADABLE) from None
    if inserted:
        logger.info("license_trial_recorded key=%s", lic.key_id)


def _after_a_race(lic: License) -> None:
    """The insert lost to another process: accepted only when what that
    process recorded is this very trial."""
    try:
        with _engine().connect() as conn:
            used, _ = _recorded(conn, lic.installation_id or "", lic.key_id)
    except Exception as exc:  # noqa: BLE001 — fails closed
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        raise LicenseError(LEDGER_UNREADABLE) from None
    if used != {lic.key_id}:
        logger.warning("license_trial_race_lost key=%s", lic.key_id)
        raise LicenseError(TRIAL_ALREADY_USED)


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


def tasks_used() -> int:
    """Tasks counted against this installation's trial (``license_trials.tasks_used``),
    0 when there is no trial record or the ledger cannot be read."""
    table = LicenseTrial.__table__
    try:
        inst = installation_id()
        with _engine().connect() as conn:
            row = conn.execute(select(table.c.tasks_used)
                               .where(table.c.installation_id == inst)).first()
    except Exception as exc:  # noqa: BLE001 — shown as 0, never a 500
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        return 0
    return int(row[0]) if row else 0


class TrialLedger:
    """The trial's row, locked by the caller's transaction (see :func:`locked_trial`)."""

    def __init__(self, conn: Any, inst: str, used: int) -> None:
        self._conn, self._inst, self.used = conn, inst, used

    def count_one(self) -> None:
        """Count one more task. Takes effect when the ``with`` block ends cleanly."""
        table = LicenseTrial.__table__
        self._conn.execute(update(table).where(table.c.installation_id == self._inst)
                           .values(tasks_used=table.c.tasks_used + 1))
        self.used += 1


@contextmanager
def locked_trial() -> Iterator[TrialLedger | None]:
    """Hold the trial's row for the length of the ``with`` block, so that the
    checks of the limits, the creation of the task and the count are ONE step
    that two requests cannot interleave: the second waits here until the first
    has committed (a no-op UPDATE takes the row lock on Postgres and the write
    lock on SQLite). Yields None when this installation has no trial record
    (nothing was admitted: the caller refuses). A block that raises rolls the
    count back. Raises LicenseError when the ledger cannot be written, which
    fails closed."""
    table = LicenseTrial.__table__
    try:
        conn_cm = _engine().begin()
        conn = conn_cm.__enter__()
        try:
            inst = installation_id()
            held = conn.execute(update(table).where(table.c.installation_id == inst)
                                .values(tasks_used=table.c.tasks_used))
            used = None
            if held.rowcount == 1:
                used = conn.execute(select(table.c.tasks_used)
                                    .where(table.c.installation_id == inst)).scalar()
        except BaseException as exc:
            conn_cm.__exit__(type(exc), exc, exc.__traceback__)
            raise
    except Exception as exc:  # noqa: BLE001 - fails closed
        logger.warning("license_trial_ledger_unreadable err=%s", type(exc).__name__)
        raise LicenseError(LEDGER_UNREADABLE) from None
    ledger = TrialLedger(conn, inst, int(used)) if used is not None else None
    try:
        yield ledger
    except BaseException as exc:
        conn_cm.__exit__(type(exc), exc, exc.__traceback__)
        raise
    else:
        conn_cm.__exit__(None, None, None)


__all__ = ["CLOCK_TOLERANCE", "LEDGER_UNREADABLE", "TrialLedger", "admit_trial",
           "installation_id", "locked_trial", "observe_clock", "tasks_used",
           "trials_used", "try_installation_id"]
