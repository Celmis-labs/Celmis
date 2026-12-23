# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""After the PR: the merge at autonomy L2, and the deploy of the merge
(docs/factory-complex-tasks.md §4).

**Auto-merge (L2).** An open PR of a task merges without a person when all of
these hold, read on each PR poll (``pipeline.poll_factory_prs``):

* the commit's CI is green on the git host (every check run and status passed);
* the Celmis review of the PR finished with no critical finding and no error;
* the change touches no protected path and no file that runs in CI;
* the task's money limit holds.

CI still running, or a review not finished, is waited for. Anything else is a
hard stop: the PR stays for a person, told why, and the artefact rules keep
it as a blocker (``policy_denied``). The draft is marked ready and merged
with the head it was checked at, so a commit pushed meanwhile is never merged
unread.

**The deploy.** Celmis never deploys and holds no deploy credential: it reads
what the repository's own CD reports for the merge commit (GitHub
Deployments, GitLab deployments). A merged task whose merge commit gets a
deployment goes to MEASURING; every deployment succeeding ends it MEASURED; a
deployment failing ends it FAILED. At L2 a failed deploy opens a revert PR (a
draft, for a person to merge: Celmis never merges a revert of its own). A
repository whose CD reports nothing within :data:`DEPLOY_WAIT_HOURS` of the
merge leaves the task MERGED: that is where it ends.

A complex task follows its steps: it is MEASURING while one of them is, and
MEASURED once all are; a step whose deploy failed fails it.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from src.ee.factory import evidence as run_evidence
from src.ee.factory import policy as policies
from src.factory.states import TaskStatus as T

logger = logging.getLogger(__name__)

#: How long after a merge the factory looks for the deploy of it.
DEPLOY_WAIT_HOURS = 24
#: Deploy states that are a failure, and those that went through.
FAILED = frozenset({"failure", "error"})
DONE = frozenset({"success", "active", "inactive"})
WAIT = "wait"
AUTO_MERGED = "merged by Celmis at autonomy L2: CI green, the Celmis review clean"
DEPLOYING = "the merge is being deployed"
DEPLOYED = "the merge was deployed"
NO_STEP_DEPLOY_FAILED = "a step's deploy failed"


# ─── auto-merge ──────────────────────────────────────────────────────


def _review_holds(row) -> str:  # noqa: ANN001
    """Why the Celmis review keeps the PR from merging: WAIT while it runs,
    "" when it finished clean."""
    from src.api.review_runs import get_review_run_store

    pulls = (row.structured or {}).get("repos") or {}
    store = get_review_run_store()
    for slug, pull in sorted(pulls.items()):
        review_id = pull.get("review_run_id")
        found = store.get(str(review_id)) if review_id else None
        if found is None:
            return f"{slug}: the PR has no Celmis review"
        if found.finished_at is None:
            return WAIT
        if found.status not in ("done", "completed", "complete", "success", "finished"):
            return f"{slug}: the Celmis review did not finish ({found.status})"
        if int(found.critical or 0) or int(found.error_count or 0):
            return (f"{slug}: the Celmis review found {int(found.critical or 0)} critical and "
                    f"{int(found.error_count or 0)} error finding(s)")
    return ""


def _change_holds(session, task, row, pol: policies.Policy) -> str:  # noqa: ANN001
    """Why the change itself keeps the PR from merging: protected paths, CI
    files, the money limit."""
    from src.ee.factory import pipeline as p

    run_id = (row.structured or {}).get("run_id")
    diff = p._artifact_for_run(session, task.id, "diff", run_id) if run_id else None
    repos = dict((diff.structured or {}).get("repos") or {}) if diff is not None else {}
    if not repos:
        return "the PR's diff is not recorded"
    ci = run_evidence.ci_files(repos)
    if ci:
        return "files that run in CI changed: " + ", ".join(ci)
    held = [f"{slug}: {path}" for slug, info in sorted(repos.items())
            for _status, path in info.get("files") or []
            if any(p._matches(str(path), g) for g in pol.protected_paths)]
    if held:
        return "protected paths changed: " + ", ".join(held)
    spent = p._spent(session, task)
    if spent > pol.task_cost_limit_usd + 1e-9:
        return f"the task spent ${spent:.2f} of its ${pol.task_cost_limit_usd:.2f}"
    return ""


