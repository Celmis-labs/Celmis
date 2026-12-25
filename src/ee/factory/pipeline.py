# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory's working path (design §4, §17.7-§17.9, §18).

    task ─► CLARIFY run (questions wait for a person's answers) ─► PLAN run ─►
    plan gate (comments in one batch ─► the next PLAN run) ─► IMPLEMENT run ─►
    patches applied and pushed to refs/celmis/<key>-a<N> ─► diff gate ─► branch
    celmis/<key>-a<N> and PR ─► the Celmis review (advice from an LLM) ─► poll ─►
    merged

The clarify stage is the policy's ``clarify: auto`` (src/ee/factory/clarify.py).
A change of the task's text (a manual edit, :func:`edit_task`, or a member's
edit of its issue, src/ee/factory/tracker_changes.py) while its plan waits or
after the plan was approved sends the plan back (:func:`replan`): a live
implementation is cancelled with nothing pushed, and a new plan waits for
approval. A clarify or plan run made from text that changed since is not used
(:func:`_stale`); another run is made.

WHAT MOVES A TASK
-----------------
* :func:`tick` (the worker, every :data:`TICK_SECONDS`, and at once when
  :func:`kick` wakes it): starts each new manual task, and for each task at a
  stage looks at its latest run of that stage. A live run is left alone; a
  finished one decides what comes next (:func:`advance`).
* The result hook (:func:`on_run_finished`, registered with
  ``runner_service.on_result``): a plan that arrives becomes the plan artifact
  and the task waits for a person at once; a failed run gets its new attempt at
  once; an implementation wakes the worker, which applies it.
* A person, through src/ee/factory/gates.py: approves or rejects the plan,
  the protected paths of a series, and the diff.
* :func:`poll_factory_prs`, every :data:`POLL_MINUTES` minutes, whatever the
  repository's review mode: the PR's state in git is the authority once it is
  open (§17.7 items 1 and 2).

Every status change is one conditional UPDATE (src/factory/transitions.py).
The move into VERIFYING is also who does Celmis's own step: only the caller
whose UPDATE moved the task applies the patches or opens the PR, so two
replicas, or the worker and a person's click, never do it twice. That caller
holds the step (:class:`_Step`) by the task's ``updated_at``: it renews it
before each push, fetch and call to the provider, and every write it makes
is conditional on still holding it. A task left in VERIFYING untouched for
:data:`RESUME_AFTER_SECONDS` (above the timeouts of any one of those calls)
was left by a process that died; the worker takes the step over by one
conditional UPDATE of that time, and a slow first owner then finds the step
gone and stops. Opening the PR looks for an open PR of the branch first, so a
step taken up again after the PR was opened opens no second one.

A step that fails in a way nobody planned for ends the task with the reason
rather than leaving it working forever: a fetch that cannot run, a series
that cannot be read, a run that cannot be made fail the task; a PR that
cannot be opened waits at the diff gate for a person to try again. A task
whose code is still being fetched after :func:`_start_timeout` was left by a
process that died, and fails. Without a SafeGit in the process (this build
ships none; the product installs it, :func:`install_git`) a new task fails at
once, saying so.

WHAT A PERSON APPROVES
----------------------
Each gate names exactly what it shows by its sha256: the plan
(``plan_sha256`` of its text; the file boundary read from it is shown with
it), the protected paths of a series (an artifact whose content is the list,
the diff of those files from the series, and the approval tokens of
src/factory/patches.py), the diff (an artifact whose content is every changed
file by name and the diff read from the objects, each file's part cut on its
own). What is cut is named, and an approval of an artifact with a cut part
must name those files too. An approval of anything else is refused, so the
agent's own text cannot approve anything: it is the thing being approved, and
nothing it says reaches a gate. The routes are for a signed-in person with
factory access and the review or admin permission on every repository of the
task (design §9.4); a runner's token is not a person.

The diff gate is on unless the policy lifts it (Q17.2), and even then it
stays for a change that touched a protected path, a file outside the
approved plan, or a repository that does not pass the secrets check
(§17.9 item 2) at that moment.

ATTEMPTS AND COST (§17.7 item 6, Q17.9)
---------------------------------------
A run that ends in error, an implementation whose patches do not apply, and
checks that fail are a failed attempt. The task makes a new run of the same
stage until ``max_attempts`` attempts of the task failed, then it fails, and
says what each of the last ones failed on (:func:`what_failed`). An
implementation that stopped at its run budget and handed back new work is a
continuation, not a failed attempt (:func:`continuations`): the next run goes
on from that work, and only the task's money limit bounds them. A
run that goes stale (its runner stopped answering) is the machine's failure,
not an attempt: the run is made again, and after :data:`MAX_STALE` of them the
task fails. So is a run that ended because the model provider could not be
reached or was down: the next waits a while, longer each time
(:func:`_unreachable_wait`), and after :data:`MAX_UNREACHABLE` of them in a
row the task fails, saying so. A check this place cannot run (its program is not installed)
fails nothing: the diff waits for a person, told so. No run is
made that could take the task's spending past ``run_budget_usd *
task_cost_multiple``. Both are policy (src/ee/factory/policy.py), and both
count from the task's latest start (its ``base`` artifact), so a task started
again has its attempts and its budget again.

A run's files (src/factory/run_files.py) go when nothing needs them: its
bundles once it is over, its series once it became commits or failed
(:func:`tidy_run_files`, every pass of the worker).

CHECKS RUN BY THE SYSTEM (§4.3, §17.8 item 5, D9)
-------------------------------------------------
Once the series is commits on ``refs/celmis/<key>-a<N>`` and its diff is
written, the plan's ``## Verify`` commands (:func:`plan_checks`), the policy's
``verify_commands`` and its ``hidden_checks`` run on that commit: a VERIFY run
whose bundle holds the applied commit (``clones.mark_applied``), worked by the
server runner in a checks container that is offline but for the install step
(src/factory/checks.py). The task waits in VERIFYING for it; the worker takes
the step up when it ends (:func:`_after_checks`). Each command is one evidence
row of the VERIFY run. All passed: the diff gate or the PR, as before, and the
PR body names the checks that passed. Anything else is a failed attempt: the
task goes back to IMPLEMENTING, and the next implementation's prompt says what
failed, a hidden check only as "a hidden check failed" (:func:`_checks_note`).

