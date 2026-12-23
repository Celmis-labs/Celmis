# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Writing a tracker task's progress back to its issue (design §8, §15.3).

The bot links the issue to its task in Celmis, comments when the plan is
ready for review, when a pull request is opened (and links the PR), and when
the task has ended. It writes with the connection's token, held by the Celmis
API in the credential store; nothing here runs in a runner or a sandbox.

Every write is kept as a ``tracker_writeback`` artifact of the task, so a
restart writes nothing twice, and so the task page can show a write that the
tracker refused.

When the tracker answers a write with 401/403 (:class:`WriteBackRejected`):

  * the task gets a "write-back failed" notice (the refused write's artifact,
    which the task page shows) and its work goes on: nothing here moves a task
    or a run;
  * the workspace is notified once and the refusal is in the audit log;
  * the task is not written to again until the connection is saved again
    (a new token), so a revoked token does not alert every minute.

Any other tracker error is tried again on the next pass. Tasks waiting for a
member (needs_triage, awaiting_task_approval) are not written to: nobody in
the workspace has taken them yet.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from src.factory.states import TaskStatus as T
from src.factory.trackers import TrackerAPIError, WriteBackRejected

logger = logging.getLogger(__name__)

KIND = "tracker_writeback"
TICK_SECONDS = 60
#: A finished task is still written to (its last comment) for this long.
RECENT = timedelta(days=7)
#: Statuses whose arrival is told to the tracker, with the comment.
COMMENTS: dict[str, str] = {
    T.AWAITING_PLAN_APPROVAL.value: "Celmis: a plan for this issue is ready for review.",
    T.MERGED.value: "Celmis: the pull request for this issue was merged.",
    T.FAILED.value: "Celmis: the work on this issue failed. The reason is on the task in Celmis.",
    T.CANCELLED.value: "Celmis: the work on this issue was cancelled. "
                       "The reason is on the task in Celmis.",
}
#: Tasks nobody in the workspace has taken yet.
UNTAKEN = frozenset({T.NEEDS_TRIAGE.value, T.AWAITING_TASK_APPROVAL.value})
#: The audit action and the notification event of a refused write.
REFUSED = "factory.tracker_writeback_failed"
EVENT = "factory_tracker_writeback_failed"


def _session():  # noqa: ANN202
    from src.ee.factory import triggers

    return triggers._session()


def _written(session, task_id: str) -> list:  # noqa: ANN001
    from src.db.models import FactoryArtifact

    return list(session.scalars(
        sa.select(FactoryArtifact)
        .where(FactoryArtifact.task_id == task_id, FactoryArtifact.kind == KIND)
        .order_by(FactoryArtifact.version)))


def _record(session, task, what: dict[str, Any], content: str) -> None:  # noqa: ANN001
    from src.db.models import FactoryArtifact

    version = (session.scalar(sa.select(sa.func.max(FactoryArtifact.version)).where(
        FactoryArtifact.task_id == task.id, FactoryArtifact.kind == KIND)) or 0) + 1
    session.add(FactoryArtifact(
        id=str(uuid.uuid4()), workspace_id=task.workspace_id, task_id=task.id, kind=KIND,
        version=version, content=content, structured=what,
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(), author="celmis"))
    session.flush()


def _pr_urls(session, task_id: str) -> list[str]:  # noqa: ANN001
    from src.db.models import FactoryArtifact

    rows = session.scalars(sa.select(FactoryArtifact).where(
        FactoryArtifact.task_id == task_id, FactoryArtifact.kind == "pr")
        .order_by(FactoryArtifact.version))
    urls: list[str] = []
    for row in rows:
        for pr in ((row.structured or {}).get("repos") or {}).values():
            url = str((pr or {}).get("url") or "")
            if url.startswith("https://") and url not in urls:
                urls.append(url)
    return urls


def task_link(task_id: str) -> str | None:
    from src.notifications.dispatch import public_link

    return public_link(f"factory/{task_id}")


def pending(task, written: list, pr_urls: list[str]) -> list[dict[str, Any]]:  # noqa: ANN001
    """What is still to be written for ``task``, in order."""
    ok = [a.structured or {} for a in written if (a.structured or {}).get("ok")]
    todo: list[dict[str, Any]] = []
    if not any(w.get("what") == "link" for w in ok):
        todo.append({"what": "link"})
    done_prs = {w.get("url") for w in ok if w.get("what") == "pr"}
    todo.extend({"what": "pr", "url": url} for url in pr_urls if url not in done_prs)
    last_status = next((w.get("status") for w in reversed(ok) if w.get("what") == "status"), None)
    if task.status in COMMENTS and task.status != last_status:
        todo.append({"what": "status", "status": task.status})
    return todo


def blocked(written: list, connection: Any) -> bool:
    """The last write was refused and the connection was not saved since."""
    last = written[-1].structured if written else None
    return bool(last and last.get("refused")
                and last.get("connection_at") == connection.updated_at)


