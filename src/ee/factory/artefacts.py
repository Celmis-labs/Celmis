# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What the pipeline keeps up to date about a complex task: its ADRs,
blockers, nuances and doc changes (``factory_artefacts``).

Three parts:

* **Storage.** :func:`upsert` writes one artefact by ``(task, kind,
  dedup_key)``: reported again, the same row is updated (``seen`` counts up,
  a resolved blocker opens again). :func:`resolve` closes one with who closed
  it. Rows are kept on the *root* task: a step's artefact lives on the complex
  task it is a step of (``step_id`` says which step), a standalone task's on
  itself.
* **Events.** The pipeline calls :func:`emit` at the points listed in
  :data:`EVENTS`; rules registered with :func:`on` turn them into artefacts.
  A rule that raises is logged and skipped: an artefact never stops a task.
* **Reconcile.** :func:`reconcile` asks the checker registered for each open
  blocker's key prefix (:func:`checks`) whether its condition still holds,
  and resolves the ones that no longer do.

The owner of an artefact's next step is ``(kind, user_id, action, link)``:
"Needs you" is the open artefacts whose ``owner_user_id`` is the caller.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)

KINDS = ("adr", "blocker", "nuance", "doc")

#: The points the pipeline emits, with what each carries (keyword arguments
#: after ``session`` and ``task``):
EVENTS: dict[str, str] = {
    # A run ended: run (its status, status_reason and result with notes).
    "run_ended": "run",
    # A clarify run asked: run, questions (list[str]).
    "questions_asked": "run, questions",
    # A person answered a task's questions: answers (list[str]).
    "questions_answered": "answers",
    # A rule refused something: run (or None), rule (str), detail (str).
    "policy_denied": "run, rule, detail",
    # A task or a run hit its money limit: scope ("task" | "run"), spent, limit.
    "budget_exhausted": "scope, spent, limit",
    # A plan was made: plan (the artifact; structured has "decisions" when
    # the plan names ADRs it changes, [{"adr": id, "why": str}]).
    "plan_ready": "plan",
    # A step waits for steps that have not merged: waiting_on (list of tasks).
    "waiting_on": "waiting_on",
    # The Celmis review on a PR reported: findings (list[dict]).
    "review_findings": "findings",
    # A task's PR merged: pr (the pr artifact's structured).
    "merged": "pr",
    # A deploy of a merge commit was seen: deploy (dict: environment, state, url, sha).
    "deploy_seen": "deploy",
    # A task finished: status (its final status).
    "finished": "status",
}

#: Where an artefact came from, as the page names it (``source=("<kind>|<label>",
#: href)``; web/lib/factory-complex.ts ``SourceKind``).
SOURCE_KINDS = ("decision", "dependency", "review", "task", "run")

#: Prefixes of a blocker's dedup key (``<prefix>:<rest>``).
BLOCKER_KEYS = ("run_failed", "question", "policy", "dep_unmerged", "budget", "deploy", "spec")


@dataclass(frozen=True)
class Owner:
    """Who takes the next step, and what it is."""

    kind: str = "system"           # "person" | "agent" | "system"
    user_id: str | None = None
    action: str = ""
    link: str = ""


Rule = Callable[..., None]
Check = Callable[[Any, Any, Any], bool]

_rules: dict[str, list[Rule]] = {name: [] for name in EVENTS}
_checks: dict[str, Check] = {}


def on(event: str) -> Callable[[Rule], Rule]:
    """Register ``rule(session, task, **data)`` for ``event``."""
    if event not in EVENTS:
        raise ValueError(f"no such factory event: {event}")

    def register(rule: Rule) -> Rule:
        _rules[event].append(rule)
        return rule

    return register


def checks(prefix: str) -> Callable[[Check], Check]:
    """Register ``check(session, root_task, artefact) -> still_blocked`` for
    open blockers whose key starts with ``prefix:``."""
    if prefix not in BLOCKER_KEYS:
        raise ValueError(f"no such blocker key: {prefix}")

    def register(check: Check) -> Check:
        _checks[prefix] = check
        return check

    return register


def emit(session, event: str, task, **data: Any) -> None:  # noqa: ANN001
    """Run every rule registered for ``event``. Never raises."""
    for rule in list(_rules.get(event, ())):
        try:
            with session.begin_nested():
                rule(session, task, **data)
        except Exception:  # noqa: BLE001 — an artefact never stops a task
            logger.warning("factory_artefact_rule_failed event=%s task=%s", event, task.id,
                           exc_info=True)


def root_of(session, task):  # noqa: ANN001,ANN201
    """The complex task ``task`` is a step of, or ``task`` itself."""
    from src.db.models import FactoryTask

    if task.parent_id:
        parent = session.get(FactoryTask, task.parent_id)
        if parent is not None:
            return parent
    return task