ON A PERSON'S OWN MACHINE (§18, "Start on my machine")
-----------------------------------------------------
A person with factory access, the review permission on every repository of
the task and a live runner of their own for all of them chooses
(:func:`set_placement`, ``POST /api/factory/tasks/{id}/placement``) that the
task's next runs work on their machine. Every clarify, plan and
implementation run made after that is LOCAL: ``started_by_user_id`` is that
person, only their own runners take it (src/ee/factory/runner_service.py),
the engine is one their runner offers that runs on their own subscription,
and the claim carries the repository's remote with no credential in it,
the branch to push (an implementation's), user settings only, the run's own
MCP token, and no model key, no endpoint and no git token. A run no runner
took yet is made again in the new place; one under way finishes where it
is. One person holds at most one run on their own subscription at a time: a
second task is refused while a run of another is live, and the database
holds one active such run per person. The checks run by the system (VERIFY)
stay the server's.

A local implementation pushes its branch ``celmis/<key>-a<N>`` itself and
reports the commit (``LocalResult``). Nothing it says is believed
(:func:`_take_pushed`): the API's own git fetches that branch, which must be
at exactly that commit, one commit whose only parent is the base; anything
else is a failed attempt. Then the diff, the checks on that commit and the
gate as for a server run, and the PR is opened from that branch, which is
read again first and not pushed (it must still be at the reviewed commit).
Its protected paths are already on the remote, so they cannot wait before a
push: the diff gate holds them whatever the policy says, and names them. A
local run that ends in error is a failed attempt; one cancelled on the
laptop (not confirmed there) cancels the task with its reason.

A task starts from the page or from a tracker (src/ee/factory/triggers.py,
``triggers.STARTABLE_SOURCES``); a polled or held-back one waits in
needs_triage or awaiting_task_approval until a member accepts it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from src.ee.factory import deploy, runner_service
from src.ee.factory import evidence as run_evidence
from src.ee.factory import policy as policies
from src.ee.factory.hosting import HostingError, RemoteRepo, get_hosting, printable
from src.factory import clones, gitops, patches, run_files
from src.factory.protocol import (
    MAX_LONG_TEXT,
    MAX_PLAN_COMMENTS,
    MAX_PREVIOUS_WORK,
    MAX_SHORT,
    MAX_TEXT,
    PLAN_FORMAT,
    Placement,
    PushedBranch,
    Stage,
    plan_sha256,
)
from src.factory.states import RUN_LIVE, RunStatus, TaskStatus
from src.factory.transitions import transition

logger = logging.getLogger(__name__)

T, R = TaskStatus, RunStatus

#: The worker looks at the tasks this often, and at once when kicked.
TICK_SECONDS = 30.0
#: How often the PRs of open tasks are read (``CELMIS_FACTORY_PR_POLL_MINUTES``).
POLL_MINUTES = 5
_ENV_POLL = "CELMIS_FACTORY_PR_POLL_MINUTES"
_ENV_DISABLE = "CELMIS_DISABLE_FACTORY_PIPELINE"
#: A task in VERIFYING untouched this long was left by a process that died:
#: above any one push (a push and an ls-remote, src/factory/patches.py) and
#: any one fetch or diff of src/factory/clones.py, each of which the step
#: renews before it starts.
RESUME_AFTER_SECONDS = 3600
#: A task taken up again this often in VERIFYING fails: what kills the process
#: will kill it again.
MAX_RESUMES = 3
#: Files of a run that never became a row are removed after this long.
ORPHAN_FILES_SECONDS = 3600
#: A cancelled task's PR is still read for this long (it may yet be merged).
CANCELLED_PR_DAYS = 30
#: Tasks one pass looks at, per status.
BATCH = 100

PR_CLOSED = "the pull request was closed without a merge"
NO_GIT = ("the factory's git (SafeGit) is not installed in this process, so the code cannot "
          "be fetched")
#: What the plan's file boundary is read from; the plan stage's prompt asks
#: for it (src.factory.protocol.PLAN_FORMAT, imported above).

_FILES_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*files\s*#*\s*$", re.I)
_VERIFY_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*verify\s*#*\s*$", re.I)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
_BULLET = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
_PATH = re.compile(r"[A-Za-z0-9._*?\[\]/-]{1,300}")
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MAX_PATHS = 500


class GateRefused(Exception):
    """A person's decision that cannot be taken, with the HTTP status."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ─── small reads ─────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(UTC)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def task_key(task) -> str:  # noqa: ANN001
    """The tracker key when it can name a ref, else ``T-<first 8 of the id>``."""
    key = (task.external_key or "").strip()
    return key if _KEY.fullmatch(key) else f"T-{task.id[:8]}"


def broad(path: str) -> bool:
    """A glob whose first component is a wildcard (``**``, ``*``, ``*.py``):
    one that reaches across the whole repository. The agent's plan cannot set
    one; a person may, by naming it in the approval."""
    first = path.split("/", 1)[0]
    return any(ch in first for ch in "*?[")


def plan_paths(plan: str) -> list[str]:
    """The file boundary a plan names under its ``## Files`` heading
    (:data:`PLAN_FORMAT`), without the globs that reach across the whole
    repository (:func:`broad`)."""
    out: list[str] = []
    inside = False
    for line in (plan or "").splitlines():
        if _FILES_HEADING.match(line):
            inside = True
            continue
        if inside and _HEADING.match(line):
            inside = False
        if not inside:
            continue
        m = _BULLET.match(line)
        if not m:
            continue
        item = m[1].strip().strip("`").strip()
        item = item.split()[0].strip("`") if item else ""
        if check_path(item) and not broad(item) and item not in out:
            out.append(item)
    return out[:MAX_PATHS]


def plan_checks(plan: str) -> list[str]:
    """The commands a plan names under its ``## Verify`` heading (:data:`PLAN_FORMAT`)."""
    out: list[str] = []
    inside = False
    for line in (plan or "").splitlines():
        if _VERIFY_HEADING.match(line):
            inside = True
            continue
        if inside and _HEADING.match(line):
            inside = False
        m = _BULLET.match(line) if inside else None
        if not m:
            continue
        command = m[1].strip()
        if len(command) > 1 and command[0] == command[-1] == "`":
            command = command.strip("`").strip()
        if command and len(command) <= MAX_SHORT and command not in out:
            out.append(command)
    return out[:policies.MAX_VERIFY_COMMANDS]


def check_path(path: str) -> bool:
    """A relative path or glob inside the repository."""
    return bool(isinstance(path, str) and _PATH.fullmatch(path) and not path.startswith("/")
                and ".." not in path.split("/") and "//" not in path)


def _artifacts(session, task_id: str, kind: str) -> list:
    from src.db.models import FactoryArtifact

    return list(session.scalars(sa.select(FactoryArtifact).where(
        FactoryArtifact.task_id == task_id, FactoryArtifact.kind == kind)
        .order_by(FactoryArtifact.version)))


def _latest_artifact(session, task_id: str, kind: str):  # noqa: ANN202
    found = _artifacts(session, task_id, kind)
    return found[-1] if found else None


def _artifact_for_run(session, task_id: str, kind: str, run_id: str):  # noqa: ANN202
    for a in reversed(_artifacts(session, task_id, kind)):
        if (a.structured or {}).get("run_id") == run_id:
            return a
    return None


def _add_artifact(session, task, kind: str, content: str, structured: dict, author: str,
                  sha256: str | None = None):  # noqa: ANN202
    from src.db.models import FactoryArtifact

    clean = printable(content)
    if clean != content:
        content, sha256 = clean, None
    structured = printable(structured)
    latest = _latest_artifact(session, task.id, kind)
    row = FactoryArtifact(id=str(uuid.uuid4()), workspace_id=task.workspace_id, task_id=task.id,
                          kind=kind, version=(latest.version + 1) if latest else 1,
                          content=content, structured=structured,
                          sha256=sha256 or _sha256(content), author=author)
    session.add(row)
    session.flush()
    return row


def _runs(session, task_id: str, stage: str | None = None) -> list:
    from src.db.models import FactoryRun

    query = sa.select(FactoryRun).where(FactoryRun.task_id == task_id)
    if stage is not None:
        query = query.where(FactoryRun.stage == stage)
    return list(session.scalars(query.order_by(FactoryRun.attempt, FactoryRun.created_at)))


def _approval(session, task_id: str, gate: str, artifact_id: str):  # noqa: ANN202
    from src.db.models import FactoryApproval

    return session.scalar(sa.select(FactoryApproval).where(
        FactoryApproval.task_id == task_id, FactoryApproval.gate == gate,
        FactoryApproval.artifact_id == artifact_id, FactoryApproval.decision == "approved"))


def _patch_evidence(session, run_id: str):  # noqa: ANN202
    from src.db.models import FactoryEvidence

    return session.scalar(sa.select(FactoryEvidence).where(
        FactoryEvidence.run_id == run_id, FactoryEvidence.kind == "patches")
        .order_by(FactoryEvidence.created_at.desc()))


def _evidence(session, run, kind: str, title: str, outcome: str, source: str,
              detail: dict) -> None:
    from src.db.models import FactoryEvidence

    session.add(FactoryEvidence(id=str(uuid.uuid4()), workspace_id=run.workspace_id,
                                run_id=run.id, kind=kind, title=printable(title[:500]),
                                outcome=outcome, source=source, detail=printable(detail)))


def _base_row(session, task):  # noqa: ANN001,ANN202
    return _latest_artifact(session, task.id, "base")


def _this_start(session, task) -> list:  # noqa: ANN001
    """The task's runs since its latest start: what its attempts and its
    spending count (a task started again has both again)."""
    row = _base_row(session, task)
    first = dict((row.structured or {}).get("first_attempt") or {}) if row is not None else {}
    return [r for r in _runs(session, task.id) if r.attempt >= int(first.get(r.stage, 1))]


#: Runs of one start whose runner stopped answering, after which the task
#: fails: a stale run is the machine's failure, not the agent's, so it is not
#: one of the task's attempts, but a machine that keeps dying ends the task.
MAX_STALE = 3


def _stale_runs(session, task) -> list:  # noqa: ANN001
    return [r for r in _this_start(session, task) if r.status == R.STALE.value]


#: Runs in a row of one start that ended because the model provider could not
#: be reached, after which the task fails: an outage outlasting the waits
#: between them (about two hours) is a person's to look at.
MAX_UNREACHABLE = 8


def _unreachable(run) -> bool:  # noqa: ANN001
    from src.factory.model_key import provider_unreachable

    return run.status == R.ERROR.value and provider_unreachable(run.status_reason or "")


def _unreachable_in_a_row(session, task) -> list:  # noqa: ANN001
    """This start's latest runs that ended because the model provider could
    not be reached, oldest first; empty when the latest did not."""
    out = []
    for run in reversed(_this_start(session, task)):
        if not _unreachable(run):
            break
        out.append(run)
    return out[::-1]


def _unreachable_wait(n: int) -> float:
    """Seconds the next run waits after the ``n``-th run in a row the model
    provider could not be reached on: 1, 2, 4 … minutes, at most 30."""
    return float(min(60 * 2 ** max(n - 1, 0), 1800))


def _baseline_runs(session, task) -> set[str]:  # noqa: ANN001
    """The VERIFY runs that ran failed checks again on the base of a change."""
    return {str(d.structured["baseline_run_id"]) for d in _artifacts(session, task.id, "diff")
            if (d.structured or {}).get("baseline_run_id")}


def _failed_runs(session, task) -> list:  # noqa: ANN001
    """The attempts of this start that failed: a run that errored, an
    implementation that did not apply, checks that failed. A stale run is
    not one (:data:`MAX_STALE`), nor checks that could not run."""
    failed = []
    baselines = _baseline_runs(session, task)
    going_on = set(continuations(session, task))
    for run in _this_start(session, task):
        if run.id in baselines:
            continue        # the checks on the base: what they find is not the agent's
        if run.id in going_on:
            continue        # stopped at its budget with work the next run goes on from
        if _unreachable(run):
            continue        # the model provider was down: the machine's failure
        if run.status == R.ERROR.value:
            failed.append(run)
        elif run.status == R.COMPLETE.value and run.stage == Stage.IMPLEMENT.value:
            ev = _patch_evidence(session, run.id)
            if ev is not None and ev.outcome == "failed":
                failed.append(run)
        elif run.status == R.COMPLETE.value and run.stage == Stage.VERIFY.value and any(
                c.get("outcome") == "failed" for c in (run.result or {}).get("checks") or []):
            failed.append(run)
    return failed


def _series_hashes(run) -> tuple[str, ...]:  # noqa: ANN001
    return tuple(sorted(str(p.get("sha256") or "") for p in (run.result or {}).get("patches") or []
                        if isinstance(p, dict)))


def continuations(session, task) -> list:  # noqa: ANN001
    """The implementations of this start that stopped at their run budget and
    handed back work other than what they were handed: the next run goes on
    from it (previous_work), so none is a failed attempt. The task's money
    limit bounds how many there are; one that wrote nothing new is a failure."""
    from src.factory.model_key import budget_refused

    out, before = [], ()
    for run in _this_start(session, task):
        if run.stage != Stage.IMPLEMENT.value:
            continue
        hashes = _series_hashes(run)
        if (run.status == R.ERROR.value and budget_refused(run.status_reason or "")
                and hashes and hashes != before):
            out.append(run.id)
        before = hashes
    return out


def what_failed(session, run) -> str:  # noqa: ANN001
    """What went wrong in one failed attempt, in a line: the checks that
    failed, why the series did not become commits, or why the run ended."""
    checks = [str(c.get("command") or "") for c in (run.result or {}).get("checks") or []
              if isinstance(c, dict) and c.get("outcome") == "failed"]
    if run.status == R.COMPLETE.value and checks:
        return "checks failed: " + ", ".join(checks)[:300]
    if run.status == R.COMPLETE.value and run.stage == Stage.IMPLEMENT.value:
        ev = _patch_evidence(session, run.id)
        reason = str(((ev.detail or {}) if ev is not None else {}).get("reason") or "")
        if reason:
            return f"the series did not become commits: {reason[:300]}"
    why = run.status_reason or str((run.result or {}).get("summary") or "") or run.status
    return why[:300]


#: How many failed attempts the reason a task failed names, latest last.
NAMED_FAILURES = 3


def _spent(session, task) -> float:  # noqa: ANN001
    """What this start spent of money the task's limit holds: a run on a
    person's own subscription spends none (its CLI's figure is an estimate)."""
    return float(sum(float(r.spent_usd or 0) for r in _this_start(session, task)
                     if r.model_source != "subscription"))


def _parent(session, task):  # noqa: ANN001,ANN202
    from src.db.models import FactoryTask

    return session.get(FactoryTask, task.parent_id) if task.parent_id else None


def tree_spent(session, task) -> float:  # noqa: ANN001
    """What a complex task and its steps spent since its latest start, of
    money its limit holds: every run of a step counts, a step started again
    included, since the steps share the complex task's limit."""
    from src.db.models import FactoryRun, FactoryTask

    base = _base_row(session, task)
    since = _utc(base.created_at) if base is not None and base.created_at is not None else None
    steps = sa.select(FactoryTask.id).where(FactoryTask.parent_id == task.id)
    rows = session.execute(sa.select(FactoryRun.spent_usd, FactoryRun.created_at).where(
        FactoryRun.task_id.in_(steps), FactoryRun.model_source != "subscription"))
    return _spent(session, task) + sum(
        float(spent or 0) for spent, at in rows
        if since is None or at is None or _utc(at) >= since)


def _move(session, task, expected, target, reason: str = "", *,  # noqa: ANN001
          step: _Step | None = None) -> bool:
    from src.db.models import FactoryTask

    moved = transition(session, FactoryTask, task.id, expected=expected, target=target,
                       values={"status_reason": printable(reason[:500])},
                       where=step.where() if step is not None else ())
    if moved:
        session.flush()
        session.refresh(task)
    return moved


def _emit(session, event: str, task, **data: Any) -> None:  # noqa: ANN001
    """Tell the artefact rules (src/ee/factory/artefacts.py) what happened,
    and keep what they wrote. Never raises: an artefact never stops a task."""
    from src.ee.factory import artefacts

    try:
        artefacts.emit(session, event, task, **printable(data))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.warning("factory_artefact_emit_failed event=%s task=%s", event, task.id,
                       exc_info=True)


def _fail(session, task, reason: str, *, expected=None, step: _Step | None = None) -> bool:  # noqa: ANN001
    """The task fails with ``reason``, from whatever unfinished status it is
    in (``expected``), and, inside a step, only while it holds the step."""
    current = expected or task.status
    moved = _move(session, task, current, T.FAILED, reason, step=step)
    if moved:
        logger.warning("factory_task_failed task=%s reason=%s", task.id, reason)
        session.commit()
        _emit(session, "finished", task, status=T.FAILED.value)
    else:
        session.rollback()
    return moved


def _still(session, task, status: TaskStatus) -> bool:  # noqa: ANN001
    """Whether ``task`` is still in ``status``, asked as an UPDATE of its time
    in the caller's transaction: a write that goes with it stands only while
    the task did not move on, and holds the row until the caller commits."""
    from src.db.models import FactoryTask

    return session.execute(
        sa.update(FactoryTask).where(FactoryTask.id == task.id,
                                     FactoryTask.status == status.value)
        .values(updated_at=_now()).execution_options(synchronize_session=False)).rowcount == 1


class _StepLost(Exception):
    """Another caller took over the task's step in VERIFYING."""


class _Step:
    """Who does Celmis's own step of a task in VERIFYING (applying, pushing,
    opening the PR): the caller whose conditional UPDATE last wrote the task's
    ``updated_at``. :meth:`touch` renews it before each call that can take
    long; every write of the step is conditional on :meth:`where`."""

    def __init__(self, task_id: str, at: datetime) -> None:
        self.task_id, self.at = task_id, at

    @classmethod
    def take(cls, session, task) -> _Step:  # noqa: ANN001
        """Right after the caller's own move of ``task`` into VERIFYING."""
        from src.db.models import FactoryTask

        at = _now()
        session.execute(sa.update(FactoryTask).where(
            FactoryTask.id == task.id, FactoryTask.status == T.VERIFYING.value)
            .values(updated_at=at).execution_options(synchronize_session=False))
        session.commit()
        return cls(task.id, at)

    def where(self) -> list:
        from src.db.models import FactoryTask

        return [FactoryTask.updated_at == self.at]

    def touch(self, session) -> None:  # noqa: ANN001
        from src.db.models import FactoryTask

        session.commit()
        at = _now()
        held = session.execute(sa.update(FactoryTask).where(
            FactoryTask.id == self.task_id, FactoryTask.status == T.VERIFYING.value,
            FactoryTask.updated_at == self.at)
            .values(updated_at=at).execution_options(synchronize_session=False)).rowcount == 1
        if not held:
            session.rollback()
            raise _StepLost(self.task_id)
        session.commit()
        self.at = at


def _audit(action: str, task, *, actor: str, actor_id: str | None = None, ip: str | None = None,
           detail: dict | None = None) -> None:
    try:
        from src.security import audit

        audit.record_action(action=action, actor=actor, actor_id=actor_id,
                            workspace_id=task.workspace_id, target=f"task:{task.id}", ip=ip,
                            detail=printable(detail or {}))
    except Exception:  # noqa: BLE001 — the decision stands; the audit must not undo it
        logger.warning("factory_pipeline_audit_failed action=%s", action, exc_info=True)


def _older_than(at: datetime | None, seconds: float, now: datetime | None = None) -> bool:
    if at is None:
        return True
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return at < (now or _now()) - timedelta(seconds=seconds)


# ─── the base and the runs ───────────────────────────────────────────


def _fragments(session, task) -> list[dict]:  # noqa: ANN001
    """The task's text as the claim carries it: the brief a member typed (or
    the members' text of its issue), and each set of answers a person posted
    to the clarify run's questions (src/ee/factory/clarify.py). Nothing the
    agent wrote is among them. A person's comments on a plan go with the next
    plan run only (:func:`_plan_extra`)."""
    out: list[dict] = []
    brief = _latest_artifact(session, task.id, "brief")
    if brief is not None and brief.content.strip():
        out.append({"kind": "description", "text": brief.content[:MAX_TEXT], "trusted": True})
    for row in _artifacts(session, task.id, "answers"):
        if row.author.startswith("user:") and row.content.strip():
            out.append({"kind": "answer", "text": row.content[:MAX_TEXT], "trusted": True})
    return out[:200]


def _snapshot(task, fragments: list[dict]) -> str:  # noqa: ANN001
    """The tracker's snapshot hash, or for a task typed in Celmis the hash of
    its title and text: what an approval is made on."""
    stored = (task.snapshot_hash or "").strip()
    if re.fullmatch(r"[0-9a-f]{64}", stored):
        return stored
    return _sha256(json.dumps([task.title, [f["text"] for f in fragments]], ensure_ascii=False))


def _base(session, task) -> dict[str, dict[str, str]]:  # noqa: ANN001
    """``{slug: {"base_sha", "branch"}}`` the task is built on: its ``base``
    artifact, made by :func:`start_task`."""
    row = _base_row(session, task)
    return dict((row.structured or {}).get("repos") or {}) if row is not None else {}


def _bundle_spec(task, run_id: str, base: dict[str, dict[str, str]],  # noqa: ANN001
                 heads: dict[str, str] | None = None,
                 refs: dict[str, str] | None = None) -> list[dict]:
    """Bundle each repository's base for ``run_id`` and say where the runner
    gets it; with ``heads``, the commit the factory applied instead (a VERIFY
    run's), for each repository it names."""
    repos = []
    for slug in task.repo_slugs or []:
        info = base.get(slug)
        if not info:
            raise clones.CloneError(f"no base recorded for {slug}")
        path = clones.clone_dir(task.workspace_id, slug)
        sha = (heads or {}).get(slug)
        if sha:
            ref = clones.mark_applied(path, task.id, sha)
        else:
            ref, sha = clones.base_ref(task.id), info["base_sha"]
        if clones.commit_of(path, ref) != sha:
            raise clones.CloneError(f"the factory's clone of {slug} no longer holds {sha}")
        run_files.put_with(run_id, f"bundle/{slug}",
                           lambda dest, path=path, ref=ref: clones.bundle(path, ref, dest))
        repos.append({"slug": slug, "base_sha": sha,
                      "base_ref": (refs or {}).get(slug) or info.get("branch") or None,
                      "bundle_url": run_files.bundle_route(run_id, slug)})
    return repos


def _remote_spec(task, base: dict[str, dict[str, str]],  # noqa: ANN001
                 heads: dict[str, str] | None = None,
                 refs: dict[str, str] | None = None) -> list[dict]:
    """Each repository's base for a LOCAL run: the remote the developer's own
    git reaches, with no credential in it (the claim's contract refuses one
    that has), never a bundle and never a token."""
    hosting = get_hosting()
    repos = []
    for slug in task.repo_slugs or []:
        info = base.get(slug)
        if not info:
            raise clones.CloneError(f"no base recorded for {slug}")
        try:
            url = hosting.remote(task.workspace_id, slug).companion_url
        except HostingError as exc:
            raise ValueError(f"{slug}: {exc}") from None
        repos.append({"slug": slug, "base_sha": (heads or {}).get(slug) or info["base_sha"],
                      "base_ref": (refs or {}).get(slug) or info.get("branch") or None,
                      "remote_url": url})
    return repos


def _make_run(session, task, stage: Stage, pol: policies.Policy, extra: dict[str, Any],  # noqa: ANN202
              expected: TaskStatus, *, run_id: str | None = None,
              heads: dict[str, str] | None = None):
    """A pending run of ``stage`` for ``task``, its claim checked against the
    contract, made only while the task is still in ``expected``: a server run
    with its bundles written, or, for a task a person chose to run on their
    own machine (:func:`placement_of`), a local run of theirs on the remote
    with no bundle. A VERIFY run is always the server's. None when another
    live run of the task won the race (one live run per task is a unique
    index) or the task moved on. Raises ValueError when the run would not
    make a valid claim, CloneError when its base cannot be bundled. Commits."""
    from src.db.models import FactoryRun

    if not task.repo_slugs:
        raise ValueError("the task names no repository")

    attempt = max((r.attempt for r in _runs(session, task.id, stage.value)), default=0) + 1
    run_id = run_id or str(uuid.uuid4())
    local = placement_of(session, task) if stage in LOCAL_STAGES else None
    extra = dict(extra)
    # A rework (:func:`request_changes`) builds on the PR's head, on its branch.
    rework_branch = str(extra.pop("rework_branch", "") or "")
    heads = heads or extra.pop("rework_heads", None)
    extra.pop("rework_heads", None)
    refs = {slug: rework_branch for slug in heads or {}} if rework_branch else None
    if local is not None:
        # A companion may speak an older protocol; the developer's own
        # machine starts again, as before.
        extra.pop("previous_work", None)
    if pol.language and "language" not in extra:
        extra["language"] = pol.language
    try:
        base = _base(session, task)
        fragments = _fragments(session, task)
        if local is not None:
            # The checks run by the system are the server's (VERIFY), never
            # the companion's: a local claim carries no verify commands.
            spec: dict[str, Any] = {"repos": _remote_spec(task, base, heads, refs),
                                    "fragments": fragments,
                                    "deadline_seconds": pol.deadline_seconds,
                                    "setting_sources": ["user"], **extra}
        else:
            spec = {"repos": _bundle_spec(task, run_id, base, heads, refs),
                    "fragments": fragments, "deadline_seconds": pol.deadline_seconds, **extra}
            if pol.verify_commands:
                spec.setdefault("verify_commands", list(pol.verify_commands))
        branch = ""
        if stage is Stage.IMPLEMENT:
            branch = rework_branch or patches.attempt_ref(task_key(task), attempt, as_branch=True)
        run = FactoryRun(id=run_id, workspace_id=task.workspace_id, task_id=task.id,
                         stage=stage.value, attempt=attempt,
                         placement=(Placement.LOCAL if local else Placement.SERVER).value,
                         engine=local["engine"] if local else pol.engine,
                         model_source=local["model_source"] if local else pol.model_source,
                         started_by_user_id=local["user_id"] if local else None,
                         status=R.PENDING.value, repo_slugs=list(task.repo_slugs or []),
                         claim_spec=spec, budget_usd=pol.run_budget_usd, branch=branch)
        runner_service.build_claim(run, task, "x" * 32)
    except BaseException:
        run_files.remove(run_id)
        raise
    session.add(run)
    try:
        if not _still(session, task, expected):
            session.rollback()
            run_files.remove(run_id)
            return None
        session.commit()
    except sa.exc.IntegrityError:
        session.rollback()
        run_files.remove(run_id)
        return None
    logger.info("factory_run_made task=%s run=%s stage=%s attempt=%d", task.id, run_id,
                stage.value, attempt)
    return run


def _next_run(session, task, stage: Stage, extra: dict[str, Any]) -> None:  # noqa: ANN001
    """Make the next run of ``stage``, unless the attempts or the cost limit
    say the task has failed, or it cannot be made (the task fails, with why)."""
    from src.ee.factory import winddown

    if winddown.refuse_run(session, task):
        return      # switched off in the workspace, or the licence ends: cancelled, with why
    expected = TaskStatus(task.status)
    pol = policies.for_task(session, task)
    stale = _stale_runs(session, task)
    if len(stale) >= MAX_STALE:
        _fail(session, task, f"the runner stopped answering on {len(stale)} runs; the last "
                             f"({stale[-1].stage} attempt {stale[-1].attempt}): "
                             f"{stale[-1].status_reason or 'no heartbeat'}", expected=expected)
        return
    down = _unreachable_in_a_row(session, task)
    if len(down) >= MAX_UNREACHABLE:
        took = (_utc(down[-1].finished_at or _now()) - _utc(down[0].created_at or _now()))
        _fail(session, task, f"the model provider could not be reached on {len(down)} runs in a "
                             f"row, over {int(took.total_seconds() // 60)} minutes; the last "
                             f"({down[-1].stage} attempt {down[-1].attempt}): "
                             f"{down[-1].status_reason}", expected=expected)
        return
    failed = _failed_runs(session, task)
    if len(failed) >= pol.max_attempts:
        named = "; ".join(f"{r.stage} attempt {r.attempt}: {what_failed(session, r)}"
                          for r in failed[-NAMED_FAILURES:])
        _fail(session, task, f"{len(failed)} of {pol.max_attempts} attempts failed: {named}",
              expected=expected)
        return
    stuck = _stuck(session, task) if stage is Stage.IMPLEMENT else None
    if stuck is not None:
        _fail(session, task, stuck, expected=expected)
        return
    base_row = _base_row(session, task)
    if base_row is not None and (base_row.structured or {}).get(
            "task_cost_limit_usd") != pol.task_cost_limit_usd:
        # The limit this start's spending is held to, for the task's page.
        base_row.structured = {**(base_row.structured or {}),
                               "task_cost_limit_usd": pol.task_cost_limit_usd}
    spent = _spent(session, task)
    # A run on a person's own subscription spends nothing of the task's money
    # (its estimate is reported apart): it is held to no run budget here.
    local = placement_of(session, task) if stage in LOCAL_STAGES else None
    budget = (0.0 if local is not None and local.get("model_source") == "subscription"
              else pol.run_budget_usd)
    if spent + budget > pol.task_cost_limit_usd + 1e-9:
        _emit(session, "budget_exhausted", task, scope="task", spent=spent,
              limit=pol.task_cost_limit_usd)
        _fail(session, task, f"the task has spent ${spent:.2f} of its ${pol.task_cost_limit_usd:.2f}"
                             f" {OVER_LIMIT}", expected=expected)
        return
    parent = _parent(session, task)
    if parent is not None:
        together = tree_spent(session, parent)
        if together + budget > pol.task_cost_limit_usd + 1e-9:
            # A complex task's limit holds it and its steps together; its
            # blocker holds while a step it stopped is failed.
            _emit(session, "budget_exhausted", parent, scope="complex task", spent=together,
                  limit=pol.task_cost_limit_usd)
            _fail(session, task, f"the complex task has spent ${together:.2f} of its "
                                 f"${pol.task_cost_limit_usd:.2f} {OVER_LIMIT}",
                  expected=expected)
            return
    try:
        _make_run(session, task, stage, pol, extra, expected)
    except (ValueError, TypeError, clones.CloneError, run_files.RunFileError) as exc:
        session.rollback()
        _fail(session, task, f"the next {stage.value} run cannot be made: "
                             f"{runner_service._what_is_wrong(exc)}"[:500], expected=expected)
    except Exception as exc:  # noqa: BLE001 — a run nobody can make must not be retried forever
        session.rollback()
        logger.warning("factory_run_not_made task=%s", task.id, exc_info=True)
        _fail(session, task, f"the next {stage.value} run cannot be made: "
                             f"{type(exc).__name__}", expected=expected)


def _implement_extra(session, task) -> dict[str, Any]:  # noqa: ANN001
    """What an implementation carries: the approved plan, its boundary and the
    snapshot it was approved on."""
    plan = _latest_artifact(session, task.id, "plan")
    approval = _approval(session, task.id, "plan", plan.id) if plan is not None else None
    if plan is None or approval is None:
        raise ValueError("no approved plan")
    paths = []
    for comment in approval.comments or []:
        if isinstance(comment, dict) and isinstance(comment.get("allowed_paths"), list):
            paths = [str(p) for p in comment["allowed_paths"]]
    extra = {"plan": plan.content, "plan_sha256": plan.sha256, "allowed_paths": paths,
             "snapshot_hash": approval.snapshot_hash}
    note = _previous_checks(session, task)
    if note:
        extra["previous_checks"] = note
    from src.db.models import FactoryRun

    work = _previous_work(session, task)
    sent = _sent_back(session, task)
    if sent is not None:
        # The change a person sent back, and what they said of it: the new
        # attempt starts from that work, not from nothing.
        extra["changes_requested"] = sent.content[:MAX_TEXT]
        run_id = str((sent.structured or {}).get("run_id") or "")
        sent_run = session.get(FactoryRun, run_id) if run_id and not work else None
        if sent_run is not None:
            work = _series_of(sent_run.id, sent_run.result)
    if work:
        extra["previous_work"] = work
    from src.ee.factory import complex as cx

    if cx.is_step(task):
        # A step is built to its complex task's approved spec (its ADRs), as
        # it was planned to it.
        spec = cx.approved_spec(session, task)
        if spec is not None:
            extra["spec"] = cx._whole(spec.content, "specification")
    asked = _rework(session, task)
    if asked is not None:
        pr, request = asked
        repos = (pr.structured or {}).get("repos") or {}
        extra.update(rework=True, changes_requested=request.content[:MAX_TEXT],
                     reviewed=_diff_read_by_a_person(session, task),
                     rework_branch=next(iter(repos.values()))["branch"],
                     rework_heads={slug: info["head_sha"] for slug, info in repos.items()})
    return extra


def _previous_work(session, task) -> str | None:  # noqa: ANN001
    """The work the next implementation is handed to finish (see
    :func:`_work_so_far`), or None: none, or more than a claim carries."""
    found = _work_so_far(session, task)
    return found[1] if found is not None and len(found[1]) <= MAX_PREVIOUS_WORK else None


def _work_so_far(session, task) -> tuple[Any, str] | None:  # noqa: ANN001
    """``(run, series)``: the work this start's implementations left at their
    budget, for the next one to finish, and the run it is of; None when
    there is none, or an implementation since ended otherwise.

    Newest first: an implementation that reached its budget with a series
    hands on that series; one that handed back nothing (stale, cancelled, an
    error before it wrote) hands on what it was handed itself, so the work
    outlives a lost run. A series built on what its run was handed holds
    that work too, and is taken as it is. One that started from nothing,
    while work an earlier run was handed or wrote is still known, is
    weighed against that work: the one that changes more lines goes on."""
    from src.factory.model_key import budget_refused

    found: list[tuple[Any, str]] = []
    for run in reversed(_work_runs(session, task)):
        wrote = bool((run.result or {}).get("patches"))
        handed = str((run.claim_spec or {}).get("previous_work") or "")
        if run.status == R.ERROR.value and budget_refused(run.status_reason or "") and wrote:
            own = _series_text(run.id, run.result)
            if own:
                found.append((run, own))
            if handed:
                if own:
                    # Built on what it was handed: its series holds that.
                    return found[0] if len(found) == 1 else max(found, key=_weight)
                found.append((run, handed))
                break
            continue
        if wrote or run.status == R.COMPLETE.value:
            break               # it ended otherwise, with work of its own: none is handed on
        if handed:
            found.append((run, handed))
            break
    return max(found, key=_weight) if found else None


def _work_floor(session, task) -> int:  # noqa: ANN001
    """The first implement attempt the work so far is looked for from: this
    start's first, or an earlier one whose work a retry carried over
    (:func:`_implement_afresh`)."""
    row = _base_row(session, task)
    s = (row.structured or {}) if row is not None else {}
    if s.get("work_from") is not None:
        return int(s["work_from"])
    return int((s.get("first_attempt") or {}).get(Stage.IMPLEMENT.value, 1))


def _work_runs(session, task) -> list:  # noqa: ANN001
    return [r for r in _runs(session, task.id, Stage.IMPLEMENT.value)
            if r.attempt >= _work_floor(session, task)]


def _weight(found: tuple[Any, str]) -> int:
    return len(_changed_lines(found[1]))


def _diff_read_by_a_person(session, task) -> bool:  # noqa: ANN001
    """The diff the open PR was made from was approved by a person, not let
    through by the workspace's autonomy."""
    diff = _latest_artifact(session, task.id, "diff")
    approval = _approval(session, task.id, "diff", diff.id) if diff is not None else None
    return approval is not None and not str(approval.decided_by).startswith("celmis:")


REWORK_ASKED = "a person asked for changes on the pull request"


def _rework(session, task):  # noqa: ANN001,ANN202
    """``(the PR artifact, the request)`` while a person's request for
    changes on the open PR waits for a new commit, else None: the request is
    newer than the latest PR (a rework that published made a newer one)."""
    pr = _latest_artifact(session, task.id, "pr")
    request = _latest_artifact(session, task.id, "changes_requested")
    if pr is None or request is None or (request.structured or {}).get("pr_id") != pr.id:
        return None
    return pr, request


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _answers_rework(session, task, run) -> bool:  # noqa: ANN001
    """``run`` is an implementation made for the request for changes that
    waits, or none waits."""
    asked = _rework(session, task)
    if asked is None:
        return True
    made = run.created_at
    return bool((run.claim_spec or {}).get("rework")) and made is not None and (
        asked[1].created_at is None or _utc(made) >= _utc(asked[1].created_at))


RETRIED = "a person tried the task again"


def _implement_afresh(session, task, *, keep_work: bool = False) -> None:  # noqa: ANN001
    """A new start from the implementation, on the base and the plan a person
    approved (while the task's text is still what that approval was made on):
    its attempts and its budget counted afresh. With ``keep_work``, work an
    implementation left at its budget (:func:`_work_so_far`) is still handed
    to the new start's first attempt, when a claim can carry it."""
    plan = _latest_artifact(session, task.id, "plan")
    approval = _approval(session, task.id, "plan", plan.id) if plan is not None else None
    base = _base_row(session, task)
    if approval is None or base is None or (base.structured or {}).get("fetching"):
        raise GateRefused(409, "the task has no approved plan to implement; try it again "
                               "from its start")
    if approval.snapshot_hash and approval.snapshot_hash != _snapshot(
            task, _fragments(session, task)):
        raise GateRefused(409, "the task's text changed since its plan was approved; try "
                               "it again from its start")
    first = {st.value: max((r.attempt for r in _runs(session, task.id, st.value)),
                           default=0) + 1
             for st in (Stage.CLARIFY, Stage.PLAN, Stage.IMPLEMENT, Stage.VERIFY)}
    repos = dict((base.structured or {}).get("repos") or {})
    structured = {"repos": repos, "first_attempt": first, "plan_id": plan.id}
    found = _work_so_far(session, task) if keep_work else None
    if found is not None and len(found[1]) <= MAX_PREVIOUS_WORK:
        structured["work_from"] = _work_floor(session, task)
    _add_artifact(session, task, "base", json.dumps({"repos": repos}, sort_keys=True),
                  structured, author="celmis")


#: The finished statuses a person may try a task again from: a failure, or a
#: cancellation (a rejected diff, a switch turned off), whose PR is not open.
RETRYABLE = (T.FAILED, T.CANCELLED)


#: Why a step is not started again while its complex task's money limit
#: refuses the next run (HTTP 402, from either start).
OVER_CAP_RETRY = ("the complex task has spent ${spent:.2f} of its ${cap:.2f} limit, and a run "
                  "may cost up to ${budget:.2f}: raise the run budget or task_cost_multiple in "
                  "the factory's settings, then try the step again")


def retry(session, task, *, user, from_: str = "start", ip: str | None = None) -> None:  # noqa: ANN001
    """A failed or cancelled task again, its attempts and its budget counted
    afresh: from its start (the code fetched again, clarify and plan as for a
    new task), or from its implementation (:func:`_implement_afresh`)."""
    current = next((st for st in RETRYABLE if st.value == task.status), None)
    if current is None:
        raise GateRefused(409, f"the task is {task.status}, not failed or cancelled")
    parent = _parent(session, task)
    if parent is not None and from_ in ("start", "implement"):
        # A step started again spends of its complex task's limit, which no
        # retry resets: a run that limit refuses would fail it at once.
        pol = policies.for_task(session, task)
        together = tree_spent(session, parent)
        if together + pol.run_budget_usd > pol.task_cost_limit_usd + 1e-9:
            raise GateRefused(402, OVER_CAP_RETRY.format(
                spent=together, cap=pol.task_cost_limit_usd, budget=pol.run_budget_usd))
    if from_ == "implement":
        # Whoever raised the budget or the limit and tries again expects
        # the work that ran out of it to go on, not to start again.
        _implement_afresh(session, task, keep_work=True)
        target = T.IMPLEMENTING
    elif from_ == "start":
        target = T.NEW
    else:
        raise GateRefused(422, "try it again from its start or from its implementation")
    if not _move(session, task, current, target, RETRIED):
        session.rollback()
        raise GateRefused(409, "the task moved on while it was tried again")
    session.commit()
    _audit("factory.task_retried", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"from": from_})
    if target is T.IMPLEMENTING:
        advance(session, task, heavy=False)
    else:
        kick()


