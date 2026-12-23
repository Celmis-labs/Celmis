# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What happens to a task when its issue changes in the tracker (design §15.3, §17.11).

A task is keyed by the issue's IMMUTABLE id, so an issue moved to another Jira
project or Linear team (``PROJ-123`` becomes ``NEW-7``) is the same task: its
key and address follow, and its work goes on. A key never names a task.

An issue that is no longer there (deleted, or moved where this connection
cannot read it: a GitHub transfer, a GitLab move, an answer of 404) stops its
task, and so does an issue closed in the tracker before its pull request was
opened (GitHub and GitLab ``closed``, Jira's "done" status category, Linear's
completed or cancelled state, or a trashed or archived Linear issue). Once a
pull request is open, the pull request decides, not the issue: a tracker that
closes the issue on merge does not cancel a merged task.

Stopping goes the way every other stop does (src/factory/stops.py): a run no
runner holds is cancelled, a held one is asked to stop and hand back what it
did, and the task ends ``cancelled`` with a reason that says what happened in
the tracker. A webhook is only a signal: the issue is read again first, and a
delivery the tracker could not be asked about is decided again on its retry.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

from src.factory.states import TASK_FINISHED
from src.factory.states import TaskStatus as T
from src.factory.trackers import TrackerAPIError, TrackerIssue, TrackerIssueGone

logger = logging.getLogger(__name__)

GONE = ("the issue was deleted in the tracker, or moved where this tracker connection "
        "cannot read it")
CLOSED = "the issue was closed in the tracker before its pull request was opened"
MOVED = "the issue moved in the tracker; the task follows it"
SAME = "the issue changed in the tracker; the task goes on"
EDITED = ("a member changed the issue's text in the tracker; the task reads the new text, "
          "and a plan that waited or was approved goes back for approval")
#: Statuses in which the pull request, not the issue, decides.
PR_DECIDES = frozenset({T.PR_OPEN.value, T.CHANGES_REQUESTED.value, T.MERGED.value,
                        T.MEASURING.value, T.MEASURED.value})


def closed(issue: TrackerIssue) -> bool:
    extra = issue.extra or {}
    if extra.get("removed") == "true":
        return True
    if issue.source.value in ("github_issue", "gitlab_issue"):
        return issue.status.lower() == "closed"
    if issue.source.value in ("jira_cloud", "jira_dc"):
        return extra.get("status_category") == "done"
    if issue.source.value == "linear":
        return extra.get("state_type") in ("completed", "canceled")
    return False


def unfinished_task(session, workspace_id: str, source: str, site: str,  # noqa: ANN001, ANN201
                    external_id: str):
    from src.db.models import FactoryTask

    return session.scalars(sa.select(FactoryTask).where(
        FactoryTask.workspace_id == workspace_id, FactoryTask.source == source,
        FactoryTask.site == site, FactoryTask.external_id == external_id,
        FactoryTask.status.not_in([s.value for s in TASK_FINISHED]))).first()


def follow(adapter: Any, task_id: str, *, now: datetime | None = None) -> str:
    """Read the task's issue again and act on it; the sentence that says what
    was done. Raises ``TrackerAPIError`` (not ``TrackerIssueGone``) when the
    tracker could not be asked."""
    from src.db.models import FactoryTask
    from src.ee.factory import triggers

    now = now or datetime.now(UTC)
    with triggers._session() as s:
        task = s.get(FactoryTask, task_id)
        if task is None:
            return SAME
        external_id = task.external_id
        s.rollback()
    try:
        issue = adapter.fetch(external_id)
    except TrackerIssueGone:
        return stop(task_id, GONE, now=now)
    with triggers._session() as s:
        task = s.get(FactoryTask, task_id)
        if task is None or task.status in {x.value for x in TASK_FINISHED}:
            return SAME
        if closed(issue) and task.status not in PR_DECIDES:
            s.rollback()
            return stop(task_id, CLOSED, now=now)
        moved = {k: v for k, v in (("external_key", issue.key), ("external_url", issue.url))
                 if v and getattr(task, k) != v}
        before = task.external_key
        if moved:
            s.execute(sa.update(FactoryTask).where(FactoryTask.id == task_id).values(**moved)
                      .execution_options(synchronize_session=False))
            s.commit()
            logger.info("factory_issue_moved task=%s from=%s to=%s", task_id, before,
                        moved.get("external_key", before))
        if text_changed(s, task, issue, now):
            return EDITED
    return MOVED if moved else SAME


