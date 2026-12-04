"""An uploaded repository that follows a GitLab project.

An upload (a code archive, no ``.git``) gets a new version when a person
uploads one. When the same code is also kept in a GitLab project — someone
commits each new export there — the upload can follow that project instead:
Celmis looks at the head of the branch every interval and, when it moved,
downloads the code and applies it as the next version through the path a
manual upload takes (``apply_new_version``: unpack, index, swap, then the
knowledge base check). The repository keeps its name, so tokens, shares,
projects and cards that point at it keep working.

What is downloaded at the head commit:

* ``path`` names an archive file (.zip, .tar.gz, .tgz): that file;
* the folder (``path``, or the root) holds exactly one archive file and no
  sub-folder: that archive — the case of a team that commits its export as
  one zip next to a README;
* otherwise the folder itself, as GitLab's repository archive.

The workspace's GitLab connection supplies the instance and the token; the
address guard of every other GitLab call applies. The state lives in
``follow.json`` in the repository's data directory, which a version swap
keeps (``upload_versions._PERSISTENT``).

A commit is tried once: an archive that is refused, too large or no different
from the current version is recorded against that commit and not downloaded
again until the branch moves. A failure to reach GitLab is not recorded
against the commit, so the next check tries again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

logger = logging.getLogger(__name__)

FOLLOW_FILE = "follow.json"
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz")

_ENV_INTERVAL = "CELMIS_UPLOAD_FOLLOW_MINUTES"
_ENV_FIRST_DELAY = "CELMIS_UPLOAD_FOLLOW_FIRST_DELAY_SECONDS"
_TASK: asyncio.Task | None = None
_LOCK = threading.Lock()


class FollowError(Exception):
    """A refusal meant for the person. ``final``: recorded against the
    commit, so the same commit is not tried again."""

    def __init__(self, message: str, *, status: int = 422, final: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.final = final


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ─── the state file ───────────────────────────────────────────────────


def _file(slug: str) -> Path:
    from src.config import get_settings

    return get_settings().repo_data_path(slug) / FOLLOW_FILE


def read_follow(slug: str) -> dict[str, Any] | None:
    try:
        data = json.loads(_file(slug).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("project") else None


def _write(slug: str, data: dict[str, Any]) -> None:
    path = _file(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _update(slug: str, **fields: Any) -> dict[str, Any] | None:
    """Merge ``fields`` into the state; None when the follow was removed meanwhile."""
    with _LOCK:
        data = read_follow(slug)
        if data is None:
            return None
        data.update(fields)
        _write(slug, data)
        return data


def set_follow(slug: str, *, project: str, branch: str | None, path: str,
               user_id: str, set_by: str, web_url: str = "") -> dict[str, Any]:
    data = {"project": project, "branch": branch or None, "path": path, "web_url": web_url,
            "user_id": user_id, "set_by": set_by, "set_at": _now(),
            "head": None, "applied_commit": None, "last_checked_at": None,
            "state": "idle", "message": "", "version": None}
    with _LOCK:
        _write(slug, data)
    return data


def remove_follow(slug: str) -> bool:
    with _LOCK:
        try:
            _file(slug).unlink()
            return True
        except FileNotFoundError:
            return False


# ─── what a person types ──────────────────────────────────────────────


def normalise_project(value: str, instance_host: str) -> str:
    """``group/sub/name`` from a path, ``gitlab:`` form, or a URL on ``instance_host``."""
    raw = (value or "").strip()
    if raw.lower().startswith("gitlab:"):
        raw = raw[len("gitlab:"):]
    if "://" in raw:
        parts = urlsplit(raw)
        if (parts.hostname or "").lower() != instance_host.lower():
            raise FollowError(f"The project must be on {instance_host}, the GitLab this "
                              "workspace is connected to.")
        raw = parts.path
    raw = raw.split("/-/", 1)[0].strip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]
    segments = [s for s in raw.split("/") if s]
    if len(segments) < 2 or any(s in (".", "..") or s.startswith(".") for s in segments):
        raise FollowError("Name the project as group/name or paste its address.")
    return "/".join(segments)


def normalise_path(value: str | None) -> str:
    raw = (value or "").strip().strip("/")
    if not raw:
        return ""
    segments = raw.split("/")
    if any(s in ("", ".", "..") for s in segments):
        raise FollowError("The path must be a plain path inside the project.")
    return raw


def is_archive_name(name: str) -> bool:
    return name.lower().endswith(ARCHIVE_SUFFIXES)


# ─── GitLab ───────────────────────────────────────────────────────────


def _connection(workspace_id: str | None, user_id: str) -> tuple[Any, str]:
    """(instance, token) of the workspace's GitLab connection."""
    from src.credentials import resolve_git_credential
    from src.sync.gitlab_instance import instance_for_credential

    cred = resolve_git_credential("gitlab", user_id=user_id or "default",
                                  workspace_id=workspace_id or "default")
    if cred is None or not getattr(cred, "secret", None):
        raise FollowError("This workspace has no GitLab connection. Connect GitLab first.",
                          status=400, final=False)
    return instance_for_credential(cred), cred.secret