SENT_BACK = "a person sent the change back from the diff review"


def send_back(session, task, *, user, sha256: str, reason: str,  # noqa: ANN001
              ip: str | None = None) -> None:
    """At the diff gate: a person sends the change back with what to do. The
    implementation starts afresh on the approved plan and base, given the
    sent-back series and the reason (:func:`_sent_back`); nothing that was
    pushed to refs/celmis becomes a branch."""
    row = _awaiting(session, task, T.AWAITING_DIFF_REVIEW, "diff", sha256)
    _implement_afresh(session, task)
    _record(session, task, gate="diff", decision="sent_back", artifact=row, user_id=user.id,
            comments=[{"reason": reason}])
    _add_artifact(session, task, "sent_back", reason.strip()[:MAX_TEXT],
                  {"diff_id": row.id, "run_id": (row.structured or {}).get("run_id")},
                  author=f"user:{user.id}")
    if not _move(session, task, T.AWAITING_DIFF_REVIEW, T.IMPLEMENTING, SENT_BACK):
        session.rollback()
        raise GateRefused(409, "the task moved on while it was sent back")
    session.commit()
    _audit("factory.diff_sent_back", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256})
    advance(session, task, heavy=False)


def _sent_back(session, task):  # noqa: ANN001,ANN202
    """The person's word on the diff they sent back, while no newer diff
    answers it, else None."""
    sent = _latest_artifact(session, task.id, "sent_back")
    diff = _latest_artifact(session, task.id, "diff")
    if sent is None or diff is None or (sent.structured or {}).get("diff_id") != diff.id:
        return None
    return sent


def _series_of(run_id: str, result: dict | None) -> str | None:
    """A run's patch series as a claim carries it (previous_work): ``# <slug>``
    and the series of each repository; None when there is none or it is too
    long."""
    text = _series_text(run_id, result)
    return text if text and len(text) <= MAX_PREVIOUS_WORK else None


def _series_text(run_id: str, result: dict | None) -> str:
    """A run's patch series, ``# <slug>`` and the series of each repository,
    whatever its length; empty when its files are gone."""
    parts = []
    for item in (result or {}).get("patches") or []:
        slug = str((item or {}).get("repo_slug") or "")
        try:
            data = run_files.read(run_id, f"patch/{slug}")
        except run_files.RunFileError:
            continue
        if data is None:
            continue
        parts.append(f"# {slug}\n{data.decode('utf-8', 'replace')}")
    return "\n".join(parts)


def _changed_lines(series: str) -> list[str]:
    """The lines a series adds and removes, without what git writes around
    them (commit ids, dates, blob ids): two series that make the same change
    have the same lines."""
    return [line for line in series.splitlines()
            if line[:1] in "+-" and not line.startswith(("+++ ", "--- "))
            and line not in ("---", "-- ")]


def _stuck(session, task) -> str | None:  # noqa: ANN001
    """Why the next implementation would not get any further: the work so
    far is longer than a claim carries (it would start again from nothing),
    or the latest implementation went on from it, reached its budget and
    added nothing to it. None when it would."""
    from src.factory.model_key import budget_refused

    found = _work_so_far(session, task)
    if found is None:
        return None
    run, text = found
    if len(text) > MAX_PREVIOUS_WORK:
        return (f"implement attempt {run.attempt} left {len(text) // 1000} KB of work, more "
                f"than the next attempt can be handed ({MAX_PREVIOUS_WORK // 1000} KB): split "
                "the task or raise the run budget")
    impl = [r for r in _this_start(session, task) if r.stage == Stage.IMPLEMENT.value]
    if not impl:
        return None     # work a retry carried over: the new start has not run yet
    last = impl[-1]
    handed = str((last.claim_spec or {}).get("previous_work") or "")
    if (last.status == R.ERROR.value and budget_refused(last.status_reason or "")
            and (last.result or {}).get("patches") and handed):
        own = _series_text(last.id, last.result)
        if own and _changed_lines(own) == _changed_lines(handed):
            return (f"implement attempt {last.attempt} went on from the work so far and "
                    "reached its budget without adding to it: split the task or raise the run "
                    "budget")
    return None


def request_changes(session, task, *, user, sha256: str, text: str,  # noqa: ANN001
                    comments: list[dict] | None = None, ip: str | None = None) -> None:
    """On an open PR: a person asks for changes, and an implementation run
    builds a new commit on the PR's head, on the same branch, never forced;
    its diff, checks and gate are an implementation's, and the same PR
    updates when it is published."""
    pr = _awaiting(session, task, T.PR_OPEN, "pr", sha256)
    if (pr.structured or {}).get("partial") or not (pr.structured or {}).get("repos"):
        raise GateRefused(409, "the pull request was not opened in full; it cannot be reworked")
    lines = [text.strip()]
    for c in comments or []:
        where = str(c.get("path") or "").strip()
        if c.get("line"):
            where += f":{int(c['line'])}"
        lines += ["", f"On {where}:" if where else "On the change:", str(c.get("text") or "")]
    body = "\n".join(lines).strip()[:MAX_TEXT]
    _record(session, task, gate="pr", decision="changes_requested", artifact=pr,
            user_id=user.id, comments=[{"text": text.strip()}, *list(comments or [])])
    _add_artifact(session, task, "changes_requested", body, {"pr_id": pr.id},
                  author=f"user:{user.id}")
    if not (_move(session, task, T.PR_OPEN, T.CHANGES_REQUESTED, REWORK_ASKED)
            and _move(session, task, T.CHANGES_REQUESTED, T.IMPLEMENTING, REWORK_ASKED)):
        session.rollback()
        raise GateRefused(409, "the task moved on while the changes were asked for")
    session.commit()
    _audit("factory.changes_requested", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256, "comments": len(comments or [])})
    advance(session, task, heavy=False)


def _plan_extra(session, task) -> dict[str, Any]:  # noqa: ANN001
    """:func:`_plain_plan_extra`, and for a complex task or a step of one, its
    approved spec (src/ee/factory/complex.py ``plan_extra``)."""
    from src.ee.factory import complex as cx

    return cx.plan_extra(session, task, _plain_plan_extra(session, task))


def _plain_plan_extra(session, task) -> dict[str, Any]:  # noqa: ANN001
    """What a plan run carries besides the task's text: the snapshot of that
    text it was made on, and when a plan came before, that plan and every
    comment a person sent back on it, so the new plan answers them together."""
    from src.db.models import FactoryApproval

    extra: dict[str, Any] = {"snapshot_hash": _snapshot(task, _fragments(session, task))}
    plan = _latest_artifact(session, task.id, "plan")
    if plan is None or (plan.structured or {}).get("run_id") not in {
            r.id for r in _this_start(session, task)}:
        return extra        # no plan since the task's latest start
    extra["previous_plan"] = plan.content[:MAX_LONG_TEXT]
    sent_back = session.scalars(sa.select(FactoryApproval).where(
        FactoryApproval.task_id == task.id, FactoryApproval.artifact_id == plan.id,
        FactoryApproval.gate == "plan", FactoryApproval.decision == "changes_requested")
        .order_by(FactoryApproval.decided_at)).all()
    comments = []
    for row in sent_back:
        for c in row.comments or []:
            if isinstance(c, dict) and str(c.get("text") or "").strip():
                line = c.get("line")
                comments.append({"quote": str(c.get("quote") or "")[:MAX_TEXT],
                                 "line": line if isinstance(line, int) and line > 0 else None,
                                 "text": str(c["text"])[:MAX_TEXT]})
    if comments:
        extra["plan_comments"] = comments[:MAX_PLAN_COMMENTS]
    return extra


def _stale(session, task, run) -> bool:  # noqa: ANN001
    """The task's text changed after ``run`` was made from it: its result
    answers text that is no longer the task's."""
    made_on = (run.claim_spec or {}).get("snapshot_hash")
    return bool(made_on) and made_on != _snapshot(task, _fragments(session, task))


def _cancel_live_runs(session, task, reason: str) -> list[str]:  # noqa: ANN001
    """Cancel every live run of ``task`` at once, without asking it to hand
    its work back: nothing it did is pushed. The caller commits, then calls
    ``stops.forget(stops.Stopped(cancelled=...))`` with what this returned."""
    from src.db.models import FactoryRun
    from src.factory import run_token, stops

    cancelled = []
    for run_id in stops.live_runs(session, workspace_id=task.workspace_id,
                                  where=[FactoryRun.task_id == task.id]):
        run = session.get(FactoryRun, run_id, populate_existing=True)
        if run is not None and transition(session, FactoryRun, run_id, expected=run.status,
                                          target=R.CANCELLED,
                                          values={"status_reason": reason[:500]}):
            cancelled.append(run_id)
    run_token.revoke_run_tokens(session, cancelled, by="factory")
    return cancelled


#: Where a change of the task's text sends the plan back: once a plan waits
#: for a person or was approved, until Celmis's own step takes the series.
REPLAN_FROM = (T.AWAITING_PLAN_APPROVAL, T.IMPLEMENTING)
TEXT_CHANGED = "the task's text changed; a new plan is made and waits for approval"
#: Why a clarified task is planned. It says why the plan run was made, so it
#: is not kept once the plan waits for approval (a replan's reason is).
ANSWERED = "a person answered the agent's questions"


