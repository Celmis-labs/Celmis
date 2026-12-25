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
hard stop: the PR stays for a person, the task's reason says why (CI checks
the token may not read, with the permission it needs), and the artefact
rules keep it as a blocker (``policy_denied``). Every poll reads the PR's
head first: a head that moved since the PR was recorded (a person's push) is
recorded, its files read from the host and a Celmis review asked for it, and
the merge waits for that review and that head's CI. The draft is marked
ready and merged with the head it was checked at, so a commit pushed
meanwhile is never merged unread.

**A PR whose CI fails, or whose review finds errors.** At L1 and L2 the agent
reworks it (:func:`pr_rework`), told which jobs failed and what their logs
say and the blocking findings, at most the policy's ``max_attempts`` times a
task; then it waits for a person. A held PR's reason
says every hold at once.

**A PR that no longer merges.** At L1 and L2 a step of a complex task whose
PR conflicts with its base (a sibling merged first) is rebuilt: Celmis
closes the PR and the step starts again from the new base, at most
:data:`MAX_REBUILDS` times. Any other task's conflict waits for a person.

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
#: How a task's reason starts while Celmis holds its PR back from the merge.
MERGE_HELD = "Celmis did not merge the PR: "
CHECKS_UNREADABLE = "the commit's CI checks could not be read"
CHECKS_UNREADABLE_FIX = ("Give the git connection read access to the commits' CI (on GitHub, "
                         "the token needs \"Actions: Read-only\" and \"Commit statuses: "
                         "Read-only\" on the repository, or a GitHub App \"Checks: Read-only\"; "
                         "on GitLab, the read_api scope), or merge the PR yourself")
CONFLICTS = "the PR no longer merges into its base"
REBUILT = (f"{CONFLICTS} (a change merged there first): Celmis closed it and starts the "
           "step again from the new base")
#: How often a step's PR is rebuilt on a new base before a person resolves it.
MAX_REBUILDS = 2
#: How often Celmis asks for a review of one head that came back skipped.
MAX_REVIEW_ASKS = 3
#: How a task's reason starts while Celmis's own reworks of its PR (at L1 and
#: L2, for a failed CI or blocking review findings, at most the policy's
#: max_attempts) are spent and the PR still fails, and while one runs.
REWORKS_SPENT = "Celmis's reworks did not fix the PR: "
REWORK_ASKED = "Celmis asked the agent to fix the PR: "
#: How a task's reason starts while its PR's CI jobs failed without running
#: (the account's CI minutes or payments, no runner): no rework, no attempt;
#: the PR waits until the jobs run again.
CI_NOT_STARTED = "the PR's CI did not start: "
#: The finding severities a rework answers (what holds an L2 merge), and how
#: many findings of a repository it names.
BLOCKING_SEVERITIES = frozenset({"critical", "error"})
MAX_FINDINGS = 15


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
        if found.status == "skipped":
            return (f"{slug}: the Celmis review was skipped {MAX_REVIEW_ASKS} times on the "
                    "PR's head; ask for one on the PR, or merge it yourself")
        if found.status not in ("done", "completed", "complete", "success", "finished"):
            return f"{slug}: the Celmis review did not finish ({found.status})"
        if int(found.critical or 0) or int(found.error_count or 0):
            return (f"{slug}: the Celmis review found {int(found.critical or 0)} critical and "
                    f"{int(found.error_count or 0)} error finding(s)")
    return ""


def _change_holds(session, task, row, pol: policies.Policy) -> str:  # noqa: ANN001
    """Why the change itself keeps the PR from merging: protected paths, CI
    files, the money limit. The files are the diff's, or, once the head moved
    outside Celmis, what the host says the PR changes."""
    from src.ee.factory import pipeline as p

    moved = (row.structured or {}).get("files")
    if isinstance(moved, dict):
        repos = {slug: {"files": [["M", path] for path in paths]}
                 for slug, paths in moved.items()}
    else:
        run_id = (row.structured or {}).get("run_id")
        diff = p._artifact_for_run(session, task.id, "diff", run_id) if run_id else None
        repos = dict((diff.structured or {}).get("repos") or {}) if diff is not None else {}
    if not repos:
        return "the PR's diff is not recorded"
    # What a person approved before the push of this very head holds them no
    # more; a head moved outside Celmis was approved by nobody.
    read = (p.approved_protected(session, task, str(row.structured.get("run_id")))
            if not isinstance(moved, dict) and (row.structured or {}).get("run_id") else set())
    holds: list[str] = []
    # At L2 a person is not asked about the CI files or protected paths of
    # Celmis's own work (the owner's word, 23.12.2026); a head moved outside
    # Celmis is nobody's, so it is asked about; below L2 the merge is a
    # person's anyway.
    asks = pol.autonomy != "L2" or isinstance(moved, dict)
    ci = [c for c in run_evidence.ci_files(repos) if c not in read] if asks else []
    if ci:
        holds.append("files that run in CI changed: " + ", ".join(ci))
    held = [f"{slug}: {path}" for slug, info in sorted(repos.items())
            for _status, path in info.get("files") or []
            if asks and any(p._matches(str(path), g) for g in pol.protected_paths)
            and f"{slug}: {path}" not in read]
    if held:
        holds.append("protected paths changed: " + ", ".join(held))
    paths = [str(path) for info in repos.values() for _status, path in info.get("files") or []]
    if not run_evidence.docs_only(paths) and not _tested(session, task, row, pol):
        holds.append(NO_TEST)
    spent = p._spent(session, task)
    if spent > pol.task_cost_limit_usd + 1e-9:
        holds.append(f"the task spent ${spent:.2f} of its ${pol.task_cost_limit_usd:.2f}")
    return "; ".join(holds)


NO_TEST = ("no check that runs the code's tests ran on it (only a compile, a lint or "
           "nothing): add one to the plan's `## Verify` or the policy's verify_commands")


def _tested(session, task, row, pol: policies.Policy) -> bool:  # noqa: ANN001
    """A check that runs the code's tests ran on the PR's change: one of the
    commands of the run's checks (src/ee/factory/pipeline.py ``_checks``)."""
    from src.db.models import FactoryRun
    from src.ee.factory import pipeline as p

    run = session.get(FactoryRun, str((row.structured or {}).get("run_id") or ""))
    if run is None:
        return False
    return any(run_evidence.runs_tests(c["command"]) for c in p._checks(session, task, run, pol))


def _ci_holds(hosting, task, pulls: dict[str, dict[str, Any]]) -> str:  # noqa: ANN001
    from src.ee.factory.hosting import ChecksUnreadable

    for slug, pull in sorted(pulls.items()):
        try:
            state = hosting.checks_state(hosting.remote(task.workspace_id, slug),
                                         str(pull["head_sha"]))
        except ChecksUnreadable as exc:
            return f"{slug}: {CHECKS_UNREADABLE} ({exc})"
        if state == "pending":
            return WAIT
        if state == "none":
            return f"{slug}: no CI ran on the PR's commit"
        if state != "success":
            return f"{slug}: " + _ci_failure(
                hosting, hosting.remote(task.workspace_id, slug), str(pull["head_sha"]))
    return ""


def _ci_failure(hosting, remote, sha: str) -> str:  # noqa: ANN001
    """How the CI of ``sha`` failed: its failed jobs, or that none of them ran."""
    try:
        failed = hosting.failed_checks(remote, sha, logs=False) or []
    except Exception:  # noqa: BLE001 — the reason stands without the names
        failed = []
    names = f" ({', '.join(f.name for f in failed)})" if failed else ""
    if failed and not any(f.started for f in failed):
        return f"CI did not start on the PR's commit{names}: {failed[0].excerpt}"
    return f"CI failed on the PR's commit{names}"


def _not_started_text(jobs: list[tuple[str, Any]]) -> str:
    """The jobs of a PR that did not run, and what the host says of the first."""
    names = ", ".join(f"{slug}: {f.name}" for slug, f in jobs)
    return f"{names}: {jobs[0][1].excerpt}" if jobs[0][1].excerpt else names


#: The blockers a held PR raises, by the start of the task's reason; each
#: holds while the task is PR_OPEN and its reason still starts so.
#: A rework Celmis tried to start and could not, poll after poll.
REWORK_FAILED = "Celmis could not hand the PR back to the agent: "
HELD_RULES = {"auto_merge": MERGE_HELD, "conflict": CONFLICTS, "pr_rework": REWORKS_SPENT,
              "rework_failed": REWORK_FAILED, "ci_not_started": CI_NOT_STARTED}


def _held(session, task, reason: str, *, rule: str = "auto_merge", action: str = "") -> None:  # noqa: ANN001
    """The task says why its PR waits for a person, and the blocker holds it."""
    from src.ee.factory import pipeline as p

    reason = p.printable(reason)
    if task.status_reason != reason[:500]:
        task.status_reason = reason[:500]
        session.commit()
    p._emit(session, "policy_denied", task, run=None, rule=rule, detail=reason[:2000],
            action=action)


def _unheld(session, task, *rules: str) -> None:  # noqa: ANN001
    """Nothing of ``rules`` holds the PR any more."""
    if any((task.status_reason or "").startswith(HELD_RULES[r]) for r in rules):
        task.status_reason = ""
        session.commit()


def _ask_review(hosting, task, slug: str, number: int) -> str | None:  # noqa: ANN001
    try:
        return hosting.request_review(hosting.remote(task.workspace_id, slug), number,
                                      workspace_id=task.workspace_id,
                                      user_id=task.accountable_user_id or "default")
    except Exception as exc:  # noqa: BLE001 — without a review the merge waits for one
        logger.warning("factory_review_not_queued task=%s err=%s", task.id, type(exc).__name__)
        return None


def _skipped_reviews(session, hosting, task, row) -> bool:  # noqa: ANN001
    """A Celmis review of the PR's head that came back skipped (a review of
    the same PR was already running, a gate said no) is asked for again, at
    most :data:`MAX_REVIEW_ASKS` times a head; a skip is never a pass. True
    when one was asked for (the merge waits for it)."""
    from src.api.review_runs import get_review_run_store
    from src.ee.factory import pipeline as p

    pulls = dict((row.structured or {}).get("repos") or {})
    asks = dict((row.structured or {}).get("review_asks") or {})
    store = get_review_run_store()
    again = []
    for slug, pull in sorted(pulls.items()):
        review_id = pull.get("review_run_id")
        found = store.get(str(review_id)) if review_id else None
        if found is not None and found.status == "skipped" and int(asks.get(slug, 0)) < (
                MAX_REVIEW_ASKS - 1):
            again.append(slug)
    if not again:
        return False
    for slug in again:
        pulls[slug] = {**pulls[slug],
                       "review_run_id": _ask_review(hosting, task, slug, int(pulls[slug]["number"]))}
        asks[slug] = int(asks.get(slug, 0)) + 1
    p._add_artifact(session, task, "pr", json.dumps(pulls, sort_keys=True),
                    {**(row.structured or {}), "repos": pulls, "review_asks": asks},
                    author="celmis")
    session.commit()
    logger.info("factory_review_asked_again task=%s repos=%s", task.id, again)
    return True


def _moved_heads(session, hosting, task, row, heads: dict[str, str]) -> bool:  # noqa: ANN001
    """A head that moved outside Celmis since the PR was recorded: record it,
    with the files the PR changes now and a Celmis review of it. True when
    one moved (the merge waits for that review and that head's CI)."""
    from src.ee.factory import pipeline as p

    pulls = dict((row.structured or {}).get("repos") or {})
    moved = {slug: sha for slug, sha in heads.items()
             if sha and slug in pulls and sha != pulls[slug].get("head_sha")}
    if not moved:
        return False
    files = dict((row.structured or {}).get("files") or {})
    for slug in pulls:
        remote = hosting.remote(task.workspace_id, slug)
        files[slug] = hosting.pull_files(remote, int(pulls[slug]["number"]))
    asks = dict((row.structured or {}).get("review_asks") or {})
    for slug, sha in moved.items():
        review = _ask_review(hosting, task, slug, int(pulls[slug]["number"]))
        pulls[slug] = {**pulls[slug], "head_sha": sha, "review_run_id": review}
        asks.pop(slug, None)            # a new head: its review is asked for afresh
    structured = {**(row.structured or {}), "repos": pulls, "files": files, "review_asks": asks,
                  "moved_from": {slug: (row.structured or {})["repos"][slug].get("head_sha")
                                 for slug in moved}}
    p._add_artifact(session, task, "pr", json.dumps(pulls, sort_keys=True), structured,
                    author="celmis")
    session.commit()
    logger.info("factory_pr_head_moved task=%s repos=%s", task.id, sorted(moved))
    return True


def auto_merge(session, hosting, task, row, heads: dict[str, str] | None = None) -> bool:  # noqa: ANN001
    """At L2, merge the task's open PRs when nothing holds them, at ``heads``
    (each PR's head now, as the poll read it). True when they were merged
    (the task moves to MERGED on the same poll)."""
    from src.ee.factory import pipeline as p

    pol = policies.for_task(session, task)
    pulls = (row.structured or {}).get("repos") or {}
    if pol.autonomy != "L2" or task.status != T.PR_OPEN.value or not pulls:
        return False
    try:
        if (heads and _moved_heads(session, hosting, task, row, heads)) or _skipped_reviews(
                session, hosting, task, row):
            _unheld(session, task, "auto_merge")
            return False
        found = [_change_holds(session, task, row, pol), _review_holds(row),
                 _ci_holds(hosting, task, pulls)]
    except Exception as exc:  # noqa: BLE001 — the next poll asks again
        session.rollback()
        logger.warning("factory_auto_merge_unread task=%s err=%s", task.id, type(exc).__name__)
        return False
    # Every hold is said at once; only with none is a running CI or review
    # waited for.
    why = "; ".join(h for h in found if h and h != WAIT)
    if not why and WAIT in found:
        _unheld(session, task, "auto_merge")
        return False
    if why:
        _held(session, task, f"{MERGE_HELD}{why}",
              action=CHECKS_UNREADABLE_FIX if CHECKS_UNREADABLE in why else "")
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


def _blocking_findings(row) -> tuple[dict[str, list[dict]], bool]:  # noqa: ANN001
    """The critical and error findings of each repository's finished Celmis
    review of the PR's head, and whether a review still runs."""
    from src.api.review_runs import get_review_run_store

    store = get_review_run_store()
    found: dict[str, list[dict]] = {}
    running = False
    for slug, pull in sorted(((row.structured or {}).get("repos") or {}).items()):
        review_id = pull.get("review_run_id")
        run = store.get(str(review_id)) if review_id else None
        if run is None:
            continue
        if run.finished_at is None:
            running = True
            continue
        if not (int(run.critical or 0) or int(run.error_count or 0)):
            continue
        items = [f for f in store.findings_of(str(review_id)) or []
                 if str(f.get("severity") or "").lower() in BLOCKING_SEVERITIES]
        found[slug] = items or [{"title": f"{int(run.critical or 0)} critical and "
                                          f"{int(run.error_count or 0)} error finding(s)"}]
    return found, running


def _finding_line(slug: str, f: dict) -> str:
    where = str(f.get("file_path") or "")
    if where and f.get("line"):
        where += f":{f['line']}"
    head = f"- {slug}: {where} [{f.get('severity') or 'error'}] " if where else f"- {slug}: "
    text = head + str(f.get("title") or "").strip()
    fix = str(f.get("suggestion") or "").strip()
    return text + (f"\n  Fix: {fix[:600]}" if fix else "")


def pr_rework(session, hosting, task, row, now_heads: dict[str, str] | None = None) -> bool:  # noqa: ANN001
    """At L1 and L2, an open PR whose CI failed on its head, or whose Celmis
    review found critical or error findings, is reworked by the agent, told
    the failed jobs and what their logs say and the findings (where, what, the
    fix), at most the policy's ``max_attempts`` times a task; past that the
    PR waits for a person (:data:`REWORKS_SPENT`). A CI still running is
    waited for, so one rework answers it all. True when the rework started
    (the task is implementing)."""
    from src.ee.factory import pipeline as p

    pol = policies.for_task(session, task)
    pulls = (row.structured or {}).get("repos") or {}
    if pol.autonomy == "L0" or task.status != T.PR_OPEN.value or not pulls:
        return False
    if (row.structured or {}).get("partial"):
        return False
    heads = {slug: str(pull.get("head_sha") or "") for slug, pull in sorted(pulls.items())}
    if now_heads and any(sha and sha != heads.get(slug) for slug, sha in now_heads.items()):
        return False        # pushed to outside Celmis: recorded first (auto_merge), then read
    done = p._artifacts(session, task.id, "pr_rework")
    if done and (done[-1].structured or {}).get("heads") == heads:
        return False        # this head was reworked already
    failed: dict[str, list] = {}
    for slug, sha in heads.items():
        remote = hosting.remote(task.workspace_id, slug)
        state = hosting.checks_state(remote, sha)
        if state == "pending":
            return False    # a job still runs: what it says is waited for too
        if state != "failure":
            continue
        found = hosting.failed_checks(remote, sha)
        if found is None:
            return False
        failed[slug] = found or []
    # A job that never ran is the CI's failure (its minutes, its payments, no
    # runner), not the change's: the agent is not handed it.
    not_started = [(slug, f) for slug, found in failed.items() for f in found if not f.started]
    failed = {slug: [f for f in found if f.started] for slug, found in failed.items()
              if not found or any(f.started for f in found)}
    findings, _running = _blocking_findings(row)
    if not failed and not findings:
        if not not_started:
            _unheld(session, task, "pr_rework", "ci_not_started")
        elif pol.autonomy != "L2":      # at L2 the merge's own hold says it
            _held(session, task, f"{CI_NOT_STARTED}{_not_started_text(not_started)}",
                  rule="ci_not_started")
        return False
    what = [w for w in (
        "its CI failed (" + ", ".join(f"{slug}: {f.name}" for slug, found in failed.items()
                                      for f in found or []) + ")" if failed else "",
        f"the Celmis review found {sum(len(v) for v in findings.values())} blocking "
        "finding(s)" if findings else "") if w]
    said = "; ".join(what).replace(" ()", "")
    if len(done) >= pol.max_attempts:
        if pol.autonomy != "L2":    # at L2 the merge's own hold says it
            _held(session, task, f"{REWORKS_SPENT}{len(done)} rework(s); {said}",
                  rule="pr_rework")
        return False
    lines: list[str] = []
    if failed:
        lines += ["The repository's CI failed on the pull request's commit. Fix the change so "
                  "every CI job passes. The jobs run on each platform the CI configuration "
                  "names (.github/workflows, .gitlab-ci.yml): Windows, macOS and Linux alike, "
                  "so mind paths, line endings, file locks and the shell.", ""]
        for slug, found in failed.items():
            for f in found or []:
                lines += [f"Failed: {slug}: {f.name}" + (f" ({f.url})" if f.url else "")]
                if f.excerpt:
                    lines += ["```", f.excerpt, "```"]
            if not found:
                lines += [f"Failed: {slug}: a CI check (its name and log could not be read)"]
        if not_started:
            lines += ["", "These jobs did not run at all, whatever the change (the CI's own "
                          "failure): " + _not_started_text(not_started)]
        lines += [""]
    if findings:
        lines += ["The Celmis review of the pull request found these blocking findings. Fix "
                  "each (a vulnerable dependency: raise it to a fixed version, with an "
                  "override for a transitive one, and update the lock file with an install "
                  "command):", ""]
        lines += [_finding_line(slug, f) for slug, items in findings.items()
                  for f in items[:MAX_FINDINGS]]
    body = "\n".join(lines).strip()[:p.MAX_TEXT]
    p._add_artifact(session, task, "changes_requested", body, {"pr_id": row.id, "by": "celmis"},
                    author="celmis")
    p._add_artifact(session, task, "pr_rework", said[:2000],
                    {"heads": heads,
                     "failed": {slug: [f.name for f in found or []]
                                for slug, found in failed.items()},
                     "findings": {slug: len(items) for slug, items in findings.items()}},
                    author="celmis")
    reason = f"{REWORK_ASKED}{said}"[:500]
    if not (p._move(session, task, T.PR_OPEN, T.CHANGES_REQUESTED, reason)
            and p._move(session, task, T.CHANGES_REQUESTED, T.IMPLEMENTING, reason)):
        session.rollback()
        return False
    session.commit()
    p._audit("factory.pr_rework", task, actor="celmis",
             detail={"attempt": len(done) + 1, "why": said[:500]})
    logger.info("factory_pr_rework task=%s attempt=%d", task.id, len(done) + 1)
    p.advance(session, task, heavy=False)
    return True


def no_conflict(session, task) -> None:  # noqa: ANN001
    """The PR merges into its base again (a person resolved it)."""
    _unheld(session, task, "conflict")


def rebuild(session, hosting, task, row, conflicted: list[str]) -> bool:  # noqa: ANN001
    """An open PR that conflicts with its base: a step of a complex task at
    L1 or L2 starts again from the new base (its PR closed), at most
    :data:`MAX_REBUILDS` times; any other task, or a step past that, waits
    for a person, told why. True when the step started again."""
    from src.ee.factory import complex as cx
    from src.ee.factory import pipeline as p

    pol = policies.for_task(session, task)
    where = ", ".join(sorted(conflicted))
    done = len(p._artifacts(session, task.id, "rebuild"))
    if pol.autonomy == "L0" or not cx.is_step(task) or done >= MAX_REBUILDS:
        tried = (f"; Celmis started it again from a new base {done} time(s) already"
                 if done else "")
        _held(session, task, f"{CONFLICTS} ({where}){tried}", rule="conflict",
              action="Resolve the conflict on the PR, or cancel the task")
        return False
    pulls = (row.structured or {}).get("repos") or {}
    try:
        for slug, pull in sorted(pulls.items()):
            hosting.close_pull(hosting.remote(task.workspace_id, slug), int(pull["number"]))
    except Exception as exc:  # noqa: BLE001 — the next poll asks again
        logger.warning("factory_rebuild_not_closed task=%s err=%s", task.id, type(exc).__name__)
        return False
    p._add_artifact(session, task, "rebuild", json.dumps({"pr_id": row.id, "repos": conflicted}),
                    {"pr_id": row.id, "repos": sorted(conflicted),
                     "pulls": {s: pull.get("url") for s, pull in pulls.items()}},
                    author="celmis")
    if not p._move(session, task, T.PR_OPEN, T.NEW, REBUILT):
        session.rollback()
        return False
    session.commit()
    p._audit("factory.step_rebuilt", task, actor="celmis",
             detail={"closed": {s: pull.get("url") for s, pull in pulls.items()},
                     "repos": sorted(conflicted)})
    logger.info("factory_step_rebuilt task=%s repos=%s", task.id, sorted(conflicted))
    p.kick()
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
    pol = policies.for_task(session, task)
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


__all__ = ["AUTO_MERGED", "CHECKS_UNREADABLE", "CHECKS_UNREADABLE_FIX", "CONFLICTS",
           "DEPLOY_WAIT_HOURS", "MAX_REBUILDS", "MERGE_HELD", "REBUILT", "auto_merge",
           "follow_deploy", "follow_parent", "no_conflict", "rebuild", "record_merge"]