def _ci_holds(hosting, task, pulls: dict[str, dict[str, Any]]) -> str:  # noqa: ANN001
    for slug, pull in sorted(pulls.items()):
        state = hosting.checks_state(hosting.remote(task.workspace_id, slug),
                                     str(pull["head_sha"]))
        if state == "pending":
            return WAIT
        if state == "none":
            return f"{slug}: no CI ran on the PR's commit"
        if state != "success":
            return f"{slug}: CI failed on the PR's commit"
    return ""


def auto_merge(session, hosting, task, row) -> bool:  # noqa: ANN001
    """At L2, merge the task's open PRs when nothing holds them. True when
    they were merged (the task moves to MERGED on the same poll)."""
    from src.ee.factory import pipeline as p

    pol = policies.for_workspace(session, task.workspace_id)
    pulls = (row.structured or {}).get("repos") or {}
    if pol.autonomy != "L2" or task.status != T.PR_OPEN.value or not pulls:
        return False
    try:
        why = (_change_holds(session, task, row, pol) or _review_holds(row)
               or _ci_holds(hosting, task, pulls))
    except Exception as exc:  # noqa: BLE001 — the next poll asks again
        logger.warning("factory_auto_merge_unread task=%s err=%s", task.id, type(exc).__name__)
        return False
    if why == WAIT:
        return False
    if why:
        p._emit(session, "policy_denied", task, run=None, rule="auto_merge",
                detail=f"Celmis did not merge the PR: {why}"[:2000])
        return False
    merged: dict[str, str] = {}
    try:
        for slug, pull in sorted(pulls.items()):
            merged[slug] = hosting.merge_pull(hosting.remote(task.workspace_id, slug),
                                              int(pull["number"]), sha=str(pull["head_sha"]))
    except Exception as exc:  # noqa: BLE001 — a PR the host would not merge waits for a person
        p._emit(session, "policy_denied", task, run=None, rule="auto_merge",
                detail=f"the git host did not merge the PR: {type(exc).__name__}: {exc}"[:2000])
        logger.warning("factory_auto_merge_refused task=%s merged=%s", task.id, sorted(merged))
        return False
    p._audit("factory.auto_merged", task, actor="celmis", detail={"merges": merged})
    logger.info("factory_auto_merged task=%s repos=%s", task.id, sorted(merged))
    return True


# ─── the deploy ──────────────────────────────────────────────────────


def record_merge(session, hosting, task, row) -> None:  # noqa: ANN001
    """The merge commit of each PR, read once the task is MERGED: what its
    deploy is looked for by."""
    from src.ee.factory import pipeline as p

    pulls = (row.structured or {}).get("repos") or {}
    run_id = (row.structured or {}).get("run_id")
    diff = p._artifact_for_run(session, task.id, "diff", run_id) if run_id else None
    bases = {slug: str(info.get("base_branch") or "")
             for slug, info in ((diff.structured or {}).get("repos") or {}).items()} if diff else {}
    merges: dict[str, dict[str, Any]] = {}
    for slug, pull in sorted(pulls.items()):
        try:
            state = hosting.pull_state(hosting.remote(task.workspace_id, slug),
                                       int(pull["number"]))
        except Exception as exc:  # noqa: BLE001 — without it no deploy is followed
            logger.warning("factory_merge_unread task=%s err=%s", task.id, type(exc).__name__)
            return
        if not state.merge_sha:
            return
        merges[slug] = {"merge_sha": state.merge_sha, "number": int(pull["number"]),
                        "base_branch": bases.get(slug, ""),
                        "url": str(pull.get("url") or "")}
    p._add_artifact(session, task, "merge", json.dumps(merges, sort_keys=True),
                    {"pr_id": row.id, "repos": merges}, author="celmis")
    session.commit()


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def follow_deploy(session, hosting, task, now: datetime) -> bool:  # noqa: ANN001
    """A MERGED or MEASURING task: what the repository's CD reports for its
    merge commits. True when the task moved."""
    from src.ee.factory import pipeline as p

    merge = p._latest_artifact(session, task.id, "merge")
    merges = (merge.structured or {}).get("repos") if merge is not None else None
    if not merges:
        return False
    if (task.status == T.MERGED.value and merge.created_at is not None
            and now - _utc(merge.created_at) > timedelta(hours=DEPLOY_WAIT_HOURS)):
        return False
    seen: list[dict[str, str]] = []
    try:
        for slug, info in sorted(merges.items()):
            for d in hosting.deployments(hosting.remote(task.workspace_id, slug),
                                         str(info["merge_sha"])):
                seen.append({"slug": slug, "environment": d.environment,
                             "state": d.state.lower(), "url": d.url,
                             "sha": str(info["merge_sha"])})
    except Exception as exc:  # noqa: BLE001 — the next poll asks again
        logger.warning("factory_deploy_unread task=%s err=%s", task.id, type(exc).__name__)
        return False
    if not seen:
        return False
    failed = [d for d in seen if d["state"] in FAILED]
    if task.status == T.MERGED.value:
        if not p._move(session, task, T.MERGED, T.MEASURING, DEPLOYING):
            session.rollback()
            return False
        session.commit()
    for d in seen:
        if d["state"] in FAILED or d["state"] in DONE:
            p._emit(session, "deploy_seen", task, deploy=d)
    if failed:
        return _deploy_failed(session, hosting, task, merges, failed)
    if all(d["state"] in DONE for d in seen) and set(merges) <= {d["slug"] for d in seen}:
        if p._move(session, task, T.MEASURING, T.MEASURED, DEPLOYED):
            session.commit()
            p._emit(session, "finished", task, status=T.MEASURED.value)
            return True
        session.rollback()
    return task.status == T.MEASURING.value


