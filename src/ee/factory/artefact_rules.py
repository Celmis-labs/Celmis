# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The rules that keep a task's artefacts up to date from what the pipeline
emits (src/ee/factory/artefacts.py ``EVENTS``; docs/factory-complex-tasks.md §3).

Registered by importing this module, which :func:`pipeline.register_hooks`
does when the worker starts. Nothing in the pipeline depends on these rules,
and a rule that fails is logged and skipped by :func:`artefacts.emit`.

**Blockers** are what keeps a task from going on, each with the owner of the
next step. A blocker is never deleted: it is resolved when its cause is gone,
either by the event that removes it (an answer, a merge, a deploy that went
through) or by :func:`artefacts.reconcile`. ``reconcile`` asks the checker of
each open blocker's key prefix whether its condition still holds, so a missed
event cannot leave a blocker open for good. Keys:

==========================  =================================================
``run_failed:<task>``        the task failed and waits for a person: retry it or
                             cancel it. A failed attempt that the pipeline tries
                             again is not a blocker.
``question:<clarification>``  the clarify run asked; nobody has answered yet.
``policy:<run>:<rule>``      a rule refused what a run asked for.
``dep_unmerged:<task>``      a step waits for a step that has not merged.
``budget:<scope>:<task>``    the money limit is reached.
``deploy:<environment>``     the deploy of a merge failed.
``spec:<task>:<n>``          the spec names it (a ``Blocker:`` line); settled at
                             the spec gate.
==========================  =================================================

**Nuances** are gotchas, kept once each (:func:`artefacts.nuance_key`) and
linked to where they came from: the ``notes`` of a run's result, and the
findings of the Celmis review on a PR.

**ADR drafts**: when a plan says it changes an accepted decision
(``structured["decisions"]`` = ``[{"adr", "why"}]``), a draft change to that
ADR, for the person who approves the plan. The accepted ADR itself is not
touched: only a person changes it.

The docs step of a complex task is made by the decomposition, not here.
"""

from __future__ import annotations

import logging
from typing import Any

import sqlalchemy as sa

from src.ee.factory import artefacts

logger = logging.getLogger(__name__)

#: Statuses of a task whose PR merged.
MERGED = frozenset({"merged", "measuring", "measured"})
#: Deploy states (GitHub Deployments) that are a failure, and those that went through.
DEPLOY_FAILED = frozenset({"failure", "error"})
DEPLOY_DONE = frozenset({"success", "active"})
#: At most this many nuances from one event.
MAX_NUANCES = 50


# ─── who, where ──────────────────────────────────────────────────────


def _link(task) -> str:  # noqa: ANN001
    """The task's page."""
    return f"/factory/{task.id}"


def _person(task, run=None, *, action: str) -> artefacts.Owner:  # noqa: ANN001
    """The person who takes the next step on ``task``: its accountable user,
    else whoever started the run."""
    user = getattr(task, "accountable_user_id", None) or getattr(run, "started_by_user_id", None)
    return artefacts.Owner("person", user, action, _link(task))


def _system(task, action: str) -> artefacts.Owner:  # noqa: ANN001
    return artefacts.Owner("system", None, action, _link(task))


def _get_task(session, task_id: str):  # noqa: ANN001,ANN202
    from src.db.models import FactoryTask

    return session.get(FactoryTask, task_id) if task_id else None


def _origin(session, root, row):  # noqa: ANN001,ANN202
    """The task an artefact came from: its step, or the root."""
    if not row.step_id or row.step_id == root.id:
        return root
    return _get_task(session, row.step_id)


def _rest(row) -> str:  # noqa: ANN001
    return row.dedup_key.split(":", 1)[1] if ":" in row.dedup_key else ""


def _resolve_open(session, task, prefix: str, *, by: str) -> int:  # noqa: ANN001
    """Resolve every open blocker of ``task``'s root with this key prefix that
    came from ``task`` (a step, or the root itself)."""
    root = artefacts.root_of(session, task)
    done = 0
    for row in artefacts.of(session, root.id, kind="blocker", open_only=True):
        if not row.dedup_key.startswith(prefix + ":"):
            continue
        if (row.step_id or root.id) != task.id:
            continue
        done += artefacts.resolve(session, task, "blocker", row.dedup_key, by=by)
    return done


def _nuance(session, task, text: str, *, source: tuple[str, str]) -> None:  # noqa: ANN001
    """One nuance, by its text. Seen again in other words, it keeps the
    wording it was first kept with; the source is the latest one."""
    text = " ".join(str(text).split())
    if not text:
        return
    key = artefacts.nuance_key(text)
    root = artefacts.root_of(session, task)
    known = next((a for a in artefacts.of(session, root.id, kind="nuance")
                  if a.dedup_key == key), None)
    if known is not None:
        text = known.summary or known.title
    artefacts.upsert(session, task, "nuance", key, title=text[:200],
                     summary=text if len(text) > 200 else "", source=source)


# ─── rules ───────────────────────────────────────────────────────────


