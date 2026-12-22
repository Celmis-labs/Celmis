# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Stopping the factory's work so that what it did is kept (design §9.4, §15.9, §16.7).

Three things stop work that is not finished, and each says why:

* **A person's access is taken away** (src/factory/access.py): the runs of
  the tasks they answer for are stopped (src/factory/stops.py), their own
  runners revoked.
* **The workspace's factory is switched off** by its owner or the
  superadmin (:func:`switch_off`, the "kill switch" of §9.4): every run of the
  workspace is stopped, and no task or run starts there until it is switched
  on again (:func:`refusal`). Kept in the workspace's policy document
  (``factory_policies.policy["stopped"]``: who and when); the instance-wide
  operator switch ``CELMIS_FACTORY_ENABLED`` is separate and stays.
* **The licence that grants the factory ends** (a trial after its 14 days):
  from :data:`ENDING_WINDOW_SECONDS` before the end every run is stopped and
  no run starts (:func:`refusal`), so the runners can still hand their work
  back while the runner routes are mounted; once it has ended, what is still
  live is cancelled and each task an agent was working on ends ``cancelled``
  with the reason (:func:`tick`). History stays readable. A trial paused by a
  clock set back (src/ee/factory/entitlement.py) is not ended: nothing is
  cancelled for it.

A stopped implementation hands back the series of what the agent wrote so
far, and :func:`on_run_finished` (a result hook, registered before the
pipeline's so the task's reason names the ref) turns it into bot commits and
pushes them to the attempt's ``refs/celmis/<key>-a<N>``, where no CI runs. No
branch and no pull request are made from it. A series that changes a
protected path (src/factory/patches.py) is not pushed: nobody approved it, so
it is kept on the task as a ``stopped_work`` artifact instead.

A run asked to stop that is not handed back within
:data:`~src.factory.stops.STOP_GRACE_SECONDS` is cancelled by :func:`tick`.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from src.factory import stops
from src.factory.states import RUN_HELD, RUN_LIVE, RunStatus, TaskStatus
from src.factory.transitions import transition

logger = logging.getLogger(__name__)

T, R = TaskStatus, RunStatus

#: The workspace policy key the switch is kept under.
POLICY_KEY = "stopped"
#: How long before the licence ends the runs are stopped, so their runners
#: can still hand the work back (the runner routes go with the licence).
ENDING_WINDOW_SECONDS = 15 * 60
#: How often the worker looks.
TICK_SECONDS = 30.0

SWITCHED_OFF = "the Software Factory is switched off in this workspace"
LICENCE_ENDING = "the Software Factory licence ends at {at}"
LICENCE_ENDED = "the Software Factory licence ended"
NOT_HANDED_BACK = "the runner did not hand the stopped run back in time"
#: Statuses in which an agent or Celmis's own step is at work: a task in one
#: of them when the licence has ended is cancelled. A task waiting for a
#: person, or with an open PR, is left as it is (history, nothing runs).
WORKING = (T.NEW, T.CLARIFYING, T.SPECIFYING, T.PLANNING, T.IMPLEMENTING, T.VERIFYING)

#: Set by :func:`tick` while the licence is within its ending window.
_ENDING: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(at: datetime | None) -> datetime | None:
    return at.replace(tzinfo=UTC) if at is not None and at.tzinfo is None else at


# ─── the workspace switch ────────────────────────────────────────────


def switched_off(session, workspace_id: str) -> dict[str, Any] | None:
    """``{"by", "at"}`` when the workspace's factory is switched off, else None."""
    from src.db.models import FactoryPolicy

    row = session.get(FactoryPolicy, workspace_id)
    value = (row.policy or {}).get(POLICY_KEY) if row is not None else None
    return dict(value) if isinstance(value, dict) else None


