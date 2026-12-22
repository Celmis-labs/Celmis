# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The workspace's Software Factory switch (design §9.4: "a switch per workspace
stops every run at once").

    PUT /api/factory/switch   {"on": false}  switch the factory off in the
                              active workspace: every run there is stopped
                              (src/ee/factory/winddown.py) and no task or run
                              starts until it is switched on again
                              {"on": true}   switch it on again

    GET /api/factory/engine   the engine and model source of the workspace's
    PUT /api/factory/engine   server runs: one of :data:`SERVER_ENGINES`
                              ({"engine", "model_source"}); the next run takes it

Only the workspace's owner or the superadmin (the people who give access,
``src.factory.access.can_grant``). Each real change is in the audit log with
who made it and what it stopped. The instance-wide operator switch
(``CELMIS_FACTORY_ENABLED``) is separate. Whether a workspace is switched off
is in ``GET /api/factory/status`` (``switched_off``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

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


#: What a workspace's server runs may use (the server image ships these two
#: engines): Claude Code on the workspace's API key (the default), OpenCode on
#: it, or OpenCode on a model the customer runs (an OpenAI-compatible server,
#: shown with the quality note).
SERVER_ENGINES: tuple[tuple[str, str], ...] = (
    ("claude-code", "api_key"), ("opencode", "api_key"), ("opencode", "local_model"))


class EngineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: str = Field(max_length=100)
    model_source: str = Field(max_length=100)


@router.get("/engine")
def get_engine(caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from src.ee.factory import policy
    from src.factory.engines import ENGINES

    with _session() as s:
        pol = policy.for_workspace(s, caller.workspace_id)
    return {"engine": pol.engine, "model_source": pol.model_source,
            "choices": [{"engine": e, "model_source": m, "title": ENGINES[e].title}
                        for e, m in SERVER_ENGINES]}


@router.put("/engine")
def set_engine(payload: EngineIn, request: Request,
               caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from datetime import UTC, datetime

    from src.db.models import FactoryPolicy
    from src.security.audit import record_action

    if (payload.engine, payload.model_source) not in SERVER_ENGINES:
        raise HTTPException(422, "a server run uses Claude Code or OpenCode on an API key, or "
                                 "OpenCode on a local model")
    with _session() as s:
        row = s.get(FactoryPolicy, caller.workspace_id, with_for_update=True)
        if row is None:
            row = FactoryPolicy(workspace_id=caller.workspace_id, policy={})
            s.add(row)
        doc = dict(row.policy or {})
        before = (doc.get("engine"), doc.get("model_source"))
        doc["engine"], doc["model_source"] = payload.engine, payload.model_source
        row.policy, row.updated_by, row.updated_at = doc, caller.user.id, datetime.now(UTC)
        s.commit()
    if before != (payload.engine, payload.model_source):
        record_action(
            action="factory.engine_set", actor=caller.user.email, actor_id=caller.user.id,
            workspace_id=caller.workspace_id, target=f"workspace:{caller.workspace_id}",
            ip=client_ip(request),
            detail={"engine": payload.engine, "model_source": payload.model_source})
    return {"engine": payload.engine, "model_source": payload.model_source}


__all__ = ["SERVER_ENGINES", "router"]