def replan(session, task, reason: str = TEXT_CHANGED) -> bool:  # noqa: ANN001
    """The task's text changed while its plan waited for a person or after it
    was approved: a live implementation is cancelled (nothing it wrote is
    pushed), the task goes back to PLANNING and a new plan run is made, whose
    plan waits for approval again. The old approval is of the old plan and
    builds nothing. False when the task is in no such status. Commits."""
    from src.factory import stops

    current = TaskStatus(task.status)
    if current not in REPLAN_FROM:
        return False
    cancelled = _cancel_live_runs(session, task, reason)
    if not _move(session, task, current, T.PLANNING, reason):
        session.rollback()
        return False
    session.commit()
    stops.forget(stops.Stopped(cancelled=tuple(cancelled)))
    logger.info("factory_replan task=%s from=%s cancelled=%d", task.id, current.value,
                len(cancelled))
    extra = _plan_extra(session, task)
    if "previous_plan" in extra:
        extra["plan_comments"] = [*extra.get("plan_comments", []), {
            "quote": "", "line": None,
            "text": "The task's text changed after this plan was written. Plan again for "
                    "the task as it reads now."}][:MAX_PLAN_COMMENTS]
    _next_run(session, task, Stage.PLAN, extra)
    return True


# ─── where a task's runs work: the server, or a person's own machine ─


#: Where a person may choose where the task's next runs work: while runs of
#: the stages an agent works in are still to be made.
PLACEABLE = (T.NEW, T.CLARIFYING, T.PLANNING, T.AWAITING_PLAN_APPROVAL, T.IMPLEMENTING)
#: The stages a person's own machine works; VERIFY (the checks run by the
#: system) is always the server's.
LOCAL_STAGES = frozenset({Stage.CLARIFY, Stage.PLAN, Stage.IMPLEMENT})
#: The reason a pending run is cancelled with when a person moves the task
#: to another place; the next run of its stage is made there, as after
#: :data:`TEXT_CHANGED`.
MOVED = "a person chose where the task runs; the run is made again there"


def placement_of(session, task) -> dict | None:  # noqa: ANN001
    """The task's choice to run on a person's own machine (its latest
    ``placement`` artifact): ``{"placement": "local", "user_id", "engine",
    "model_source"}``, or None for the server."""
    row = _latest_artifact(session, task.id, "placement")
    found = dict(row.structured or {}) if row is not None else {}
    if found.get("placement") != Placement.LOCAL.value or not found.get("user_id"):
        return None
    return found


def _local_engine(session, task, user, pol: policies.Policy) -> str:  # noqa: ANN001
    """The engine the person's own live runners offer for every repository
    of ``task`` that runs on their own subscription: the policy's engine, else
    Claude Code, else the first such one they offer."""
    from src.db.models import FactoryRunner
    from src.factory import engines

    runners = session.scalars(sa.select(FactoryRunner).where(
        FactoryRunner.workspace_id == task.workspace_id,
        FactoryRunner.owner_user_id == user.id,
        FactoryRunner.placement == Placement.LOCAL.value,
        FactoryRunner.revoked_at.is_(None))).all()
    slugs = [str(s) for s in task.repo_slugs or []]
    offered: list[str] = []
    for row in runners:
        patterns = tuple(str(p) for p in row.repo_slugs or [])
        if not slugs or not all(runner_service._covers(patterns, slug) for slug in slugs):
            continue
        for engine in (row.capabilities or {}).get("engines") or []:
            name = str(engine.get("name") or "") if isinstance(engine, dict) else ""
            if name and name not in offered:
                offered.append(name)
    if not offered:
        raise GateRefused(409, "you have no runner on your own machine for every repository of "
                               "this task: sign one in with `celmis runner login` first")
    for name in dict.fromkeys([pol.engine, "claude-code", *offered]):
        if name not in offered:
            continue
        try:
            engines.check(name, Placement.LOCAL, "subscription")
        except engines.EngineNotAllowed:
            continue
        return name
    raise GateRefused(409, "none of your runners offers an engine that runs on your own "
                           f"subscription (they offer {', '.join(offered)})")


def _own_subscription_run(session, task, user_id: str):  # noqa: ANN001,ANN202
    """A live run on ``user_id``'s own subscription of another task, if any."""
    from src.db.models import FactoryRun, FactoryTask

    return session.execute(
        sa.select(FactoryRun, FactoryTask).join(FactoryTask, FactoryTask.id == FactoryRun.task_id)
        .where(FactoryRun.started_by_user_id == user_id,
               FactoryRun.model_source == "subscription",
               FactoryRun.status.in_([s.value for s in RUN_LIVE]),
               FactoryRun.task_id != task.id).limit(1)).first()


def _move_pending(session, task) -> list[str]:  # noqa: ANN001
    """Cancel the task's pending run that no runner has taken, of a stage a
    person's machine may work, with :data:`MOVED`: the next run of its stage
    is made where the task now runs. A run a runner took goes on where it
    is. The caller commits."""
    from src.db.models import FactoryRun

    moved = []
    for run in _runs(session, task.id):
        if (run.status == R.PENDING.value and run.runner_id is None
                and Stage(run.stage) in LOCAL_STAGES
                and transition(session, FactoryRun, run.id, expected=R.PENDING,
                               target=R.CANCELLED, where=[FactoryRun.runner_id.is_(None)],
                               values={"status_reason": MOVED})):
            moved.append(run.id)
    return moved


def set_placement(session, task, *, user, placement: str, ip: str | None = None) -> None:  # noqa: ANN001
    """A person chooses where the task's next runs work: ``local``, on their
    own machine through their own runner and their own subscription (every
    clarify, plan and implementation run made from now on is theirs, taken
    only by their runners), or ``server``. The checks run by the system stay
    on the server. A pending run no runner has taken yet is made again in the
    new place; a run under way finishes where it is. One person has at most
    one run on their own subscription at a time: a second task is refused
    while a run of another is live. Audited. Commits."""
    if TaskStatus(task.status) not in PLACEABLE:
        raise GateRefused(409, f"the task is {task.status}: no run of it is still to be made "
                               "that could run elsewhere")
    pol = policies.for_task(session, task)
    current = placement_of(session, task)
    if placement == Placement.LOCAL.value:
        engine = _local_engine(session, task, user, pol)
        other = _own_subscription_run(session, task, user.id)
        if other is not None:
            raise GateRefused(409, "you already have a run on your own machine, for the task "
                                   f"{other[1].title!r}: one person runs one task at a time on "
                                   "their own subscription; wait for it to end, or move it to "
                                   "the server")
        chosen: dict[str, Any] = {"placement": Placement.LOCAL.value, "user_id": user.id,
                                  "engine": engine, "model_source": "subscription"}
        if current is not None and all(current.get(k) == v for k, v in chosen.items()):
            return      # already so
    elif placement == Placement.SERVER.value:
        if current is None:
            return      # already so
        chosen = {"placement": Placement.SERVER.value}
    else:
        raise GateRefused(422, "placement is local or server")
    if not _still(session, task, TaskStatus(task.status)):
        session.rollback()
        raise GateRefused(409, "the task moved on while its place was chosen")
    _add_artifact(session, task, "placement", json.dumps(chosen, sort_keys=True), chosen,
                  author=f"user:{user.id}")
    moved = _move_pending(session, task)
    session.commit()
    _audit("factory.placement_set", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={**chosen, "moved_runs": moved})
    if moved:
        advance(session, task, heavy=False)


# ─── starting a task ─────────────────────────────────────────────────


def _start_timeout(task) -> float:  # noqa: ANN001
    """How long fetching a task's code can take: an ls-remote and a fetch per
    repository, and some room."""
    return 2 * clones.NETWORK_TIMEOUT * max(1, len(task.repo_slugs or [])) + 600


def _fetch(task) -> dict[str, dict[str, str]]:  # noqa: ANN001
    hosting = get_hosting()
    base: dict[str, dict[str, str]] = {}
    for slug in task.repo_slugs or []:
        remote = hosting.remote(task.workspace_id, slug)
        path = clones.ensure_clone(clones.clone_dir(task.workspace_id, slug))
        branch = remote.branch or clones.default_branch(
            path, remote.url, token=remote.token, username=remote.username,
            schemes=remote.schemes)
        sha = clones.fetch_base(path, remote.url, branch, clones.base_ref(task.id),
                                token=remote.token, username=remote.username,
                                schemes=remote.schemes)
        base[slug] = {"base_sha": sha, "branch": branch}
    return base


def start_task(session, task) -> None:  # noqa: ANN001
    """NEW → CLARIFYING (policy ``clarify: auto``) or PLANNING: fetch each
    repository's branch into the factory's clone, record the base, and make
    the first clarify or plan run. Commits.

    The move is made with a ``base`` artifact that says the code is being
    fetched, in one transaction, so a task started again never runs on its
    old base, and a fetch left by a process that died is seen by
    :func:`advance` and fails the task after :func:`_start_timeout`."""
    if not gitops.is_wired():
        if _move(session, task, T.NEW, T.FAILED, NO_GIT):
            session.commit()
            logger.warning("factory_task_failed task=%s reason=no_safe_git", task.id)
        else:
            session.rollback()
        return
    from src.ee.factory import complex as cx

    # A step of a complex task was specified with it: it is not clarified.
    clarify = (policies.for_task(session, task).clarify == "auto"
               and not cx.is_step(task))
    status, stage = (T.CLARIFYING, Stage.CLARIFY) if clarify else after_clarify(task)
    if not _move(session, task, T.NEW, status):
        session.rollback()
        return
    first = {s.value: max((r.attempt for r in _runs(session, task.id, s.value)),
                          default=0) + 1
             for s in (Stage.CLARIFY, Stage.SPEC, Stage.PLAN, Stage.IMPLEMENT, Stage.VERIFY)}
    _add_artifact(session, task, "base", json.dumps({"fetching": True}),
                  {"fetching": True, "repos": {}, "first_attempt": first}, author="celmis")
    session.commit()
    try:
        base = _fetch(task)
    except (HostingError, clones.CloneError, patches.RemoteRefused) as exc:
        _fail(session, task, f"the code could not be fetched: {exc}"[:500], expected=status)
        return
    except Exception as exc:  # noqa: BLE001 — a task must never be left fetching forever
        session.rollback()
        logger.warning("factory_fetch_failed task=%s", task.id, exc_info=True)
        _fail(session, task, f"the code could not be fetched: {type(exc).__name__}",
              expected=status)
        return
    content = json.dumps({"repos": base}, sort_keys=True)
    if not _still(session, task, status):
        session.rollback()
        return
    _add_artifact(session, task, "base", content,
                  {"repos": base, "first_attempt": first}, author="celmis")
    session.commit()
    _next_run(session, task, stage, stage_extra(session, task, stage))


def after_clarify(task) -> tuple[TaskStatus, Stage]:  # noqa: ANN001
    """Where a task goes once it is clarified (or not clarified at all): a
    complex task to its spec, any other to its plan."""
    from src.ee.factory import complex as cx

    return (T.SPECIFYING, Stage.SPEC) if cx.is_complex(task) else (T.PLANNING, Stage.PLAN)


def stage_extra(session, task, stage: Stage) -> dict[str, Any]:  # noqa: ANN001
    """What the next run of ``stage`` carries besides the task's text."""
    from src.ee.factory import complex as cx

    if stage is Stage.PLAN:
        return _plan_extra(session, task)
    if stage is Stage.SPEC:
        return cx.spec_extra(session, task)
    if stage is Stage.IMPLEMENT:
        return _implement_extra(session, task)
    return {"snapshot_hash": _snapshot(task, _fragments(session, task))}


# ─── what a finished run leads to ────────────────────────────────────


def _on_plan(session, task, run) -> None:  # noqa: ANN001
    """The plan a run reported becomes the plan artifact; the task waits for a
    person, with the reason it was planned again, if it was. A plan made from
    text that has changed since is not shown: another plan run is made. A
    complex task's plan is its steps (src/ee/factory/complex.py)."""
    from src.ee.factory import complex as cx

    if cx.is_complex(task):
        cx.on_decomposition(session, task, run)
        return
    if _stale(session, task, run):
        _next_run(session, task, Stage.PLAN, _plan_extra(session, task))
        return
    text = str((run.result or {}).get("summary") or "")
    base = {slug: info["base_sha"] for slug, info in _base(session, task).items()}
    _add_artifact(session, task, "plan", text,
                  {"run_id": run.id, "allowed_paths": plan_paths(text),
                   "verify_commands": plan_checks(text), "base": base},
                  author=f"agent:{run.id}", sha256=plan_sha256(text))
    reason = "" if task.status_reason == ANSWERED else task.status_reason or ""
    if not _move(session, task, T.PLANNING, T.AWAITING_PLAN_APPROVAL, reason):
        session.rollback()
        return
    session.commit()
    logger.info("factory_plan_ready task=%s run=%s", task.id, run.id)
    plan = _latest_artifact(session, task.id, "plan")
    _emit(session, "plan_ready", task, plan=plan)
    cx.after_step_plan(session, task, plan)


def advance(session, task, *, heavy: bool = True, now: datetime | None = None) -> None:  # noqa: ANN001
    """Look at ``task`` and take the step its latest run asks for. ``heavy``
    lets it apply an implementation (git and the network); without it the
    worker is woken for that instead."""
    from src.ee.factory import clarify
    from src.ee.factory import complex as cx

    stage = {T.CLARIFYING.value: Stage.CLARIFY, T.SPECIFYING.value: Stage.SPEC,
             T.PLANNING.value: Stage.PLAN,
             T.IMPLEMENTING.value: Stage.IMPLEMENT}.get(task.status)
    if stage is None:
        return
    if stage is Stage.IMPLEMENT and cx.is_complex(task):
        cx.follow_steps(session, task)      # its steps implement it
        return
    base = _base_row(session, task)
    if base is None:
        return          # not a task this pipeline started
    if (base.structured or {}).get("fetching"):
        if stage is not Stage.IMPLEMENT and _older_than(task.updated_at,
                                                        _start_timeout(task), now):
            _fail(session, task, "the code was never fetched: the process fetching it stopped",
                  expected=TaskStatus(task.status))
        return
    runs = _runs(session, task.id, stage.value)
    latest = runs[-1] if runs else None
    if latest is not None and latest.status in {s.value for s in RUN_LIVE}:
        return
    first = int(((base.structured or {}).get("first_attempt") or {}).get(stage.value, 1))
    if latest is not None and latest.attempt < first:
        latest = None       # a run of an earlier start (a retry, a diff sent back)
    if stage is Stage.IMPLEMENT and latest is not None and not _answers_rework(session, task,
                                                                                latest):
        latest = None       # a person asked for changes since: the rework run is made
    if latest is not None and latest.status == R.COMPLETE.value:
        evidence = _patch_evidence(session, latest.id) if stage is Stage.IMPLEMENT else None
        if stage is Stage.CLARIFY:
            if _artifact_for_run(session, task.id, "clarification", latest.id) is None:
                clarify.on_clarify(session, task, latest)
            return      # its questions wait for a person's answers
        if stage is Stage.SPEC:
            if _artifact_for_run(session, task.id, "spec", latest.id) is None:
                cx.on_spec(session, task, latest)
                return
            # Its spec was sent back: on to the next spec run.
        elif stage is Stage.PLAN:
            if _artifact_for_run(session, task.id, "plan", latest.id) is None:
                _on_plan(session, task, latest)
                return
            # Its plan was rejected: on to the next plan run.
        elif evidence is None and _stale(session, task, latest):
            pass    # made for text that changed before it was applied: never applied
        elif evidence is None:
            if heavy:
                claim_and_apply(session, task, latest)
            else:
                kick()
            return
        elif evidence.outcome != "failed" and not _checks_failed(session, task, latest):
            # Applying moves the task out of implementing first, so a task
            # still here with an applied series has lost its way: it fails
            # with why (and can be tried again) rather than wait in silence.
            _fail(session, task, f"implement attempt {latest.attempt} was applied, yet the "
                                 "task is still implementing: there is no next step to take",
                  expected=T.IMPLEMENTING)
            return
        # A series that did not apply, or whose checks did not pass, is a
        # failed attempt: on to the next run.
    elif (latest is not None and latest.status == R.CANCELLED.value
          and latest.status_reason not in (TEXT_CHANGED, MOVED)):
        # (A run cancelled because the task's text changed was replaced by a
        # new plan, and one a person moved to another place is made again
        # there: the next run of its stage is made as for any other.)
        if _move(session, task, task.status, T.CANCELLED,
                 f"the run was cancelled: {latest.status_reason or 'no reason given'}"):
            session.commit()
        else:
            session.rollback()
        return
    if latest is not None and _unreachable(latest):
        down = _unreachable_in_a_row(session, task)
        if down and len(down) < MAX_UNREACHABLE and not _older_than(
                latest.finished_at or latest.heartbeat_at or latest.created_at,
                _unreachable_wait(len(down)), now):
            return      # the model provider was down: the next run waits a while
    try:
        extra = stage_extra(session, task, stage)
    except ValueError as exc:
        _fail(session, task, f"the next {stage.value} run cannot be made: {exc}")
        return
    _next_run(session, task, stage, extra)


def on_run_finished(run_id: str, status: RunStatus) -> None:
    """runner_service's result hook: take the task's next step now."""
    from src.db.models import FactoryRun, FactoryTask

    with _session() as s:
        run = s.get(FactoryRun, run_id)
        task = s.get(FactoryTask, run.task_id) if run is not None else None
        if run is None or task is None:
            return
        _emit(s, "run_ended", task, run=run)
        if run.stage == Stage.VERIFY.value:
            kick()      # the worker takes the step up (:func:`_after_checks`)
            return
        advance(s, task, heavy=False)


# ─── applying an implementation ──────────────────────────────────────


def _is_local(run) -> bool:  # noqa: ANN001
    return (run.result or {}).get("placement") == Placement.LOCAL.value


def _result_patches(run) -> list[patches.PatchFile] | str:  # noqa: ANN001
    result = run.result or {}
    if result.get("placement") != Placement.SERVER.value:
        return "the result is not a server run's patch series"
    items = [patches.PatchFile.model_validate(p) for p in result.get("patches") or []]
    items = [p for p in items if p.commits > 0]
    return items or "the agent reported no change"


def _result_pushed(run) -> list[PushedBranch] | str:  # noqa: ANN001
    """The branches a local run says it pushed: only its own branch, each of
    its repositories at most once. Still only the runner's word."""
    items = [PushedBranch.model_validate(p) for p in (run.result or {}).get("pushed") or []]
    if not items:
        return "the agent reported no change"
    slugs = [str(s) for s in run.repo_slugs or []]
    seen: set[str] = set()
    for item in items:
        if item.branch != run.branch:
            raise ValueError(f"{item.branch} is not the branch this run was given")
        if item.repo_slug not in slugs or item.repo_slug in seen:
            raise ValueError(f"{item.repo_slug} is not a repository of this run, or named twice")
        seen.add(item.repo_slug)
    return items


def claim_and_apply(session, task, run) -> None:  # noqa: ANN001
    """IMPLEMENTING → VERIFYING, and whoever moved it applies the series."""
    if not _move(session, task, T.IMPLEMENTING, T.VERIFYING):
        session.rollback()
        return
    session.commit()
    apply_series(session, task, run, _Step.take(session, task))