class GitLab:
    """The few GitLab calls following needs, through the guarded client."""

    def __init__(self, instance: Any, token: str, *, timeout: float = 30.0) -> None:
        from src.sync.gitlab_instance import build_gitlab_client

        self.instance = instance
        self.client = build_gitlab_client(instance, token=token, timeout=timeout)

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> GitLab:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _project_url(self, project: str) -> str:
        return f"{self.instance.api_base}/projects/{quote(project, safe='')}"

    def _get(self, url: str, **params: Any) -> Any:
        import httpx

        try:
            resp = self.client.get(url, params={k: v for k, v in params.items() if v not in (None, "")})
        except httpx.HTTPError as exc:
            raise FollowError(f"GitLab did not answer: {type(exc).__name__}.", status=502,
                              final=False) from None
        if resp.status_code in (401, 403):
            raise FollowError("The GitLab token cannot read this project.", status=422, final=False)
        if resp.status_code == 404:
            raise FollowError("GitLab has no such project, branch or path (or the token "
                              "cannot see it).", status=422, final=False)
        if resp.status_code >= 400:
            raise FollowError(f"GitLab answered {resp.status_code}.", status=502, final=False)
        return resp.json()

    def project(self, project: str) -> dict[str, Any]:
        return self._get(self._project_url(project))

    def head(self, project: str, branch: str | None) -> tuple[str, str]:
        """(branch, commit sha) — the project's default branch when none is given."""
        if not branch:
            branch = str(self.project(project).get("default_branch") or "")
            if not branch:
                raise FollowError("The project has no default branch yet.", final=False)
        data = self._get(f"{self._project_url(project)}/repository/branches/{quote(branch, safe='')}")
        sha = str(((data or {}).get("commit") or {}).get("id") or "")
        if not sha:
            raise FollowError(f"GitLab gave no commit for branch {branch}.", status=502, final=False)
        return branch, sha

    def tree(self, project: str, sha: str, path: str) -> list[dict[str, Any]]:
        items = self._get(f"{self._project_url(project)}/repository/tree",
                          ref=sha, path=path or None, per_page=100)
        return items if isinstance(items, list) else []

    def download(self, url: str, params: dict[str, Any], tmp_dir: Path) -> Any:
        """Stream ``url`` into a temp file under the upload size limit."""
        import httpx

        from src.repos.upload import ArchiveError, max_archive_bytes, stream_to_temp

        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            with self.client.stream("GET", url, params=params, headers={"Accept": "*/*"}) as resp:
                if resp.status_code >= 400:
                    raise FollowError(f"GitLab answered {resp.status_code} to the download.",
                                      status=502, final=resp.status_code == 404)
                chunks = resp.iter_bytes(1024 * 1024)
                return stream_to_temp(lambda: next(chunks, b""), tmp_dir, limit=max_archive_bytes())
        except ArchiveError as exc:
            raise FollowError(str(exc)) from None
        except httpx.HTTPError as exc:
            raise FollowError(f"The download from GitLab broke off: {type(exc).__name__}.",
                              status=502, final=False) from None


def choose_download(gl: GitLab, project: str, sha: str, path: str) -> tuple[str, dict[str, Any], str]:
    """(url, params, filename) of what to download at ``sha``."""
    base = gl._project_url(project)
    if path and is_archive_name(path):
        return (f"{base}/repository/files/{quote(path, safe='')}/raw",
                {"ref": sha, "lfs": "true"}, path.rsplit("/", 1)[-1])
    items = gl.tree(project, sha, path)
    archives = [i for i in items if i.get("type") == "blob" and is_archive_name(str(i.get("name")))]
    folders = [i for i in items if i.get("type") == "tree" and not str(i.get("name")).startswith(".")]
    if len(archives) == 1 and not folders:
        one = archives[0]
        file_path = str(one.get("path") or one.get("name"))
        return (f"{base}/repository/files/{quote(file_path, safe='')}/raw",
                {"ref": sha, "lfs": "true"}, str(one.get("name")))
    if len(archives) > 1 and not folders:
        raise FollowError("The folder holds several archives. Set the path of the one to follow.")
    params: dict[str, Any] = {"sha": sha}
    if path:
        params["path"] = path
    return f"{base}/repository/archive.zip", params, f"{project.rsplit('/', 1)[-1]}.zip"


