# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A tracker trigger becomes a factory task, or nothing (design §15.3, §17.7 item 4, §17.10).

A tracker adapter (src/factory/trackers.py and its implementations) turns a
verified webhook into a :class:`~src.factory.trackers.Delivery`. This module
decides what the delivery does, by these rules:

  * **Deduplicated in Postgres.** Every delivery decided on leaves a row in
    ``tracker_deliveries`` keyed by its source, site and delivery id. A
    redelivery (Jira sends up to five), or the same delivery replayed after a
    restart, finds the row and does nothing. A delivery whose decision could
    not be made (the tracker did not answer, a rule could not be read) leaves
    no row, so the tracker's own retry decides it.
  * **The bot's own events are not triggers.** Its status comments come back
    through the webhook; they are neither a mention nor an answer.
  * **Only assignment to the bot, the trigger label and a mention start work.**
  * **Who did it is a linked member with access.** The delivery's account is
    looked up in the explicit links (src/factory/tracker_links.py), never by
    e-mail; the person must have Software Factory access in the workspace and
    read every repository the tracker is routed to. Otherwise: no task.
  * **The webhook is only a signal.** The issue is read again through the
    tracker's API, and the decision follows what it says NOW: an assignment to
    the bot that was already undone, or a label already removed, starts
    nothing, whatever order the deliveries came in.
  * **One task per issue.** A task is keyed by the issue's immutable id and
    site. A trigger while the issue's task is unfinished changes nothing; a
    trigger after it finished (failed, cancelled, merged, measured) starts it
    again as a new attempt (design §15.3).
  * **Only members' text is the task's text.** The brief the agent reads is
    the issue's fragments by linked members; anybody else's comment stays out.
    If the description itself is not by a linked member, the task waits in
    ``awaiting_task_approval`` and no agent reads it.
  * **The factory's own limits hold.** No licence in force, the workspace's
    factory switched off or the licence ending, or a trial's task or
    repository limit used up: no task, with the reason.

What is NOT here yet: the HTTP receiver that verifies a webhook with the
workspace's tracker connection and calls :func:`handle`, and the settings
that say which tracker is routed to which repositories (:class:`Route`).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from src.factory.states import TASK_FINISHED
from src.factory.states import TaskStatus as T
from src.factory.trackers import (
    Delivery,
    TrackerAdapter,
    TrackerIssue,
    TrackerIssueGone,
    TrackerSource,
    TriggerKind,
)

logger = logging.getLogger(__name__)

#: The sources whose new tasks the pipeline starts (src/ee/factory/pipeline.py ``tick``).
TRACKER_SOURCES: tuple[str, ...] = (
    TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value, TrackerSource.LINEAR.value,
    TrackerSource.GITHUB_ISSUE.value, TrackerSource.GITLAB_ISSUE.value,
)
STARTABLE_SOURCES: tuple[str, ...] = (TrackerSource.MANUAL.value, *TRACKER_SOURCES)

#: The deliveries that may start work. Anything else (an edit, a removal) is
#: for a task that already exists, and is not decided here.
STARTING = frozenset({TriggerKind.ASSIGNED_TO_BOT, TriggerKind.LABELLED,
                      TriggerKind.MENTIONED, TriggerKind.AGENT_SESSION})

MAX_BRIEF = 50_000

# Why a delivery started nothing. Plain sentences: they are logged and returned.
DUPLICATE = "this delivery was decided before"
OWN_EVENT = "the bot's own event is not a trigger"
NOT_A_TRIGGER = "the event does not start work"
NOT_LICENSED = "the Software Factory is not licensed here"
NO_REPOS = "the tracker is routed to no repository"
NOT_LINKED = "the person who did it is not linked to a member of this workspace"
NO_ACCESS = "the person who did it has no Software Factory access here"
NO_READ = "the person who did it may not read every repository the tracker is routed to"
GONE = "the issue is no longer there"
NO_LONGER = "the issue no longer shows the trigger"
UNFINISHED = "the issue already has a task that is not finished"
ENDED = "the issue's task has ended; a new trigger in the tracker starts it again"
TRIAL_TASKS = "the trial's tasks are used"
TRIAL_REPOS = "the trial does not cover these repositories"
TRIAL_UNRECORDED = "this trial is not recorded on this installation"
#: The task's status_reason when the tracker did not say who handed it over.
NEEDS_PERSON = ("the tracker did not say who handed this issue to the bot: a member with "
                "Software Factory access takes it in Celmis")