def text_changed(session, task, issue: TrackerIssue, now: datetime) -> bool:  # noqa: ANN001
    """The members' text of the issue (src/ee/factory/triggers.py ``_brief``:
    a linked member's description and comments, and what a person approved
    as it was) is not the task's brief any more: the new text becomes the
    next brief version, and a plan that waits or was approved goes back for
    approval (pipeline ``replan``). An unlinked person's comment is not in
    that text, so it changes nothing. Before a plan waits, the next run reads
    the new brief; a task waiting for a member to take it is left to that
    member. Commits."""
    from src.db.models import FactoryTask
    from src.ee.factory import pipeline, triggers

    if task.status not in {x.value for x in pipeline.EDITABLE}:
        return False
    brief = triggers._brief(issue, dict(task.approved_fragments or {}))
    latest = pipeline._latest_artifact(session, task.id, "brief")
    if brief == (latest.content if latest is not None else ""):
        return False
    if not pipeline._still(session, task, T(task.status)):
        session.rollback()
        return False
    session.execute(sa.update(FactoryTask).where(FactoryTask.id == task.id)
                    .values(snapshot_hash=issue.snapshot_hash())
                    .execution_options(synchronize_session=False))
    pipeline._add_artifact(session, task, "brief", brief, {}, author=f"tracker:{task.source}")
    session.commit()
    session.refresh(task)
    from src.security.audit import record_action

    record_action(action="factory.task_text_changed", actor=f"tracker:{task.source}",
                  workspace_id=task.workspace_id, target=f"task:{task.id}",
                  detail={"issue": issue.key, "status": task.status})
    sent_back = pipeline.replan(session, task)
    logger.info("factory_issue_text_changed task=%s sent_back=%s", task.id, sent_back)
    return True


def stop(task_id: str, reason: str, *, now: datetime | None = None) -> str:
    """Stop the task's live runs and end it ``cancelled`` with ``reason``."""
    from src.db.models import FactoryRun, FactoryTask
    from src.ee.factory import pipeline, triggers
    from src.factory import stops
    from src.factory.transitions import transition
    from src.security.audit import record_action

    now = now or datetime.now(UTC)
    with triggers._session() as s:
        task = s.get(FactoryTask, task_id)
        if task is None or task.status in {x.value for x in TASK_FINISHED}:
            return SAME
        by = f"tracker:{task.source}"
        live = stops.live_runs(s, workspace_id=task.workspace_id,
                               where=[FactoryRun.task_id == task_id])
        stopped = stops.request_stop(s, live, reason=reason, by=by, now=now)
        if not stopped.asked:
            # Nothing to hand back: the task ends now. A run asked to stop is
            # handed back first, and the pipeline then ends its task with it.
            unfinished = [x.value for x in T if x not in TASK_FINISHED]
            transition(s, FactoryTask, task_id, expected=unfinished, target=T.CANCELLED,
                       values={"status_reason": reason[:500]}, now=now)
        else:
            s.execute(sa.update(FactoryTask).where(FactoryTask.id == task_id)
                      .values(status_reason=f"stopping: {reason}"[:500])
                      .execution_options(synchronize_session=False))
        workspace_id, key = task.workspace_id, task.external_key
        s.commit()
    stops.forget(stopped)
    record_action(action="factory.task_stopped_by_tracker", actor=by, workspace_id=workspace_id,
                  target=f"task:{task_id}",
                  detail={"issue": key, "reason": reason, "runs_cancelled": len(stopped.cancelled),
                          "runs_asked_to_stop": len(stopped.asked)})
    pipeline.kick()
    logger.info("factory_task_stopped_by_tracker task=%s reason=%s", task_id, reason)
    return reason


def follow_open_tasks(adapter: Any, connection: Any, *, skip: set[str] = frozenset(),
                      now: datetime | None = None) -> dict[str, str]:
    """For the poller: read each unfinished task of ``connection`` again (a
    tracker that sends no webhook for a deletion, or a missed one)."""
    from src.db.models import FactoryTask
    from src.ee.factory import triggers

    with triggers._session() as s:
        rows = s.execute(sa.select(FactoryTask.id, FactoryTask.external_id).where(
            FactoryTask.workspace_id == connection.workspace_id,
            FactoryTask.source == connection.source, FactoryTask.site == connection.site,
            FactoryTask.status.not_in([x.value for x in TASK_FINISHED]))).all()
    out: dict[str, str] = {}
    for task_id, external_id in rows:
        if external_id in skip:
            continue
        try:
            out[task_id] = follow(adapter, task_id, now=now)
        except TrackerAPIError as exc:
            logger.info("factory_follow_later task=%s err=%s", task_id, exc.kind)
    return out


__all__ = ["CLOSED", "EDITED", "GONE", "MOVED", "PR_DECIDES", "SAME", "closed", "follow",
           "follow_open_tasks", "stop", "text_changed", "unfinished_task"]