def _back_to_implementing(session, task, run, reason: str, step: _Step) -> None:  # noqa: ANN001
    _evidence(session, run, "patches", "The series did not become commits", "failed",
              "harness", {"reason": reason[:2000]})
    if not _move(session, task, T.VERIFYING, T.IMPLEMENTING, reason, step=step):
        session.rollback()
        return
    session.commit()
    _discard_series(run)
    advance(session, task, heavy=False)


def _discard_series(run) -> None:  # noqa: ANN001
    for slug in run.repo_slugs or []:
        with contextlib.suppress(run_files.RunFileError, OSError):
            run_files.discard(run.id, f"patch/{slug}")


def apply_series(session, task, run, step: _Step) -> None:  # noqa: ANN001
    """In VERIFYING, holding ``step``: turn the run's series into bot commits
    in the factory's clone, stop for protected paths, push to
    ``refs/celmis/<key>-a<N>``, write the diff a person reviews, and then
    wait for that person or, with the gate lifted, open the PR. A failure
    nobody planned for fails the task: a step taken up again would meet it
    again."""
    try:
        _apply_series(session, task, run, step)
    except _StepLost:
        session.rollback()
        logger.info("factory_step_taken_over task=%s", task.id)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("factory_apply_failed task=%s", task.id, exc_info=True)
        _fail(session, task, f"the series could not be applied: {type(exc).__name__}",
              expected=T.VERIFYING, step=step)


def _apply_series(session, task, run, step: _Step) -> None:  # noqa: ANN001
    pol = policies.for_task(session, task)
    if _is_local(run):
        _take_pushed(session, task, run, pol, step)
        return
    try:
        found = _result_patches(run)
    except ValueError as exc:
        _back_to_implementing(session, task, run, f"the reported series is not valid: {exc}"[:500],
                              step)
        return
    if isinstance(found, str):
        _fail(session, task, found, expected=T.VERIFYING, step=step)
        return
    base = {r["slug"]: r["base_sha"] for r in (run.claim_spec or {}).get("repos", [])}
    branches = _base(session, task)
    allowed = list((run.claim_spec or {}).get("allowed_paths") or [])
    key = task_key(task)
    summary = str((run.result or {}).get("summary") or "")
    approved = _approved_tokens(session, task, run)
    built: dict[str, dict[str, Any]] = {}
    held: dict[str, dict[str, Any]] = {}
    unasked: list[str] = []
    for patch in found:
        step.touch(session)
        try:
            data = run_files.read(run.id, f"patch/{patch.repo_slug}")
        except run_files.RunFileError as exc:
            _back_to_implementing(session, task, run, f"{patch.repo_slug}: {exc}"[:500], step)
            return
        if data is None:
            _back_to_implementing(session, task, run,
                                  f"no series was uploaded for {patch.repo_slug}", step)
            return
        bare = clones.clone_dir(task.workspace_id, patch.repo_slug)
        try:
            shas = patches.build_commits(
                bare, base[patch.repo_slug], patch, data, run_id=run.id, task_key=key,
                agent_summary=summary, policy_extra=pol.protected_paths,
                approval=approved.get(patch.repo_slug))
            changed = patches.inspect(data, bare_repo=bare)
        except patches.ProtectedChange as exc:
            if pol.autonomy == "L2" and not any(_needs_a_person(i) for i in exc.items):
                # At L2 no person is asked about a protected path or a CI file;
                # a symlink or a submodule, which may point outside, still is.
                shas = patches.build_commits(
                    bare, base[patch.repo_slug], patch, data, run_id=run.id, task_key=key,
                    agent_summary=summary, policy_extra=pol.protected_paths,
                    approval=exc.approval_token)
                changed = patches.inspect(data, bare_repo=bare)
                unasked += [f"{patch.repo_slug}: {i.path}" for i in exc.items]
                paths = {p for c in changed for p in (c.path, c.old_path) if p}
                built[patch.repo_slug] = {"shas": shas, "outside": sorted(
                    p for p in paths if not any(_matches(p, glob) for glob in allowed))}
                continue
            held[patch.repo_slug] = {
                "approval_token": exc.approval_token,
                "items": [{"path": i.path, "reasons": list(i.reasons),
                           "symlink_targets": [[n, t] for n, t in i.symlink_targets]}
                          for i in exc.items],
                "series": data.decode("utf-8", "replace")}
            continue
        except (patches.PatchRefused, gitops.GitFailed, KeyError) as exc:
            _back_to_implementing(session, task, run, f"{patch.repo_slug}: {exc}"[:500], step)
            return
        paths = {p for c in changed for p in (c.path, c.old_path) if p}
        outside = sorted(p for p in paths
                         if not any(_matches(p, glob) for glob in allowed))
        built[patch.repo_slug] = {"shas": shas, "outside": outside}
    if held:
        _hold_for_protected(session, task, run, held, step)
        return
    pushed: dict[str, dict[str, Any]] = {}
    hosting = get_hosting()
    ref = patches.attempt_ref(key, run.attempt)
    for slug, info in built.items():
        head = info["shas"][-1]
        try:
            remote = hosting.remote(task.workspace_id, slug)
            step.touch(session)
            patches.push_commits(clones.clone_dir(task.workspace_id, slug), remote.url, ref, head,
                                 remote.token, username=remote.username, schemes=remote.schemes)
            step.touch(session)
            view = clones.diff_view(clones.clone_dir(task.workspace_id, slug), base[slug], head)
        except (HostingError, patches.PushFailed, patches.RemoteRefused, patches.InvalidRef,
                clones.CloneError) as exc:
            _fail(session, task, f"the commits could not be pushed: {exc}"[:500],
                  expected=T.VERIFYING, step=step)
            return
        pushed[slug] = {"base_sha": base[slug], "head_sha": head, "ref": ref,
                        "commits": info["shas"], "outside_plan": info["outside"],
                        "base_branch": (branches.get(slug) or {}).get("branch", ""),
                        "files": [list(f) for f in view.files],
                        "not_shown": list(view.not_shown), "diff": view.text}
    outside_any = {slug: p["outside_plan"] for slug, p in pushed.items() if p["outside_plan"]}
    read = approved_protected(session, task, run.id) if approved else set()
    if read:
        _evidence(session, run, "protected_paths", "Protected paths a person approved before "
                  "the push, exactly as pushed", "passed", "harness", {"paths": sorted(read)})
    if unasked:
        _evidence(session, run, "protected_paths", "Protected paths pushed without a person: "
                  "autonomy L2 asks nobody about them", "not_run", "harness",
                  {"paths": sorted(unasked)})
    ci = [] if pol.autonomy == "L2" else [
        c for c in run_evidence.ci_files(pushed) if c not in read]
    reason = _gate_reason(session, task, run, pol, outside_any,
                          protected_seen=bool(approved) and not read, step=step, ci=ci)
    _evidence(session, run, "patches", "The series became bot commits on refs/celmis", "passed",
              "harness", {slug: {"ref": p["ref"], "head_sha": p["head_sha"],
                                 "commits": len(p["commits"])} for slug, p in pushed.items()})
    _to_the_diff(session, task, run, pol, pushed, reason, step)


def _to_the_diff(session, task, run, pol: policies.Policy, pushed: dict[str, dict[str, Any]],  # noqa: ANN001
                 reason: str, step: _Step) -> None:
    """The diff a person reviews, of commits that are on the remote (bot
    commits on refs/celmis, or a local run's own branch), then the checks,
    the wait for a person, or the PR."""
    allowed = list((run.claim_spec or {}).get("allowed_paths") or [])
    outside_any = {slug: p["outside_plan"] for slug, p in pushed.items() if p["outside_plan"]}
    _evidence(session, run, "file_boundary", "Files outside the approved plan",
              "failed" if outside_any else "passed", "harness",
              {"outside": outside_any, "allowed_paths": allowed})
    summary = patches.clean_agent_text(str((run.result or {}).get("summary") or ""))
    for row in run_evidence.rows(pushed, summary):
        _evidence(session, run, *row)
    gated = pol.diff_gate or bool(reason)
    content = _diff_document(pushed)
    structured = {"run_id": run.id, "gated": gated, "gate_reason": reason,
                  "not_shown": [f"{slug}: {name}" for slug, p in sorted(pushed.items())
                                for name in p["not_shown"]],
                  "repos": {slug: {k: v for k, v in p.items() if k != "diff"}
                            for slug, p in pushed.items()}}
    checks = _checks(session, task, run, pol)
    if checks:
        structured.update(checks=checks, checks_run_id=str(uuid.uuid4()), checks_passed=None)
    diff_row = _add_artifact(session, task, "diff", content, structured, author="celmis")
    if checks:
        _start_checks(session, task, run, diff_row, pol, step)
        return
    if gated:
        # The diff and the wait for a person in one commit: no moment where
        # the one exists without the other.
        if not _move(session, task, T.VERIFYING, T.AWAITING_DIFF_REVIEW, reason[:500],
                     step=step):
            session.rollback()
            return
        session.commit()
        # The series stays while the diff waits: a person may send it back
        # (send_back), and the next attempt starts from it; tidy_run_files
        # takes it once nothing needs it.
        _held_by_a_stop(session, task, run, pol, reason)
        return
    step.touch(session)
    _discard_series(run)
    publish(session, task, diff_row, step)


# ─── a branch a local run pushed ─────────────────────────────────────


def _take_pushed(session, task, run, pol: policies.Policy, step: _Step) -> None:  # noqa: ANN001
    """In VERIFYING, holding ``step``: a local run pushed its branch itself,
    with the developer's own git access. Nothing it says is believed: the
    API's own git fetches that branch from the remote, and it must be at
    exactly the commit reported, one commit whose only parent is the base.
    Anything else is a failed attempt. Then the same diff, checks and gate as
    a server run's. Its protected paths are on the remote already, so they
    cannot wait before a push as a series does: the diff gate holds them,
    whatever the policy, and names them; the PR opens only once a person
    approved that diff."""
    try:
        found = _result_pushed(run)
    except ValueError as exc:
        _back_to_implementing(session, task, run,
                              f"the reported branches are not valid: {exc}"[:500], step)
        return
    if isinstance(found, str):
        _fail(session, task, found, expected=T.VERIFYING, step=step)
        return
    base = {r["slug"]: r["base_sha"] for r in (run.claim_spec or {}).get("repos", [])}
    branches = _base(session, task)
    allowed = list((run.claim_spec or {}).get("allowed_paths") or [])
    hosting = get_hosting()
    pushed: dict[str, dict[str, Any]] = {}
    held: dict[str, list[dict[str, Any]]] = {}
    for item in found:
        slug = item.repo_slug
        bare = clones.clone_dir(task.workspace_id, slug)
        try:
            remote = hosting.remote(task.workspace_id, slug)
            step.touch(session)
            head = clones.fetch_base(bare, remote.url, item.branch, clones.pushed_ref(task.id),
                                     token=remote.token, username=remote.username,
                                     schemes=remote.schemes)
        except (HostingError, clones.CloneError, patches.RemoteRefused) as exc:
            _back_to_implementing(session, task, run, f"{slug}: the branch {item.branch} could "
                                  f"not be fetched from the remote: {exc}"[:500], step)
            return
        if head != item.head_sha:
            _back_to_implementing(session, task, run, f"{slug}: {item.branch} on the remote is "
                                  f"{head}, not the reported {item.head_sha}"[:500], step)
            return
        try:
            changed, protected = patches.pushed_changes(bare, base[slug], head,
                                                        policy_extra=pol.protected_paths)
            step.touch(session)
            view = clones.diff_view(bare, base[slug], head)
        except (patches.PatchRefused, gitops.GitFailed, clones.CloneError, KeyError) as exc:
            _back_to_implementing(session, task, run, f"{slug}: {exc}"[:500], step)
            return
        paths = {p for c in changed for p in (c.path, c.old_path) if p}
        if protected:
            held[slug] = [{"path": i.path, "reasons": list(i.reasons),
                           "symlink_targets": [[n, t] for n, t in i.symlink_targets]}
                          for i in protected]
        pushed[slug] = {"base_sha": base[slug], "head_sha": head, "ref": item.branch,
                        "commits": [head], "local": True,
                        "outside_plan": sorted(p for p in paths
                                               if not any(_matches(p, g) for g in allowed)),
                        "protected": held.get(slug, []),
                        "base_branch": (branches.get(slug) or {}).get("branch", ""),
                        "files": [list(f) for f in view.files],
                        "not_shown": list(view.not_shown), "diff": view.text}
    _evidence(session, run, "patches", "The pushed branch is on the remote at the reported "
              "commit, one commit on the base (checked by Celmis's own git)", "passed",
              "harness", {slug: {"ref": p["ref"], "head_sha": p["head_sha"], "commits": 1}
                          for slug, p in pushed.items()})
    if held:
        names = [f"{slug}: {i['path']}" for slug, items in sorted(held.items()) for i in items]
        _evidence(session, run, "protected_paths", "Protected paths in the pushed branch: a "
                  "person approves the diff before the PR", "failed", "harness", {"repos": held})
        reason = ("the pushed branch changes protected paths, already on the remote; approving "
                  "this diff approves them: " + ", ".join(names))
    else:
        outside_any = {slug: p["outside_plan"] for slug, p in pushed.items()
                       if p["outside_plan"]}
        reason = _gate_reason(session, task, run, pol, outside_any, protected_seen=False,
                              step=step, ci=run_evidence.ci_files(pushed))
    _to_the_diff(session, task, run, pol, pushed, reason, step)


# ─── the checks on the applied commit ────────────────────────────────


def _checks(session, task, run, pol: policies.Policy) -> list[dict[str, str]]:  # noqa: ANN001
    """What runs on the applied commit: the plan's ``## Verify`` commands,
    for a step of a complex task the plan checks of its steps already merged
    (their code is in this base, so what checked it still holds), the
    policy's verify commands, then its hidden checks, each with where it came
    from. A command is run once."""
    plan = str((run.claim_spec or {}).get("plan") or "")
    found = [{"command": c, "source": "plan"} for c in plan_checks(plan)]
    found += [{"command": c, "source": "steps"} for c in _merged_steps_checks(session, task)]
    found += [{"command": c, "source": "policy"} for c in pol.verify_commands]
    seen: set[str] = set()
    found = [c for c in found if not (c["command"] in seen or seen.add(c["command"]))]
    found += [{"command": c, "source": "hidden"} for c in pol.hidden_checks]
    return found[:policies.MAX_VERIFY_COMMANDS]


def _merged_steps_checks(session, task) -> list[str]:  # noqa: ANN001
    """The plan checks of the merged steps of ``task``'s complex task, in
    their order: none for a task that is not a step."""
    from src.db.models import FactoryTask

    if not task.parent_id:
        return []
    done = {T.MERGED.value, T.MEASURING.value, T.MEASURED.value}
    siblings = session.scalars(sa.select(FactoryTask).where(
        FactoryTask.parent_id == task.parent_id, FactoryTask.id != task.id,
        FactoryTask.status.in_(done)).order_by(FactoryTask.external_id))
    out: list[str] = []
    for sib in siblings:
        plan = _latest_artifact(session, sib.id, "plan")
        out += list((plan.structured or {}).get("verify_commands") or []) if plan else []
    return out


def _start_checks(session, task, run, diff_row, pol: policies.Policy, step: _Step) -> None:  # noqa: ANN001
    """The VERIFY run of the applied commits, made in the same commit as the
    diff that names it; the task waits in VERIFYING until it ends. In a
    workspace switched off, or as the licence ends, no run starts: the task
    ends cancelled with why, its commits kept on refs/celmis."""
    from src.ee.factory import winddown

    stopped = winddown.refusal(session, task.workspace_id)
    if stopped is not None:
        if _move(session, task, T.VERIFYING, T.CANCELLED, stopped, step=step):
            session.commit()
            _discard_series(run)
        else:
            session.rollback()
        return
    structured = diff_row.structured
    spec = run.claim_spec or {}
    extra = {key: spec.get(key) for key in ("plan", "plan_sha256", "allowed_paths",
                                            "snapshot_hash")}
    extra["verify_commands"] = [c["command"] for c in structured["checks"]]
    heads = {slug: info["head_sha"] for slug, info in structured["repos"].items()}
    # The series stays for the gate after the checks (_series_needed).
    try:
        _make_run(session, task, Stage.VERIFY, pol, extra, T.VERIFYING,
                  run_id=structured["checks_run_id"], heads=heads)
    except Exception as exc:  # noqa: BLE001 — checks nobody can start fail the task
        session.rollback()
        logger.warning("factory_checks_not_started task=%s", task.id, exc_info=True)
        _fail(session, task, f"the checks cannot be started: {type(exc).__name__}: {exc}"[:500],
              expected=T.VERIFYING, step=step)


def _checks_diff(session, task, run):  # noqa: ANN001,ANN202
    """The diff of implementation ``run`` when checks were made for it."""
    diff = _artifact_for_run(session, task.id, "diff", run.id)
    return diff if diff is not None and (diff.structured or {}).get("checks_run_id") else None


def _checks_failed(session, task, run) -> bool:  # noqa: ANN001
    diff = _checks_diff(session, task, run)
    return diff is not None and (diff.structured or {}).get("checks_passed") is False


def _checks_waiting(session, task):  # noqa: ANN001,ANN202
    """``(implementation, its diff, the VERIFY run)`` while that run's checks
    have not been taken up yet, else None."""
    from src.db.models import FactoryRun

    impl = [r for r in _runs(session, task.id, Stage.IMPLEMENT.value)
            if r.status == R.COMPLETE.value]
    diff = _checks_diff(session, task, impl[-1]) if impl else None
    if diff is None or diff.structured.get("checks_passed") is not None:
        return None
    return impl[-1], diff, session.get(FactoryRun, diff.structured["checks_run_id"])


def _after_checks(session, task, run, diff, verify, now: datetime) -> None:  # noqa: ANN001
    """The VERIFY run ended: whoever takes the step (one conditional UPDATE
    of the task's time) records the checks and moves the task on, once the
    run that tries the failed ones on the base (when there is one) ended too."""
    from src.db.models import FactoryRun, FactoryTask

    if verify is not None and verify.status in {s.value for s in RUN_LIVE}:
        return
    base_id = (diff.structured or {}).get("baseline_run_id")
    baseline = session.get(FactoryRun, base_id) if base_id else None
    if baseline is not None and baseline.status in {s.value for s in RUN_LIVE}:
        return
    claimed = session.execute(
        sa.update(FactoryTask)
        .where(FactoryTask.id == task.id, FactoryTask.status == T.VERIFYING.value,
               FactoryTask.updated_at == task.updated_at)
        .values(updated_at=now).execution_options(synchronize_session=False)).rowcount
    session.commit()
    if claimed != 1:
        return
    session.refresh(task)
    try:
        _record_checks(session, task, run, diff, verify, _Step(task.id, now))
    except _StepLost:
        session.rollback()