def write_one(task, adapter: Any, connection: Any, session) -> int:  # noqa: ANN001
    """Write what is pending for ``task``; how many writes went through.
    A refused write is recorded and reported, then the task waits."""
    written = _written(session, task.id)
    if blocked(written, connection):
        return 0
    link = task_link(task.id)
    done = 0
    for item in pending(task, written, _pr_urls(session, task.id)):
        what = item["what"]
        try:
            if what == "link":
                if link is None:      # no public address: nothing to link to
                    continue
                adapter.link(task.external_id, link, "Celmis factory task")
                content = link
            elif what == "pr":
                adapter.comment(task.external_id, f"Celmis: pull request opened: {item['url']}")
                adapter.link(task.external_id, item["url"], "Pull request")
                content = item["url"]
            else:
                content = COMMENTS[item["status"]] + (f" {link}" if link else "")
                adapter.comment(task.external_id, content)
        except WriteBackRejected as exc:
            _record(session, task, {**item, "ok": False, "refused": True,
                                    "error_kind": exc.kind,
                                    "connection_at": connection.updated_at},
                    exc.sentence[:500])
            session.commit()
            _report(task, what, exc)
            return done
        except TrackerAPIError as exc:
            logger.info("factory_writeback_later task=%s what=%s err=%s", task.id, what,
                        exc.kind)
            return done
        _record(session, task, {**item, "ok": True}, content)
        session.commit()
        done += 1
    return done


def _report(task, what: str, exc: WriteBackRejected) -> None:  # noqa: ANN001
    from src.security.audit import record_action

    record_action(action=REFUSED, actor="celmis", workspace_id=task.workspace_id,
                  target=f"task:{task.id}",
                  detail={"source": task.source, "issue": task.external_key, "what": what,
                          "status": exc.status})
    try:
        from src.notifications.dispatch import notify

        notify(workspace_id=task.workspace_id, event=EVENT, repo_slug=None,
               title="The tracker refused the factory's bot",
               body_md=(f"Celmis could not write to {task.external_key or 'the issue'} "
                        f"({task.source}): the tracker refused the bot's token. The work goes "
                        "on; the workspace's owner updates the token under Factory, "
                        "Trackers."),
               severity="warn", link_url=task_link(task.id))
    except Exception as exc_:  # noqa: BLE001 — the notice on the task stands
        logger.warning("factory_writeback_notify_failed err=%s", type(exc_).__name__)


def tick(lic: Any, now: datetime | None = None, *, adapters: Any = None) -> int:
    """One pass over the tracker tasks of every workspace; writes made.
    ``adapters(connection, session)`` replaces the adapter (tests)."""
    from src.db.models import FactoryTask
    from src.ee.factory import entitlement, tracker_connections, triggers

    now = now or datetime.now(UTC)
    if not entitlement.in_force(lic, now):
        return 0
    finished = [T.MERGED.value, T.MEASURED.value, T.FAILED.value, T.CANCELLED.value]
    made = 0
    with _session() as s:
        tasks = list(s.scalars(sa.select(FactoryTask).where(
            FactoryTask.source.in_(triggers.TRACKER_SOURCES),
            FactoryTask.status.not_in(sorted(UNTAKEN)),
            sa.or_(FactoryTask.status.not_in(finished),
                   FactoryTask.updated_at >= now - RECENT))))
        cache: dict[tuple[str, str], Any] = {}
        for task in tasks:
            key = (task.workspace_id, task.source)
            if key not in cache:
                connection = tracker_connections.load(*key)
                adapter = None
                if connection is not None and connection.site == task.site:
                    try:
                        adapter = (adapters or tracker_connections.adapter_for)(connection, s)
                    except Exception as exc:  # noqa: BLE001 — no token, no provider
                        logger.info("factory_writeback_no_adapter ws=%s source=%s err=%s",
                                    *key, type(exc).__name__)
                cache[key] = (connection, adapter)
            connection, adapter = cache[key]
            if adapter is None:
                continue
            try:
                made += write_one(task, adapter, connection, s)
            except Exception as exc:  # noqa: BLE001 — one task never stops the others
                s.rollback()
                logger.warning("factory_writeback_failed task=%s err=%s", task.id,
                               type(exc).__name__)
    return made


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
                logger.warning("factory_writeback_tick_failed err=%s", type(exc).__name__)
            await asyncio.sleep(TICK_SECONDS)

    _WORKER = asyncio.get_running_loop().create_task(loop())


def stop_worker() -> None:
    global _WORKER
    if _WORKER is not None:
        _WORKER.cancel()
        _WORKER = None


__all__ = ["COMMENTS", "EVENT", "KIND", "REFUSED", "blocked", "pending", "start_worker",
           "stop_worker", "tick", "write_one"]
