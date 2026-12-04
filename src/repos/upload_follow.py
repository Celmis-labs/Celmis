"""An uploaded repository that follows a project on GitLab, GitHub or Bitbucket.

An upload (a code archive, no ``.git``) gets a new version when a person
uploads one. When the same code is also kept in a git project — someone
commits each new export there — the upload can follow that project instead:
Celmis looks at the head of the branch every interval and, when it moved,
downloads the code and applies it as the next version through the path a
manual upload takes (``apply_new_version``: unpack, index, swap, then the
knowledge base check). The repository keeps its name, so tokens, shares,
projects and cards that point at it keep working.

What is downloaded at the head commit:

* ``path`` names an archive file (.zip, .tar.gz, .tgz): that file, through Git
  LFS where the provider serves it (GitLab, GitHub);
* the folder (``path``, or the root) holds exactly one archive file and no
  sub-folder: that archive — the case of a team that commits its export as
  one zip next to a README;
* otherwise the folder itself: GitLab archives one folder; GitHub and Bitbucket
  archive the whole repository, and the folder is cut out of it here.

The workspace's connection to the provider supplies the token (and, for
GitLab, the instance); the address guard of every other call applies. The
state lives in ``follow.json`` in the repository's data directory, which a
version swap keeps (``upload_versions._PERSISTENT``). A state written before
there was a choice of provider follows GitLab.

A commit is tried once: an archive that is refused, too large or no different
from the current version is recorded against that commit and not downloaded
again until the branch moves. A failure to reach the provider is not recorded
against the commit, so the next check tries again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from dataclasses import dataclass, field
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


#: The providers an upload can follow, with the names a person reads.
PROVIDERS: dict[str, str] = {"gitlab": "GitLab", "github": "GitHub", "bitbucket": "Bitbucket"}
#: Where GitHub and Bitbucket live; GitLab's host is the workspace's instance.
HOSTS: dict[str, str] = {"github": "github.com", "bitbucket": "bitbucket.org"}
GITHUB_API = "https://api.github.com"
GITHUB_MEDIA = "https://media.githubusercontent.com/media"
BITBUCKET_API = "https://api.bitbucket.org/2.0"
BITBUCKET_WEB = "https://bitbucket.org"
#: The first bytes of a Git LFS pointer: what a raw endpoint that does not
#: resolve LFS serves in place of the file.
LFS_POINTER = b"version https://git-lfs.github.com/spec/"


def provider_of(data: dict[str, Any] | None) -> str:
    """The provider a follow state names; GitLab for one written before the choice."""
    provider = str((data or {}).get("provider") or "gitlab")
    return provider if provider in PROVIDERS else "gitlab"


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
               user_id: str, set_by: str, web_url: str = "",
               provider: str = "gitlab") -> dict[str, Any]:
    data = {"provider": provider, "project": project, "branch": branch or None, "path": path, "web_url": web_url,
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


def normalise_project(value: str, instance_host: str, provider: str = "gitlab") -> str:
    """``group/sub/name`` from a path, the ``<provider>:`` form, or an address on
    ``instance_host``. GitHub and Bitbucket name a repository by two parts
    (owner/name, workspace/name); an address may go on past them (a branch, a
    folder) and that part is not the name."""
    name = PROVIDERS.get(provider, "GitLab")
    raw = (value or "").strip()
    if raw.lower().startswith(f"{provider}:"):
        raw = raw[len(provider) + 1:]
    if "://" in raw:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        if provider != "gitlab" and host.startswith("www."):
            host = host[len("www."):]
        if host != instance_host.lower():
            raise FollowError(f"The project must be on {instance_host}, the {name} this "
                              "workspace is connected to.")
        raw = parts.path
    raw = raw.split("/-/", 1)[0].strip("/")
    segments = [s for s in raw.split("/") if s]
    if provider != "gitlab":
        segments = segments[:2]
    if segments and segments[-1].endswith(".git"):
        segments[-1] = segments[-1][:-len(".git")]
    if len(segments) < 2 or any(s in (".", "..") or s.startswith(".") for s in segments):
        owner = {"github": "owner", "bitbucket": "workspace"}.get(provider, "group")
        raise FollowError(f"Name the project as {owner}/name or paste its address.")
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


# ─── the providers ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Download:
    """What to download at a commit, and how to read it."""

    url: str
    params: dict[str, Any]
    filename: str
    headers: dict[str, str] = field(default_factory=dict)
    #: A folder to keep from a whole-repository archive: GitHub and Bitbucket
    #: archive a whole repository only. Empty: keep everything.
    subdir: str = ""
    #: Where the file itself is when the provider answered with its Git LFS
    #: pointer. Empty: the provider has no such address.
    lfs_url: str = ""


def _credential(provider: str, workspace_id: str | None, user_id: str) -> Any:
    from src.credentials import resolve_git_credential

    cred = resolve_git_credential(provider, user_id=user_id or "default",
                                  workspace_id=workspace_id or "default")
    if cred is None or not getattr(cred, "secret", None):
        name = PROVIDERS[provider]
        raise FollowError(f"This workspace has no {name} connection. Connect {name} first.",
                          status=400, final=False)
    return cred


def _connection(workspace_id: str | None, user_id: str) -> tuple[Any, str]:
    """(instance, token) of the workspace's GitLab connection."""
    from src.sync.gitlab_instance import instance_for_credential

    cred = _credential("gitlab", workspace_id, user_id)
    return instance_for_credential(cred), cred.secret