#: The task's status_reason when its description is not by a linked member.
NEEDS_APPROVAL = ("the issue's description is not by a linked member of this workspace: "
                  "a member approves it before an agent reads it")


@dataclass(frozen=True)
class Route:
    """Where one tracker's work goes: the workspace, and the repositories its
    tasks are built in. ``trigger_label`` must be the adapter's."""

    workspace_id: str
    repo_slugs: tuple[str, ...]
    trigger_label: str = "celmis"


@dataclass(frozen=True)
class Outcome:
    """What a delivery did. ``task_id`` is the task it made or started again,
    or the unfinished one it left alone; ``reason`` says why nothing started."""

    started: bool
    task_id: str | None = None
    reason: str = ""


class Undecided(RuntimeError):
    """A rule the decision needs could not be read now. Nothing was recorded:
    the tracker's retry of the same delivery is decided again."""


# ─── the decision ────────────────────────────────────────────────────


def _session():  # noqa: ANN202
    from sqlalchemy.orm import Session

    from src.access.resolver import _sync_engine

    return Session(_sync_engine())


def handle(adapter: TrackerAdapter, delivery: Delivery, route: Route, *, lic: Any,
           now: datetime | None = None, polled: bool = False) -> Outcome:
    """Decide ``delivery`` from ``adapter``'s tracker for ``route``'s workspace.

    ``polled``: the delivery was made up by the poller for an issue handed to
    the bot (src/ee/factory/tracker_poll.py). It is not recorded (the next poll
    decides again; one task per issue keeps it to one), counts when the issue
    is assigned to the bot OR carries the label, never starts a finished task
    again, and names nobody: its task waits for a member to take it.

    A delivery that names nobody (``actor_id`` empty: the tracker did not say
    who) makes a task in ``needs_triage``, which a member takes in Celmis
    (design §17.10 item 2); it starts nothing on its own.

    Raises :class:`Undecided` when the tracker could not be read or a rule
    could not be read; the delivery is then not recorded."""
    from src.ee.factory import entitlement, winddown
    from src.ee.factory.runner_service import People, Unsure
    from src.factory import tracker_links
    from src.factory.trackers import TrackerAPIError

    now = now or datetime.now(UTC)
    ws = route.workspace_id
    rec = not polled
    person, user_id = None, None
    with _session() as s:
        if rec and _seen(s, delivery):
            return Outcome(False, reason=DUPLICATE)
        if delivery.is_bot_itself:
            return _ignored(s, delivery, ws, OWN_EVENT, rec)
        if delivery.trigger not in STARTING:
            # An edit or a removal: for the issue's unfinished task, if it has one.
            from src.ee.factory import tracker_changes

            task = tracker_changes.unfinished_task(s, ws, delivery.source.value, delivery.site,
                                                   delivery.external_id)
            if task is None:
                return _ignored(s, delivery, ws, NOT_A_TRIGGER, rec)
            task_id = task.id
            s.rollback()
            return _follow(adapter, delivery, ws, task_id, rec, now)
        if not entitlement.in_force(lic, now):
            return _ignored(s, delivery, ws, NOT_LICENSED, rec)
        stopped = winddown.refusal(s, ws)
        if stopped is not None:
            return _ignored(s, delivery, ws, stopped, rec)
        slugs = sorted({str(x) for x in route.repo_slugs if str(x).strip()})
        if not slugs:
            return _ignored(s, delivery, ws, NO_REPOS, rec)
        if delivery.actor_id and not polled:
            user_id = tracker_links.linked_user(s, ws, delivery.source.value, delivery.site,
                                                delivery.actor_id)
            if user_id is None:
                return _ignored(s, delivery, ws, NOT_LINKED, rec)
            people = People(s, ws)
            try:
                if not people.may_run(user_id):
                    return _ignored(s, delivery, ws, NO_ACCESS, rec)
                if not people.reads_all(user_id, slugs):
                    return _ignored(s, delivery, ws, NO_READ, rec)
            except Unsure as exc:
                s.rollback()
                raise Undecided(str(exc)) from None
            person = people.user(user_id)
        s.rollback()            # nothing is held while the tracker is read

    try:
        issue = adapter.fetch(delivery.external_id)
    except TrackerIssueGone:
        with _session() as s:
            return _ignored(s, delivery, ws, GONE, rec)
    except TrackerAPIError as exc:
        raise Undecided(str(exc)) from None
    if not _still_triggered(issue, delivery.trigger, adapter, route, either=polled):
        with _session() as s:
            return _ignored(s, delivery, ws, NO_LONGER, rec)

    outcome = _start(delivery, route, issue, slugs, user_id, lic, now, polled=polled)
    if outcome.started:
        from src.ee.factory import pipeline
        from src.security.audit import record_action

        record_action(
            action="factory.task_created", actor=getattr(person, "email", None),
            actor_id=user_id, workspace_id=ws, target=f"task:{outcome.task_id}",
            detail={"source": delivery.source.value, "trigger": delivery.trigger.value,
                    "issue": issue.key, "repo_slugs": slugs, "polled": polled,
                    "needs_triage": user_id is None})
        pipeline.kick()
    logger.info("factory_trigger ws=%s source=%s delivery=%s started=%s reason=%s", ws,
                delivery.source.value, delivery.delivery_id, outcome.started, outcome.reason)
    return outcome


