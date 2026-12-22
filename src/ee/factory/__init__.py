# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory's licensed routes: the code that creates work (design
§11.1). One router per concern, each in its own module, combined here into
the ``licensed_router`` that ``src.ee._router_for("factory")`` mounts behind the licence check.
"""

from __future__ import annotations

from fastapi import APIRouter

# Creating tasks by hand, and who may use the factory.
from src.ee.factory.router import router as tasks_router

# The runner protocol: register, claim, heartbeat, events, result, revoke.
from src.ee.factory.runner_api import router as runner_router

licensed_router = APIRouter()
licensed_router.include_router(tasks_router)
licensed_router.include_router(runner_router)

__all__ = ["licensed_router"]