def connections(workspace_id: str | None, user_id: str) -> list[dict[str, Any]]:
    """Which providers the workspace is connected to, and where. Never raises."""
    out: list[dict[str, Any]] = []
    for provider in PROVIDERS:
        host = ""
        try:
            if provider == "gitlab":
                instance, _token = _connection(workspace_id, user_id)
                host = str(instance.host)
            else:
                _credential(provider, workspace_id, user_id)
                host = HOSTS[provider]
        except FollowError:
            pass
        except Exception as exc:  # noqa: BLE001 — an unreadable row is not a connection
            logger.warning("upload_follow_connection_failed provider=%s err=%s",
                           provider, type(exc).__name__)
        out.append({"provider": provider, "connected": bool(host), "host": host})
    return out


def open_source(provider: str, workspace_id: str | None, user_id: str, *,
                timeout: float = 30.0) -> Source:
    """A client for the workspace's connection to ``provider``."""
    if provider == "gitlab":
        instance, token = _connection(workspace_id, user_id)
        return GitLab(instance, token, timeout=timeout)
    cred = _credential(provider, workspace_id, user_id)
    if provider == "github":
        return GitHub(cred.secret, timeout=timeout)
    if provider == "bitbucket":
        email = str((cred.metadata or {}).get("atlassian_email") or "")
        return Bitbucket(cred.secret, email=email, timeout=timeout)
    raise FollowError(f"Unknown provider {provider!r}.", status=400)