def _follow(adapter: TrackerAdapter, delivery: Delivery, workspace_id: str, task_id: str,
            record: bool, now: datetime) -> Outcome:
    """An edit or a removal of an issue that has an unfinished task
    (src/ee/factory/tracker_changes.py): the task follows a move, or stops."""
    from src.ee.factory import tracker_changes
    from src.factory.trackers import TrackerAPIError

    try:
        reason = tracker_changes.follow(adapter, task_id, now=now)
    except TrackerAPIError as exc:
        raise Undecided(str(exc)) from None
    with _session() as s:
        out = _ignored(s, delivery, workspace_id, reason, record)
    return Outcome(False, task_id=task_id, reason=out.reason)


def _seen(session, delivery: Delivery) -> bool:  # noqa: ANN001
    from src.db.models import TrackerDelivery

    return session.get(TrackerDelivery, (delivery.source.value, delivery.site,
                                         delivery.delivery_id)) is not None


def _record(session, delivery: Delivery, workspace_id: str) -> None:  # noqa: ANN001
    from src.db.models import TrackerDelivery

    session.add(TrackerDelivery(source=delivery.source.value, site=delivery.site,
                                delivery_id=delivery.delivery_id, workspace_id=workspace_id))
    session.flush()


def _ignored(session, delivery: Delivery, workspace_id: str, reason: str,  # noqa: ANN001
             record: bool = True) -> Outcome:
    """Record the delivery as decided (unless ``record`` is False: a poll's),
    with nothing started."""
    try:
        if record:
            _record(session, delivery, workspace_id)
        session.commit()
    except IntegrityError:
        session.rollback()
        return Outcome(False, reason=DUPLICATE)
    logger.info("factory_trigger_ignored ws=%s source=%s delivery=%s reason=%s", workspace_id,
                delivery.source.value, delivery.delivery_id, reason)
    return Outcome(False, reason=reason)


def _bot_ids(adapter: TrackerAdapter) -> frozenset[str]:
    ids = getattr(adapter, "_bot_ids", None)        # Jira Data Center: key and name
    found = {str(x) for x in ids} if isinstance(ids, (set, frozenset)) else set()
    return frozenset(found | {str(adapter.bot_account_id)})


