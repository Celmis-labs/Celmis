# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory's licensed routes: the code that creates work (design
§11.1). One router per concern, each in its own module, combined here into
the ``licensed_router`` that ``src.ee._router_for("factory")`` mounts behind
the licence check, and only while the factory is on (CELMIS_FACTORY_ENABLED).
"""

from __future__ import annotations

from fastapi import APIRouter

# A complex task's own view, and the overview's complex tasks.
from src.ee.factory.complex_routes import router as complex_router

# `runner login` through the browser (a device code) and a person's runners.
from src.ee.factory.device_flow import router as device_router

# A person's decisions at the gates: the plan, the protected paths, the diff.
# Importing it imports the pipeline; its result hook is registered when the
# pipeline's worker starts, not here.
from src.ee.factory.gates import router as gates_router

# Creating tasks by hand, and who may use the factory.
from src.ee.factory.router import router as tasks_router

# The runner protocol: register, claim, heartbeat, events, result, revoke,
# and a server run's data plane (its bundles, patch series and transcript).
from src.ee.factory.runner_api import router as runner_router

# The workspace's switch: off stops every run there and starts none.
from src.ee.factory.switch_routes import router as switch_router

# A member takes a tracker task that waits for one.
from src.ee.factory.task_accept import router as accept_router

# The workspace's tracker connections and who is which tracker account.
from src.ee.factory.tracker_routes import router as tracker_router

# Jira and Linear deliver here (GitHub and GitLab issues come through the
# review receiver, src/ee/factory/tracker_webhooks.py).
from src.ee.factory.tracker_webhooks import router as tracker_webhook_router

licensed_router = APIRouter()
licensed_router.include_router(tasks_router)
licensed_router.include_router(gates_router)
licensed_router.include_router(runner_router)
licensed_router.include_router(device_router)
licensed_router.include_router(switch_router)
licensed_router.include_router(tracker_webhook_router)
licensed_router.include_router(tracker_router)
licensed_router.include_router(accept_router)
licensed_router.include_router(complex_router)

__all__ = ["licensed_router"]