def _write_switch(session, workspace_id: str, value: dict | None, by: str) -> None:
    from src.db.models import FactoryPolicy

    row = session.get(FactoryPolicy, workspace_id, with_for_update=True)
    if row is None:
        row = FactoryPolicy(workspace_id=workspace_id, policy={})
        session.add(row)
    doc = dict(row.policy or {})
    if value is None:
        doc.pop(POLICY_KEY, None)
    else:
        doc[POLICY_KEY] = value
    # A new dict, so the JSON column is seen as changed.
    row.policy, row.updated_by, row.updated_at = doc, by, _now()
    session.flush()


def switch_off(session, workspace_id: str, *, by: str,
               now: datetime | None = None) -> tuple[bool, stops.Stopped]:
    """Switch the workspace's factory off and stop every run in it. Returns
    whether it was on, and what was stopped (src/factory/stops.py): the runs
    cancelled at once (nobody held them) and the runs asked to stop and hand
    their work back. Idempotent: switching off again stops what is live and
    changes nothing else. The caller commits, then calls ``stops.forget``."""
    now = now or _now()
    changed = switched_off(session, workspace_id) is None
    if changed:
        _write_switch(session, workspace_id, {"by": by, "at": now.isoformat()}, by)
    stopped = stops.request_stop(
        session, stops.live_runs(session, workspace_id=workspace_id),
        reason=SWITCHED_OFF, by=by, now=now)
    _cancel_new_tasks(session, workspace_id, SWITCHED_OFF, now)
    return changed, stopped


def switch_on(session, workspace_id: str, *, by: str) -> bool:
    """Switch the workspace's factory on again; True if it was off. The
    caller commits."""
    if switched_off(session, workspace_id) is None:
        return False
    _write_switch(session, workspace_id, None, by)
    return True


def refusal(session, workspace_id: str) -> str | None:
    """Why no task or run may start in ``workspace_id`` now, or None."""
    if _ENDING is not None:
        return _ENDING
    if switched_off(session, workspace_id) is not None:
        return SWITCHED_OFF
    return None


def refuse_run(session, task) -> bool:  # noqa: ANN001
    """For the pipeline, before it makes a run: when :func:`refusal` says no,
    the task ends ``cancelled`` with the reason (committed) and True is
    returned; otherwise False and nothing is written."""
    from src.db.models import FactoryTask

    reason = refusal(session, task.workspace_id)
    if reason is None:
        return False
    if transition(session, FactoryTask, task.id, expected=task.status, target=T.CANCELLED,
                  values={"status_reason": reason[:500]}):
        session.commit()
        logger.info("factory_task_not_run task=%s reason=%s", task.id, reason)
    else:
        session.rollback()
    return True


def _cancel_new_tasks(session, workspace_id: str | None, reason: str, now: datetime) -> list[str]:
    from src.db.models import FactoryTask

    query = sa.select(FactoryTask.id).where(FactoryTask.status == T.NEW.value)
    if workspace_id is not None:
        query = query.where(FactoryTask.workspace_id == workspace_id)
    done = []
    for task_id in list(session.scalars(query)):
        if transition(session, FactoryTask, task_id, expected=T.NEW.value, target=T.CANCELLED,
                      values={"status_reason": reason[:500]}, now=now):
            done.append(task_id)
    return done


# ─── what a stopped run hands back ───────────────────────────────────


def _artifact(session, task, kind: str, content: str, structured: dict) -> None:  # noqa: ANN001
    from src.db.models import FactoryArtifact

    latest = session.scalar(sa.select(sa.func.max(FactoryArtifact.version)).where(
        FactoryArtifact.task_id == task.id, FactoryArtifact.kind == kind)) or 0
    session.add(FactoryArtifact(
        id=str(uuid.uuid4()), workspace_id=task.workspace_id, task_id=task.id, kind=kind,
        version=latest + 1, content=content, structured=structured,
        sha256=hashlib.sha256(content.encode()).hexdigest(), author="celmis"))


