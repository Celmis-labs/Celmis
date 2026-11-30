"""Review routes — manual trigger + history.

Runs are persisted to ReviewRunStore (sqlite) so queued/in-progress/failed
runs are visible in the UI, not just successful ones.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from src.api.deps import (
    can_see_review_cost,
    current_workspace_id,
    enforce_repo_permission,
    get_current_user,
    is_workspace_admin,
    slug_from_pr_ref,
)
from src.api.review_runs import (
    ReviewRun,
    adjustments_payload,
    completion_status,
    finish_stages,
    get_review_run_store,
    hidden_payload,
    post_failure,
    pr_snapshot,
    record_issues_stage,
    run_stage_sink,
)
from src.api.schemas import ReviewRunOut, ReviewRunWaitingOut, ReviewTriggerRequest
from src.users import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reviews", tags=["reviews"])


def attach_waiting(outs: list[ReviewRunOut]) -> list[ReviewRunOut]:
    """Fill `waiting` on the deferred runs of `outs` from the queue, in one
    query. Never raises: a queue that cannot be read costs the extra line,
    not the list."""
    deferred = [o for o in outs if o.status == "deferred"]
    if not deferred:
        return outs
    try:
        from src.sync.queue import deferred_for_runs

        rows = deferred_for_runs([o.id for o in deferred])
    except Exception as exc:  # noqa: BLE001
        logger.warning("review_waiting_lookup_failed err_type=%s", type(exc).__name__)
        return outs
    for o in deferred:
        row = rows.get(o.id)
        if row:
            o.waiting = ReviewRunWaitingOut(
                job_id=row["id"], reason=row.get("defer_reason"),
                since=_iso(row.get("deferred_since")),
                next_check_at=_iso(row.get("next_run_at")))
    return outs


def _iso(value) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (
        str(value) if value else None)


def _run_to_out(run: ReviewRun, *, with_adjustments: bool = True,
                with_stages: bool | None = None,
                show_cost: bool = False) -> ReviewRunOut:
    """The wire row for a run.

    `with_adjustments=False` is the history list's shape: the count travels,
    the list does not — fifty rows times every agent's adjustments is weight
    the list view has no use for, it badges and links to the detail view.
    The stages follow the same rule unless `with_stages` says otherwise (a
    pull request's run list ships them: that is the page's timeline).
    """
    if with_stages is None:
        with_stages = with_adjustments
    return ReviewRunOut(
        id=run.id,
        pr_ref=run.pr_ref,
        # `verdict` has always doubled as the display state, which is why
        # 'partial' is NOT folded into it: the UI reads this field and a run
        # that posted comments with one stage missing still has a real
        # verdict to show. The gap travels in `status` + `agents_failed`.
        verdict=(run.status if run.status in ("queued", "running", "deferred", "failed")
                 else run.verdict),
        status=run.status,
        agents_run=run.agents_run,
        agents_failed=run.agents_failed,
        agents_skipped=run.agents_skipped,
        findings_count=run.findings_count,
        critical=run.critical,
        error=run.error_count,
        warning=run.warning,
        info=run.info,
        cross_repo_callers=run.cross_repo_callers,
        drift_hits=getattr(run, "drift_hits", 0),
        posted=run.posted,
        started_at=run.started_at,
        elapsed_seconds=run.elapsed_seconds,
        # `or run.summary`: 'failed' used to be reachable only from the
        # except-branch that writes `error_message`, so swapping the two was
        # safe. A run in which every agent errored now finishes normally and
        # is FAILED with no error_message — the explanation is the banner in
        # `summary`, and the bare swap blanked it.
        summary=(run.error_message or run.summary) if run.status == "failed" else run.summary,
        # What a review cost is for whoever pays for the workspace; everyone
        # else gets the run without a price (None, not 0 — "free" is a claim).
        cost_usd=run.cost_usd if show_cost else None,
        cost_source=run.cost_source if show_cost else None,
        tokens_input=run.tokens_input,
        tokens_output=run.tokens_output,
        cleanup=run.cleanup,
        # Plain dicts in, typed models out — every field of the Out model
        # defaults, so a row another version shaped cannot fail the request.
        parameter_adjustments=(
            run.parameter_adjustments if with_adjustments else None
        ),
        adjustments_count=run.adjustments_count,
        hidden=run.hidden,
        finished_at=run.finished_at,
        status_reason=run.status_reason,
        pr_provider=getattr(run, "pr_provider", None),
        pr_repo=getattr(run, "pr_repo", None),
        pr_number=getattr(run, "pr_number", None),
        scope=getattr(run, "scope", None),
        scope_base_sha=getattr(run, "scope_base_sha", None),
        stages=(getattr(run, "stages", None) if with_stages else None),
    )


@router.post("/trigger", response_model=ReviewRunOut)
async def trigger_review(
    req: ReviewTriggerRequest,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> ReviewRunOut:
    # RBAC (Stage 14): resolve slug from pr_ref, then enforce team
    # permission. Falls open if the repo has no team grants configured
    # — matches the path-param dep behaviour so single-user workspaces
    # keep working without any RBAC setup.
    slug = slug_from_pr_ref(req.pr_ref)
    gitlab_base = _gitlab_base(workspace_id) if "://" in req.pr_ref else None
    if gitlab_base:
        # A merge-request URL on a self-hosted GitLab under a sub-path
        # (https://host/gitlab/group/proj/-/merge_requests/7): the generic
        # parse above would count the sub-path as a group.
        from src.cli import _parse_pr_ref

        try:
            prov, repo, _n = _parse_pr_ref(req.pr_ref, gitlab_base_url=gitlab_base)
            if prov == "gitlab":
                slug = repo
        except ValueError:
            pass
    if slug:
        # The workspace lets the check reach a grant stored under the other
        # spelling — see repo_grant_candidates.
        await enforce_repo_permission(
            slug, user, min_perm="review", workspace_id=workspace_id)

    run = _new_manual_run(req.pr_ref, user_id=user.id, workspace_id=workspace_id)
    run_id = run.id

    background.add_task(
        _run_review_task,
        pr_ref=req.pr_ref, post_comments=req.post_comments,
        run_id=run_id, user_id=user.id, workspace_id=workspace_id,
        force=req.force,
    )
    # A run that was just queued has no cost yet: nothing to show or hide.
    return attach_waiting([_run_to_out(run)])[0]


def _gitlab_base(workspace_id: str) -> str | None:
    """The workspace's self-hosted GitLab root, so a merge-request URL on it
    parses. None for gitlab.com / no connection / an unreadable store."""
    try:
        from src.sync.gitlab_instance import instance_for_workspace

        inst = instance_for_workspace(workspace_id)
    except Exception:  # noqa: BLE001 — the URL then simply does not parse
        return None
    return None if inst.is_default else inst.base_url


def _parse_ref(parse, pr_ref: str, workspace_id: str):
    """`_parse_pr_ref`, told about the workspace's self-hosted GitLab only
    when it has one and the reference is a URL (the shorthand needs no host)."""
    base = _gitlab_base(workspace_id) if "://" in (pr_ref or "") else None
    return parse(pr_ref, gitlab_base_url=base) if base else parse(pr_ref)


def _new_manual_run(pr_ref: str, *, user_id: str, workspace_id: str) -> ReviewRun:
    """The row of a manually triggered review, with its "Review started"
    stage and — when the reference parses — the PR it is about, so a run
    that fails before fetching the PR still belongs to it."""
    try:
        from src.cli import _parse_pr_ref

        provider, repo, number = _parse_ref(_parse_pr_ref, pr_ref, workspace_id)
    except ValueError:
        run = ReviewRun(id=str(uuid.uuid4()), user_id=user_id, pr_ref=pr_ref,
                        workspace_id=workspace_id)
        get_review_run_store().insert(run)
        return run
    from src.review.dispatch import new_run

    # The row keeps the reference as it was typed, not the normalised one.
    run, _ = new_run(provider, repo, number, user_id=user_id,
                     workspace_id=workspace_id, source="manual", pr_ref=pr_ref)
    return run


def _in_workspace(run, user: User, workspace_id: str) -> bool:
    """The run belongs to this workspace; the user_id fallback covers legacy
    rows persisted before workspace tenancy."""
    return run.workspace_id == workspace_id or run.user_id == user.id


async def _can_see(
    run, user: User, workspace_id: str, verdicts: dict[str, bool] | None = None,
) -> bool:
    """May this person read this run: its diff, its findings, its summary?

    Belonging to the workspace is not enough. A run is the content of ONE
    repository, so it is readable exactly when the repository is — a team
    grant or a ``code`` rule, or owner/admin of the workspace — and a
    repository nobody granted anything on is closed (the same default-deny the
    MCP tools apply). The answer for a repository the caller may not read is
    the answer for a run that does not exist.

    ``verdicts`` memoises per repository for a list.
    """
    if not _in_workspace(run, user, workspace_id):
        return False
    slug = getattr(run, "pr_repo", None) or slug_from_pr_ref(run.pr_ref)
    if not slug:
        # No repository to ask about: only its author and the admins.
        if run.user_id == user.id:
            return True
        return await asyncio.to_thread(is_workspace_admin, user, workspace_id)
    if verdicts is not None and slug in verdicts:
        return verdicts[slug]
    try:
        await enforce_repo_permission(slug, user, "read", workspace_id)
        ok = True
    except HTTPException:
        ok = False
    if verdicts is not None:
        verdicts[slug] = ok
    return ok


def _run_row(db_path, sql: str, run_id: str):
    """One row of ``review_runs`` by id (blocking: call off the event loop)."""
    import sqlite3

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, (run_id,)).fetchone()


@router.get("/history", response_model=list[ReviewRunOut])
async def history(
    # Bounded: an open `limit` let one request pull the whole visible history.
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> list[ReviewRunOut]:
    runs = await asyncio.to_thread(
        get_review_run_store().list_for_workspace,
        workspace_id, user_id=user.id, limit=limit, offset=offset)
    verdicts: dict[str, bool] = {}
    runs = [r for r in runs if await _can_see(r, user, workspace_id, verdicts)]
    # The count only — see `_run_to_out`.
    show_cost = await asyncio.to_thread(can_see_review_cost, user, workspace_id)
    return attach_waiting(
        [_run_to_out(r, with_adjustments=False, show_cost=show_cost) for r in runs])


@router.get("/{run_id}", response_model=ReviewRunOut)
async def get_run(
    run_id: str,
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> ReviewRunOut:
    run = await asyncio.to_thread(get_review_run_store().get, run_id)
    if run is None or not await _can_see(run, user, workspace_id):
        raise HTTPException(status_code=404, detail="Run not found")
    show_cost = await asyncio.to_thread(can_see_review_cost, user, workspace_id)
    return attach_waiting([_run_to_out(run, show_cost=show_cost)])[0]


@router.get("/{run_id}/diff")
async def get_diff(
    run_id: str,
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> dict:
    """Return the persisted unified diff for a run (Stage 21). Empty when
    the run predates diff persistence — the UI shows a hint instead."""
    store = get_review_run_store()
    run = await asyncio.to_thread(store.get, run_id)
    if run is None or not await _can_see(run, user, workspace_id):
        raise HTTPException(status_code=404, detail="Run not found")
    row = await asyncio.to_thread(
        _run_row, store.db_path, "SELECT raw_diff FROM review_runs WHERE id = ?", run_id)
    diff = (row["raw_diff"] if row else None) or ""
    return {
        "run_id": run_id,
        "diff": diff,
        "bytes": len(diff),
        "available": bool(diff),
    }


@router.get("/{run_id}/findings")
async def get_findings(
    run_id: str,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(get_current_user),
    workspace_id: str = Depends(current_workspace_id),
) -> dict:
    """Return the persisted findings snapshot + PR coordinates so the UI
    can render an actionable list (one Apply-fix button per finding)
    without hitting the audit-log JSONL or re-fetching from the provider.

    Older runs (predating the findings_json ALTER) return an empty list
    with a note flag so the UI can degrade gracefully.
    """
    import json
    store = get_review_run_store()
    run = await asyncio.to_thread(store.get, run_id)
    if run is None or not await _can_see(run, user, workspace_id):
        raise HTTPException(status_code=404, detail="Run not found")
    row = await asyncio.to_thread(
        _run_row, store.db_path,
        "SELECT findings_json, drift_json, pr_head_sha, pr_head_ref, "
        "       pr_provider, pr_repo, pr_number FROM review_runs WHERE id = ?",
        run_id)
    findings: list = []
    if row and row["findings_json"]:
        try:
            findings = json.loads(row["findings_json"])
        except (json.JSONDecodeError, TypeError):
            findings = []
    # The deterministic half, travelling BESIDE the model's findings rather
    # than inside them. It is not paginated and not filtered: a drift report is
    # a handful of rows, and it is the part that needs no defending.
    drift = None
    # sqlite3.Row: `in row` tests values, not column names.
    if row is not None and "drift_json" in row.keys() and row["drift_json"]:  # noqa: SIM118
        try:
            drift = json.loads(row["drift_json"])
        except (json.JSONDecodeError, TypeError):
            drift = None
    total = len(findings)
    # Stage 21 — pagination. A 500-finding monorepo PR would otherwise
    # push a multi-MB payload; UI loads pages of 50.
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    page = findings[offset:offset + limit]
    return {
        "run_id": run_id,
        "pr": {
            "provider": row["pr_provider"] if row else None,
            "repo": row["pr_repo"] if row else None,
            "number": row["pr_number"] if row else None,
            "head_sha": row["pr_head_sha"] if row else None,
            "head_ref": row["pr_head_ref"] if row else None,
        },
        "findings": page,
        # Separate key, not merged into `findings`. They are different KINDS of
        # claim — one is a grep result with a file and a line, the other is a
        # model's judgement — and a single list with a badge invites the reader
        # to trust them equally. The market number behind that: 20% false
        # positives is where developers stop reading a tool at all, so the
        # proven part is kept out of reach of the inferred part's reputation.
        "drift": drift,
        "count": len(page),
        "total": total,
        "limit": limit,
        "offset": offset,
        "legacy": total == 0 and (run.findings_count or 0) > 0,
    }


def _run_review_task(
    *, pr_ref: str, post_comments: bool, run_id: str, user_id: str,
    workspace_id: str = "default", force: bool = False,
) -> None:
    """Background task — runs orchestrator + updates run row at every step."""
    from src.review.stages import StageRecorder

    store = get_review_run_store()
    store.update(run_id, status="running")
    existing = store.get(run_id) if hasattr(store, "get") else None
    stages = StageRecorder(sink=run_stage_sink(run_id, store),
                           stages=getattr(existing, "stages", None) or None)
    t0 = datetime.now(UTC)
    try:
        from src.cli import _parse_pr_ref
        from src.review.orchestrator import ReviewOrchestrator
        from src.review.providers import get_provider_for
        from src.review.scope import ReviewRequest

        provider, repo, pr_number = _parse_ref(_parse_pr_ref, pr_ref, workspace_id)
        pr_provider = get_provider_for(provider, user_id=user_id, workspace_id=workspace_id)
        try:
            # Nothing is posted if the model is down: this route cannot queue,
            # so the run fails with a clear, curated reason instead.
            from src.review.model_preflight import check_for_review

            check_for_review(provider, repo, workspace_id=workspace_id,
                             user_id=user_id).raise_if_unavailable()
            orch = ReviewOrchestrator()
            result = orch.review(
                provider, repo, pr_number,
                dry_run=not post_comments,
                post_comments=post_comments,
                provider=pr_provider,
                user_id=user_id,     # Stage 11 — routes BYOK keys + policy overrides
                workspace_id=workspace_id,  # multi-tenant — ws:{id} keys/config
                stages=stages,
                request=ReviewRequest(trigger="manual", force=force),
            )
        finally:
            pr_provider.close()

        batch = result.batch
        import json as _json
        findings_payload = [
            {
                "id": f.rule_id or f"{f.agent}.{f.file_path}:{f.line}",
                "agent": f.agent,
                "file_path": f.file_path,
                "line": f.line,
                "severity": f.severity.value if hasattr(f.severity, "value") else str(f.severity),
                "title": f.title,
                "body": f.body,
                "suggestion": f.suggestion,
                "suggested_code": getattr(f, "suggested_code", None),
                "suggested_end_line": getattr(f, "suggested_end_line", None),
                "rule_id": f.rule_id,
                "confidence": f.confidence,
                # The sentence the evidence gate exists to force, and the one
                # the bench judge most often matches on: 43 of 51 extracted
                # candidates were lexically closer to the comment's first
                # `*Why:*` line than to the whole rest of the body. It was
                # dropped here while `evidence_kind` — HOW the finding was
                # arrived at — was kept, so the history page, every report and
                # any reconstruction of a review that failed to post showed a
                # finding with no reason attached. Measured on a full run of
                # the benchmark: 0 of 63 stored findings carried it.
                "reasoning": getattr(f, "reasoning", "") or "",
                # How it was arrived at, which is a different question from
                # how sure we are. A float cannot carry both.
                "evidence_kind": getattr(f, "evidence_kind", "inferred"),
                # The review rule the finding cites — the same field the
                # queue writer (src/api/review_runs.py) stores.
                "rule": getattr(f, "rule", "") or "",
            }
            for f in batch.findings
        ]
        # The providers count what their cleanup actually did ({deleted,
        # failed, kept_threaded, complete}) — and the count used to die right
        # here, in a provider_response nothing persisted, so the UI could not
        # tell a finished cleanup from one that left the previous run's
        # comments on the PR. Only a dict qualifies: a dry-run's {} and an
        # {"error": ...} post carry no report, and NULL must keep meaning
        # "never cleaned", not become an empty report that reads as clean.
        # getattr, not attribute access — record_completed_review reads the
        # same field the same way, and a result object without it (test
        # doubles have shipped without one) must degrade to "no report",
        # not fail the whole run into 'failed'.
        cleanup = getattr(result, "provider_response", None)
        cleanup = cleanup.get("cleanup") if isinstance(cleanup, dict) else None
        # Same two helpers as record_completed_review: a review the provider
        # refused to receive is PARTIAL with the refusal recorded, not
        # COMPLETE — and the PR record below gets the same word as this row.
        post_error = post_failure(result)
        final_status = completion_status(batch, post_error)
        store.update(
            run_id,
            # See record_completed_review: "complete" is a claim, and a run
            # that lost its security agent is not entitled to make it.
            status=final_status,
            post_error=post_error,
            agents_run=list(batch.agents_run),
            agents_failed=list(batch.agents_failed),
            agents_skipped=list(getattr(batch, "agents_skipped", []) or []),
            verdict=batch.verdict.value,
            findings_count=len(batch.findings),
            critical=batch.critical_count,
            error_count=batch.error_count,
            warning=batch.warning_count,
            info=batch.info_count,
            cross_repo_callers=batch.cross_repo_callers,
            posted=bool(result.posted),
            elapsed_seconds=batch.elapsed_seconds,
            summary=(batch.summary or "")[:500],
            finished=True,
            # Stage 11 — cost + token accounting
            cost_usd=batch.cost_usd,
            cost_source=batch.cost_source,
            tokens_input=batch.tokens_in,
            tokens_output=batch.tokens_out,
            # Stage 17 — findings + PR coordinates snapshot
            findings_json=_json.dumps(findings_payload),
            # The deterministic half, kept as data. Without this the drift
            # detector's output exists only inside the architect's prompt, so
            # the user reads a model's summary of a fact instead of the fact.
            drift_json=(_json.dumps(orch._last_drift_facts)
                        if getattr(orch, "_last_drift_facts", None)
                        else None),
            # PR coordinates and the diff snapshot — one helper for both
            # writers (see `pr_snapshot`).
            **pr_snapshot(batch),
            cleanup_json=(_json.dumps(cleanup)
                          if isinstance(cleanup, dict) else None),
            # Same helper as record_completed_review — the two writers have
            # drifted before, and this list must not be the third field to.
            parameter_adjustments=adjustments_payload(batch),
            hidden=hidden_payload(batch),
        )
        # The issue ledger and the PR record — the same call the queue writer
        # makes. Best-effort: never fails the run it describes.
        record_issues_stage(stages, result, run_id=run_id,
                            workspace_id=workspace_id, status=final_status)
        finish_stages(stages, final_status, batch=batch)
        logger.info(
            "review_run_complete id=%s user=%s pr_ref=%s verdict=%s findings=%d",
            run_id, user_id, pr_ref, batch.verdict.value, len(batch.findings),
        )
    except Exception as exc:  # noqa: BLE001
        elapsed = (datetime.now(UTC) - t0).total_seconds()
        msg = str(exc)[:500] or exc.__class__.__name__
        from src.review.orchestrator import _safe_failure_reason

        if isinstance(exc, ValueError) and "Expected:" in str(exc):
            reason = "The pull request reference could not be parsed."
        else:
            reason = _safe_failure_reason(exc)
            reason = reason[:1].upper() + reason[1:]
        stages.fail_running(reason)
        finish_stages(stages, "failed", error=reason)
        store.update(
            run_id, status="failed",
            error_message=msg, elapsed_seconds=elapsed,
            finished=True,
        )
        logger.exception("review_run_failed id=%s err=%s", run_id, exc)
        try:
            from src.cli import _parse_pr_ref
            from src.review.issues import record_failed_review
            f_provider, f_repo, f_number = _parse_ref(_parse_pr_ref, pr_ref, workspace_id)
            record_failed_review(
                workspace_id=workspace_id, provider=f_provider, repo=f_repo,
                number=int(f_number), run_id=run_id,
            )
        except Exception:  # noqa: BLE001
            pass  # an unparseable pr_ref is what failed the run in the first place