def _still_triggered(issue: TrackerIssue, trigger: TriggerKind, adapter: TrackerAdapter,
                     route: Route, *, either: bool = False) -> bool:
    """What the delivery said, checked against the issue as it is now.
    ``either``: assigned to the bot or labelled, whichever (a poll's)."""
    assigned = bool(issue.assignee_id) and issue.assignee_id in _bot_ids(adapter)
    wanted = route.trigger_label.casefold()
    labelled = bool(wanted) and any(label.casefold() == wanted for label in issue.labels)
    if either:
        return assigned or labelled
    if trigger is TriggerKind.ASSIGNED_TO_BOT:
        return assigned
    if trigger is TriggerKind.LABELLED:
        return labelled
    # A mention or an agent session is an act, not a state: the issue being
    # readable is what is left to check.
    return True


def _brief(issue: TrackerIssue, approved) -> str:  # noqa: ANN001
    parts = [f.text.strip() for f in issue.prompt_fragments(approved or {}) if f.text.strip()]
    return "\n\n".join(parts)[:MAX_BRIEF]


def _description_trusted(issue: TrackerIssue, approved) -> bool:  # noqa: ANN001
    readable = {(f.kind, f.fragment_id) for f in issue.prompt_fragments(approved or {})}
    return all((f.kind, f.fragment_id) in readable
               for f in issue.fragments if f.kind == "description")


def _start(delivery: Delivery, route: Route, issue: TrackerIssue, slugs: list[str],
           user_id: str | None, lic: Any, now: datetime, *, polled: bool = False) -> Outcome:
    """Make the issue's task, or start its finished one again, with the
    delivery recorded in the same transaction; on a trial under the ledger's
    lock, counted as one of its tasks."""
    import contextlib

    from src.api.routers.factory import installation_repos
    from src.ee import installation
    from src.ee.factory import entitlement
    from src.ee.license import LicenseError

    ws = route.workspace_id
    key = (ws, delivery.source.value, delivery.site, delivery.external_id)
    limits = entitlement.limits_of(lic)
    try:
        gate = installation.locked_trial() if limits is not None else contextlib.nullcontext(None)
        with gate as ledger, _session() as s:
            rec = not polled
            existing = _task(s, *key)
            if existing is not None and T(existing.status) not in TASK_FINISHED:
                found = existing.id
                out = _ignored(s, delivery, ws, UNFINISHED, rec)
                return Outcome(False, found if out.reason == UNFINISHED else None, out.reason)
            if existing is not None and polled:
                return _ignored(s, delivery, ws, ENDED, rec)
            if limits is not None:
                refused = _over_trial(ledger, limits, installation_repos(s), slugs)
                if refused is not None:
                    return _ignored(s, delivery, ws, refused, rec)
            try:
                if rec:
                    _record(s, delivery, ws)
                task = _make(s, existing, delivery, route, issue, slugs, user_id, now)
            except IntegrityError:
                # The same delivery, or another trigger on the issue, got
                # there first: one of them makes the task.
                s.rollback()
                return Outcome(False, reason=DUPLICATE)
            if task is None:
                s.rollback()
                return _ignored(s, delivery, ws, UNFINISHED, rec)
            task_id = task.id
            if ledger is not None:
                ledger.count_one()
            s.commit()
    except LicenseError as exc:
        raise Undecided(str(exc)) from None
    return Outcome(True, task_id)


def _over_trial(ledger, limits: dict, used_repos: set[str], slugs: list[str]) -> str | None:  # noqa: ANN001
    if ledger is None:
        return TRIAL_UNRECORDED
    tasks, repos = limits.get("tasks"), limits.get("repos")
    if tasks is not None and ledger.used >= tasks:
        return TRIAL_TASKS
    if repos is not None and len(used_repos | set(slugs)) > repos:
        return TRIAL_REPOS
    return None