def _evidence(session, run, title: str, outcome: str, detail: dict) -> None:  # noqa: ANN001
    from src.db.models import FactoryEvidence

    session.add(FactoryEvidence(id=str(uuid.uuid4()), workspace_id=run.workspace_id,
                                run_id=run.id, kind="stopped_work", title=title[:500],
                                outcome=outcome, source="harness", detail=detail))


def push_stopped_work(session, run) -> str:  # noqa: ANN001
    """Turn the series a stopped implementation handed back into bot commits
    and push them to the attempt's ``refs/celmis/…`` ref. Returns what
    happened, in words, for the run's and the task's reason ("" when the run
    handed back nothing). Commits. Done once per run."""
    from src.db.models import FactoryRun, FactoryTask
    from src.ee.factory import policy as policies
    from src.ee.factory.hosting import HostingError, get_hosting
    from src.ee.factory.pipeline import task_key
    from src.factory import clones, gitops, patches, run_files

    result = dict(run.result or {})
    if result.get("stopped_work") is not None:
        return str(result["stopped_work"].get("note") or "")
    items = [patches.PatchFile.model_validate(p) for p in result.get("patches") or []]
    items = [p for p in items if p.commits > 0]
    task = session.get(FactoryTask, run.task_id)
    if not items or task is None:
        return ""
    base = {r["slug"]: r["base_sha"] for r in (run.claim_spec or {}).get("repos", [])}
    key = task_key(task)
    ref = patches.attempt_ref(key, run.attempt)
    pol = policies.for_workspace(session, task.workspace_id)
    reason = stops.requested(run) or run.status_reason or "stopped"
    pushed: dict[str, dict[str, Any]] = {}
    held: dict[str, str] = {}
    failed: dict[str, str] = {}
    for patch in items:
        slug = patch.repo_slug
        if not gitops.is_wired():
            failed[slug] = "the factory's git is not installed in this process"
            continue
        try:
            data = run_files.read(run.id, f"patch/{slug}")
        except run_files.RunFileError as exc:
            failed[slug] = str(exc)
            continue
        if data is None or slug not in base:
            failed[slug] = "no series was uploaded"
            continue
        bare = clones.clone_dir(task.workspace_id, slug)
        try:
            shas = patches.build_commits(
                bare, base[slug], patch, data, run_id=run.id, task_key=key,
                agent_summary=f"Work stopped before it was finished: {reason}",
                policy_extra=pol.protected_paths)
        except patches.ProtectedChange:
            held[slug] = data.decode("utf-8", "replace")
            continue
        except (patches.PatchRefused, gitops.GitFailed, KeyError) as exc:
            failed[slug] = str(exc)[:300]
            continue
        try:
            remote = get_hosting().remote(task.workspace_id, slug)
            patches.push_commits(bare, remote.url, ref, shas[-1], remote.token,
                                 username=remote.username, schemes=remote.schemes)
        except (HostingError, patches.PushFailed, patches.RemoteRefused, patches.InvalidRef,
                gitops.GitFailed) as exc:
            failed[slug] = f"the push failed: {exc}"[:300]
            continue
        pushed[slug] = {"ref": ref, "head_sha": shas[-1], "commits": len(shas)}
    parts = []
    if pushed:
        parts.append(f"the work so far is on {ref}")
    if held:
        parts.append("the work on " + ", ".join(sorted(held)) + " changes protected paths and "
                     "was kept on the task, not pushed")
    if failed:
        parts.append("the work on " + ", ".join(sorted(failed)) + " could not be pushed")
    note = "; ".join(parts)
    if pushed:
        _evidence(session, run, f"The stopped run's work was pushed to {ref}", "passed", pushed)
    if held:
        _artifact(session, task, "stopped_work", "\n".join(held.values()),
                  {"run_id": run.id, "repos": sorted(held), "reason": "protected paths"})
    if failed:
        _evidence(session, run, "The stopped run's work could not be pushed", "failed", failed)
    result["stopped_work"] = {"note": note, "pushed": pushed, "held": sorted(held),
                              "failed": failed}
    run_reason = f"{reason}; {note}"[:500] if note else run.status_reason
    session.execute(sa.update(FactoryRun).where(FactoryRun.id == run.id)
                    .values(result=result, status_reason=run_reason)
                    .execution_options(synchronize_session=False))
    # The pipeline may already have ended the task with the run's old reason.
    if note and task.status == T.CANCELLED.value and reason in (task.status_reason or ""):
        session.execute(sa.update(FactoryTask).where(
            FactoryTask.id == task.id, FactoryTask.status == T.CANCELLED.value)
            .values(status_reason=f"{task.status_reason}; {note}"[:500])
            .execution_options(synchronize_session=False))
    session.commit()
    for slug in [p.repo_slug for p in items]:
        with contextlib.suppress(run_files.RunFileError, OSError):
            run_files.discard(run.id, f"patch/{slug}")
    logger.info("factory_stopped_work run=%s pushed=%s held=%s failed=%s", run.id,
                ",".join(sorted(pushed)), ",".join(sorted(held)), ",".join(sorted(failed)))
    return note