# ─── checking and applying ────────────────────────────────────────────


def check(slug: str, *, workspace_id: str | None, enqueue_job=None) -> dict[str, Any] | None:
    """Look at the head of the followed branch; queue the update when it moved.

    Cheap: one or two GitLab calls. Returns the state, None when ``slug``
    follows nothing. Never raises."""
    data = read_follow(slug)
    if data is None:
        return None
    try:
        instance, token = _connection(workspace_id, str(data.get("user_id") or ""))
        with GitLab(instance, token) as gl:
            branch, sha = gl.head(str(data["project"]), data.get("branch"))
    except FollowError as exc:
        return _update(slug, last_checked_at=_now(), state="failed", message=str(exc))
    except Exception as exc:  # noqa: BLE001 — a check must not end a sweep
        logger.warning("upload_follow_check_failed repo=%s err=%s", slug, type(exc).__name__)
        return _update(slug, last_checked_at=_now(), state="failed",
                       message="The check failed. See the server log.")
    if sha == data.get("applied_commit"):
        keep = {} if data.get("state") in ("done", "unchanged", "failed") else {"state": "done"}
        return _update(slug, last_checked_at=_now(), head=sha, **keep)
    # A job for this commit that is still pending or running is not queued twice
    # (the queue's dedup key); one lost to a restart is queued again.
    if enqueue_job is None:
        from src.sync.queue import enqueue as enqueue_job
    from src.sync.queue import KIND_UPLOAD_FOLLOW

    job = enqueue_job(
        kind=KIND_UPLOAD_FOLLOW, dedup_key=f"upload_follow:{workspace_id}:{slug}:{sha}",
        payload={"repo_slug": slug, "workspace_id": workspace_id, "commit": sha, "branch": branch},
        enqueued_by="upload-follow", max_attempts=1,
    )
    # No new job means one for this commit is still waiting or at work.
    at_work = job is None and data.get("state") == "running" and data.get("head") == sha
    state = "running" if at_work else "queued"
    return _update(slug, last_checked_at=_now(), head=sha, state=state,
                   message="" if state == "queued" else data.get("message", ""))


def apply_commit(slug: str, *, workspace_id: str | None, commit: str) -> dict[str, Any] | None:
    """Download ``commit`` of the followed project and apply it as the next
    version. Blocking and heavy (it indexes): runs in the worker. Never raises."""
    from src.config import get_settings
    from src.repos.upload_versions import UpdateError, apply_new_version

    data = read_follow(slug)
    if data is None:
        return None
    if data.get("applied_commit") == commit:
        return data
    if data.get("head") and data.get("head") != commit:
        return data  # the branch moved on since; the job queued for the newer head applies it
    project = str(data["project"])
    _update(slug, state="running", message="")
    stored = None
    try:
        instance, token = _connection(workspace_id, str(data.get("user_id") or ""))
        with GitLab(instance, token, timeout=300.0) as gl:
            url, params, filename = choose_download(gl, project, commit, str(data.get("path") or ""))
            stored = gl.download(url, params, get_settings().workspace_dir / "tmp")
        result = apply_new_version(stored, filename, slug,
                                   uploaded_by=f"gitlab:{project}@{commit[:12]}",
                                   workspace_id=workspace_id)
    except UpdateError as exc:
        if exc.busy:
            return _update(slug, state="failed",
                           message=f"{exc} It is tried again at the next check.")
        same = exc.status == 409
        return _update(slug, applied_commit=commit, state="unchanged" if same else "failed",
                       message=str(exc))
    except FollowError as exc:
        fields: dict[str, Any] = {"state": "failed", "message": str(exc)}
        if exc.final:
            fields["applied_commit"] = commit
        return _update(slug, **fields)
    except Exception as exc:  # noqa: BLE001
        logger.exception("upload_follow_apply_failed repo=%s", slug)
        del exc
        return _update(slug, state="failed",
                       message="The new version could not be applied. The previous version is still served.")
    finally:
        if stored is not None:
            Path(stored.path).unlink(missing_ok=True)
    version = result.version.get("version")
    from src.security.audit import record_action

    record_action(action="repo.version_uploaded", actor=f"gitlab:{project}",
                  actor_id=str(data.get("user_id") or ""), workspace_id=workspace_id, target=slug,
                  detail={"version": version, "commit": commit, "sha256": result.version.get("sha256"),
                          "added": result.added, "removed": result.removed, "changed": result.changed})
    logger.info("upload_follow_applied repo=%s commit=%s version=%s", slug, commit[:12], version)
    return _update(slug, applied_commit=commit, state="done", version=version,
                   message=f"v{version}: {result.added} added, {result.changed} changed, "
                           f"{result.removed} removed")


