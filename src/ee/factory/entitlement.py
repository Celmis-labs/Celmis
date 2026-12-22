# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What the licence in force lets the Software Factory do, for the status route.

The AGPL router (``src/api/routers/factory.py``) imports nothing from here; it
calls what :func:`publish` left on ``app.state``. The answer is computed on
each call from the licence IN FORCE (the runtime's, which ``PUT /api/license``
replaces), so a key removed or lapsed in the UI shows at once.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from src.ee import installation
from src.ee.license import License

FEATURE = "factory"
#: Same name as ``src.api.routers.factory.ENTITLEMENT_ATTR``; kept as a literal
#: because the AGPL module must not be needed to run this one.
STATE_ATTR = "celmis_factory_entitlement"


def in_force(lic: License | None, now: datetime | None = None) -> bool:
    """A key that grants ``factory`` has not lapsed."""
    return lic is not None and lic.factory_terms(now)[0]


def limits_of(lic: License | None) -> dict[str, int] | None:
    """The trial limits in force now: None for no licence, a paid factory key (it
    lifts them), and a licence without factory (nothing to limit)."""
    return None if lic is None else lic.factory_terms()[2]


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def describe(rt: Any) -> dict[str, Any]:
    """The status of the licence in force in ``rt`` (the runtime), read per call.

    ``expires_at`` is the end of the latest key that grants ``factory`` and is
    None when no such key is, or was, in the set. ``ended`` says a key granting it
    is in the set but none is in force now (it lapsed, or the trial ran out by
    date); a key that was removed leaves no trace and is not "ended"."""
    lic = rt.license
    licensed, trial, limits = lic.factory_terms() if lic is not None else (False, False, None)
    ends: list[datetime] = []
    if lic is not None:
        ends += [k.expires_at for k in (lic.all_keys or (lic,)) if k.grants(FEATURE)]
    # A key that was expired when it was read does not verify, so it is not in
    # the licence; its (signature-checked) expiry is all that is known of it.
    ends += [st.expires_at for st in rt.keys
             if st.license is None and st.problem == "expired" and FEATURE in st.features
             and st.expires_at is not None]
    return {
        "licensed": licensed,
        "trial": trial,
        "expires_at": _iso(max(ends)) if ends else None,
        "ended": bool(ends) and not licensed,
        "limits": limits,
        "tasks_used": installation.tasks_used() if limits is not None else 0,
        "installation_id": installation.try_installation_id(),
    }


def publish(app: Any, runtime: Any) -> None:
    """Leave the status provider on the app; it reads ``runtime`` on each call."""
    setattr(app.state, STATE_ATTR, lambda: describe(runtime))