#: Why a change whose failing checks fail on its base too waits for a person.
FAILS_ON_BASE = ("These checks fail on the base too, before this change: {}. They say "
                 "nothing of the change. Read the diff and the checks' output before "
                 "approving.")


def _failed_checks(verify) -> list[str]:  # noqa: ANN001
    """The commands of ``verify`` (a VERIFY run) that ran and failed."""
    if verify is None or verify.status != R.COMPLETE.value:
        return []
    return [str(c.get("command")) for c in (verify.result or {}).get("checks") or []
            if c.get("kind") == "check" and c.get("outcome") == "failed"]


def _start_baseline(session, task, run, diff, structured: dict, failed: list[str]) -> bool:  # noqa: ANN001
    """Run the checks that failed again, on the base the change was made on,
    before the agent is told it broke them: one that fails there too is the
    place's or the repository's, not the change's. True when the task now
    waits for that run (or moved on meanwhile); False when it cannot start,
    and the checks are taken as they are."""
    pol = policies.for_task(session, task)
    spec = run.claim_spec or {}
    extra = {key: spec.get(key) for key in ("plan", "plan_sha256", "allowed_paths",
                                            "snapshot_hash")}
    extra["verify_commands"] = failed
    base = {slug: info["base_sha"] for slug, info in structured["repos"].items()}
    structured["baseline_run_id"] = str(uuid.uuid4())
    diff.structured = structured
    try:
        _make_run(session, task, Stage.VERIFY, pol, extra, T.VERIFYING,
                  run_id=structured["baseline_run_id"], heads=base)
    except Exception:  # noqa: BLE001 — without a baseline the checks stand as they are
        session.rollback()
        logger.warning("factory_checks_baseline_not_started task=%s", task.id, exc_info=True)
        return False
    return True


def _record_checks(session, task, run, diff, verify, step: _Step) -> None:  # noqa: ANN001
    from src.db.models import FactoryRun

    structured = dict(diff.structured)
    sources = [c["source"] for c in structured["checks"]]
    done = verify is not None and verify.status == R.COMPLETE.value
    results = list((verify.result or {}).get("checks") or []) if done else []
    failed = _failed_checks(verify)
    base_id = structured.get("baseline_run_id")
    if base_id:
        baseline = session.get(FactoryRun, base_id)
        on_base = set(_failed_checks(baseline))
        for check in (baseline.result or {}).get("checks") or [] if baseline is not None else []:
            if check.get("kind") != "check" or check.get("command") not in failed:
                continue
            hidden = any(c["source"] == "hidden" and c["command"] == check.get("command")
                         for c in structured["checks"])
            title = ("Hidden check, on the base" if hidden
                     else f"On the base: {check.get('command')}")
            _evidence(session, baseline, "check", title, str(check.get("outcome") or "not_run"),
                      "harness", {"command": check.get("command"), "source": "baseline",
                                  "exit_code": check.get("exit_code"),
                                  "output": "" if hidden else str(check.get("output") or "")})
        structured["failing_on_base"] = [c for c in failed if c in on_base]
    ran = 0
    for check in results:
        source = "install"
        if check.get("kind") == "check":
            source = sources[ran] if ran < len(sources) else "plan"
            ran += 1
        if base_id:
            continue    # its evidence was kept before the run on the base
        title = ("Hidden check (only people see it)" if source == "hidden"
                 else f"{'Install' if source == 'install' else 'Check'}: {check.get('command')}")
        _evidence(session, verify, "check", title, str(check.get("outcome") or "not_run"),
                  "harness", {"command": check.get("command"), "source": source,
                              "exit_code": check.get("exit_code"),
                              "output": str(check.get("output") or "")})
    if verify is not None and not done:
        _evidence(session, verify, "check", "The checks could not run", "not_run", "harness",
                  {"output": verify.status_reason or verify.status})
    passed = done and ran == len(sources) and all(c.get("outcome") == "passed" for c in results)
    if failed and not base_id and _start_baseline(session, task, run, diff, structured, failed):
        return
    structured["checks_passed"] = passed
    # Checks that ran to the end, none of them failing, but not all of them
    # run (a program this place lacks): nothing the agent can fix, so the
    # diff goes to a person, said so, whatever the policy's diff gate.
    on_base = structured.get("failing_on_base") or []
    unrun = done and not passed and ran == len(sources) and all(
        c.get("command") in on_base for c in results if c.get("outcome") == "failed")
    if unrun and on_base:
        named = [c for c in on_base if not any(
            x["source"] == "hidden" and x["command"] == c for x in structured["checks"])]
        hidden = len(on_base) - len(named)
        listed = "; ".join(named + ([f"{hidden} hidden check(s)"] if hidden else []))
        structured["gated"] = True
        structured["gate_reason"] = FAILS_ON_BASE.format(listed)[:500]
    elif unrun:
        named = [str(c.get("command")) for c, src in zip(
            [c for c in results if c.get("kind") == "check"], sources, strict=False)
            if c.get("outcome") != "passed" and src != "hidden"]
        missing = _missing_programs(results)
        structured["gated"] = True
        structured["gate_reason"] = (
            "Celmis could not run every check here" + (f": {'; '.join(named)}" if named else "")
            + (f" ({', '.join(missing)} not installed there)" if missing else "")
            + ". Read the diff and the checks' output before approving.")[:500]
    diff.structured = structured
    if verify is not None and verify.status == R.CANCELLED.value:
        if _move(session, task, T.VERIFYING, T.CANCELLED,
                 f"the checks were cancelled: {verify.status_reason or 'no reason given'}",
                 step=step):
            session.commit()
        else:
            session.rollback()
        return
    if not passed and not unrun:
        why = (str((verify.result or {}).get("summary") or "") if done
               else f"they could not run: {verify.status_reason if verify else 'the run is gone'}")
        if not _move(session, task, T.VERIFYING, T.IMPLEMENTING,
                     f"the checks on attempt {run.attempt} did not pass ({why})", step=step):
            session.rollback()
            return
        session.commit()
        advance(session, task, heavy=False)
        return
    if structured.get("gated"):
        if _move(session, task, T.VERIFYING, T.AWAITING_DIFF_REVIEW,
                 str(structured.get("gate_reason") or "")[:500], step=step):
            session.commit()
            _held_by_a_stop(session, task, run, policies.for_task(session, task),
                            str(structured.get("gate_reason") or ""))
        else:
            session.rollback()
        return
    session.commit()
    publish(session, task, diff, step)


def _previous_checks(session, task) -> str | None:  # noqa: ANN001
    """What the checks found on the task's latest implementation, when they
    did not pass: for its next implementation's prompt."""
    from src.db.models import FactoryRun

    impl = [r for r in _this_start(session, task) if r.stage == Stage.IMPLEMENT.value]
    diff = _checks_diff(session, task, impl[-1]) if impl else None
    if diff is None or diff.structured.get("checks_passed") is not False:
        return None
    return _checks_note(session.get(FactoryRun, diff.structured["checks_run_id"]),
                        diff.structured["checks"], diff.structured.get("failing_on_base") or [])


#: What a shell says of a program it cannot find: ``sh: 1: tsc: not found``,
#: ``bash: tsc: command not found``, ``env: 'node': No such file or directory``.
_NOT_FOUND = re.compile(r"([A-Za-z0-9_.+-]{1,64})'?: (?:command )?not found|"
                        r"env: '?([A-Za-z0-9_.+-]{1,64})'?: No such file or directory")


def _missing_programs(results: list[dict]) -> list[str]:
    """The programs the checks that were not run could not find, each once."""
    out: list[str] = []
    for c in results:
        if c.get("kind") != "check" or c.get("outcome") == "passed":
            continue
        for m in _NOT_FOUND.finditer(str(c.get("output") or "")):
            name = m.group(1) or m.group(2)
            if name and name not in out and not name.isdigit():
                out.append(name)
    return out[:5]


def _checks_note(verify, checks: list[dict], on_base: list[str] = ()) -> str:  # noqa: ANN001
    """Each check that did not pass, for the agent: the command, its exit
    code and the end of its output; a hidden check only as "a hidden check
    failed", nothing of its command or its output. One that fails on the base
    too is said to: the agent need not make it pass."""
    if verify is None or verify.status != R.COMPLETE.value:
        return ("The checks could not run: "
                f"{(verify.status_reason if verify is not None else '') or 'no reason given'}")
    lines: list[str] = []
    ran = 0
    for check in (verify.result or {}).get("checks") or []:
        source = "install"
        if check.get("kind") == "check":
            source = checks[ran]["source"] if ran < len(checks) else "plan"
            ran += 1
        if check.get("outcome") == "passed":
            continue
        if source == "hidden":
            if "- a hidden check failed" not in lines:
                lines.append("- a hidden check failed")
            continue
        what = "Installing the dependencies with" if source == "install" else "The check"
        if source != "install" and check.get("command") in on_base:
            lines.append(f"- The check `{check.get('command')}` fails on the base too, before "
                         "your change: leave it, unless the task is to fix it.")
            continue
        tail = str(check.get("output") or "")[-3000:]
        lines.append(f"- {what} `{check.get('command')}` "
                     f"{'was not run' if check.get('outcome') == 'not_run' else 'failed'} "
                     f"(exit {check.get('exit_code')}):\n{tail}")
    return "\n".join(lines)[:MAX_TEXT]


def _checks_line(diff_row) -> list[str]:  # noqa: ANN001
    """The PR body's word on the checks: which passed, or that none ran."""
    structured = diff_row.structured or {}
    checks = structured.get("checks") or []
    if not checks:
        # The same for a server and a local run: the checks are the plan's
        # `## Verify` commands and the policy's, and here there were none.
        return ["- Checks: none ran. The plan named no `## Verify` commands and the "
                "workspace's policy has no verify commands or hidden checks."]
    on_base = structured.get("failing_on_base") or []
    if on_base and structured.get("checks_passed") is False:
        shown = [c["command"] for c in checks
                 if c["source"] != "hidden" and c["command"] in on_base]
        lines = ["- Checks: some fail on the base too, before this change, so they say nothing "
                 "of it; a person read the diff. Failing on the base:"]
        if shown:
            lines += ["", _fenced("\n".join(shown))]
        if len(shown) < len(on_base):
            lines.append(f"  and {len(on_base) - len(shown)} hidden check(s)")
        return lines
    if structured.get("checks_passed") is not True:
        return ["- Checks: the plan's verify commands and hidden checks have not run on this "
                "change."]
    shown = [c["command"] for c in checks if c["source"] != "hidden"]
    hidden = len(checks) - len(shown)
    lines = ["- Checks run by Celmis on its own server, on this commit, offline; each passed:"]
    if shown:
        lines += ["", _fenced("\n".join(shown))]
    if hidden:
        lines.append(f"  and {hidden} hidden check(s) of the workspace's policy")
    return lines


#: How a diff's reason starts when its agent said the work is not finished.
UNFINISHED = "the agent says the work is not finished: "
UNVERIFIED = "the agent says part of the change is unverified: "


#: What holds a diff the policy would let through, by the start of its
#: reason (:func:`_gate_reason`), as the pages name it (web/lib/factory-complex.ts
#: ``HardStop``).
STOPS: tuple[tuple[str, str], ...] = (
    ("files outside the approved plan", "policy"),
    ("the series changed protected paths", "protected_path"),
    ("the pushed branch changes protected paths", "protected_path"),
    ("files that run in CI changed", "ci_file"),
    ("protected paths changed", "protected_path"),
    (UNFINISHED, "policy"),
    (UNVERIFIED, "policy"),
    ("the secrets check did not pass", "secret"),
)
#: How a reason ends when the money limit refused the next run.
OVER_LIMIT = "limit, and another run's budget would pass it"
#: What a person does when the secrets check could not read the secrets.
SECRETS_UNREADABLE_FIX = ("Give the git connection read access to the repository's CI "
                          "secrets (on GitHub, the token's \"Secrets: read\" permission), or "
                          "review the diff yourself")


def stop_of(reason: str) -> str | None:
    """The hard stop a gate reason or a failure names, if it names one; a PR
    Celmis held back from the merge at L2 is one (a policy's, unless it names
    a stop of its own)."""
    if reason.startswith(deploy.MERGE_HELD):
        rest = reason[len(deploy.MERGE_HELD):]
        return next((kind for start, kind in STOPS if start in rest), "policy")
    for start, kind in STOPS:
        if reason.startswith(start):
            return kind
    return "budget" if OVER_LIMIT in reason else None


def _held_by_a_stop(session, task, run, pol: policies.Policy, reason: str) -> None:  # noqa: ANN001
    """A diff the workspace's autonomy would have let through waits for a
    person all the same: the artefact rules keep it as a blocker."""
    if reason and not pol.diff_gate:
        rule = reason.split(":", 1)[0].split(".", 1)[0].removeprefix("the ")
        action = SECRETS_UNREADABLE_FIX if "could not be read" in reason else ""
        _emit(session, "policy_denied", task, run=run, rule=rule[:80], detail=reason,
              action=action)


#: What an agent writes on such a line when it has nothing to say.
_NOTHING = re.compile(r"(?:none|n/?a|nothing|no(?:ne)?\.?|-|—)\.?", re.IGNORECASE)


def _said_all(run, prefix: str) -> list[str]:  # noqa: ANN001
    """Every ``prefix`` line of the run's summary that says something, in
    order: ``none`` and the like say nothing."""
    out = []
    for line in str((run.result or {}).get("summary") or "").splitlines():
        text = line.strip().strip("*_`> ").strip()
        if text.lower().startswith(prefix.lower()):
            said = text[len(prefix):].strip().strip("*_`").strip()
            if not _NOTHING.fullmatch(said):
                out.append(said or "no reason given")
    return out


def _said(run, prefix: str) -> str:  # noqa: ANN001
    """The last ``prefix`` line that says something: the summary ends with
    it (UNFINISHED_FORMAT), and a draft of it earlier is not the word."""
    said = _said_all(run, prefix)
    return said[-1] if said else ""


def manual_checks(run) -> list[str]:  # noqa: ANN001
    """The checks the agent says only a person can make by hand (its
    summary's ``Manual check:`` lines): they hold nothing."""
    from src.factory.protocol import MANUAL_PREFIX

    return _said_all(run, MANUAL_PREFIX)[:20]


def unfinished(run) -> str:  # noqa: ANN001
    """What the implementation's agent said it could not finish (its summary's
    ``Incomplete:`` line, :data:`~src.factory.protocol.UNFINISHED_PREFIX`), or ""."""
    from src.factory.protocol import UNFINISHED_PREFIX

    return _said(run, UNFINISHED_PREFIX)


def unverified(run) -> str:  # noqa: ANN001
    """What the agent said its change relies on and it could not check (its
    summary's ``Unverified:`` line), or ""."""
    from src.factory.protocol import UNVERIFIED_PREFIX

    return _said(run, UNVERIFIED_PREFIX)


#: An ``Unverified:`` line the PR's CI settles: it ends ``(CI: <jobs>)``.
_BY_CI = re.compile(r"\(\s*CI\s*:\s*(?:[^()]|\([^()]*\))+\)\s*\.?\s*$", re.IGNORECASE)


def unverified_by_ci(said: str) -> bool:
    """The agent says the PR's CI checks what it could not (a job on a
    platform it could not run): the diff goes on where the policy lifts the
    gate, and the merge waits for that CI (L2 merges only on green, a red one
    is reworked)."""
    return bool(_BY_CI.search(said))


def _gate_reason(session, task, run, pol: policies.Policy, outside_any: dict,  # noqa: ANN001
                 *, protected_seen: bool, step: _Step, ci: list[str] = ()) -> str:
    """Why this diff waits for a person although the policy may lift the
    gate; empty when nothing keeps it. Asked only when the policy lifts it."""
    manual = manual_checks(run)
    if manual:
        _evidence(session, run, "manual_check", "Checks only a person can make by hand; the "
                  "pull request lists them and they hold nothing", "not_run", "agent",
                  {"checks": manual})
    if outside_any:
        return "files outside the approved plan: " + ", ".join(
            p for ps in outside_any.values() for p in ps)
    if protected_seen:
        return "the series changed protected paths"
    said = unfinished(run)
    if said:
        return f"{UNFINISHED}{said}"[:500]
    said = unverified(run)
    if said and not unverified_by_ci(said):
        return f"{UNVERIFIED}{said}"[:500]
    if said:
        _evidence(session, run, "unverified", "What the agent could not check; the PR's CI "
                  "checks it", "not_run", "agent", {"said": said[:2000]})
    if pol.diff_gate:
        return ""
    if ci:
        return "files that run in CI changed: " + ", ".join(ci)
    hosting = get_hosting()
    results: dict[str, dict[str, Any]] = {}
    failed: list[str] = []
    for slug in task.repo_slugs or []:
        step.touch(session)
        try:
            check = hosting.secrets_check(hosting.remote(task.workspace_id, slug))
            passed, detail = bool(check.passed), str(check.detail)[:300]
        except Exception as exc:  # noqa: BLE001 — a check that cannot run did not pass
            passed, detail = False, f"the check could not run: {type(exc).__name__}"
        results[slug] = {"passed": passed, "detail": detail}
        if not passed:
            failed.append(f"{slug}: {detail}")
    _evidence(session, run, "secrets_check", "The repository's CI secrets check (§17.9)",
              "failed" if failed else "passed", "harness", results)
    return ("the secrets check did not pass, so the diff gate stays: " + "; ".join(failed)
            if failed else "")


def _matches(path: str, glob: str) -> bool:
    from pathlib import PurePosixPath

    return path == glob or PurePosixPath(path).full_match(glob)


def _diff_document(pushed: dict[str, dict[str, Any]]) -> str:
    parts = []
    for slug, p in sorted(pushed.items()):
        parts.append(f"# {slug}: {p['base_sha']}..{p['head_sha']} ({p['ref']})\n")
        parts.append(f"Every file this changes ({len(p['files'])}):")
        parts.extend(f"  {status} {name}" for status, name in p["files"])
        parts.append("")
        if p["outside_plan"]:
            parts.append("Files outside the approved plan: " + ", ".join(p["outside_plan"]) + "\n")
        if p.get("local"):
            parts.append(f"Pushed from the developer's own machine to {p['ref']}, checked on "
                         "the remote by Celmis.\n")
        if p.get("protected"):
            parts.append("Protected paths this branch changes (it is on the remote already; "
                         "approving this diff approves them):")
            for item in p["protected"]:
                targets = "".join(f" (points at {t!r})" for _n, t in item["symlink_targets"])
                parts.append(f"  {item['path']}: {', '.join(item['reasons'])}{targets}")
            parts.append("")
        if p["not_shown"]:
            parts.append("Files whose diff is not shown here in full (an approval names them): "
                         + ", ".join(p["not_shown"]) + "\n")
        parts.append(p["diff"])
    return "\n".join(parts)


