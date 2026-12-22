# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Where tracker webhooks arrive for the factory (design §8.2, §15.3, §17.11 item 1).

* **GitHub and GitLab issues** come through the EXISTING review receiver
  (src/review/webhook.py), verified there with the workspace's webhook secret
  and offered to :func:`on_git_issue` (src/factory/issue_events.py). The hook
  the review installs subscribes to issue events (webhook_install.EVENTS).
* **Jira** (Cloud and Data Center) delivers to a static webhook its admin sets
  up, ``POST /webhook/factory/jira_cloud/{workspace}`` (or ``jira_dc``), signed
  with the connection's secret; redeliveries share
  ``X-Atlassian-Webhook-Identifier``. Polling covers what a webhook misses
  (src/ee/factory/tracker_poll.py).
* **Linear** delivers to ``POST /webhook/factory/linear/{workspace}`` when the
  instance is public, signed with ``Linear-Signature``; otherwise it is polled.

Every delivery is verified by the tracker's adapter against the workspace's
own connection before anything is read from it, and then decided by
src/ee/factory/triggers.py. A delivery that could not be decided now (the
tracker did not answer) is answered 503, so a tracker that retries does.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from src.factory.trackers import TrackerSource, WebhookRejected

logger = logging.getLogger(__name__)

router = APIRouter()

#: The trackers that deliver to the factory's own route.
OWN_ROUTE = frozenset({TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value,
                       TrackerSource.LINEAR.value})
MAX_BODY = 1_000_000

_GIT_SOURCE = {"github": TrackerSource.GITHUB_ISSUE.value,
               "gitlab": TrackerSource.GITLAB_ISSUE.value}


def _license(app: Any) -> Any:
    from src.ee import runtime

    return runtime(app).license


def _repo_slug(provider: str, workspace_id: str, body: bytes) -> str | None:
    """The workspace's registered repository the issue lives in, or None."""
    from src.api.auto_review import get_auto_review_store

    try:
        payload = json.loads(body)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    if provider == "github":
        full_name = str((payload.get("repository") or {}).get("full_name") or "")
    else:
        full_name = str((payload.get("project") or {}).get("path_with_namespace") or "")
    if not full_name:
        return None
    cfg = get_auto_review_store().config_for_repo(provider, full_name)
    if cfg is None or str(getattr(cfg, "workspace_id", "") or "") != workspace_id:
        return None
    return str(cfg.repo_slug)


def decide(app: Any, connection: Any, headers: dict[str, str], body: bytes, *,
           webhook_secret: str = "", repo_slugs: tuple[str, ...] | None = None,
           http: Any = None) -> dict[str, Any]:
    """Verify ``body`` with the connection's adapter and decide it. Raises
    WebhookRejected for a delivery that does not check out, and
    triggers.Undecided for one that could not be decided now."""
    from src.ee.factory import tracker_connections, triggers

    with triggers._session() as s:
        extra = {"http": http} if http is not None else {}
        adapter = tracker_connections.adapter_for(connection, s, webhook_secret=webhook_secret,
                                                  **extra)
        s.rollback()
    delivery = adapter.verify_webhook(headers, body)
    if delivery is None:
        return {"status": "ignored"}
    route = triggers.Route(
        workspace_id=connection.workspace_id,
        repo_slugs=tuple(repo_slugs if repo_slugs is not None else connection.repo_slugs),
        trigger_label=connection.trigger_label)
    outcome = triggers.handle(adapter, delivery, route, lic=_license(app))
    return {"status": "started" if outcome.started else "ignored",
            "task_id": outcome.task_id, "reason": outcome.reason}


def on_git_issue(app: Any, provider: str, workspace_id: str, headers: dict[str, str],
                 body: bytes, secret: str) -> None:
    """The review receiver's offer of a GitHub or GitLab issue event."""
    from src.ee.factory import tracker_connections, triggers

    source = _GIT_SOURCE.get(provider)
    connection = tracker_connections.load(workspace_id, source) if source else None
    if connection is None:
        return
    slug = _repo_slug(provider, workspace_id, body)
    try:
        result = decide(app, connection, headers, body, webhook_secret=secret,
                        repo_slugs=(slug,) if slug else ())
    except WebhookRejected:
        logger.warning("factory_issue_event_rejected ws=%s provider=%s", workspace_id, provider)
        return
    except triggers.Undecided as exc:
        logger.warning("factory_issue_event_undecided ws=%s provider=%s err=%s", workspace_id,
                       provider, exc)
        return
    logger.info("factory_issue_event ws=%s provider=%s status=%s", workspace_id, provider,
                result["status"])


def install(app: Any) -> None:
    """Take the review receiver's issue events for this app."""
    from src.factory import issue_events

    issue_events.set_handler(functools.partial(on_git_issue, app))


def uninstall() -> None:
    from src.factory import issue_events

    issue_events.set_handler(None)


@router.post("/webhook/factory/{source}/{workspace_id}")
async def tracker_webhook(source: str, workspace_id: str, request: Request) -> JSONResponse:
    from src.ee.factory import tracker_connections, triggers

    if source not in OWN_ROUTE:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    if declared > MAX_BODY:
        raise HTTPException(status_code=413, detail="Too large")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status_code=413, detail="Too large")
    connection = await asyncio.to_thread(tracker_connections.load, workspace_id, source)
    if connection is None or not connection.has_webhook_secret:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        result = await asyncio.to_thread(decide, request.app, connection,
                                         dict(request.headers), body)
    except WebhookRejected:
        raise HTTPException(status_code=401, detail="The delivery does not check out") from None
    except triggers.Undecided:
        return JSONResponse({"status": "retry"}, status_code=503)
    return JSONResponse(result)


__all__ = ["decide", "install", "on_git_issue", "router", "uninstall"]
