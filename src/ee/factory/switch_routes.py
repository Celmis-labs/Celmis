# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The workspace's Software Factory switch (design §9.4: "a switch per workspace
stops every run at once").

    PUT /api/factory/switch   {"on": false}  switch the factory off in the
                              active workspace: every run there is stopped
                              (src/ee/factory/winddown.py) and no task or run
                              starts until it is switched on again
                              {"on": true}   switch it on again

Only the workspace's owner or the superadmin (the people who give access,
``src.factory.access.can_grant``). Each real change is in the audit log with
who made it and what it stopped. The instance-wide operator switch
(``CELMIS_FACTORY_ENABLED``) is separate. Whether a workspace is switched off
is in ``GET /api/factory/status`` (``switched_off``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from src.api.deps import client_ip
from src.api.routers.factory import Caller, _session
from src.ee.factory.router import require_grantor

router = APIRouter(prefix="/api/factory", tags=["factory"])


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool


@router.put("/switch")
def set_switch(payload: SwitchIn, request: Request,
               caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.ee.factory import winddown
    from src.factory import stops
    from src.security.audit import record_action

    stopped = stops.Stopped()
    with _session() as s:
        if payload.on:
            changed = winddown.switch_on(s, caller.workspace_id, by=caller.user.id)
        else:
            changed, stopped = winddown.switch_off(s, caller.workspace_id, by=caller.user.id)
        s.commit()
        state = winddown.switched_off(s, caller.workspace_id)
    stops.forget(stopped, background=True)
    cancelled, asked = list(stopped.cancelled), list(stopped.asked)
    if changed or cancelled or asked:
        record_action(
            action="factory.switched_on" if payload.on else "factory.switched_off",
            actor=caller.user.email, actor_id=caller.user.id, workspace_id=caller.workspace_id,
            target=f"workspace:{caller.workspace_id}", ip=client_ip(request),
            detail={"cancelled_run_ids": cancelled, "stopping_run_ids": asked})
    return {"on": state is None, "switched_off": state,
            "cancelled_run_ids": cancelled, "stopping_run_ids": asked}


__all__ = ["router"]