def _approved_tokens(session, task, run) -> dict[str, str]:  # noqa: ANN001
    """The approval tokens a person approved for this run's protected paths."""
    row = _artifact_for_run(session, task.id, "protected", run.id)
    if row is None or _approval(session, task.id, "protected", row.id) is None:
        return {}
    return {slug: str(info.get("approval_token") or "")
            for slug, info in ((row.structured or {}).get("repos") or {}).items()}


def _needs_a_person(item) -> bool:  # noqa: ANN001
    """A protected change autonomy L2 still asks a person about: a symlink or
    a submodule, which may point outside the repository."""
    return any(r.startswith(("symlink (", "submodule (")) for r in item.reasons)


def approved_protected(session, task, run_id: str) -> set[str]:  # noqa: ANN001
    """The protected paths (``slug: path``) a person approved before the push
    for run ``run_id``. The approval holds those paths' exact changes (its
    token): a series that changed them otherwise was held again, so what was
    pushed of them is what the person read, and nothing asks about it twice."""
    row = _artifact_for_run(session, task.id, "protected", run_id)
    if row is None or _approval(session, task.id, "protected", row.id) is None:
        return set()
    return {f"{slug}: {item.get('path')}"
            for slug, info in ((row.structured or {}).get("repos") or {}).items()
            for item in info.get("items") or [] if isinstance(item, dict)}


def _protected_sections(series: str, paths: set[str]) -> tuple[list[tuple[str, str]], set[str]]:
    """The parts of ``series`` that change ``paths``, and the paths none was found for."""
    found = [(name, text) for name, text in clones.diff_sections(series)
             if name in paths]
    return found, paths - {name for name, _ in found}


def _hold_for_protected(session, task, run, held: dict[str, dict[str, Any]],  # noqa: ANN001
                        step: _Step) -> None:
    lines = ["The agent's series changes paths a person approves before anything is pushed.", ""]
    not_shown: list[str] = []
    structured_repos: dict[str, dict[str, Any]] = {}
    for slug, info in sorted(held.items()):
        lines.append(f"{slug}:")
        for item in info["items"]:
            targets = "".join(f" (commit {n} points it at {t!r})"
                              for n, t in item["symlink_targets"])
            lines.append(f"  {item['path']}: {', '.join(item['reasons'])}{targets}")
        sections, missing = _protected_sections(info["series"],
                                                {i["path"] for i in info["items"]})
        text, cut = clones.cut_sections(sections)
        lines += ["", f"The series' changes to these paths in {slug}:", "", text]
        if missing:
            lines.append("No part of the series names these paths by themselves (read the "
                         "series): " + ", ".join(sorted(missing)))
        not_shown += [f"{slug}: {name}" for name in (*cut, *sorted(missing))]
        structured_repos[slug] = {k: v for k, v in info.items() if k != "series"}
    _add_artifact(session, task, "protected", "\n".join(lines) + "\n",
                  {"run_id": run.id, "repos": structured_repos,
                   "not_shown": list(dict.fromkeys(not_shown))}, author="celmis")
    if not _move(session, task, T.VERIFYING, T.AWAITING_PATCH_APPROVAL,
                 "protected paths wait for a person's approval", step=step):
        session.rollback()
        return
    session.commit()


# ─── the branch, the PR and the review ───────────────────────────────


def _fenced(text: str) -> str:
    """``text`` as a fenced block longer than any run of backticks in it: in a
    code block neither GitHub nor GitLab turns ``@name`` into a mention or
    ``owner/repo#N`` into a cross-reference."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _pr_body(task, run, diff_row, gated: bool) -> str:  # noqa: ANN001
    summary = patches.clean_agent_text(str((run.result or {}).get("summary") or ""))
    who = ("The commit was pushed from the developer's own machine, with their own git access; "
           "an agent wrote the change there from a plan a person approved in Celmis, and Celmis "
           "checked the pushed commit on the remote." if _is_local(run)
           else "The commits are by the Celmis bot. An agent wrote the change from a plan a "
                "person approved in Celmis.")
    lines = [
        f"Opened by the Celmis Software Factory for {task_key(task)}: {task.title}",
        "",
        who,
        "",
        f"- Agent run: `{run.id}`",
        f"- Plan: approved in Celmis (sha256 `{(run.claim_spec or {}).get('plan_sha256', '')}`)",
        (f"- Diff: reviewed in Celmis before this pull request (sha256 `{diff_row.sha256}`)"
         if gated and _is_local(run) else
         f"- Diff: reviewed in Celmis before this branch existed (sha256 `{diff_row.sha256}`)"
         if gated else "- Diff: the workspace's policy does not ask for a review before the PR, "
                       "and the repository passed the secrets check"),
        *_checks_line(diff_row),
        *run_evidence.pr_lines((diff_row.structured or {}).get("repos") or {}, _fenced),
        "",
        "The Celmis review on this pull request is advice from an LLM, not a passed check.",
        "",
        "The agent's summary, in its own words, not checked by Celmis:",
        "",
        _fenced(summary or "(none)"),
    ]
    return "\n".join(lines)[:60_000]


def publish(session, task, diff_row, step: _Step) -> None:  # noqa: ANN001
    """In VERIFYING, holding ``step``: push the branch ``celmis/<key>-a<N>``
    at the reviewed commit, open the PR (a draft) with a body Celmis writes,
    or find the one already open for that branch, queue the Celmis review
    (advice from an LLM), and the task is ``pr_open``. When the provider
    refuses, or anything else stops it, the task waits at the diff gate again
    with the reason, so a person can try once more."""
    try:
        _publish(session, task, diff_row, step)
    except _StepLost:
        session.rollback()
        logger.info("factory_step_taken_over task=%s", task.id)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("factory_publish_failed task=%s", task.id, exc_info=True)
        reason = (f"the pull request could not be opened: {type(exc).__name__}; approve the "
                  "diff to try again")
        if _move(session, task, T.VERIFYING, T.AWAITING_DIFF_REVIEW, reason, step=step):
            session.commit()
        else:
            session.rollback()


def _publish(session, task, diff_row, step: _Step) -> None:  # noqa: ANN001
    from src.db.models import FactoryRun

    structured = diff_row.structured or {}
    run = session.get(FactoryRun, structured.get("run_id"))
    if run is None:
        _fail(session, task, "the diff names a run that is gone", expected=T.VERIFYING, step=step)
        return
    gated = _approval(session, task.id, "diff", diff_row.id) is not None
    hosting = get_hosting()
    # A rework's run carries the open PR's branch; a branch is never forced.
    branch = run.branch or patches.attempt_ref(task_key(task), run.attempt, as_branch=True)
    opened: dict[str, dict[str, Any]] = {}
    title = f"{task_key(task)}: {task.title}"[:250]
    body = _pr_body(task, run, diff_row, gated)
    try:
        for slug, info in sorted((structured.get("repos") or {}).items()):
            remote: RemoteRepo = hosting.remote(task.workspace_id, slug)
            step.touch(session)
            if info.get("local"):
                # The developer pushed the branch: it is not pushed again,
                # only read, and the PR opens only while it is still at the
                # commit whose diff was reviewed.
                branch = info["ref"]
                now_at = clones.fetch_base(clones.clone_dir(task.workspace_id, slug), remote.url,
                                           branch, clones.pushed_ref(task.id),
                                           token=remote.token, username=remote.username,
                                           schemes=remote.schemes)
                if now_at != info["head_sha"]:
                    raise patches.PushFailed(f"{branch} on the remote moved to {now_at} after "
                                             f"its diff ({info['head_sha']}) was read; reject "
                                             "this diff")
            else:
                patches.push_commits(clones.clone_dir(task.workspace_id, slug), remote.url,
                                     branch, info["head_sha"], remote.token,
                                     username=remote.username, as_branch=True,
                                     schemes=remote.schemes)
            step.touch(session)
            pull = hosting.find_pull(remote, head=branch) or hosting.open_pull(
                remote, head=branch, base=info["base_branch"], title=title, body=body)
            opened[slug] = {"provider": remote.provider, "full_name": remote.full_name,
                            "number": pull.number, "url": pull.url, "branch": branch,
                            "head_sha": info["head_sha"]}
    except (HostingError, patches.PushFailed, patches.RemoteRefused, patches.InvalidRef,
            clones.CloneError, KeyError) as exc:
        reason = f"the pull request could not be opened: {exc}; approve the diff to try again"
        if opened:
            _add_artifact(session, task, "pr", json.dumps(opened, sort_keys=True),
                          {"run_id": run.id, "repos": opened, "partial": True}, author="celmis")
        if not _move(session, task, T.VERIFYING, T.AWAITING_DIFF_REVIEW, reason[:500],
                     step=step):
            session.rollback()
            return
        session.commit()
        return
    reviews: dict[str, str | None] = {}
    for slug, pr in opened.items():
        try:
            remote = hosting.remote(task.workspace_id, slug)
            reviews[slug] = hosting.request_review(remote, pr["number"],
                                                   workspace_id=task.workspace_id,
                                                   user_id=task.accountable_user_id or "default")
        except Exception as exc:  # noqa: BLE001 — the PR stands; the review is advice
            logger.warning("factory_review_not_queued task=%s err=%s", task.id,
                           type(exc).__name__)
            reviews[slug] = None
        pr["review_run_id"] = reviews[slug]
    _add_artifact(session, task, "pr", json.dumps(opened, sort_keys=True),
                  {"run_id": run.id, "repos": opened}, author="celmis")
    first = next(iter(opened.values()))
    session.execute(sa.update(FactoryRun).where(FactoryRun.id == run.id).values(
        pr_url=first["url"], review_run_id=first.get("review_run_id"))
        .execution_options(synchronize_session=False))
    _evidence(session, run, "review", "Celmis review of the PR: advice from an LLM, not a check",
              "not_run", "review", {"advisory": True, "review_run_ids": reviews})
    if not _move(session, task, T.VERIFYING, T.PR_OPEN, step=step):
        # Someone else holds the step now: they find this PR open and record it.
        session.rollback()
        logger.info("factory_step_taken_over task=%s", task.id)
        return
    session.commit()
    _audit("factory.pr_opened", task, actor="factory",
           detail={"run_id": run.id, "pulls": {s: p["url"] for s, p in opened.items()}})


# ─── a person's decisions ────────────────────────────────────────────


def _record(session, task, *, gate: str, decision: str, artifact, user_id: str,  # noqa: ANN001
            snapshot: str = "", comments: list | None = None) -> None:
    from src.db.models import FactoryApproval

    session.add(FactoryApproval(id=str(uuid.uuid4()), workspace_id=task.workspace_id,
                                task_id=task.id, artifact_id=artifact.id,
                                artifact_sha256=artifact.sha256, snapshot_hash=snapshot,
                                gate=gate, decision=decision, comments=comments or [],
                                decided_by=user_id))


def _awaiting(session, task, status: TaskStatus, kind: str, sha256: str):  # noqa: ANN001,ANN202
    if task.status != status.value:
        raise GateRefused(409, f"the task is {task.status}, not {status.value}")
    row = _latest_artifact(session, task.id, kind)
    if row is None or row.sha256 != sha256:
        raise GateRefused(409, f"that is not the {kind} awaiting a decision; read the task again")
    return row


def _confirmed(row, files_not_shown: list[str] | None) -> list[str]:  # noqa: ANN001
    """What an approval of ``row`` confirms it approves unseen: exactly the
    files the artifact says it does not show in full, or the approval is
    refused."""
    unseen = [str(n) for n in (row.structured or {}).get("not_shown") or []]
    if unseen and sorted(set(files_not_shown or [])) != sorted(set(unseen)):
        raise GateRefused(422, "the diff of these files is not shown in full; approve with "
                               "files_not_shown naming exactly them: " + "; ".join(unseen))
    return unseen


def approve_plan(session, task, *, user, sha256: str, allowed_paths: list[str] | None = None,
                 ip: str | None = None) -> None:  # noqa: ANN001
    """A person approves exactly the plan whose sha256 they name, and the
    implementation run is made with it and its file boundary. A complex
    task's plan is its steps: they are made (src/ee/factory/complex.py)."""
    from src.ee.factory import complex as cx

    if cx.is_complex(task):
        cx.approve_decomposition(session, task, user=user, sha256=sha256, ip=ip)
        return
    plan = _awaiting(session, task, T.AWAITING_PLAN_APPROVAL, "plan", sha256)
    paths = list(allowed_paths) if allowed_paths else list(
        (plan.structured or {}).get("allowed_paths") or [])
    if not paths:
        raise GateRefused(422, "the plan names no files it may change; approve it with "
                               "allowed_paths")
    bad = [p for p in paths if not check_path(p)]
    if bad or len(paths) > MAX_PATHS:
        raise GateRefused(422, "allowed_paths are relative paths or globs inside the repository")
    snapshot = _snapshot(task, _fragments(session, task))
    _record(session, task, gate="plan", decision="approved", artifact=plan, user_id=user.id,
            snapshot=snapshot, comments=[{"allowed_paths": paths}])
    if not _move(session, task, T.AWAITING_PLAN_APPROVAL, T.IMPLEMENTING):
        session.rollback()
        raise GateRefused(409, "the task moved on while the plan was approved")
    session.commit()
    _audit("factory.plan_approved", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256, "allowed_paths": paths})
    advance(session, task, heavy=False)


def reject_plan(session, task, *, user, sha256: str, reason: str = "",
                comments: list[dict] | None = None, ip: str | None = None) -> None:  # noqa: ANN001
    """The plan goes back to the agent with the person's comments, all of
    them in one batch (each ``{quote, line, text}``; a reason is a comment on
    the whole plan): one new plan run, whose prompt has this plan and every
    comment."""
    batch = [{"quote": str(c.get("quote") or ""), "line": c.get("line"),
              "text": str(c.get("text") or "").strip()} for c in comments or []]
    if reason.strip():
        batch.append({"quote": "", "line": None, "text": reason.strip()})
    batch = [c for c in batch if c["text"]]
    if not batch:
        raise GateRefused(422, "say what to change: a reason or at least one comment")
    if len(batch) > MAX_PLAN_COMMENTS:
        raise GateRefused(422, f"at most {MAX_PLAN_COMMENTS} comments in one batch")
    plan = _awaiting(session, task, T.AWAITING_PLAN_APPROVAL, "plan", sha256)
    _record(session, task, gate="plan", decision="changes_requested", artifact=plan,
            user_id=user.id, comments=batch)
    if not _move(session, task, T.AWAITING_PLAN_APPROVAL, T.PLANNING,
                 f"a person sent the plan back with {len(batch)} comment(s)"):
        session.rollback()
        raise GateRefused(409, "the task moved on while the plan was rejected")
    session.commit()
    _audit("factory.plan_rejected", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256, "comments": len(batch)})
    _next_run(session, task, Stage.PLAN, _plan_extra(session, task))


#: Where a person may change a manual task's text, and what follows: before
#: a plan waits, the next run reads it (a run already made from the old text
#: is not taken: :func:`_stale`); from the plan's gate on, :func:`replan`.
EDITABLE = (T.NEW, T.CLARIFYING, T.PLANNING, *REPLAN_FROM)


def edit_task(session, task, *, user, title: str | None, description: str | None,  # noqa: ANN001
              ip: str | None = None) -> None:
    """A person changes a manual task's title or text: a new brief version,
    audited. While its plan waits or after it was approved, the plan goes back
    for approval (:func:`replan`). Commits."""
    if task.source != "manual":
        raise GateRefused(409, "a tracker task's text is its issue's; edit it in the tracker")
    if TaskStatus(task.status) not in EDITABLE:
        raise GateRefused(409, f"the task is {task.status}: its change is made already; "
                               "decide on it at its gate")
    brief = _latest_artifact(session, task.id, "brief")
    old_text = brief.content if brief is not None else ""
    new_title = (title or "").strip() or task.title
    new_text = old_text if description is None else description
    if new_title == task.title and new_text == old_text:
        raise GateRefused(422, "nothing changed")
    from src.db.models import FactoryTask

    expected, title_changed = task.status, new_title != task.title
    if not _still(session, task, TaskStatus(expected)):
        session.rollback()
        raise GateRefused(409, "the task moved on while it was edited")
    session.execute(sa.update(FactoryTask).where(FactoryTask.id == task.id)
                    .values(title=new_title).execution_options(synchronize_session=False))
    version = None
    if new_text != old_text:
        version = _add_artifact(session, task, "brief", new_text, {}, author=f"user:{user.id}"
                                ).version
    session.commit()
    session.refresh(task)
    _audit("factory.task_edited", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"title_changed": title_changed, "brief_version": version,
                   "status": expected})
    replan(session, task)


def approve_protected(session, task, *, user, sha256: str,  # noqa: ANN001
                      files_not_shown: list[str] | None = None, ip: str | None = None) -> None:
    """A person approves exactly the protected paths and their diff shown;
    the series is applied with that approval and pushed to refs/celmis, and
    its diff then waits for a person whatever the policy says."""
    from src.db.models import FactoryRun

    row = _awaiting(session, task, T.AWAITING_PATCH_APPROVAL, "protected", sha256)
    unseen = _confirmed(row, files_not_shown)
    _record(session, task, gate="protected", decision="approved", artifact=row, user_id=user.id,
            comments=[{"files_not_shown": unseen}] if unseen else [])
    if not _move(session, task, T.AWAITING_PATCH_APPROVAL, T.VERIFYING):
        session.rollback()
        raise GateRefused(409, "the task moved on while the paths were approved")
    session.commit()
    _audit("factory.patch_approved", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256, "files_not_shown": unseen})
    run = session.get(FactoryRun, (row.structured or {}).get("run_id"))
    apply_series(session, task, run, _Step.take(session, task))


def approve_diff(session, task, *, user, sha256: str, files_not_shown: list[str] | None = None,
                 ip: str | None = None) -> None:  # noqa: ANN001
    """A person approves exactly the diff they read; the branch and the PR follow."""
    row = _awaiting(session, task, T.AWAITING_DIFF_REVIEW, "diff", sha256)
    unseen = _confirmed(row, files_not_shown)
    if _approval(session, task.id, "diff", row.id) is None:
        _record(session, task, gate="diff", decision="approved", artifact=row, user_id=user.id,
                comments=[{"files_not_shown": unseen}] if unseen else [])
    if not _move(session, task, T.AWAITING_DIFF_REVIEW, T.VERIFYING):
        session.rollback()
        raise GateRefused(409, "the task moved on while the diff was approved")
    session.commit()
    _audit("factory.diff_approved", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256, "files_not_shown": unseen})
    publish(session, task, row, _Step.take(session, task))