async def handle_upload_follow(job: dict[str, Any]) -> None:
    p = job["payload"]
    await asyncio.to_thread(apply_commit, p["repo_slug"], workspace_id=p.get("workspace_id"),
                            commit=p["commit"])


# ─── the schedule ─────────────────────────────────────────────────────


def _number(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        logger.warning("upload_follow_bad_setting %s=%r — using %s", name, raw, default)
        return default


def _minutes() -> float:
    return _number(_ENV_INTERVAL, 60.0)


def on_push(workspace_id: str, *, project: str, branch: str,
            default_branch: str | None) -> list[str]:
    """A push to ``project``@``branch`` on the workspace's GitLab: check now every
    upload of that workspace that follows this project and branch (an empty
    branch follows the default one). Returns the repositories checked. Never
    raises."""
    from src.api.auto_review import get_auto_review_store
    from src.repos.upload import is_upload_provider

    try:
        configs = get_auto_review_store().list_all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("upload_follow_push_list_failed err=%s", type(exc).__name__)
        return []
    checked: list[str] = []
    for cfg in configs:
        if cfg.workspace_id != workspace_id or not is_upload_provider(cfg.provider):
            continue
        data = read_follow(cfg.repo_slug)
        if data is None or str(data.get("project") or "").lower() != project.lower():
            continue
        wanted = data.get("branch") or default_branch
        if wanted and wanted != branch:
            continue
        try:
            check(cfg.repo_slug, workspace_id=workspace_id)
        except Exception as exc:  # noqa: BLE001 — one repository must not end the others
            logger.warning("upload_follow_push_check_failed repo=%s err=%s",
                           cfg.repo_slug, type(exc).__name__)
            continue
        checked.append(cfg.repo_slug)
    return checked


async def tick_once() -> dict[str, int]:
    """One check of every upload that follows a project. Never raises for one."""
    from src.api.auto_review import get_auto_review_store
    from src.repos.upload import is_upload_provider

    counts = {"checked": 0, "queued": 0, "failed": 0}
    try:
        configs = get_auto_review_store().list_all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("upload_follow_list_failed err=%s", type(exc).__name__)
        return counts
    for cfg in configs:
        if not is_upload_provider(cfg.provider) or read_follow(cfg.repo_slug) is None:
            continue
        counts["checked"] += 1
        try:
            state = await asyncio.to_thread(check, cfg.repo_slug, workspace_id=cfg.workspace_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("upload_follow_tick_failed repo=%s err=%s", cfg.repo_slug, type(exc).__name__)
            state = None
        outcome = (state or {}).get("state")
        if outcome == "queued":
            counts["queued"] += 1
        elif outcome == "failed" or state is None:
            counts["failed"] += 1
    return counts


async def _run_forever() -> None:
    await asyncio.sleep(_number(_ENV_FIRST_DELAY, 180.0))
    while True:  # upstream-ok: a scheduler, not paging: one head request per followed repository, then a sleep of at least a minute
        try:
            counts = await tick_once()
            if counts["checked"]:
                logger.info("upload_follow_tick checked=%d queued=%d failed=%d",
                            counts["checked"], counts["queued"], counts["failed"])
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("upload_follow_tick_crashed err=%s", exc)
        await asyncio.sleep(max(60.0, _minutes() * 60.0))


def start_upload_follow() -> None:
    """Start the periodic check. Idempotent; a zero interval disables it."""
    global _TASK
    if _TASK and not _TASK.done():
        return
    if _minutes() <= 0:
        logger.info("upload_follow_disabled (%s=%s)", _ENV_INTERVAL, os.environ.get(_ENV_INTERVAL))
        return
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    _TASK = loop.create_task(_run_forever())
    logger.info("upload_follow_started interval_minutes=%s", _minutes())


def stop_upload_follow() -> None:
    global _TASK
    if _TASK and not _TASK.done():
        _TASK.cancel()
    _TASK = None


__all__ = [
    "FOLLOW_FILE", "FollowError", "GitLab", "apply_commit", "check", "choose_download",
    "handle_upload_follow", "normalise_path", "normalise_project", "read_follow", "remove_follow",
    "set_follow", "start_upload_follow", "stop_upload_follow", "tick_once",
]
