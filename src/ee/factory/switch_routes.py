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

    GET /api/factory/policy   the workspace's policy as the pipeline reads it
                              (src/ee/factory/policy.py: autonomy, language,
                              budgets, gates, checks), its defaults and the
                              autonomy levels
    PUT /api/factory/policy   change some of it: {"autonomy": "L1",
                              "language": "uk", ...}; a key set to null goes
                              back to its default. Every key is checked as
                              the policy reads it, and one that is unknown or
                              out of range refuses the whole change (422). The
                              engine has its own route above. A move to L2
                              answers ``warnings`` too: each repository whose
                              git connection may not read CI checks, which
                              the merge at L2 waits on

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
from src.ee.factory import policy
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


#: The policy's keys ``PUT /api/factory/policy`` changes: all but the engine
#: and its model source, which are checked as a pair by ``PUT /engine``.
EDITABLE: tuple[str, ...] = tuple(k for k in policy.DEFAULTS if k not in ("engine", "model_source"))


def _policy_out(pol: policy.Policy) -> dict[str, Any]:
    from dataclasses import asdict

    return {"policy": {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(pol).items()},
            "defaults": dict(policy.DEFAULTS), "editable": list(EDITABLE),
            "autonomy_levels": list(policy.AUTONOMY_LEVELS)}


@router.get("/policy")
def get_policy(caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    with _session() as s:
        return _policy_out(policy.for_workspace(s, caller.workspace_id))


#: How many repositories a move to L2 reads the permissions of.
_L2_REPOS = 20


def _l2_warnings(workspace_id: str) -> list[str]:
    """What keeps a merge at L2 from happening on its own, read now on each of
    the workspace's repositories: a git connection that may not read CI checks."""
    from src.api.auto_review import get_auto_review_store
    from src.ee.factory import deploy
    from src.ee.factory.hosting import HostingError, get_hosting

    hosting = get_hosting()
    out: list[str] = []
    for cfg in list(get_auto_review_store().list_for_workspace(workspace_id))[:_L2_REPOS]:
        name = getattr(cfg, "full_name", None) or cfg.repo_slug
        try:
            lacks = hosting.checks_readable(hosting.remote(workspace_id, cfg.repo_slug))
        except HostingError as exc:
            lacks = str(exc)
        except Exception as exc:  # noqa: BLE001 — a warning, never a refusal
            lacks = type(exc).__name__
        if lacks:
            out.append(f"{name}: {deploy.CHECKS_UNREADABLE} ({lacks}). "
                       f"{deploy.CHECKS_UNREADABLE_FIX}.")
    return out


@router.put("/policy")
def set_policy(payload: dict[str, Any], request: Request,
               caller: Caller = Depends(require_grantor)) -> dict[str, Any]:
    from datetime import UTC, datetime

    from src.db.models import FactoryPolicy
    from src.security.audit import record_action

    if not payload:
        raise HTTPException(422, "name at least one policy key to change")
    for key, value in payload.items():
        if key not in EDITABLE:
            raise HTTPException(422, f"{key!r} is not a policy key this route changes"
                                + (" (PUT /api/factory/engine does)"
                                   if key in ("engine", "model_source") else ""))
        if value is not None and not policy.valid(key, value):
            raise HTTPException(422, f"{key!r} is not a value the policy takes for it")
    with _session() as s:
        row = s.get(FactoryPolicy, caller.workspace_id, with_for_update=True)
        if row is None:
            row = FactoryPolicy(workspace_id=caller.workspace_id, policy={})
            s.add(row)
        doc = dict(row.policy or {})
        changed: dict[str, Any] = {}
        for key, value in payload.items():
            if value is None and key in doc:
                doc.pop(key)
                changed[key] = None
            elif value is not None and doc.get(key) != value:
                doc[key] = changed[key] = value
        row.policy, row.updated_by, row.updated_at = doc, caller.user.id, datetime.now(UTC)
        s.commit()
        out = _policy_out(policy.from_document(doc))
    if changed.get("autonomy") == "L2":
        out["warnings"] = _l2_warnings(caller.workspace_id)
    if changed:
        record_action(
            action="factory.policy_set", actor=caller.user.email, actor_id=caller.user.id,
            workspace_id=caller.workspace_id, target=f"workspace:{caller.workspace_id}",
            ip=client_ip(request), detail={"changed": changed})
    return out


__all__ = ["EDITABLE", "SERVER_ENGINES", "router"]