def on_run_finished(run_id: str, status: RunStatus) -> None:
    """runner_service's result hook: a stopped implementation's work is pushed."""
    from src.db.models import FactoryRun
    from src.ee.factory.pipeline import _session

    if RunStatus(status) is not R.CANCELLED:
        return
    with _session() as s:
        run = s.get(FactoryRun, run_id)
        if run is None or run.stage != "implement" or stops.requested(run) is None:
            return
        push_stopped_work(s, run)


def register_hooks() -> None:
    """Hear of each result (idempotent). Registered before the pipeline's, so
    the run's reason names the ref by the time the pipeline ends the task."""
    from src.ee.factory import runner_service

    hooks = runner_service._RESULT_HOOKS
    if on_run_finished not in hooks:
        hooks.insert(0, on_run_finished)


# ─── the licence's end, and runs not handed back ─────────────────────


def _finish_runs(session, run_ids: list[str], reason: str, now: datetime) -> list[str]:
    """Cancel live runs outright, revoking their MCP tokens and model keys."""
    from src.db.models import FactoryRun
    from src.factory import model_key, run_token

    done = [run_id for run_id in run_ids
            if transition(session, FactoryRun, run_id, expected=[s.value for s in RUN_LIVE],
                          target=R.CANCELLED, values={"status_reason": reason[:500]}, now=now)]
    tokens = run_token.revoke_run_tokens(session, done, by="factory:wind-down", now=now)
    session.commit()
    run_token.forget(tokens)
    model_key.forget_run_keys(done)
    return done


def _overdue(session, now: datetime) -> list[str]:
    from src.db.models import FactoryRun

    cutoff = now - timedelta(seconds=stops.STOP_GRACE_SECONDS)
    out = []
    for run in session.scalars(sa.select(FactoryRun).where(
            FactoryRun.status.in_([s.value for s in RUN_HELD]))):
        stop = (run.result or {}).get(stops.STOP_KEY) if isinstance(run.result, dict) else None
        if not isinstance(stop, dict):
            continue
        try:
            at = _aware(datetime.fromisoformat(str(stop.get("at"))))
        except ValueError:
            at = None
        if at is None or at <= cutoff:
            out.append(run.id)
    return out


def licence_state(rt: Any, now: datetime | None = None) -> tuple[str, datetime | None]:
    """``("live", end)`` while a key that grants the factory is in force (by
    date; a trial paused by the clock is still live here), ``("ended", None)``
    once every such key in the set has lapsed, ``("none", None)`` when none is
    or was in the set."""
    from src.ee.factory import entitlement

    now = now or _now()
    lic = rt.license
    if lic is not None and lic.factory_terms(now)[0]:
        return "live", _aware(lic.expires_for(entitlement.FEATURE))
    return ("ended" if entitlement.ends_of(rt) else "none"), None