def _deploy_failed(session, hosting, task, merges, failed) -> bool:  # noqa: ANN001
    from src.ee.factory import pipeline as p

    where = ", ".join(sorted({f"{d['slug']} to {d['environment']}" for d in failed}))
    pol = policies.for_workspace(session, task.workspace_id)
    reverts: dict[str, dict[str, Any]] = {}
    if pol.autonomy == "L2":
        for slug in sorted({d["slug"] for d in failed}):
            info = merges[slug]
            try:
                pull = hosting.revert_pull(
                    hosting.remote(task.workspace_id, slug), int(info["number"]),
                    merge_sha=str(info["merge_sha"]), base=str(info["base_branch"] or "main"),
                    title=f"Revert “{task.title}”"[:200],
                    body=(f"The deploy of #{info['number']} failed ({where}). Celmis opened "
                          "this revert; a person merges it.\n\nCelmis task: "
                          f"/factory/{task.id}"))
                reverts[slug] = {"number": pull.number, "url": pull.url}
            except Exception as exc:  # noqa: BLE001 — the task says the revert is a person's
                logger.warning("factory_revert_not_opened task=%s err=%s", task.id,
                               type(exc).__name__)
    if reverts:
        p._add_artifact(session, task, "revert", json.dumps(reverts, sort_keys=True),
                        {"repos": reverts}, author="celmis")
        reason = (f"the deploy failed ({where}); Celmis opened a revert PR: "
                  + ", ".join(r["url"] for r in reverts.values()))
    else:
        reason = f"the deploy failed ({where}); revert the merge or fix it forward"
    if not p._move(session, task, T.MEASURING, T.FAILED, reason[:500]):
        session.rollback()
        return False
    session.commit()
    p._audit("factory.deploy_failed", task, actor="celmis",
             detail={"deploys": failed, "reverts": reverts})
    p._emit(session, "finished", task, status=T.FAILED.value)
    return True


def follow_parent(session, task) -> bool:  # noqa: ANN001
    """A complex task, merged: its stage follows its steps' deploys."""
    from src.ee.factory import complex as cx
    from src.ee.factory import pipeline as p

    steps = cx.steps_of(session, task)
    if not steps:
        return False
    states = {s.status for s in steps}
    target = None
    if task.status == T.MERGED.value and states & {T.MEASURING.value, T.MEASURED.value,
                                                   T.FAILED.value}:
        target, reason = T.MEASURING, DEPLOYING
    elif task.status == T.MEASURING.value and T.FAILED.value in states:
        target, reason = T.FAILED, NO_STEP_DEPLOY_FAILED
    elif task.status == T.MEASURING.value and states == {T.MEASURED.value}:
        target, reason = T.MEASURED, DEPLOYED
    if target is None:
        return False
    if not p._move(session, task, task.status, target, reason):
        session.rollback()
        return False
    session.commit()
    if target is not T.MEASURING:
        p._emit(session, "finished", task, status=target.value)
    return True


__all__ = ["AUTO_MERGED", "DEPLOY_WAIT_HOURS", "auto_merge", "follow_deploy", "follow_parent",
           "record_merge"]
