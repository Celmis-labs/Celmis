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
    """The licence grants ``factory`` and the last key that grants it has not lapsed."""
    now = now or datetime.now(UTC)
    return (lic is not None and lic.grants(FEATURE) and not lic.expired(now)
            and now < lic.expires_for(FEATURE))


def limits_of(lic: License | None) -> dict[str, int] | None:
    """A trial's limits; None for a paid licence and for no licence (nothing is limited)."""
    if lic is None or not lic.trial or not lic.limits:
        return None
    return dict(lic.limits)


def describe(lic: License | None) -> dict[str, Any]:
    licensed = in_force(lic)
    limits = limits_of(lic) if licensed else None
    return {
        "licensed": licensed,
        "trial": bool(licensed and lic is not None and lic.trial),
        "expires_at": (lic.expires_for(FEATURE) if lic.grants(FEATURE) else lic.expires_at)
        .isoformat().replace("+00:00", "Z") if lic is not None else None,
        "limits": limits,
        "tasks_used": installation.tasks_used() if limits is not None else 0,
        "installation_id": installation.try_installation_id(),
    }


def publish(app: Any, current: Any) -> None:
    """Leave the status provider on the app. ``current`` returns the licence in force."""
    setattr(app.state, STATE_ATTR, lambda: describe(current()))