def nuance_key(text: str) -> str:
    """A nuance's dedup key: its text lower-cased, without punctuation and
    with single spaces, hashed."""
    norm = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    return "nuance:" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def upsert(session, task, kind: str, dedup_key: str, *, title: str,  # noqa: ANN001,ANN201
           summary: str = "", body: str = "", state: str = "open",
           owner: Owner | None = None, source: tuple[str, str] | None = None):
    """The artefact ``(root of task, kind, dedup_key)``, written or updated.
    Reported again it counts up ``seen``; a resolved one opens again with the
    new state. Flushes, does not commit."""
    from src.db.models import FactoryArtefact

    if kind not in KINDS:
        raise ValueError(f"no such artefact kind: {kind}")
    root = root_of(session, task)
    row = session.scalar(sa.select(FactoryArtefact).where(
        FactoryArtefact.task_id == root.id, FactoryArtefact.kind == kind,
        FactoryArtefact.dedup_key == dedup_key))
    now = datetime.now(UTC)
    if row is None:
        row = FactoryArtefact(workspace_id=root.workspace_id, task_id=root.id,
                              kind=kind, dedup_key=dedup_key[:300], seen=1)
        session.add(row)
    else:
        row.seen = (row.seen or 0) + 1
        row.resolved_at, row.resolved_by = None, ""
    row.step_id = task.id if task.id != root.id else row.step_id
    row.title, row.summary, row.body, row.state = title[:500], summary[:2000], body, state
    who = owner or Owner()
    row.owner_kind, row.owner_user_id = who.kind, who.user_id
    row.owner_action, row.owner_link = who.action[:500], who.link[:1000]
    if source is not None:
        row.source_label, row.source_href = source[0][:300], source[1][:1000]
    row.updated_at = now
    session.flush()
    return row


def resolve(session, task, kind: str, dedup_key: str, *, by: str,  # noqa: ANN001
            state: str = "resolved") -> bool:
    """Close the open artefact ``(root of task, kind, dedup_key)``; False when
    there is none open."""
    from src.db.models import FactoryArtefact

    root = root_of(session, task)
    row = session.scalar(sa.select(FactoryArtefact).where(
        FactoryArtefact.task_id == root.id, FactoryArtefact.kind == kind,
        FactoryArtefact.dedup_key == dedup_key, FactoryArtefact.resolved_at.is_(None)))
    if row is None:
        return False
    row.state, row.resolved_at, row.resolved_by = state, datetime.now(UTC), by[:200]
    row.updated_at = row.resolved_at
    session.flush()
    return True


def of(session, root_id: str, *, kind: str | None = None, open_only: bool = False) -> list:  # noqa: ANN001
    """A root task's artefacts, newest first."""
    from src.db.models import FactoryArtefact

    query = sa.select(FactoryArtefact).where(FactoryArtefact.task_id == root_id)
    if kind is not None:
        query = query.where(FactoryArtefact.kind == kind)
    if open_only:
        query = query.where(FactoryArtefact.resolved_at.is_(None))
    return list(session.scalars(query.order_by(FactoryArtefact.updated_at.desc(),
                                               FactoryArtefact.id)))


def reconcile(session, task) -> int:  # noqa: ANN001
    """Resolve every open blocker of ``task``'s root whose checker says its
    condition no longer holds; the number resolved. A blocker whose prefix has
    no checker stays as it is."""
    root = root_of(session, task)
    done = 0
    for row in of(session, root.id, kind="blocker", open_only=True):
        check = _checks.get(row.dedup_key.split(":", 1)[0])
        if check is None:
            continue
        try:
            still = check(session, root, row)
        except Exception:  # noqa: BLE001
            logger.warning("factory_blocker_check_failed key=%s", row.dedup_key, exc_info=True)
            continue
        if not still:
            row.state, row.resolved_at, row.resolved_by = "resolved", datetime.now(UTC), "system"
            row.updated_at = row.resolved_at
            done += 1
    if done:
        session.flush()
    return done


def artefact_out(row) -> dict[str, Any]:  # noqa: ANN001
    """One artefact as the page reads it (web/lib/factory-complex.ts
    ``ComplexArtefact``)."""
    owner = None
    if row.owner_kind != "system" or row.owner_user_id or row.owner_action:
        owner = {"kind": row.owner_kind, "user_id": row.owner_user_id,
                 "action": row.owner_action or None, "link": row.owner_link or None}
    source = None
    if row.source_label:
        # "<kind>|<label>": a kind the page says in the reader's language.
        kind, _, label = row.source_label.rpartition("|")
        source = {"kind": kind if kind in SOURCE_KINDS else None, "label": label,
                  "href": row.source_href or None}
    return {"id": row.id, "kind": row.kind, "title": row.title,
            "summary": row.summary or None, "state": row.state, "owner": owner,
            "body": row.body or None, "source": source,
            "seen": row.seen, "step_id": row.step_id,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


__all__ = ["BLOCKER_KEYS", "EVENTS", "KINDS", "SOURCE_KINDS", "Owner", "artefact_out", "checks", "emit", "of",
           "on", "nuance_key", "reconcile", "resolve", "root_of", "upsert"]