def reject(session, task, *, user, gate: str, sha256: str, reason: str,
           ip: str | None = None) -> None:  # noqa: ANN001
    """A person stops the task at the protected paths or the diff: cancelled,
    with the reason. Nothing that was pushed to refs/celmis becomes a branch."""
    status, kind = ((T.AWAITING_PATCH_APPROVAL, "protected") if gate == "protected"
                    else (T.AWAITING_DIFF_REVIEW, "diff"))
    row = _awaiting(session, task, status, kind, sha256)
    _record(session, task, gate=gate, decision="rejected", artifact=row, user_id=user.id,
            comments=[{"reason": reason}])
    if not _move(session, task, status, T.CANCELLED, f"rejected at the {kind} gate: {reason}"):
        session.rollback()
        raise GateRefused(409, "the task moved on while it was rejected")
    session.commit()
    _audit(f"factory.{kind}_rejected", task, actor=user.email, actor_id=user.id, ip=ip,
           detail={"sha256": sha256})


# ─── the PR's state ──────────────────────────────────────────────────


def poll_factory_prs(session, *, now: datetime | None = None, page: int = 0) -> list[str]:
    """Read the PR of every task in ``pr_open`` (and of every task cancelled
    within :data:`CANCELLED_PR_DAYS` that has one) through the provider, and
    follow it: merged → ``merged``, closed without a merge → ``cancelled``,
    reopened → ``pr_open`` again. Every such task, ``page`` at a time by id,
    however many there are. Returns the ids of the tasks it moved."""
    from src.db.models import FactoryArtifact, FactoryTask

    now = now or _now()
    page = page or BATCH * 5
    since = now - timedelta(days=CANCELLED_PR_DAYS)
    has_pr = sa.exists().where(FactoryArtifact.task_id == FactoryTask.id,
                               FactoryArtifact.kind == "pr")
    deploy_since = now - timedelta(hours=deploy.DEPLOY_WAIT_HOURS)
    wanted = sa.or_(FactoryTask.status.in_((T.PR_OPEN.value, T.MEASURING.value)),
                    sa.and_(FactoryTask.status == T.MERGED.value,
                            FactoryTask.updated_at >= deploy_since),
                    sa.and_(FactoryTask.status == T.CANCELLED.value,
                            FactoryTask.updated_at >= since, has_pr))
    hosting = get_hosting()
    moved: list[str] = []
    after = ""
    while True:
        tasks = list(session.scalars(sa.select(FactoryTask).where(wanted, FactoryTask.id > after)
                                     .order_by(FactoryTask.id).limit(page)))
        if not tasks:
            break
        after = tasks[-1].id
        for task in tasks:
            if task.status in (T.MERGED.value, T.MEASURING.value):
                followed = (deploy.follow_parent(session, task)
                            if getattr(task, "size_class", "") == "complex"
                            else deploy.follow_deploy(session, hosting, task, now))
            else:
                followed = _follow_pr(session, hosting, task)
            if followed:
                moved.append(task.id)
    _reconcile_blockers(session)
    return moved


def _reconcile_blockers(session) -> None:  # noqa: ANN001
    """Every open blocker whose cause went without an event (a dependency
    merged outside the pipeline) is resolved on the PR poll."""
    from src.db.models import FactoryArtefact, FactoryTask
    from src.ee.factory import artefacts

    roots = session.scalars(sa.select(FactoryArtefact.task_id).where(
        FactoryArtefact.kind == "blocker", FactoryArtefact.resolved_at.is_(None))
        .distinct().limit(BATCH * 5))
    for root_id in list(roots):
        root = session.get(FactoryTask, root_id)
        if root is None:
            continue
        try:
            if artefacts.reconcile(session, root):
                session.commit()
        except Exception:  # noqa: BLE001 — the next poll asks again
            session.rollback()
            logger.warning("factory_blockers_unreconciled task=%s", root_id, exc_info=True)


def _pull_states(hosting, task, pulls: dict[str, dict[str, Any]]) -> dict[str, Any]:  # noqa: ANN001
    return {slug: hosting.pull_state(hosting.remote(task.workspace_id, slug), int(p["number"]))
            for slug, p in pulls.items()}


#: Polls in a row a PR's rework fails the same way before a person is told.
MAX_REWORK_FAILURES = 3
#: Per task, the last way its rework failed and how many polls in a row did.
_REWORK_FAILURES: dict[str, tuple[str, int]] = {}


def _follow_pr(session, hosting, task) -> bool:  # noqa: ANN001
    row = _latest_artifact(session, task.id, "pr")
    pulls = (row.structured or {}).get("repos") if row is not None else None
    if not pulls or (row.structured or {}).get("partial"):
        return False
    try:
        read = _pull_states(hosting, task, pulls)
    except Exception as exc:  # noqa: BLE001 — the next poll asks again
        logger.warning("factory_pr_poll_failed task=%s err=%s", task.id, type(exc).__name__)
        return False
    if task.status == T.PR_OPEN.value and all(st.state == "open" for st in read.values()):
        conflicted = [slug for slug, st in read.items() if st.conflicts]
        if conflicted:
            return deploy.rebuild(session, hosting, task, row, conflicted)
        deploy.no_conflict(session, task)
        try:
            if deploy.pr_rework(session, hosting, task, row,
                                {slug: st.head_sha for slug, st in read.items()}):
                _REWORK_FAILURES.pop(task.id, None)
                return True
            _REWORK_FAILURES.pop(task.id, None)
            deploy._unheld(session, task, "rework_failed")
        except Exception as exc:  # noqa: BLE001 — the next poll asks again, a few times
            session.rollback()
            logger.warning("factory_pr_rework_unread task=%s err=%s", task.id,
                           type(exc).__name__)
            seen = _REWORK_FAILURES.get(task.id, (None, 0))
            what = f"{type(exc).__name__}: {str(exc)[:200]}"
            count = seen[1] + 1 if seen[0] == what else 1
            _REWORK_FAILURES[task.id] = (what, count)
            if count >= MAX_REWORK_FAILURES:
                # Silence would leave the PR open for ever: a person is told.
                session.refresh(task)
                deploy._held(session, task, f"{deploy.REWORK_FAILED}{what} ({count} polls in a "
                             "row); a person reads the PR's CI and asks for the change",
                             rule="rework_failed")
                return False
        if deploy.auto_merge(session, hosting, task, row,
                             {slug: st.head_sha for slug, st in read.items()}):
            session.refresh(task)
            try:
                read = _pull_states(hosting, task, pulls)
            except Exception as exc:  # noqa: BLE001 — the next poll asks again
                logger.warning("factory_pr_poll_failed task=%s err=%s", task.id,
                               type(exc).__name__)
                return False
    states = [st.state for st in read.values()]
    if all(s == "merged" for s in states):
        target, reason = T.MERGED, ""
    elif any(s == "closed" for s in states):
        target, reason = T.CANCELLED, PR_CLOSED
    else:
        target, reason = T.PR_OPEN, ""
    if target.value == task.status:
        return False
    if (task.status == T.CANCELLED.value and target is T.PR_OPEN
            and task.status_reason != PR_CLOSED):
        return False        # cancelled by a person, not by the PR: a reopened PR is not a restart
    if _move(session, task, task.status, target, reason):
        session.commit()
        logger.info("factory_pr_followed task=%s status=%s", task.id, target.value)
        if target is T.MERGED:
            deploy.record_merge(session, hosting, task, row)
            _emit(session, "merged", task, pr=dict(row.structured or {}))
        elif target is T.CANCELLED:
            _emit(session, "finished", task, status=T.CANCELLED.value)
        return True
    session.rollback()
    return False


# ─── the worker ──────────────────────────────────────────────────────


def _session():  # noqa: ANN202
    from sqlalchemy.orm import Session

    from src.access.resolver import _sync_engine

    return Session(_sync_engine())


def _resume_verifying(session, task, now: datetime) -> None:  # noqa: ANN001
    """A task left in VERIFYING: take its step over, from what is recorded."""
    from src.db.models import FactoryEvidence, FactoryTask

    if _base_row(session, task) is None:
        return          # not a task this pipeline started
    waiting = _checks_waiting(session, task)
    if waiting is not None:
        _after_checks(session, task, *waiting, now)
        return
    claimed = session.execute(
        sa.update(FactoryTask)
        .where(FactoryTask.id == task.id, FactoryTask.status == T.VERIFYING.value,
               FactoryTask.updated_at < now - timedelta(seconds=RESUME_AFTER_SECONDS))
        .values(updated_at=now).execution_options(synchronize_session=False)).rowcount
    session.commit()
    if claimed != 1:
        return
    session.refresh(task)
    step = _Step(task.id, now)
    impl = [r for r in _runs(session, task.id, Stage.IMPLEMENT.value)
            if r.status == R.COMPLETE.value]
    if not impl:
        _fail(session, task, "nothing to verify", expected=T.VERIFYING, step=step)
        return
    run = impl[-1]
    resumed = session.scalar(sa.select(sa.func.count()).select_from(FactoryEvidence).where(
        FactoryEvidence.run_id == run.id, FactoryEvidence.kind == "resumed")) or 0
    if resumed >= MAX_RESUMES:
        _fail(session, task, f"Celmis's own step was taken up again {resumed} times and did "
                             "not finish", expected=T.VERIFYING, step=step)
        return
    _evidence(session, run, "resumed", "Celmis took its step up again after its process stopped",
              "not_run", "harness", {"at": now.isoformat()})
    session.commit()
    try:
        _resume_step(session, task, run, step)
    except _StepLost:
        session.rollback()


def _resume_step(session, task, run, step: _Step) -> None:  # noqa: ANN001
    pr = _artifact_for_run(session, task.id, "pr", run.id)
    if pr is not None and not (pr.structured or {}).get("partial"):
        if _move(session, task, T.VERIFYING, T.PR_OPEN, step=step):
            session.commit()
        else:
            session.rollback()
        return
    diff = _artifact_for_run(session, task.id, "diff", run.id)
    if diff is not None:
        structured = diff.structured or {}
        if _approval(session, task.id, "diff", diff.id) is not None or not structured.get(
                "gated", True):
            publish(session, task, diff, step)
        elif _move(session, task, T.VERIFYING, T.AWAITING_DIFF_REVIEW,
                   str(structured.get("gate_reason") or "")[:500], step=step):
            session.commit()
        else:
            session.rollback()
        return
    protected = _artifact_for_run(session, task.id, "protected", run.id)
    if protected is not None and _approval(session, task.id, "protected", protected.id) is None:
        if _move(session, task, T.VERIFYING, T.AWAITING_PATCH_APPROVAL, step=step):
            session.commit()
        else:
            session.rollback()
        return
    apply_series(session, task, run, step)


def _series_needed(session, run) -> bool:  # noqa: ANN001
    """Whether ``run``'s series may still be read: it is its task's latest
    implementation and the task has not got past applying it; or its diff
    waits for a person, who may send it back, or was sent back and no newer
    diff answers that yet (the next attempt starts from it)."""
    from src.db.models import FactoryTask

    task = session.get(FactoryTask, run.task_id)
    if task is None:
        return False
    diff = _latest_artifact(session, task.id, "diff")
    if (task.status in (T.VERIFYING.value, T.AWAITING_DIFF_REVIEW.value) and diff is not None
            and (diff.structured or {}).get("run_id") == run.id):
        return True
    sent = _sent_back(session, task)
    if sent is not None and (sent.structured or {}).get("run_id") == run.id:
        return True
    impl = _runs(session, task.id, Stage.IMPLEMENT.value)
    latest = bool(impl) and impl[-1].id == run.id
    if task.status in (T.FAILED.value, T.CANCELLED.value):
        # Work that ran out of its budget: a retry from the implementation
        # hands it on (:func:`retry`).
        from src.factory.model_key import budget_refused

        return latest and run.status == R.ERROR.value and budget_refused(
            run.status_reason or "") and bool((run.result or {}).get("patches"))
    if task.status not in (T.IMPLEMENTING.value, T.VERIFYING.value,
                           T.AWAITING_PATCH_APPROVAL.value):
        return False
    return latest and _artifact_for_run(session, task.id, "diff", run.id) is None


def tidy_run_files(session, *, now: datetime | None = None) -> list[str]:
    """Take away the run files nothing needs: a bundle once its run is over
    (the runner fetched it while the run lived), a series once it became
    commits or the attempt ended, every file of a run that never became a row
    after :data:`ORPHAN_FILES_SECONDS`. The transcript stays (resume reads it).
    Returns the files taken, as ``<run id>/<name>``."""
    from src.db.models import FactoryRun

    now = now or _now()
    ids = run_files.run_ids()
    taken: list[str] = []
    for at in range(0, len(ids), 500):
        chunk = ids[at:at + 500]
        rows = {r.id: r for r in session.scalars(sa.select(FactoryRun).where(
            FactoryRun.id.in_(chunk)))}
        for run_id in chunk:
            run = rows.get(run_id)
            try:
                if run is None:
                    folder = run_files.root() / run_id
                    mtime = datetime.fromtimestamp(folder.stat().st_mtime, UTC)
                    if _older_than(mtime, ORPHAN_FILES_SECONDS, now):
                        taken += [f"{run_id}/{n}" for n in run_files.names(run_id)]
                        run_files.remove(run_id)
                    continue
                if run.status in {s.value for s in RUN_LIVE}:
                    continue
                for name in run_files.names(run_id):
                    if name.startswith("bundle/") or (
                            name.startswith("patch/") and not _series_needed(session, run)):
                        run_files.discard(run_id, name)
                        taken.append(f"{run_id}/{name}")
            except (OSError, run_files.RunFileError) as exc:
                logger.warning("factory_run_files_not_tidied run=%s err=%s", run_id,
                               type(exc).__name__)
    return taken


def tick(session, *, now: datetime | None = None) -> None:
    """One pass of the worker over every workspace's tasks."""
    from src.db.models import FactoryTask

    now = now or _now()
    from src.ee.factory import complex as cx

    for status in (T.NEW, T.CLARIFYING, T.SPECIFYING, T.PLANNING, T.IMPLEMENTING, T.VERIFYING):
        query = sa.select(FactoryTask).where(FactoryTask.status == status.value)
        if status is T.NEW:
            from src.ee.factory.triggers import STARTABLE_SOURCES

            query = query.where(FactoryTask.source.in_(STARTABLE_SOURCES),
                                FactoryTask.accountable_user_id.is_not(None))
        for task in list(session.scalars(query.order_by(FactoryTask.updated_at).limit(BATCH))):
            try:
                if status is T.NEW:
                    if cx.ready(session, task):     # a step waits for the steps before it
                        start_task(session, task)
                elif status is T.VERIFYING:
                    _resume_verifying(session, task, now)
                else:
                    advance(session, task, now=now)
            except Exception as exc:  # noqa: BLE001 — one task never stops the others
                session.rollback()
                logger.warning("factory_pipeline_step_failed task=%s err=%s", task.id,
                               type(exc).__name__, exc_info=True)
    try:
        tidy_run_files(session, now=now)
    except Exception as exc:  # noqa: BLE001 — the files wait for the next pass
        session.rollback()
        logger.warning("factory_run_files_not_tidied err=%s", type(exc).__name__)


def poll_minutes() -> int:
    try:
        value = int(os.environ.get(_ENV_POLL, "") or POLL_MINUTES)
    except ValueError:
        value = POLL_MINUTES
    return max(1, value)


_WORKER: asyncio.Task | None = None
_WAKE: asyncio.Event | None = None
_LOOP: asyncio.AbstractEventLoop | None = None


def kick() -> None:
    """Wake the worker now. Nothing when no worker runs in this process."""
    loop, wake = _LOOP, _WAKE
    if loop is not None and wake is not None and not loop.is_closed():
        loop.call_soon_threadsafe(wake.set)


def _licensed(app: Any) -> bool:
    try:
        from src.ee import runtime
        from src.ee.factory import entitlement

        return entitlement.in_force(runtime(app).license)
    except Exception:  # noqa: BLE001
        return False


def _tick_once() -> None:
    with _session() as s:
        tick(s)


def _poll_once() -> None:
    with _session() as s:
        poll_factory_prs(s)


async def _run_forever(app: Any) -> None:
    last_poll = 0.0
    assert _WAKE is not None
    while True:
        try:
            if _licensed(app):
                await asyncio.to_thread(_tick_once)
                if time.monotonic() - last_poll >= poll_minutes() * 60:
                    last_poll = time.monotonic()
                    await asyncio.to_thread(_poll_once)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the next pass tries again
            logger.warning("factory_pipeline_pass_failed err=%s", type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(_WAKE.wait(), timeout=TICK_SECONDS)
        _WAKE.clear()


def install_git() -> None:
    """The product's SafeGit, where this build has it."""
    try:
        from src.repos.safe_git import install_factory_git  # type: ignore[import-not-found]
    except ImportError:
        logger.warning("factory_safe_git_not_in_this_build: a new factory task fails, saying "
                       "so, until one is installed")
        return
    install_factory_git(role="api")


def register_hooks() -> None:
    """Hear of each run's result as it is stored (idempotent). Done when the
    worker starts, never at import: with the factory off nothing is
    registered. The artefact rules register as they are imported."""
    from src.ee.factory import artefact_rules  # noqa: F401

    runner_service.on_result(on_run_finished)


def start_worker(app: Any) -> None:
    """Start the worker on the running loop (idempotent), and register the
    result hook with it; the worker acts only while the licence in force
    grants ``factory``. Nothing starts while the factory is off
    (CELMIS_FACTORY_ENABLED), and ``CELMIS_DISABLE_FACTORY_PIPELINE=1`` keeps
    the worker and its hook off."""
    global _WORKER, _WAKE, _LOOP
    from src.config import get_settings

    if not get_settings().factory_enabled:
        return
    install_git()
    if os.environ.get(_ENV_DISABLE, "").strip() == "1":
        return
    register_hooks()
    if _WORKER is not None and not _WORKER.done():
        return
    _LOOP = asyncio.get_running_loop()
    _WAKE = asyncio.Event()
    _WORKER = _LOOP.create_task(_run_forever(app), name="factory-pipeline")
    logger.info("factory_pipeline_started tick=%ss pr_poll=%smin", TICK_SECONDS, poll_minutes())


def stop_worker() -> None:
    global _WORKER, _WAKE, _LOOP
    if _WORKER is not None and not _WORKER.done():
        _WORKER.cancel()
    _WORKER, _WAKE, _LOOP = None, None, None


__all__ = [
    "NO_GIT", "PLAN_FORMAT", "POLL_MINUTES", "PR_CLOSED", "TICK_SECONDS", "GateRefused",
    "advance", "apply_series", "approve_diff", "approve_plan", "approve_protected", "broad",
    "check_path", "claim_and_apply", "kick", "on_run_finished", "placement_of", "plan_paths",
    "poll_factory_prs", "publish", "register_hooks", "reject", "reject_plan", "send_back",
    "set_placement", "unverified_by_ci",
    "start_task", "start_worker",
    "stop_worker", "task_key", "tick", "tidy_run_files",
]