@artefacts.on("run_ended")
def run_ended(session, task, *, run, **_: Any) -> None:  # noqa: ANN001
    """A run's notes become nuances; a run that went through may end blockers."""
    result = run.result or {}
    notes = result.get("notes") or []
    label = f"{run.stage} run, attempt {run.attempt}"
    for note in notes[:MAX_NUANCES] if isinstance(notes, list) else []:
        if isinstance(note, str):
            _nuance(session, task, note, source=(label, _link(task)))
    if run.status == "complete":
        artefacts.reconcile(session, task)


@artefacts.on("questions_asked")
def questions_asked(session, task, *, run, questions, **_: Any) -> None:  # noqa: ANN001
    from src.ee.factory import pipeline

    asked = [str(q) for q in questions or []]
    if not asked:
        return
    clarification = pipeline._latest_artifact(session, task.id, "clarification")
    key = clarification.id if clarification is not None else run.id
    artefacts.upsert(
        session, task, "blocker", f"question:{key}",
        title=f"The agent asks {len(asked)} question(s) before it plans",
        summary=asked[0][:2000], body="\n".join(f"- {q}" for q in asked),
        owner=_person(task, run, action="Answer the agent's questions"),
        source=(f"{run.stage} run, attempt {run.attempt}", _link(task)))


@artefacts.on("questions_answered")
def questions_answered(session, task, **_: Any) -> None:  # noqa: ANN001
    _resolve_open(session, task, "question", by="person")
    artefacts.reconcile(session, task)


@artefacts.on("policy_denied")
def policy_denied(session, task, *, run=None, rule: str, detail: str = "",  # noqa: ANN001
                  action: str = "", **_: Any) -> None:
    where = run.id if run is not None else task.id
    artefacts.upsert(
        session, task, "blocker", f"policy:{where}:{rule}",
        title=f"The policy refused: {rule}", summary=str(detail)[:2000],
        owner=_person(task, run,
                      action=action or "Change the task, or the workspace's factory policy"),
        source=((f"{run.stage} run, attempt {run.attempt}" if run is not None else "policy"),
                _link(task)))


@artefacts.on("budget_exhausted")
def budget_exhausted(session, task, *, scope: str, spent: float, limit: float,  # noqa: ANN001
                     **_: Any) -> None:
    artefacts.upsert(
        session, task, "blocker", f"budget:{scope}:{task.id}",
        title=f"The {scope}'s money limit is reached",
        summary=f"${spent:.2f} spent of ${limit:.2f}",
        owner=_person(task, action="Raise the limit in the factory policy, or cancel the task"),
        source=("budget", _link(task)))


@artefacts.on("waiting_on")
def waiting_on(session, task, *, waiting_on, **_: Any) -> None:  # noqa: ANN001
    root = artefacts.root_of(session, task)
    for dep in waiting_on or []:
        if dep.status in MERGED or (dep.parent_id and dep.parent_id == root.id):
            continue    # merged, or a sibling step: the plan's order, not a blocker
        artefacts.upsert(
            session, task, "blocker", f"dep_unmerged:{dep.id}",
            title=f"Waits for “{dep.title}” to merge",
            owner=_system(dep, f"“{dep.title}” is {dep.status.replace('_', ' ')}"),
            source=(dep.title, _link(dep)))
    artefacts.reconcile(session, task)


@artefacts.on("plan_ready")
def plan_ready(session, task, *, plan, **_: Any) -> None:  # noqa: ANN001
    """A plan that changes an accepted ADR gets a draft of that change."""
    if plan is None:
        return
    decisions = (plan.structured or {}).get("decisions") or []
    for decision in decisions if isinstance(decisions, list) else []:
        if not isinstance(decision, dict) or not decision.get("adr"):
            continue
        adr = str(decision["adr"])[:100]
        why = str(decision.get("why") or "")
        artefacts.upsert(
            session, task, "adr", f"adr_change:{adr}:{task.id}",
            title=f"Draft: “{task.title}” changes {adr}", summary=why[:2000],
            body=(f"The plan of “{task.title}” (version {plan.version}) changes {adr}.\n\n"
                  f"{why}\n\nThe accepted {adr} stays as it is until a person changes it."),
            state="draft",
            owner=_person(task, action=f"Decide on the change to {adr} with the plan"),
            source=(f"plan, version {plan.version}", _link(task)))


@artefacts.on("review_findings")
def review_findings(session, task, *, findings, **_: Any) -> None:  # noqa: ANN001
    for finding in (findings or [])[:MAX_NUANCES]:
        if not isinstance(finding, dict):
            continue
        text = finding.get("title") or finding.get("message") or finding.get("body") or ""
        where = finding.get("path") or ""
        if where and finding.get("line"):
            where = f"{where}:{finding['line']}"
        label = "Celmis review" + (f", {where}" if where else "")
        _nuance(session, task, str(text),
                source=(label, str(finding.get("url") or "") or _link(task)))


@artefacts.on("merged")
def merged(session, task, **_: Any) -> None:  # noqa: ANN001
    _resolve_open(session, task, "run_failed", by="system")
    artefacts.reconcile(session, task)