def tick(session, rt: Any, *, now: datetime | None = None) -> dict[str, list[str]]:
    """One pass: the licence's end, new tasks in switched-off workspaces, and
    runs asked to stop that were not handed back in time. Returns what it
    did, by kind."""
    global _ENDING
    from src.db.models import FactoryTask

    now = now or _now()
    out: dict[str, list[str]] = {"asked": [], "cancelled": [], "tasks": []}
    state, end = licence_state(rt, now)
    if state == "live" and end is not None and end - now <= timedelta(
            seconds=ENDING_WINDOW_SECONDS):
        _ENDING = LICENCE_ENDING.format(at=end.isoformat().replace("+00:00", "Z"))
        stopped = stops.request_stop(session, stops.live_runs(session), reason=_ENDING,
                                     by="factory:licence", now=now)
        out["cancelled"] += stopped.cancelled
        out["asked"] += stopped.asked
        out["tasks"] += _cancel_new_tasks(session, None, _ENDING, now)
        session.commit()
        stops.forget(stopped)
    elif state == "ended":
        _ENDING = LICENCE_ENDED
        out["cancelled"] += _finish_runs(session, stops.live_runs(session), LICENCE_ENDED, now)
        for task_id in list(session.scalars(sa.select(FactoryTask.id).where(
                FactoryTask.status.in_([s.value for s in WORKING])))):
            task = session.get(FactoryTask, task_id)
            if task is not None and transition(
                    session, FactoryTask, task_id, expected=task.status, target=T.CANCELLED,
                    values={"status_reason": LICENCE_ENDED}, now=now):
                out["tasks"].append(task_id)
        session.commit()
    else:
        _ENDING = None
    from src.db.models import FactoryPolicy

    for ws in list(session.scalars(sa.select(FactoryPolicy.workspace_id))):
        if switched_off(session, ws) is not None:
            out["tasks"] += _cancel_new_tasks(session, ws, SWITCHED_OFF, now)
    session.commit()
    overdue = _overdue(session, now)
    if overdue:
        out["cancelled"] += _finish_runs(session, overdue, NOT_HANDED_BACK, now)
    return out


_WORKER: asyncio.Task | None = None


async def _run_forever(app: Any) -> None:
    from sqlalchemy.orm import Session

    from src.access.resolver import _sync_engine
    from src.ee import runtime

    def once() -> dict[str, list[str]]:
        with Session(_sync_engine()) as s:
            return tick(s, runtime(app))

    while True:
        try:
            done = await asyncio.to_thread(once)
            if any(done.values()):
                logger.info("factory_wind_down asked=%d cancelled=%d tasks=%d",
                            len(done["asked"]), len(done["cancelled"]), len(done["tasks"]))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the next pass tries again
            logger.warning("factory_wind_down_failed err=%s", type(exc).__name__)
        await asyncio.sleep(TICK_SECONDS)


def start_worker(app: Any) -> None:
    """Register the result hook and start the worker on the running loop
    (idempotent). Called with the factory on, before the pipeline's worker."""
    global _WORKER
    register_hooks()
    if _WORKER is not None and not _WORKER.done():
        return
    _WORKER = asyncio.get_running_loop().create_task(_run_forever(app), name="factory-wind-down")


def stop_worker() -> None:
    global _WORKER, _ENDING
    if _WORKER is not None and not _WORKER.done():
        _WORKER.cancel()
    _WORKER, _ENDING = None, None


__all__ = ["ENDING_WINDOW_SECONDS", "LICENCE_ENDED", "LICENCE_ENDING", "NOT_HANDED_BACK",
           "POLICY_KEY", "SWITCHED_OFF", "WORKING", "licence_state", "on_run_finished",
           "push_stopped_work", "refusal", "refuse_run", "register_hooks", "start_worker",
           "stop_worker", "switch_off", "switch_on", "switched_off", "tick"]
