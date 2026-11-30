"""Lock an account after repeated failed password sign-ins.

The rate limiter in ``src/api/middleware.py`` counts requests per address, and
behind the web server every sign-in used to arrive from one address, so the
whole installation shared a single allowance of ten a minute — a guesser
needed no more than that, from anywhere, against any one account. This counts
the other way round: failures per ACCOUNT, whoever sends them. Ten failures
lock the account for an hour (never less); a success clears the count.

* The key is a hash of the address the caller typed, whether or not an account
  has it. A lock that existed only for real accounts would tell a stranger
  which addresses are real, so the unknown ones lock too.
* A locked account refuses the RIGHT password as well. Otherwise the guesser
  keeps guessing and learns the answer from the first success.
* Attempts made while locked neither count nor extend the lock, so somebody
  who cannot sign in is not kept out longer by the people who locked them.
  The price of locking by account is that a stranger who knows an address can
  keep it from signing in by password for the hour. Single sign-on is not
  behind this lock, and neither is anything but the password form.
* Failures further apart than an hour do not add up.
* The counters live in Postgres (``login_lockouts``), so a restart or a second
  replica does not hand the guesser a fresh allowance. If the table cannot be
  reached the check is skipped and an error is logged, like the rate limiter:
  a broken counter must not turn every sign-in into an error.

``CELMIS_LOGIN_MAX_FAILURES`` (1-10) and ``CELMIS_LOGIN_LOCKOUT_SECONDS``
(3600 or more) can only make this stricter.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_FAILURES = 10
LOCK_SECONDS = 3600
#: Failures spread over more than this are not one run of guesses.
WINDOW_SECONDS = 3600
#: A row nobody has touched for this long is no longer evidence of anything.
PURGE_AFTER = timedelta(hours=24)


def max_failures() -> int:
    raw = os.environ.get("CELMIS_LOGIN_MAX_FAILURES", "").strip()
    try:
        value = int(raw) if raw else MAX_FAILURES
    except ValueError:
        value = MAX_FAILURES
    return max(1, min(MAX_FAILURES, value))


def lock_seconds() -> int:
    raw = os.environ.get("CELMIS_LOGIN_LOCKOUT_SECONDS", "").strip()
    try:
        value = int(raw) if raw else LOCK_SECONDS
    except ValueError:
        value = LOCK_SECONDS
    return max(LOCK_SECONDS, value)


def key_for(email: str) -> str:
    """The row key for the address a caller typed (case and padding ignored)."""
    return hashlib.sha256(f"login:{(email or '').strip().lower()}".encode()).hexdigest()


def _engine():
    from src.llm.budget import _engine as engine

    return engine()


def _aware(moment: datetime | None) -> datetime | None:
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


def locked_for(key: str, *, now: datetime | None = None) -> int:
    """Seconds this account stays locked (0 = not locked)."""
    from src.db.models import LoginLockout

    now = now or datetime.now(UTC)
    try:
        with Session(_engine()) as s:
            row = s.get(LoginLockout, key)
            until = _aware(row.locked_until) if row is not None else None
    except Exception as exc:  # noqa: BLE001
        logger.error("login_lockout_check_failed err=%s — not enforced", type(exc).__name__)
        return 0
    if until is None or until <= now:
        return 0
    return max(1, math.ceil((until - now).total_seconds()))


def record_failure(key: str, *, now: datetime | None = None) -> bool:
    """Count one failed sign-in. True when this one locked the account."""
    now = now or datetime.now(UTC)
    for attempt in (1, 2):
        try:
            return _record(key, now)
        except IntegrityError:
            # Two first failures for the same account raced to insert the row;
            # the second one counts against the row the first one made.
            if attempt == 2:
                logger.error("login_lockout_record_failed err=IntegrityError")
        except Exception as exc:  # noqa: BLE001
            logger.error("login_lockout_record_failed err=%s", type(exc).__name__)
            break
    return False


def _record(key: str, now: datetime) -> bool:
    from src.db.models import LoginLockout

    with Session(_engine()) as s:
        row = s.execute(
            select(LoginLockout).where(LoginLockout.key == key).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            row = LoginLockout(key=key, failures=0, window_started_at=now,
                               locked_until=None, updated_at=now)
            s.add(row)
        until = _aware(row.locked_until)
        if until is not None and until > now:
            s.rollback()
            return False  # already locked: neither counted nor extended
        started = _aware(row.window_started_at) or now
        if until is not None or (now - started).total_seconds() > WINDOW_SECONDS:
            row.failures = 0
            row.window_started_at = now
            row.locked_until = None
        row.failures = (row.failures or 0) + 1
        row.updated_at = now
        locked = row.failures >= max_failures()
        if locked:
            row.locked_until = now + timedelta(seconds=lock_seconds())
        s.execute(delete(LoginLockout).where(
            LoginLockout.updated_at < now - PURGE_AFTER,
            or_(LoginLockout.locked_until.is_(None), LoginLockout.locked_until < now),
            LoginLockout.key != key,
        ))
        s.commit()
        return locked


def clear(key: str) -> None:
    """A successful sign-in: the account starts counting from zero."""
    from src.db.models import LoginLockout

    try:
        with Session(_engine()) as s:
            s.execute(delete(LoginLockout).where(LoginLockout.key == key))
            s.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("login_lockout_clear_failed err=%s", type(exc).__name__)
