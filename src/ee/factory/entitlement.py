# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What the licence in force lets the Software Factory do, for the status route.

The AGPL router (``src/api/routers/factory.py``) imports nothing from here; it
calls what :func:`publish` left on ``app.state``. The answer is computed on
each call from the licence IN FORCE (the runtime's, which ``PUT /api/license``
replaces), so a key removed or lapsed in the UI shows at once.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from src.ee import installation
from src.ee.license import License, LicenseError

FEATURE = "factory"
#: Same name as ``src.api.routers.factory.ENTITLEMENT_ATTR``; kept as a literal
#: because the AGPL module must not be needed to run this one.
STATE_ATTR = "celmis_factory_entitlement"


#: How long a clock found in order is trusted before it is read again. Kept
#: by the process's monotonic clock, which setting the wall clock back does
#: not move. A clock found behind is never cached: every request asks again,
#: so a corrected clock turns the trial back on at once.
CLOCK_RECHECK_SECONDS = 60.0
_clock_ok_at: float | None = None
_clock_lock = threading.Lock()


def forget_clock() -> None:
    """Read the clock again on the next question (tests, and a licence change)."""
    global _clock_ok_at
    with _clock_lock:
        _clock_ok_at = None


def trial_problem(lic: License | None, now: datetime | None = None) -> str | None:
    """Why a factory that only a TRIAL key grants is paused now, or None.

    The trial ends at the ``exp`` signed into it, read against this machine's
    clock; a clock set back more than a day behind the latest time this
    installation has seen (src/ee/installation.py, "THE CLOCK") turns the
    trial off, with :data:`~src.ee.license.TRIAL_CLOCK_BEHIND`, until the
    clock is right again (design §17.6 item 8: it pauses the trial, it does
    not use it up). A ledger that cannot be read pauses it too: it fails
    closed. A paid key that grants the factory is never asked about the clock."""
    global _clock_ok_at
    if lic is None:
        return None
    licensed, trial, _ = lic.factory_terms(now)
    if not (licensed and trial):
        return None
    with _clock_lock:
        fresh = (_clock_ok_at is not None
                 and time.monotonic() - _clock_ok_at < CLOCK_RECHECK_SECONDS)
    if fresh:
        return None
    try:
        installation.observe_clock()
    except LicenseError as exc:
        with _clock_lock:
            _clock_ok_at = None
        return str(exc)
    with _clock_lock:
        _clock_ok_at = time.monotonic()
    return None


def in_force(lic: License | None, now: datetime | None = None) -> bool:
    """A key that grants ``factory`` has not lapsed, and a trial is not paused
    by a clock set back (:func:`trial_problem`)."""
    return lic is not None and lic.factory_terms(now)[0] and trial_problem(lic, now) is None


def limits_of(lic: License | None) -> dict[str, int] | None:
    """The trial limits in force now: None for no licence, a paid factory key (it
    lifts them), and a licence without factory (nothing to limit)."""
    return None if lic is None else lic.factory_terms()[2]


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def ends_of(rt: Any) -> list[datetime]:
    """The ends of every key in the set that grants ``factory``, in force or
    lapsed; empty when none is or was in the set."""
    lic = rt.license
    ends: list[datetime] = []
    if lic is not None:
        ends += [k.expires_at for k in (lic.all_keys or (lic,)) if k.grants(FEATURE)]
    # A key that was expired when it was read does not verify, so it is not in
    # the licence; its (signature-checked) expiry is all that is known of it.
    ends += [st.expires_at for st in rt.keys
             if st.license is None and st.problem == "expired" and FEATURE in st.features
             and st.expires_at is not None]
    return ends


def describe(rt: Any) -> dict[str, Any]:
    """The status of the licence in force in ``rt`` (the runtime), read per call.

    ``expires_at`` is the end of the latest key that grants ``factory`` and is
    None when no such key is, or was, in the set. ``ended`` says a key granting it
    is in the set but none is in force now (it lapsed, or the trial ran out by
    date); a key that was removed leaves no trace and is not "ended".
    ``suspended`` is why a trial in force is paused (:func:`trial_problem`):
    ``licensed`` is then false, and nothing of the trial is used up.
    ``trial_used`` says this installation has taken its one trial, so the page
    offers to buy the module instead of a second trial."""
    lic = rt.license
    licensed, trial, limits = lic.factory_terms() if lic is not None else (False, False, None)
    suspended = trial_problem(lic) if licensed else None
    if suspended is not None:
        licensed = False
    ends = ends_of(rt)
    return {
        "licensed": licensed,
        "trial": trial,
        "expires_at": _iso(max(ends)) if ends else None,
        "ended": bool(ends) and not licensed and suspended is None,
        "suspended": suspended,
        "limits": limits,
        "tasks_used": installation.tasks_used() if limits is not None else 0,
        "installation_id": installation.try_installation_id(),
        "trial_used": _trial_used(),
    }


def _trial_used() -> bool:
    try:
        return bool(installation.trials_used())
    except Exception:  # noqa: BLE001 - a status page must not 500 on the ledger
        return False


def publish(app: Any, runtime: Any) -> None:
    """Leave the status provider on the app; it reads ``runtime`` on each call."""
    setattr(app.state, STATE_ATTR, lambda: describe(runtime))