@artefacts.on("deploy_seen")
def deploy_seen(session, task, *, deploy, **_: Any) -> None:  # noqa: ANN001
    deploy = deploy or {}
    environment = str(deploy.get("environment") or "production")[:100]
    state = str(deploy.get("state") or "").lower()
    key = f"deploy:{environment}"
    if state in DEPLOY_FAILED:
        sha = str(deploy.get("sha") or "")[:12]
        artefacts.upsert(
            session, task, "blocker", key,
            title=f"The deploy to {environment} failed",
            summary=f"{state} at {sha}" if sha else state,
            owner=_person(task, action=f"Look at the deploy to {environment}"),
            source=(f"deploy to {environment}", str(deploy.get("url") or "") or _link(task)))
    elif state in DEPLOY_DONE:
        artefacts.resolve(session, task, "blocker", key, by="system")


@artefacts.on("finished")
def finished(session, task, *, status: str, **_: Any) -> None:  # noqa: ANN001
    if status == "failed":
        artefacts.upsert(
            session, task, "blocker", f"run_failed:{task.id}",
            title=f"“{task.title}” failed", summary=(task.status_reason or "")[:2000],
            owner=_person(task, action="Retry the task, or cancel it"),
            source=("task", _link(task)))
    elif status == "cancelled":
        root = artefacts.root_of(session, task)
        for row in artefacts.of(session, root.id, kind="blocker", open_only=True):
            if task.id == root.id or row.step_id == task.id:
                artefacts.resolve(session, task, "blocker", row.dedup_key, by="cancelled")
    artefacts.reconcile(session, task)


# ─── checks: does an open blocker's cause still hold? ────────────────


def _task_named(session, root, row):  # noqa: ANN001,ANN202
    """The task a ``<prefix>:...:<task id>`` key ends with, or the artefact's own."""
    named = _get_task(session, _rest(row).split(":")[-1])
    return named if named is not None else _origin(session, root, row)


@artefacts.checks("run_failed")
def _run_failed_holds(session, root, row) -> bool:  # noqa: ANN001
    task = _get_task(session, _rest(row))
    return task is not None and task.status == "failed"


@artefacts.checks("budget")
def _budget_holds(session, root, row) -> bool:  # noqa: ANN001
    """The task the limit stopped is failed still; for a complex task's own
    limit, one of its steps the limit stopped is."""
    from src.db.models import FactoryTask
    from src.ee.factory.pipeline import OVER_LIMIT

    task = _task_named(session, root, row)
    if task is None:
        return False
    if task.status == "failed":
        return True
    return session.scalar(sa.select(FactoryTask.id).where(
        FactoryTask.parent_id == task.id, FactoryTask.status == "failed",
        FactoryTask.status_reason.contains(OVER_LIMIT)).limit(1)) is not None


@artefacts.checks("dep_unmerged")
def _dep_holds(session, root, row) -> bool:  # noqa: ANN001
    dep = _get_task(session, _rest(row))
    if dep is not None and dep.parent_id and dep.parent_id == root.id:
        return False    # a sibling step: the plan's order, shown on the steps
    return dep is not None and dep.status not in MERGED


@artefacts.checks("deploy")
def _deploy_holds(session, root, row) -> bool:  # noqa: ANN001
    """A failed deploy waits for a deploy that succeeds; cancelling the task drops it."""
    task = _origin(session, root, row)
    return task is not None and task.status != "cancelled"


@artefacts.checks("spec")
def _spec_blocker_holds(session, root, row) -> bool:  # noqa: ANN001
    """A blocker the spec names is settled at the spec gate: it holds until
    the spec is decided (approved, or the task ends)."""
    task = _get_task(session, _rest(row).split(":", 1)[0])
    return task is not None and task.status in ("specifying", "awaiting_spec_approval")


@artefacts.checks("question")
def _question_holds(session, root, row) -> bool:  # noqa: ANN001
    from src.ee.factory import pipeline

    task = _origin(session, root, row)
    if task is None or task.status != "clarifying":
        return False
    clarification_id = _rest(row)
    return not any((a.structured or {}).get("clarification_id") == clarification_id
                   for a in pipeline._artifacts(session, task.id, "answers"))


@artefacts.checks("policy")
def _policy_holds(session, root, row) -> bool:  # noqa: ANN001
    """Until the task runs again after the refusal, or ends."""
    from src.db.models import FactoryRun
    from src.ee.factory import pipeline
    from src.ee.factory.deploy import HELD_RULES

    where, _, rule = _rest(row).partition(":")
    run = session.get(FactoryRun, where)
    if run is None:  # refused before any run, or the merge refused: while the task waits
        task = _get_task(session, where)
        if task is not None and rule in HELD_RULES:     # while the task still says why
            return (task.status == "pr_open"
                    and (task.status_reason or "").startswith(HELD_RULES[rule]))
        return task is not None and task.status in ("failed", "pr_open")
    task = _get_task(session, run.task_id)
    if task is None or task.status in ("cancelled", *MERGED):
        return False
    since = pipeline._utc(run.created_at)
    return not any(r.id != run.id and pipeline._utc(r.created_at) > since
                   for r in pipeline._runs(session, task.id))


__all__ = ["DEPLOY_DONE", "DEPLOY_FAILED", "MERGED"]
