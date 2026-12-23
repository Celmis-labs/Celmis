# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Reading trackers that cannot, or did not, deliver a webhook (design §8.2, §15.4).

A Linear workspace cannot deliver to an instance that has no public HTTPS
address, and a Jira webhook can be missed; a connection with a polling
interval (``poll_minutes``) is read that often instead, or as well. Each read
asks the tracker for the issues handed to the bot (assigned or delegated to
it, or carrying the trigger label) updated since the last read, and decides
each as a polled delivery (src/ee/factory/triggers.py ``handle(polled=True)``):

  * an issue that already has a task changes nothing, so a webhook and a poll
    that both saw the same hand-over make one task (design §17.7 item 4);
  * a poll never starts a finished task again: only a new trigger does;
  * a poll does not know who handed the issue over, so its task waits in
    ``needs_triage`` until a member with access takes it in Celmis.

GitHub and GitLab issues are not polled: they arrive through the review
webhook the workspace already has.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from src.factory.trackers import Delivery, TrackerSource, TriggerKind

logger = logging.getLogger(__name__)

#: How often the worker looks for connections that are due.
TICK_SECONDS = 60
#: Each read reaches this far behind the last one, so an update made while
#: the last read ran is not missed. Re-reading an issue costs nothing.
OVERLAP = timedelta(minutes=2)
POLLED = frozenset({TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value,
                    TrackerSource.LINEAR.value})

#: (workspace, source) → when it was last read. In memory: after a restart
#: everything handed to the bot is read once again, which decides nothing twice.
_LAST: dict[tuple[str, str], datetime] = {}


def forget() -> None:
    _LAST.clear()


def poll_one(connection: Any, *, lic: Any, now: datetime, http: Any = None) -> list:
    """Read one connection now; the outcome of each issue it handed back."""
    from src.ee.factory import tracker_connections, triggers

    with triggers._session() as s:
        extra = {"http": http} if http is not None else {}
        adapter = tracker_connections.adapter_for(connection, s, **extra)
        s.rollback()
    key = (connection.workspace_id, connection.source)
    last = _LAST.get(key)
    ids = adapter.poll(last - OVERLAP if last is not None else None)
    route = triggers.Route(workspace_id=connection.workspace_id,
                           repo_slugs=connection.repo_slugs,
                           trigger_label=connection.trigger_label)
    outcomes = []
    for external_id in ids:
        delivery = Delivery(source=TrackerSource(connection.source), site=connection.site,
                            delivery_id=f"poll:{external_id}", external_id=external_id,
                            trigger=TriggerKind.ASSIGNED_TO_BOT)
        try:
            outcomes.append(triggers.handle(adapter, delivery, route, lic=lic, now=now,
                                            polled=True))
        except triggers.Undecided as exc:
            logger.info("factory_poll_undecided ws=%s source=%s issue=%s err=%s",
                        connection.workspace_id, connection.source, external_id, exc)
    # The open tasks are read again too: a deletion sends no webhook on
    # GitLab, and a missed one is not sent again.
    from src.ee.factory import tracker_changes

    tracker_changes.follow_open_tasks(adapter, connection, now=now)
    _LAST[key] = now
    return outcomes


def due(connection: Any, now: datetime) -> bool:
    last = _LAST.get((connection.workspace_id, connection.source))
    return last is None or now - last >= timedelta(minutes=connection.poll_minutes)


def tick(lic: Any, now: datetime | None = None) -> int:
    """Read every connection that is due; how many were read."""
    from src.ee.factory import entitlement, tracker_connections

    now = now or datetime.now(UTC)
    if not entitlement.in_force(lic, now):
        return 0
    read = 0
    for connection in tracker_connections.every_polled():
        if connection.source not in POLLED or not due(connection, now):
            continue
        try:
            poll_one(connection, lic=lic, now=now)
            read += 1
        except Exception as exc:  # noqa: BLE001 — one tracker never stops the others
            logger.warning("factory_poll_failed ws=%s source=%s err=%s",
                           connection.workspace_id, connection.source, type(exc).__name__)
    return read


_WORKER: asyncio.Task | None = None


def start_worker(app: Any) -> None:
    global _WORKER
    if _WORKER is not None and not _WORKER.done():
        return

    async def loop() -> None:
        from src.ee import runtime

        while True:
            try:
                await asyncio.to_thread(tick, runtime(app).license)
            except Exception as exc:  # noqa: BLE001 — the loop outlives one bad pass
                logger.warning("factory_poll_tick_failed err=%s", type(exc).__name__)
            await asyncio.sleep(TICK_SECONDS)

    _WORKER = asyncio.get_running_loop().create_task(loop())


def stop_worker() -> None:
    global _WORKER
    if _WORKER is not None:
        _WORKER.cancel()
        _WORKER = None


__all__ = ["due", "forget", "poll_one", "start_worker", "stop_worker", "tick"]