def _task(session, workspace_id: str, source: str, site: str, external_id: str):  # noqa: ANN001, ANN202
    from src.db.models import FactoryTask

    return session.scalars(sa.select(FactoryTask).where(
        FactoryTask.workspace_id == workspace_id, FactoryTask.source == source,
        FactoryTask.site == site, FactoryTask.external_id == external_id)).first()


def _make(session, existing, delivery: Delivery, route: Route, issue: TrackerIssue,  # noqa: ANN001, ANN202
          slugs: list[str], user_id: str | None, now: datetime):
    """The new task, or ``existing`` moved back to NEW; None when another
    trigger moved it first. Writes the brief. Does not commit."""
    from src.db.models import FactoryArtifact, FactoryTask
    from src.factory.transitions import transition

    approved = dict(existing.approved_fragments or {}) if existing is not None else {}
    trusted = _description_trusted(issue, approved)
    if user_id is None:
        waiting, reason = T.NEEDS_TRIAGE, NEEDS_PERSON
    elif not trusted:
        waiting, reason = T.AWAITING_TASK_APPROVAL, NEEDS_APPROVAL
    else:
        waiting, reason = None, ""
    values = {
        "title": issue.title[:500] or issue.key, "external_key": issue.key,
        "external_url": issue.url, "accountable_user_id": user_id, "repo_slugs": slugs,
        "snapshot_hash": issue.snapshot_hash(), "status_reason": reason,
    }
    if existing is None:
        task = FactoryTask(id=str(uuid.uuid4()), workspace_id=route.workspace_id,
                           source=delivery.source.value, site=delivery.site,
                           external_id=delivery.external_id,
                           status=(waiting or T.NEW).value, **values)
        session.add(task)
        session.flush()
    else:
        finished = [s.value for s in TASK_FINISHED]
        if not transition(session, FactoryTask, existing.id, expected=finished,
                          target=T.NEW.value, values=values, now=now):
            return None
        if waiting is not None and not transition(session, FactoryTask, existing.id,
                                                  expected=T.NEW.value, target=waiting.value,
                                                  now=now):
            return None
        task = existing
    held = issue.held_back(approved)
    if waiting is not None or held:
        _add_held_back(session, task, route.workspace_id, held, delivery.source.value)
    brief = _brief(issue, approved)
    if brief:
        version = (session.scalar(sa.select(sa.func.max(FactoryArtifact.version)).where(
            FactoryArtifact.task_id == task.id, FactoryArtifact.kind == "brief")) or 0) + 1
        session.add(FactoryArtifact(
            id=str(uuid.uuid4()), workspace_id=route.workspace_id, task_id=task.id,
            kind="brief", version=version, content=brief,
            sha256=hashlib.sha256(brief.encode("utf-8")).hexdigest(),
            author=f"tracker:{delivery.source.value}"))
    session.flush()
    return task


def held_back_content(fragments) -> str:  # noqa: ANN001
    """The held-back fragments as the artifact stores them: what a member is
    shown before taking the task, and what their approval pins."""
    import json

    return json.dumps([{"kind": f.kind, "id": f.fragment_id, "author": f.author_id,
                        "trust": f.trust.value, "text": f.text[:MAX_BRIEF],
                        "hash": f.content_hash()} for f in fragments],
                      ensure_ascii=False, sort_keys=True)


def _add_held_back(session, task, workspace_id: str, fragments, source: str) -> None:  # noqa: ANN001
    from src.db.models import FactoryArtifact

    content = held_back_content(fragments)
    version = (session.scalar(sa.select(sa.func.max(FactoryArtifact.version)).where(
        FactoryArtifact.task_id == task.id, FactoryArtifact.kind == "held_back")) or 0) + 1
    session.add(FactoryArtifact(
        id=str(uuid.uuid4()), workspace_id=workspace_id, task_id=task.id, kind="held_back",
        version=version, content=content,
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(), author=f"tracker:{source}"))


__all__ = [
    "STARTABLE_SOURCES", "STARTING", "TRACKER_SOURCES", "Outcome", "Route", "Undecided",
    "handle",
]