def _one_archive(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one archive of a folder that holds no sub-folder, None otherwise."""
    archives = [i for i in items if i.get("type") == "blob" and is_archive_name(str(i.get("name")))]
    folders = [i for i in items if i.get("type") == "tree" and not str(i.get("name")).startswith(".")]
    if folders:
        return None
    if len(archives) > 1:
        raise FollowError("The folder holds several archives. Set the path of the one to follow.")
    return archives[0] if archives else None


def _is_lfs_pointer(stored: Any) -> bool:
    if stored.size > 1024:
        return False
    with open(stored.path, "rb") as fh:
        return fh.read(len(LFS_POINTER)) == LFS_POINTER


def _narrow(stored: Any, subdir: str, tmp_dir: Path, source: str) -> Any:
    """Keep ``subdir`` of a whole-repository .tar.gz (one top folder) as a new
    archive whose one top folder holds that folder's files. The original is
    removed. Links are copied as they are: the extraction refuses them by name,
    as it does in any upload."""
    import copy
    import hashlib
    import tarfile
    import tempfile

    from src.repos.upload import StoredArchive

    wanted = subdir.split("/")
    fd, name = tempfile.mkstemp(prefix="follow-", suffix=".tar.gz", dir=tmp_dir)
    os.close(fd)
    kept = 0
    try:
        with tarfile.open(stored.path, "r:gz") as src, tarfile.open(name, "w:gz") as out:
            for member in src:
                rest = member.name.split("/")[1:]
                if rest[:len(wanted)] != wanted or len(rest) == len(wanted):
                    continue
                inner = copy.copy(member)
                inner.name = "/".join([wanted[-1], *rest[len(wanted):]])
                out.addfile(inner, src.extractfile(member) if member.isfile() else None)
                kept += 1
    except (tarfile.TarError, OSError, EOFError) as exc:
        Path(name).unlink(missing_ok=True)
        raise FollowError(f"The archive from {source} could not be read: {type(exc).__name__}.",
                          status=502, final=False) from None
    finally:
        Path(stored.path).unlink(missing_ok=True)
    if not kept:
        Path(name).unlink(missing_ok=True)
        raise FollowError(f"{source} has no folder {subdir} at this commit.")
    digest = hashlib.sha256()
    with open(name, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return StoredArchive(Path(name), digest.hexdigest(), Path(name).stat().st_size)


class Source:
    """The few calls following needs from a provider, through the guarded client."""

    name = ""
    client: Any

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> Source:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, url: str, **params: Any) -> Any:
        import httpx

        try:
            resp = self.client.get(url, params={k: v for k, v in params.items() if v not in (None, "")})
        except httpx.HTTPError as exc:
            raise FollowError(f"{self.name} did not answer: {type(exc).__name__}.", status=502,
                              final=False) from None
        if resp.status_code in (401, 403):
            raise FollowError(f"The {self.name} token cannot read this project.", status=422,
                              final=False)
        if resp.status_code == 404:
            raise FollowError(f"{self.name} has no such project, branch or path (or the token "
                              "cannot see it).", status=422, final=False)
        if resp.status_code >= 400:
            raise FollowError(f"{self.name} answered {resp.status_code}.", status=502, final=False)
        try:
            return resp.json()
        except ValueError:
            raise FollowError(f"{self.name} did not answer with JSON.", status=502,
                              final=False) from None

    def download(self, url: str, params: dict[str, Any], tmp_dir: Path,
                 headers: dict[str, str] | None = None) -> Any:
        """Stream ``url`` into a temp file under the upload size limit."""
        import httpx

        from src.repos.upload import ArchiveError, max_archive_bytes, stream_to_temp

        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            with self.client.stream("GET", url, params=params,
                                    headers=headers or {"Accept": "*/*"}) as resp:
                if resp.status_code >= 400:
                    raise FollowError(f"{self.name} answered {resp.status_code} to the download.",
                                      status=502, final=resp.status_code == 404)
                chunks = resp.iter_bytes(1024 * 1024)
                return stream_to_temp(lambda: next(chunks, b""), tmp_dir, limit=max_archive_bytes())
        except ArchiveError as exc:
            raise FollowError(str(exc)) from None
        except httpx.HTTPError as exc:
            raise FollowError(f"The download from {self.name} broke off: {type(exc).__name__}.",
                              status=502, final=False) from None

    def fetch(self, dl: Download, tmp_dir: Path) -> Any:
        """Download ``dl``: the file behind an LFS pointer, the one folder of a
        whole-repository archive."""
        stored = self.download(dl.url, dl.params, tmp_dir, headers=dl.headers or None)
        if _is_lfs_pointer(stored):
            Path(stored.path).unlink(missing_ok=True)
            if not dl.lfs_url:
                raise FollowError(f"{dl.filename} is stored in Git LFS, and {self.name} gives only "
                                  "its pointer. Commit the archive without LFS.")
            stored = self.download(dl.lfs_url, {}, tmp_dir)
        if dl.subdir:
            stored = _narrow(stored, dl.subdir, tmp_dir, self.name)
        return stored

    def choose(self, project: str, sha: str, path: str) -> Download:
        """What to download at ``sha``: the named archive, the one archive of the
        folder, else the folder itself."""
        if path and is_archive_name(path):
            return self._file(project, sha, path, path.rsplit("/", 1)[-1])
        one = _one_archive(self.tree(project, sha, path))
        if one is not None:
            return self._file(project, sha, str(one.get("path") or one.get("name")),
                              str(one.get("name")))
        return self._folder(project, sha, path)

    # each provider
    def info(self, project: str) -> tuple[str, str]:
        """(the project's own name, its web address)."""
        raise NotImplementedError

    def head(self, project: str, branch: str | None) -> tuple[str, str]:
        """(branch, commit sha) — the project's default branch when none is given."""
        raise NotImplementedError

    def tree(self, project: str, sha: str, path: str) -> list[dict[str, Any]]:
        """The folder at ``sha`` as ``{type: blob|tree, name, path}`` items."""
        raise NotImplementedError

    def _file(self, project: str, sha: str, path: str, name: str) -> Download:
        raise NotImplementedError

    def _folder(self, project: str, sha: str, path: str) -> Download:
        raise NotImplementedError


def _no_default() -> FollowError:
    return FollowError("The project has no default branch yet.", final=False)


class GitLab(Source):
    """The workspace's GitLab, through the instance's guarded client."""

    name = "GitLab"

    def __init__(self, instance: Any, token: str, *, timeout: float = 30.0) -> None:
        from src.sync.gitlab_instance import build_gitlab_client

        self.instance = instance
        self.client = build_gitlab_client(instance, token=token, timeout=timeout)

    def __enter__(self) -> GitLab:
        return self

    def _project_url(self, project: str) -> str:
        return f"{self.instance.api_base}/projects/{quote(project, safe='')}"

    def project(self, project: str) -> dict[str, Any]:
        return self._get(self._project_url(project))

    def info(self, project: str) -> tuple[str, str]:
        data = self.project(project)
        return str(data.get("path_with_namespace") or project), str(data.get("web_url") or "")

    def head(self, project: str, branch: str | None) -> tuple[str, str]:
        if not branch:
            branch = str(self.project(project).get("default_branch") or "")
            if not branch:
                raise _no_default()
        data = self._get(f"{self._project_url(project)}/repository/branches/{quote(branch, safe='')}")
        sha = str(((data or {}).get("commit") or {}).get("id") or "")
        if not sha:
            raise FollowError(f"GitLab gave no commit for branch {branch}.", status=502, final=False)
        return branch, sha

    def tree(self, project: str, sha: str, path: str) -> list[dict[str, Any]]:
        items = self._get(f"{self._project_url(project)}/repository/tree",
                          ref=sha, path=path or None, per_page=100)
        return items if isinstance(items, list) else []

    def _file(self, project: str, sha: str, path: str, name: str) -> Download:
        return Download(f"{self._project_url(project)}/repository/files/{quote(path, safe='')}/raw",
                        {"ref": sha, "lfs": "true"}, name)

    def _folder(self, project: str, sha: str, path: str) -> Download:
        params: dict[str, Any] = {"sha": sha}
        if path:
            params["path"] = path
        return Download(f"{self._project_url(project)}/repository/archive.zip", params,
                        f"{project.rsplit('/', 1)[-1]}.zip")


class GitHub(Source):
    """github.com, with the workspace's GitHub token."""

    name = "GitHub"

    def __init__(self, token: str, *, timeout: float = 30.0) -> None:
        from src.http import build_client

        # A redirect is followed (a tarball is served from codeload.github.com, an
        # LFS file from media.githubusercontent.com); httpx drops the token on a
        # redirect to another host, and the egress guard checks every hop.
        self.client = build_client(timeout=timeout, follow_redirects=True, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"})

    def _repo(self, project: str) -> str:
        return f"{GITHUB_API}/repos/{project}"

    def info(self, project: str) -> tuple[str, str]:
        data = self._get(self._repo(project))
        return str(data.get("full_name") or project), str(data.get("html_url") or "")

    def head(self, project: str, branch: str | None) -> tuple[str, str]:
        if not branch:
            branch = str(self._get(self._repo(project)).get("default_branch") or "")
            if not branch:
                raise _no_default()
        data = self._get(f"{self._repo(project)}/branches/{quote(branch, safe='')}")
        sha = str(((data or {}).get("commit") or {}).get("sha") or "")
        if not sha:
            raise FollowError(f"GitHub gave no commit for branch {branch}.", status=502, final=False)
        return branch, sha

    def tree(self, project: str, sha: str, path: str) -> list[dict[str, Any]]:
        items = self._get(f"{self._repo(project)}/contents/{quote(path, safe='/')}", ref=sha)
        if not isinstance(items, list):  # the path is a file
            return []
        return [{"type": "tree" if i.get("type") == "dir" else "blob",
                 "name": i.get("name"), "path": i.get("path")} for i in items]

    def _file(self, project: str, sha: str, path: str, name: str) -> Download:
        return Download(f"{self._repo(project)}/contents/{quote(path, safe='/')}", {"ref": sha}, name,
                        headers={"Accept": "application/vnd.github.raw"},
                        lfs_url=f"{GITHUB_MEDIA}/{project}/{sha}/{quote(path, safe='/')}")

    def _folder(self, project: str, sha: str, path: str) -> Download:
        return Download(f"{self._repo(project)}/tarball/{sha}", {},
                        f"{project.rsplit('/', 1)[-1]}.tar.gz", subdir=path)


class Bitbucket(Source):
    """bitbucket.org, with the workspace's Bitbucket token (an API token with
    its Atlassian e-mail, or an access token alone)."""

    name = "Bitbucket"

    def __init__(self, token: str, *, email: str = "", timeout: float = 30.0) -> None:
        from src.http import build_client
        from src.repos.open_pulls import bitbucket_auth

        self.client = build_client(timeout=timeout, follow_redirects=True,
                                   **bitbucket_auth(email, token))

    def _repo(self, project: str) -> str:
        return f"{BITBUCKET_API}/repositories/{project}"

    def info(self, project: str) -> tuple[str, str]:
        data = self._get(self._repo(project))
        web = str(((data.get("links") or {}).get("html") or {}).get("href") or "")
        return str(data.get("full_name") or project), web

    def head(self, project: str, branch: str | None) -> tuple[str, str]:
        if not branch:
            data = self._get(self._repo(project), fields="mainbranch.name")
            branch = str((data.get("mainbranch") or {}).get("name") or "")
            if not branch:
                raise _no_default()
        data = self._get(f"{self._repo(project)}/refs/branches/{quote(branch, safe='')}")
        sha = str(((data or {}).get("target") or {}).get("hash") or "")
        if not sha:
            raise FollowError(f"Bitbucket gave no commit for branch {branch}.", status=502,
                              final=False)
        return branch, sha

    def tree(self, project: str, sha: str, path: str) -> list[dict[str, Any]]:
        folder = f"{quote(path, safe='/')}/" if path else ""
        data = self._get(f"{self._repo(project)}/src/{sha}/{folder}", pagelen=100)
        items = (data or {}).get("values") if isinstance(data, dict) else None
        return [{"type": "tree" if i.get("type") == "commit_directory" else "blob",
                 "name": str(i.get("path") or "").rsplit("/", 1)[-1], "path": i.get("path")}
                for i in (items or [])]

    def _file(self, project: str, sha: str, path: str, name: str) -> Download:
        return Download(f"{self._repo(project)}/src/{sha}/{quote(path, safe='/')}", {}, name)

    def _folder(self, project: str, sha: str, path: str) -> Download:
        return Download(f"{BITBUCKET_WEB}/{project}/get/{sha}.tar.gz", {},
                        f"{project.rsplit('/', 1)[-1]}.tar.gz", subdir=path)


def choose_download(gl: Source, project: str, sha: str, path: str) -> tuple[str, dict[str, Any], str]:
    """(url, params, filename) of what to download at ``sha``."""
    dl = gl.choose(project, sha, path)
    return dl.url, dl.params, dl.filename


# ─── checking and applying ────────────────────────────────────────────


def check(slug: str, *, workspace_id: str | None, enqueue_job=None) -> dict[str, Any] | None:
    """Look at the head of the followed branch; queue the update when it moved.

    Cheap: one or two calls to the provider. Returns the state, None when ``slug``
    follows nothing. Never raises."""
    data = read_follow(slug)
    if data is None:
        return None
    try:
        with open_source(provider_of(data), workspace_id, str(data.get("user_id") or "")) as src:
            branch, sha = src.head(str(data["project"]), data.get("branch"))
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
    provider = provider_of(data)
    _update(slug, state="running", message="")
    stored = None
    try:
        with open_source(provider, workspace_id, str(data.get("user_id") or ""),
                         timeout=300.0) as src:
            dl = src.choose(project, commit, str(data.get("path") or ""))
            stored = src.fetch(dl, get_settings().workspace_dir / "tmp")
        result = apply_new_version(stored, dl.filename, slug,
                                   uploaded_by=f"{provider}:{project}@{commit[:12]}",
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

    record_action(action="repo.version_uploaded", actor=f"{provider}:{project}",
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
            default_branch: str | None, provider: str = "gitlab") -> list[str]:
    """A push to ``project``@``branch`` on the workspace's ``provider``: check now
    every upload of that workspace that follows this project and branch (an
    empty branch follows the default one; when the hook does not name the
    default branch, the check, which reads the head itself, decides). Returns
    the repositories checked. Never raises."""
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
        if (data is None or provider_of(data) != provider
                or str(data.get("project") or "").lower() != project.lower()):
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
    "FOLLOW_FILE", "PROVIDERS", "Bitbucket", "Download", "FollowError", "GitHub", "GitLab",
    "Source", "apply_commit", "check", "choose_download", "connections", "handle_upload_follow",
    "normalise_path", "normalise_project", "on_push", "open_source", "provider_of", "read_follow",
    "remove_follow", "set_follow", "start_upload_follow", "stop_upload_follow", "tick_once",
]
