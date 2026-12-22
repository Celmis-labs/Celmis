"""Handlers for each job kind. All async — sync work runs in thread pool
so we don't block the event loop.

Payload contracts (documented per handler). Change means bump version /
add a new kind — old queued rows have no migration path other than
"drain then deploy new code".
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


# ─── review ──────────────────────────────────────────────────────────
# payload: {provider, repo, pr_number, post_comments (bool), user_id?, workspace_id?,
#           run_id?, source?, enqueued_at?}


async def handle_review(job: dict[str, Any]) -> None:
    """Run one queued review and record it, stages and all.

    The body is `src.review.dispatch.execute_review`, shared with the webhook
    and poller inline fallbacks so the run row, the stages and the PR record
    cannot drift between the queue and its fallbacks. Sync work, so it runs
    in a thread and the event loop stays free.
    """
    from src.review.dispatch import execute_review

    await asyncio.to_thread(execute_review, job["payload"],
                            attempt=job.get("attempts"), can_defer=True)


async def handle_pr_command(job: dict[str, Any]) -> None:
    """Answer one `@celmis ...` comment on a pull request.

    The receiver already verified the delivery and claimed the comment in the
    command ledger; this runs the command (`src.review.commands.handlers`).
    It does not raise for a command that failed — the ledger row says so, and
    a retry would answer the person twice.
    """
    from src.review.commands.handlers import execute

    await asyncio.to_thread(execute, job["payload"])


# ─── index_repo (incremental) ────────────────────────────────────────
# payload: {repo_slug, force_full?: bool, since_sha?: str}


async def handle_index_repo(job: dict[str, Any]) -> None:
    p = job["payload"]
    from src.sync.incremental import run_index
    await asyncio.to_thread(
        run_index, p["repo_slug"],
        force_full=bool(p.get("force_full", False)),
        since_sha=p.get("since_sha"),
    )


# ─── full index (clone + tree-sitter) ────────────────────────────────
# payload: {repo_slug, workspace_id, user_id}


async def handle_index_repo_full(job: dict[str, Any]) -> None:
    """What the per-repo Index button does, run from the queue.

    Shares `index_repo_sync` with the route rather than reimplementing it, so
    the credential resolution and the "indexed nothing" check cannot drift
    between the button and the bulk action.
    """
    p = job["payload"]
    from src.repos.indexing import index_repo_sync
    result = await asyncio.to_thread(
        index_repo_sync, p["repo_slug"],
        user_id=p["user_id"], workspace_id=p["workspace_id"],
    )
    logger.info("index_full_done repo=%s symbols=%d", result.repo_slug, result.symbols)


# ─── a new version of an uploaded repository ───────────────────────
# payload: {update_id, repo_slug, workspace_id, user_id, filename, uploaded_by}


async def handle_upload_version(job: dict[str, Any]) -> None:
    """Apply the archive an upload session handed over (see `upload_versions`).

    A refusal or a failed index is the person's answer, not a fault of the job:
    it is written to the status the page polls and the job completes — retrying
    the same archive would only fail the same way."""
    from src.repos import upload_sessions as us
    from src.repos.upload import StoredArchive
    from src.repos.upload_versions import UpdateError, apply_new_version

    p = job["payload"]
    uid = p["update_id"]
    archive = us.pending_dir(uid) / "archive"

    def run() -> dict[str, Any]:
        import hashlib

        digest = hashlib.sha256()
        with open(archive, "rb") as f:
            while chunk := f.read(1024 * 1024):
                digest.update(chunk)
        stored = StoredArchive(archive, digest.hexdigest(), archive.stat().st_size)
        return apply_new_version(
            stored, p["filename"], p["repo_slug"], uploaded_by=p.get("uploaded_by", ""),
            workspace_id=p.get("workspace_id"),
            progress=lambda phase: us.write_status(uid, state="running", phase=phase),
        ).as_dict()

    us.write_status(uid, state="running", phase="starting")
    try:
        result = await asyncio.to_thread(run)
        us.write_status(uid, state="done", phase="done", result=result)
        from src.security.audit import record_action

        record_action(
            action="repo.version_uploaded", actor=p.get("uploaded_by"),
            actor_id=p.get("user_id"), workspace_id=p.get("workspace_id"),
            target=p["repo_slug"],
            detail={"version": result["version"]["version"],
                    "sha256": result["version"]["sha256"],
                    "bytes": result["version"]["size"], "added": result["added"],
                    "removed": result["removed"], "changed": result["changed"]},
        )
        logger.info("upload_version_done repo=%s version=%s", p["repo_slug"],
                    result["version"]["version"])
    except UpdateError as exc:
        us.write_status(uid, state="failed", phase="failed", error=str(exc), status=exc.status)
        logger.info("upload_version_refused repo=%s why=%s", p["repo_slug"], exc)
    except FileNotFoundError:
        us.write_status(uid, state="failed", phase="failed",
                        error="The uploaded archive is gone. Upload it again.", status=410)
    except Exception as exc:  # noqa: BLE001
        logger.exception("upload_version_failed repo=%s", p["repo_slug"])
        us.write_status(uid, state="failed", phase="failed",
                        error="The new version could not be applied. The previous "
                              "version is still served.", status=500)
        del exc
    finally:
        archive.unlink(missing_ok=True)


# ─── ownership rebuild ───────────────────────────────────────────────
# payload: {repo_slug, lookback_days?}


async def handle_ownership_rebuild(job: dict[str, Any]) -> None:
    p = job["payload"]
    from src.ownership.builder import compute_ownership
    await asyncio.to_thread(
        compute_ownership, p["repo_slug"],
        lookback_days=int(p.get("lookback_days", 90)),
        computed_by=job.get("enqueued_by") or "worker",
    )


# ─── cross-repo materialize ──────────────────────────────────────────
# payload: {group_name}


async def handle_cross_repo_materialize(job: dict[str, Any]) -> None:
    p = job["payload"]
    from src.groups import get_group_manager
    from src.groups.indexer import rematerialize_group
    gm = get_group_manager()
    ws = p.get("workspace_id")
    try:
        group = gm.load(p["group_name"], ws)
    except Exception as exc:  # noqa: BLE001
        logger.warning("cross_repo_group_not_found group=%s ws=%s err=%s",
                       p["group_name"], ws or "-", exc)
        return
    n = await asyncio.to_thread(rematerialize_group, group)
    logger.info("cross_repo_materialized group=%s edges=%s", p["group_name"], n)


# ─── regenerate notes (Stage 21 — targeted vault refresh) ───────────
# payload: {repo_slug, note_paths: [..]}
#
# For each affected note we read its frontmatter to learn the type +
# module name, then re-run the matching generator with force=True so
# the LLM content is rebuilt from CURRENT code. Falls back to a plain
# re-embed when the generator can't be resolved (feature/integration
# notes whose spec is auto-detected — regenerating those correctly
# needs the full auto-detect pass, which the nightly full run covers).


async def handle_regenerate_notes(job: dict[str, Any]) -> None:
    p = job["payload"]
    repo_slug = p["repo_slug"]
    note_paths = list(p.get("note_paths") or [])
    if not note_paths:
        return
    await asyncio.to_thread(
        _regenerate_notes_sync, repo_slug, note_paths,
        p.get("engine"), p.get("language"), p.get("workspace_id", "default"),
        p.get("user_id"),
    )


def _regenerate_notes_sync(
    repo_slug: str, note_paths: list[str], engine: str | None = None,
    language: str | None = None, workspace_id: str = "default",
    user_id: str | None = None,
) -> None:
    import frontmatter

    from src.config import get_settings
    settings = get_settings()
    vault_root = settings.repo_vault_path(repo_slug)
    repo_path = settings.repo_path(repo_slug)
    if not repo_path.exists():
        logger.warning("regen_no_clone repo=%s", repo_slug)
        return

    commit_sha = _git_head_or_empty(repo_path)

    regenerated = 0
    reembedded = 0
    module_names: list[str] = []
    reembed_paths: list[str] = []
    process_notes: dict[str, dict] = {}

    from src.vault.reader import note_file

    for note_path in note_paths:
        # Only a note of this repository's vault: the paths come from a request.
        full = note_file(vault_root, note_path)
        if full is None:
            continue
        try:
            post = frontmatter.load(full)
        except Exception:  # noqa: BLE001
            continue
        ntype = str(post.metadata.get("type", ""))
        module = post.metadata.get("module")
        kb_meta = post.metadata.get("kb")
        if ntype == "module" and module:
            module_names.append(str(module))
        elif (engine and ntype == "process" and isinstance(kb_meta, dict)
              and kb_meta.get("origin") == "generate" and kb_meta.get("id")):
            # Written from a team's list: redone from the spec the note carries —
            # when a person asked for it (an engine is chosen). The incremental
            # sync queues this job without one, and a push must not spend model
            # calls on every process it touches: those notes are re-embedded and
            # their staleness check (src/kb/processes.py) says they need review.
            from src.kb.processes import usable_id

            # The id comes from the note's front matter, which the repository's
            # author can write: it names the file the new note goes to.
            if usable_id(str(kb_meta["id"])):
                process_notes[str(kb_meta["id"])] = kb_meta
            else:
                logger.warning("regen_process_id_refused repo=%s", repo_slug)
        else:
            reembed_paths.append(note_path)

    # ── Module PRDs — full LLM regeneration for current code.
    if module_names:
        try:
            from src.generation.module_prd import ModulePRDGenerator
            from src.indexing.modules import ModuleDiscovery
            discovery = ModuleDiscovery(settings)
            gen = ModulePRDGenerator(settings)
            # Redoing ONE document with a different engine is the whole
            # point of this path: improving a single PRD should not mean
            # rebuilding the entire vault.
            from src.generation.doc_language import (
                resolve_doc_engine,
                resolve_doc_language,
            )
            from src.generation.engines import build_engine

            gen.language = resolve_doc_language(language, workspace_id)
            gen.engine = build_engine(
                resolve_doc_engine(engine, workspace_id), workspace_id, user_id)
            logger.info("regen_settings repo=%s engine=%s language=%s",
                        repo_slug, gen.engine.name, gen.language)
            modules = {m.name: m for m in discovery.discover(repo_path)}
            with gen.vault_writer.batched_qdrant():
                for name in module_names:
                    mod = modules.get(name)
                    if mod is None:
                        logger.info("regen_module_gone repo=%s module=%s "
                                    "(deleted from code?)", repo_slug, name)
                        continue
                    try:
                        gen.generate(
                            repo=repo_slug, repo_path=repo_path,
                            commit_sha=commit_sha, module=mod, force=True,
                        )
                        regenerated += 1
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("regen_module_failed module=%s err=%s",
                                       name, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("regen_modules_unavailable err=%s — falling back "
                           "to re-embed", exc)
            reembed_paths.extend(f"modules/{n}.md" for n in module_names)

    # ── Process notes — regenerated from their spec (the list's, else the note's own).
    if process_notes:
        try:
            from src.generation.process_doc import generate_processes
            from src.kb.processes import ProcessSpec

            carried = {
                pid: ProcessSpec(
                    id=pid, name=str((kb.get("process") or {}).get("name") or pid),
                    description=str((kb.get("process") or {}).get("description") or ""),
                    objects=[str(o) for o in (kb.get("process") or {}).get("objects") or []])
                for pid, kb in process_notes.items()}
            res = generate_processes(
                repo_slug, workspace_id=workspace_id, user_id=user_id, ids=list(carried),
                engine=engine, language=language, spec_overrides=carried)
            regenerated += len(res.ok)
            reembed_paths.extend(f"processes/{pid}.md" for pid in res.failed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("regen_processes_failed err=%s — falling back to re-embed", type(exc).__name__)
            reembed_paths.extend(f"processes/{pid}.md" for pid in process_notes)

    # ── Everything else — re-embed from disk (content may be slightly
    # stale but retrieval stays consistent with what's on disk).
    if reembed_paths:
        try:
            from src.api.auto_review import workspace_for_repo_slug
            from src.retrieval.tier1_vault import VaultRetriever
            from src.vault.reader import VaultReader
            from src.vault.writer import VaultWriter
            reader = VaultReader(settings)
            retriever = VaultRetriever(
                settings,
                workspace_id=workspace_for_repo_slug(repo_slug),
            )
            items: list[tuple] = []
            for note in reader.list_notes(repo_slug):
                if note.relative_path not in reembed_paths:
                    continue
                payload = {**note.metadata, "note_path": note.relative_path}
                embed_text = "\n".join([
                    f"Path: {note.relative_path}",
                    f"Type: {note.type}",
                    "",
                    note.content[:6000],
                ])
                items.append((
                    VaultWriter._note_id(repo_slug, note.relative_path),
                    embed_text, payload, note.content,
                ))
            if items:
                retriever.upsert_notes_batch(items)
                reembedded = len(items)
        except Exception as exc:  # noqa: BLE001
            logger.warning("regen_reembed_failed err=%s", exc)

    logger.info("regen_done repo=%s modules_regenerated=%d notes_reembedded=%d",
                repo_slug, regenerated, reembedded)


def _git_head_or_empty(repo_path) -> str:  # noqa: ANN001
    import subprocess
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


# ─── reindex qdrant ──────────────────────────────────────────────────
# payload: {repo_slug}


async def handle_reindex_qdrant(job: dict[str, Any]) -> None:
    p = job["payload"]
    from src.api.auto_review import workspace_for_repo_slug
    from src.config import get_settings
    from src.retrieval.tier1_vault import VaultRetriever
    from src.vault.reader import VaultReader
    from src.vault.writer import VaultWriter
    settings = get_settings()
    reader = VaultReader(settings)
    # Whoever enqueued this may have known the tenant; if not, the repo→
    # workspace registration does. Neither knowing means the points go in
    # unattributed rather than into somebody's workspace by accident.
    workspace_id = (
        p.get("workspace_id") or workspace_for_repo_slug(p["repo_slug"])
    )
    retriever = VaultRetriever(settings, workspace_id=workspace_id)
    notes = reader.list_notes(p["repo_slug"])
    items: list[tuple] = []
    for note in notes:
        payload = {**note.metadata, "note_path": note.relative_path}
        embed_text = "\n".join([
            f"Path: {note.relative_path}",
            f"Type: {note.type}",
            *([f"Module: {note.metadata.get('module')}"] if note.metadata.get("module") else []),
            *([f"Keywords: {', '.join(note.keywords)}"] if note.keywords else []),
            "",
            note.content[:6000],
        ])
        items.append((VaultWriter._note_id(p["repo_slug"], note.relative_path), embed_text, payload, note.content))
    batch = int(__import__("os").environ.get("CELMIS_EMBED_BATCH_SIZE", "32"))
    for i in range(0, len(items), batch):
        await asyncio.to_thread(retriever.upsert_notes_batch, items[i:i + batch])


# ─── generate_vault (full LLM vault + Qdrant embed) ──────────────────
# payload: {repo_url, repo_slug, force?: bool}


async def handle_generate_vault(job: dict[str, Any]) -> None:
    """Full vault generation: sync → discover modules → LLM notes → Qdrant.

    Long-running (one LLM call per module) and safe to re-run: the
    orchestrator's resume-mode skips modules whose vault note already matches
    the current commit, so a lease-reclaim re-run continues instead of
    duplicating spend. Requires a resolvable LLM key (BYOK or env).
    """
    p = job["payload"]
    from src.generation.orchestrator import GenerationOrchestrator
    from src.sync.queue import is_cancel_requested

    job_id = job["id"]
    orch = GenerationOrchestrator(
        workspace_id=p.get("workspace_id", "default"),
        user_id=p.get("user_id"),
    )
    result = await asyncio.to_thread(
        orch.run, p.get("repo_url") or p["repo_slug"],
        force=bool(p.get("force", False)),
        cancel_check=lambda: is_cancel_requested(job_id),
        # Resolved when the job was queued, so a run started an hour ago writes
        # the language that was chosen then rather than whatever the workspace
        # setting says by the time a worker picks it up. Absent on jobs queued
        # before this existed → orch.run falls back to the workspace setting.
        language=p.get("language"),
        # Absent on jobs queued before the engine choice existed →
        # orch.run falls back to the workspace setting.
        engine=p.get("engine"),
    )
    if getattr(result, "produced_nothing", False):
        # The queue records a job as successful unless the handler raises, so a
        # build in which every document failed was indistinguishable from one
        # that worked — the Jobs page said done, the vault was empty, and the
        # retry that would have helped never happened.
        raise RuntimeError(
            f"vault generation produced nothing for {p.get('repo_slug')}: "
            f"{len(result.failures)} document(s) failed — "
            + ", ".join(result.failures[:5]))
    if getattr(result, "embedded_nothing", False):
        # Documents exist, vectors do not. The job used to pass here, and the
        # cost of passing is a loop with no exit: the chat banner tells the
        # user to generate a vault, they do, the Jobs page says done, and the
        # banner still says generate a vault. Forever.
        #
        # Raised rather than logged, because the queue's own retry is the
        # right response to a vector store that was briefly unreachable, and
        # because a job that says "failed" is the only signal a person will
        # act on. The markdown notes stay on disk either way.
        raise RuntimeError(
            f"vault generation embedded nothing for {p.get('repo_slug')}: "
            f"{len(result.embedding_failures)} vector-store failure(s) — "
            + "; ".join(result.embedding_failures[:3])
            + " — the notes are on disk; semantic search will stay empty "
              "until they are indexed"
        )
    logger.info("generate_vault_done repo=%s language=%s failures=%d embedded=%d summary=%s",
                p.get("repo_slug"), p.get("language"),
                len(getattr(result, "failures", [])),
                getattr(result, "notes_embedded", 0),
                str(result.summary())[:300])


# ─── generate_processes (one note per process of the repo's own list) ─
# payload: {repo_slug, workspace_id, user_id, ids?, engine?, language?}


async def handle_generate_processes(job: dict[str, Any]) -> None:
    """Write the note of each process on the repository's list.

    One model call per process, so a job; cancel-aware between processes. A
    process that fails is reported in the repository's ``last_run`` and does not
    stop the others; the job fails only when NOT ONE note was written.
    """
    p = job["payload"]
    from src.generation.process_doc import generate_processes
    from src.sync.queue import is_cancel_requested

    job_id = job["id"]
    result = await asyncio.to_thread(
        generate_processes, p["repo_slug"],
        workspace_id=p.get("workspace_id", "default"), user_id=p.get("user_id"),
        ids=p.get("ids"), engine=p.get("engine"), language=p.get("language"),
        cancel_check=lambda: is_cancel_requested(job_id), job_id=str(job_id),
    )
    if result.results and not result.ok:
        raise RuntimeError(
            f"no process note was written for {p['repo_slug']}: "
            + "; ".join(f"{k}: {v.get('error', '')}" for k, v in list(result.results.items())[:3]))
    logger.info("generate_processes_done repo=%s %s", p["repo_slug"], result.summary())


# ─── deps_audit (workspace dependency + vulnerability sweep) ─────────
# payload: {run_id, workspace_id}


async def handle_deps_audit(job: dict[str, Any]) -> None:
    p = job["payload"]
    from src.deps.auditor import run_audit
    from src.sync.queue import is_cancel_requested

    job_id = job["id"]
    await asyncio.to_thread(
        run_audit, p["run_id"], p.get("workspace_id", "default"),
        repo_slugs=p.get("repo_slugs"), owner=p.get("owner"),
        branch=p.get("branch"),
        cancel_check=lambda: is_cancel_requested(job_id),
    )
    # Optional auto-report with the engine chosen at launch. Best-effort:
    # a report failure must not fail the (already successful) audit job.
    engine = p.get("report_engine") or "none"
    if engine in ("api", "claude_code"):
        try:
            from src.deps.report import (
                build_prompt_sync,
                run_api_report,
                run_claude_report,
                save_report_sync,
            )
            prompt = await asyncio.to_thread(build_prompt_sync, p["run_id"])
            if prompt:
                ws = p.get("workspace_id", "default")
                if engine == "claude_code":
                    report = await run_claude_report(
                        prompt, p.get("user_id", "default"), ws)
                else:
                    report = await asyncio.to_thread(run_api_report, prompt, ws)
                await asyncio.to_thread(
                    save_report_sync, p["run_id"], report, engine)
        except Exception as exc:  # noqa: BLE001
            logger.warning("deps_auto_report_failed run=%s err=%s", p.get("run_id"), exc)
            # Persist the failure so the UI can say WHY there is no report
            # (e.g. claude_code chosen without a connected account).
            try:
                from sqlalchemy import create_engine
                from sqlalchemy.orm import Session as _S

                from src.db.models import DepAuditRun
                from src.db.session import get_database_url
                eng = create_engine(get_database_url().replace(
                    "postgresql+asyncpg://", "postgresql+psycopg://"))
                try:
                    with _S(eng) as s:
                        run_row = s.get(DepAuditRun, p["run_id"])
                        if run_row is not None:
                            summ = dict(run_row.summary or {})
                            summ["ai_report_error"] = str(exc)[:300]
                            summ["ai_report_engine"] = engine
                            run_row.summary = summ
                            s.commit()
                finally:
                    eng.dispose()
            except Exception:  # noqa: BLE001
                pass


# ─── productivity sync (PR history, deployments) ─────────────────────
# payload: {workspace_id, provider, repo, user_id?, repo_slug?, full?}


def _seconds_until(when) -> float:  # noqa: ANN001
    from datetime import UTC, datetime

    if when is None:
        return 60.0
    return max(5.0, (when - datetime.now(UTC)).total_seconds())


async def handle_productivity_sync(job: dict[str, Any]) -> None:
    """One time-boxed slice of a repository's productivity sync.

    The slice ends at its budget (`CELMIS_PRODUCTIVITY_JOB_BUDGET_SECONDS`, 480 s;
    the queue lease is 600 s) or at a rate limit, saves its cursor and queues
    the next slice itself, so a 180-day backfill never holds a worker for
    hours at a time. An error raises, and the queue's backoff retries it.
    """
    import os

    from src.productivity import sync as ps
    from src.sync import queue as jq

    p = job["payload"]
    job_id = job["id"]
    try:
        budget = float(os.environ.get("CELMIS_PRODUCTIVITY_JOB_BUDGET_SECONDS") or ps.DEFAULT_TIME_BUDGET)
    except ValueError:
        budget = ps.DEFAULT_TIME_BUDGET
    result = await asyncio.to_thread(
        ps.run_repo_sync, p["workspace_id"], p["provider"], p["repo"],
        repo_slug=p.get("repo_slug"), user_id=p.get("user_id") or "default",
        time_budget=budget,
        # A retry of a failed full run must not wipe the cursor a second time.
        full=bool(p.get("full")) and int(job.get("attempts") or 1) <= 1,
        cancel_check=lambda: jq.is_cancel_requested(job_id),
    )
    logger.info("productivity_sync repo=%s status=%s listed=%d detailed=%d deployments=%d",
                p["repo"], result.status, result.prs_listed, result.prs_detailed, result.deployments)
    if result.status == "cancelled":
        raise jq.JobCancelled("cancelled by user")
    if result.status == "error":
        raise RuntimeError(result.error or "productivity sync failed")
    if result.more_work:
        await asyncio.to_thread(
            ps.enqueue_sync, p["workspace_id"], p["provider"], p["repo"],
            user_id=p.get("user_id") or "default", repo_slug=p.get("repo_slug"),
            delay_seconds=_seconds_until(result.resume_at) if result.resume_at else 60.0,
            continuation=job_id,
        )


# payload: {workspace_id, provider, repo, number, user_id?, repo_slug?}


async def handle_productivity_pr(job: dict[str, Any]) -> None:
    """Re-read one PR after its merge/close webhook and re-derive deployments."""
    from src.productivity import sync as ps
    from src.sync import queue as jq

    p = job["payload"]
    result = await asyncio.to_thread(
        ps.refresh_pull_request, p["workspace_id"], p["provider"], p["repo"], int(p["number"]),
        repo_slug=p.get("repo_slug"), user_id=p.get("user_id") or "default",
    )
    if result.status == "error":
        raise RuntimeError(result.error or "productivity PR refresh failed")
    if result.status == "rate_limited":
        await asyncio.to_thread(
            jq.enqueue, kind=jq.KIND_PRODUCTIVITY_PR, payload=p,
            dedup_key=f"prodpr-next:{p['workspace_id']}:{p['repo']}:{int(p['number'])}:{job['id']}",
            delay_seconds=_seconds_until(result.resume_at), workspace_id=p["workspace_id"],
        )
    elif result.status == "busy":
        # a sync slice holds the repository: come back when it is likely done
        await asyncio.to_thread(
            jq.enqueue, kind=jq.KIND_PRODUCTIVITY_PR, payload=p,
            dedup_key=f"prodpr-busy:{p['workspace_id']}:{p['repo']}:{int(p['number'])}:{job['id']}",
            delay_seconds=60, workspace_id=p["workspace_id"],
        )


async def handle_automation_plan(job: dict[str, Any]) -> None:
    """Read a sentence into a plan, on the worker rather than in the request.

    The reading used to happen inside POST /plan, which meant a person who
    navigated away while it was thinking lost it: the row stayed empty, the
    answer was computed and thrown away, and pressing again paid for the same
    model call twice.

    Here it survives the browser, survives an API restart through the queue's
    retry, and — the reason a background task would not have been enough — it
    can be told to stop.

    It also reports itself while it works. The reading takes 2-6 seconds and
    used to put nothing on screen until all of it was done, which is why it
    read as "the whole answer is generated and then shown". The planner now
    streams, the human-readable sentence is written first (see
    `src.automation.chat.interpret`), and it lands on the row as it arrives.
    """
    from src.automation.chat import (
        add_ui_safety_net,
        interpret,
        plan_readable_slugs,
        resolve_scope,
    )
    from src.automation.tour import extract_tour
    from src.sync.queue import is_cancel_requested

    p = job["payload"]
    run_id = p["run_id"]
    workspace_id = p.get("workspace_id", "default")

    if is_cancel_requested(job["id"]):
        return

    # Both of these are called from inside `interpret`, which runs on a worker
    # thread — so both are synchronous. Awaiting an async session from there
    # would be an await on a loop that is not running there.
    on_note = _partial_note_writer(run_id)
    should_stop = _cancel_poller(job["id"])

    try:
        plan = await asyncio.to_thread(
            interpret, p["message"], workspace_id=workspace_id,
            user_id=p.get("user_id", ""),
            on_note=on_note, should_stop=should_stop,
            # Absent on a job queued before the field existed; the planner
            # then says which role a task needs instead of whether they hold it.
            caller=p.get("caller"),
            # The conversation so far, read from this session's own rows
            # when the sentence was posted (src.automation.memory). Absent on
            # an older job, which is then read on its own, as it always was.
            history=p.get("history"),
        )
        plan = add_ui_safety_net(
            plan, p["message"], await _repos_for_net(plan, p))
        plan = resolve_scope(plan, workspace_id=workspace_id,
                             caller=p.get("caller"),
                             readable=await plan_readable_slugs(
                                 p.get("user_id", ""), workspace_id))
    except Exception as exc:  # noqa: BLE001
        # A model that cannot be reached is a failed reading, not a failed
        # job: retrying it would charge for the same sentence again, and the
        # person is looking at a spinner that has to end.
        logger.warning("automation_plan_failed run=%s err=%s", run_id, exc)
        await _finish_automation_plan(
            run_id, status="failed", error=f"Could not read that: {exc}"[:500],
            result=_failure_code(exc))
        return

    if is_cancel_requested(job["id"]):
        # Read but discarded on purpose: the person pressed stop while it was
        # thinking, and showing them a plan they cancelled is worse than
        # showing nothing.
        await _finish_automation_plan(run_id, status="stopped")
        return

    d = plan.as_dict()
    # A how-to answer may end with a [[guide]] block naming controls to point
    # at (src.automation.tour). It is not prose: lifted out here, validated,
    # and carried beside the answer as `result.tour`.
    d["note"], tour = extract_tour(d["note"])

    if plan.reads_only and not plan.blocked:
        # A question. Answering it IS the reply — putting a card in front of
        # somebody so they can approve "list my repositories" would be a form
        # with one button. Reads touch nothing and cost nothing.
        try:
            answer = await _run_automation_reads(plan, p)
        except Exception as exc:  # noqa: BLE001
            await _finish_automation_plan(
                run_id, status="failed", steps=d["steps"], note=d["note"],
                error=str(exc)[:500], result=_failure_code(exc))
            return
        note = d["note"]
        from src.automation.chat import ANSWER_READS, EXPLAINED_READS

        steps_read = answer.get("steps", [])
        # An answer a read already wrote (ask_code) IS the note: no second call.
        for r in steps_read:
            key = ANSWER_READS.get(r.get("action") or "")
            written = ((r.get("result") or {}).get(key) if key else "") or ""
            if written:
                note = written if note == d["note"] else f"{note}\n\n{written}"
                break
        explained_steps = [r for r in steps_read
                           if r.get("action") in EXPLAINED_READS
                           or _ui_needs_words(r)]
        if explained_steps and note == d["note"]:
            # The plan's note was written before anyone had looked at the
            # data, so it can only say generic things about it. A second
            # call, handed what the reads returned, explains the real values.
            # Its failure is not the answer's: the plan note stays.
            try:
                from src.automation.chat import explain_read

                names = [r["action"] for r in explained_steps]
                snapshot = (explained_steps[0].get("result") or {}
                            if len(names) == 1 else
                            {r["action"]: r.get("result") or {}
                             for r in explained_steps})
                explained = await asyncio.to_thread(
                    explain_read, p["message"],
                    names[0] if len(names) == 1 else tuple(names), snapshot,
                    workspace_id=workspace_id, user_id=p.get("user_id", ""),
                    language=d.get("language", ""), history=p.get("history"),
                    on_note=on_note, should_stop=should_stop,
                )
                note = _join_explained(note, explained, d["steps"])
                note, explained_tour = extract_tour(note)
                tour = explained_tour or tour
            except Exception as exc:  # noqa: BLE001
                logger.warning("automation_explain_failed run=%s err=%s",
                               run_id, exc)
            if is_cancel_requested(job["id"]):
                await _finish_automation_plan(run_id, status="stopped")
                return
        ui = next((r["result"] for r in steps_read
                   if r.get("action") == "show_in_ui"
                   and (r.get("result") or {}).get("ok")), None)
        if ui:
            # The browser's "Showing you" card; the steps are the same shape
            # a [[guide]] block yields, so one runner serves both.
            answer["ui"] = {k: v for k, v in ui.items() if k != "steps"}
            tour = ui["steps"] if ui.get("mode") == "tour" else tour
        if tour:
            answer["tour"] = tour
        await _finish_automation_plan(
            run_id, status="answered", steps=d["steps"], note=note,
            language=d.get("language", ""), result=answer)
        return

    await _finish_automation_plan(
        run_id, status="planned", steps=d["steps"], note=d["note"],
        language=d.get("language", ""),
        resolved_repos=d["resolved_repos"], blocked=d["blocked"],
    )


def _join_explained(note: str, explained: str, steps: list[dict[str, Any]]) -> str:
    """The note after the second, data-fed call has written its sentence.

    Normally the sentence replaces the plan's note, which was written before
    anything was looked at. A plan that also carries a `help` answer is the
    exception: that note IS the help text, and the second call only has the
    reason or the question about the page that could not be opened. Replacing
    would throw the help away, so the two are joined, help first.
    """
    if not explained:
        return note
    if any(st.get("action") == "help" for st in steps):
        return f"{note}\n\n{explained}" if note else explained
    return explained


def _ui_needs_words(read: dict[str, Any]) -> bool:
    """A `show_in_ui` result the plan's note could not have anticipated.

    The note is written before the repository is resolved, so when the name
    was ambiguous, unknown, or the person's role cannot change the page, the
    sentence "opening it now" would be false. Those results get the second,
    data-fed call; a clean one keeps the one-line note.
    """
    if read.get("action") != "show_in_ui":
        return False
    res = read.get("result") or {}
    return not res.get("ok") or res.get("mode") == "link"


#: How often the sentence being written is allowed to reach the database.
#: One UPDATE per token would be a database write per token for no visible
#: gain: the page polls far slower than a model emits, so all but one write
#: per poll is never seen by anybody.
_PARTIAL_WRITE_INTERVAL = 0.3
#: …unless the text jumped by this much, which is a whole clause appearing at
#: once — worth a write of its own rather than sitting invisible until the
#: next tick.
_PARTIAL_WRITE_JUMP = 120
#: The cancel flag lives in Postgres. Asked between chunks it would be a SELECT
#: per token; asked this often it still stops the model within a keystroke of
#: the person pressing the button.
_CANCEL_POLL_INTERVAL = 0.5


def _partial_note_writer(run_id: str):
    """A sink for the sentence as the model writes it, throttled, sync.

    Written to the ROW rather than pushed down a socket, and that is the whole
    point: closing the page mid-sentence and coming back shows the sentence,
    which is precisely what ordinary chat streaming cannot do.

    `status = 'reading'` in the WHERE clause is not decoration — a person who
    pressed Stop has a row that says `stopped`, and a partial arriving a
    moment later must not repaint it as if it were still thinking.
    """
    state = {"at": 0.0, "text": ""}

    def _write(note: str) -> None:
        from src.automation.tour import strip_partial

        note = strip_partial(note)
        now = time.monotonic()
        if not note or note == state["text"]:
            return
        if (now - state["at"] < _PARTIAL_WRITE_INTERVAL
                and len(note) - len(state["text"]) < _PARTIAL_WRITE_JUMP):
            return
        state["at"] = now
        state["text"] = note
        try:
            from sqlalchemy import text as _text

            # The worker's own pooled sync engine. A fresh create_engine per
            # write would be a connection handshake three times a second.
            from src.sync.queue import _engine

            with _engine().begin() as conn:
                conn.execute(_text(
                    "UPDATE automation_runs "
                    "SET partial_note = :p, updated_at = now() "
                    "WHERE id = :id AND status = 'reading'"
                ), {"p": note[:2000], "id": run_id})
        except Exception:  # noqa: BLE001
            # A partial is a courtesy. Losing one costs a moment of spinner;
            # raising here would lose the reading itself.
            logger.debug("automation_partial_not_written run=%s", run_id,
                         exc_info=True)

    return _write


def _cancel_poller(job_id: str):
    """`True` once the operator has asked for this job to stop, cached.

    Handed to the planner, which asks it between chunks — so Stop now
    interrupts the model mid-sentence instead of waiting for it to finish
    writing a plan nobody will look at.
    """
    state = {"at": 0.0, "stop": False}

    def _stop() -> bool:
        if state["stop"]:
            return True
        now = time.monotonic()
        if now - state["at"] < _CANCEL_POLL_INTERVAL:
            return False
        state["at"] = now
        try:
            from src.sync.queue import is_cancel_requested

            state["stop"] = bool(is_cancel_requested(job_id))
        except Exception:  # noqa: BLE001
            # The database being unreachable is not a stop request. The
            # handler checks again after the reading, so a cancel missed here
            # is still honoured before anything is shown.
            return False
        return state["stop"]

    return _stop


async def _repos_for_net(plan: Any, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The repositories the asker may read, fetched only when the net could fire.

    A plan of `help` alone is the only one `add_ui_safety_net` touches, so any
    other plan costs no query. A failure is an empty list: the spotlight then
    opens without a repository, exactly as before.
    """
    actions = [st.action for st in plan.steps]
    if "help" not in actions or any(a not in ("help",) for a in actions):
        return []
    try:
        from src.automation.actions import Actor, list_repos
        actor = Actor(user_id=payload.get("user_id", ""),
                      email=payload.get("user_email", ""),
                      workspace_id=payload.get("workspace_id", "default"),
                      label="chat")
        return (await list_repos(actor)).get("repos", [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("automation_net_repos_failed err=%s", exc)
        return []


async def _run_automation_reads(plan: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Run a read-only plan through the same execute every write goes through.

    Not a second implementation: the point of the catalogue split is that
    reads and writes take the same path and differ only in whether a person
    has to press anything.
    """
    from src.automation.actions import Actor
    from src.automation.chat import execute
    from src.db.session import async_session

    actor = Actor(
        user_id=payload.get("user_id", ""),
        email=payload.get("user_email", ""),
        workspace_id=payload.get("workspace_id", "default"),
        label="chat",
    )
    async with async_session() as session:
        from src.automation.ui_catalogue import detect_language

        return await execute(plan, actor, session,
                             caller=payload.get("caller"),
                             language=detect_language(payload.get("message")))


def _failure_code(exc: BaseException) -> dict:
    """``{"error_code": …}`` for a reading that failed on the model provider.

    The page says "no key for this provider, add it in Models and providers"
    in the person's language, and needs something steadier than the English
    sentence in ``error`` to know that is what happened: the code
    ``src.llm.errors.classify`` gives every provider failure (``no_api_key``,
    ``invalid_key``, ``quota_exhausted``…). An unrecognised failure carries no
    code, and the page shows the text as before.

    ``classify`` calls every ``LLMCredentialError`` ``no_api_key``, a stored
    key that cannot be decrypted included. "The model has no API key yet" is
    the wrong sentence for somebody who saved one, so that case is
    ``key_unreadable`` here, and the page asks for the key to be saved again.
    Only here: the other readers of ``classify`` have no sentence for it."""
    from src.llm.errors import classify
    from src.llm.keys import LLMCredentialUnreadable

    if isinstance(exc, LLMCredentialUnreadable):
        return {"error_code": "key_unreadable"}
    try:
        code = classify(exc).code
    except Exception:  # noqa: BLE001 - a code is a nicety; the row must be written
        return {}
    return {} if code == "generation_failed" else {"error_code": code}


async def _finish_automation_plan(
    run_id: str,
    *,
    status: str,
    steps: list | None = None,
    note: str = "",
    resolved_repos: list | None = None,
    blocked: str | None = None,
    error: str | None = None,
    result: dict | None = None,
    language: str = "",
) -> None:
    """Write the reading onto its row. Never raises into the worker."""
    import json as _json

    from sqlalchemy import text as _text

    from src.db.session import async_session

    try:
        async with async_session() as session:
            await session.execute(_text(
                "UPDATE automation_runs SET status = :s, "
                "  steps = CAST(:st AS jsonb), note = :n, "
                "  resolved_repos = CAST(:r AS jsonb), blocked = :b, "
                "  error = :e, result = CAST(:res AS jsonb), "
                "  language = COALESCE(NULLIF(:lang, ''), language), "
                "  updated_at = now() "
                "WHERE id = :id"
            ), {
                "s": status, "st": _json.dumps(steps or []), "n": note or "",
                "r": _json.dumps(resolved_repos or []), "b": blocked,
                "e": error, "res": _json.dumps(result or {}),
                "lang": language or "", "id": run_id,
            })
            await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("automation_plan_row_not_written run=%s", run_id)
