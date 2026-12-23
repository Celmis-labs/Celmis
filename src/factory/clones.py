"""The factory's own bare clone of a repository (design §15.2, §17.8).

The API is the only part of the factory that holds a git credential, so it is
the one that fetches the code a run starts from and the one that pushes what
the run produced. It does both in a bare clone of its own, one per workspace
and repository, under ``<data_dir>/factory-git/``:

* :func:`fetch_base` fetches the branch a task starts from into a ref of the
  task's own (``refs/celmis-base/<task id>``), so the base a plan was made on
  stays in the clone however the branch moves while the task goes on; and the
  branch a local run pushed into :func:`pushed_ref`, so the API checks that
  head itself rather than believing the developer's machine;
* :func:`bundle` packs that ref as a `git bundle`, written by git straight
  into the run's file: what a server runner gets instead of a remote and a
  token; :func:`mark_applied` points the task's verify ref at the commit the
  factory applied, so a VERIFY run's bundle holds that commit;
* the same clone is where :mod:`src.factory.patches` builds the bot commits
  and pushes them from, and :func:`diff_view` reads the diff a person reviews,
  from the objects, never from a working tree: every changed file named, each
  file's diff cut on its own, and the files not shown in full named.

Not the indexing clone under ``repos_dir``: that one is shallow and partial
(``git_clone_depth``, ``git_clone_filter=blob:none``), so a bundle made from it
would lack the history and the blobs a runner needs, and git would try to
fetch the missing blobs from the network while packing it. It is also reset
on every sync.

The credential reaches git through the credential helper of
:data:`src.factory.gitops.CREDENTIAL_ARGS`, never argv and never the URL, and
every networked call follows no redirect. Every git call goes through
:mod:`src.factory.gitops`.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from src.factory.gitops import (
    CREDENTIAL_ARGS,
    NETWORK_ARGS,
    GitFailed,
    SafeGit,
    credential_env,
    get_safe_git,
    redact,
    run_checked,
)
from src.factory.patches import PUSH_SCHEMES, check_remote

#: Where the factory's clones live, under the data directory.
DIRNAME = "factory-git"
#: A ref of each task's own, outside every namespace the factory pushes.
BASE_REF_PREFIX = "refs/celmis-base/"
LOCAL_TIMEOUT = 600.0
NETWORK_TIMEOUT = 900.0
#: The most of a diff a person is shown in Celmis, and of one file's part of
#: it; what is cut is named (:class:`DiffView`).
MAX_DIFF_CHARS = 400_000
MAX_FILE_DIFF_CHARS = 100_000

_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
_TASK_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,200}")
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class CloneError(RuntimeError):
    """The clone could not be made, fetched or read. The message is redacted."""


_root_override: Path | None = None


def set_root(path: Path | None) -> None:
    """Tests point the clones at a temporary directory; None restores the default."""
    global _root_override
    _root_override = path


def root() -> Path:
    if _root_override is not None:
        return _root_override
    from src.config import get_settings

    return get_settings().data_dir / DIRNAME


def clone_dir(workspace_id: str, slug: str) -> Path:
    """The bare clone of ``slug`` for ``workspace_id``. The workspace id is
    hashed into the path, so no workspace id becomes a path component."""
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or ".." in slug:
        raise CloneError("not a repository slug")
    ws = hashlib.sha256(str(workspace_id).encode("utf-8")).hexdigest()[:24]
    return root() / ws / f"{slug}.git"


def base_ref(task_id: str) -> str:
    if not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id):
        raise CloneError("not a task id")
    return BASE_REF_PREFIX + task_id


def verify_ref(task_id: str) -> str:
    """The task's ref for the commit a VERIFY run checks (next to its base ref)."""
    return base_ref(task_id).replace(BASE_REF_PREFIX, BASE_REF_PREFIX + "verify-", 1)


def pushed_ref(task_id: str) -> str:
    """The task's ref for the head of a branch a developer pushed from their
    own machine, fetched by the API's own git to check it (next to its base ref)."""
    return base_ref(task_id).replace(BASE_REF_PREFIX, BASE_REF_PREFIX + "pushed-", 1)


def mark_applied(path: Path, task_id: str, sha: str, *, git: SafeGit | None = None) -> str:
    """Point the task's verify ref at ``sha``, a commit the factory built in
    this clone; returns the ref, which :func:`bundle` can then pack."""
    git = git or get_safe_git()
    if not _SHA.fullmatch(sha):
        raise CloneError("not a commit id")
    ref = verify_ref(task_id)
    try:
        run_checked(git, ["update-ref", ref, sha], git_dir=path, timeout=LOCAL_TIMEOUT,
                    what="update-ref")
    except GitFailed as exc:
        raise CloneError(str(exc)) from None
    return ref


def _check_branch(branch: str) -> str:
    if (not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch
            or branch.startswith(("-", "/")) or branch.endswith(("/", ".", ".lock"))
            or "//" in branch or any(p.startswith(".") for p in branch.split("/"))):
        raise CloneError("not a branch name the factory fetches")
    return branch


def ensure_clone(path: Path, *, git: SafeGit | None = None) -> Path:
    """An empty bare repository at ``path`` unless one is there."""
    git = git or get_safe_git()
    if (path / "HEAD").is_file() and (path / "objects").is_dir():
        return path
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        run_checked(git, ["init", "--bare", "--quiet"], git_dir=path, timeout=LOCAL_TIMEOUT,
                    what="init")
    except GitFailed as exc:
        raise CloneError(str(exc)) from None
    return path


def _network(token: str | None, username: str) -> tuple[list[str], dict[str, str] | None,
                                                        tuple[str, ...]]:
    if not token:
        return list(NETWORK_ARGS), None, ()
    return ([*NETWORK_ARGS, *CREDENTIAL_ARGS], credential_env(username, token),
            (token, username))


def default_branch(path: Path, url: str, *, token: str | None, username: str = "x-access-token",
                   schemes: frozenset[str] = PUSH_SCHEMES, git: SafeGit | None = None) -> str:
    """The branch the remote's HEAD names (``ls-remote --symref``)."""
    git = git or get_safe_git()
    check_remote(url, schemes=schemes)
    pre, env, secrets = _network(token, username)
    try:
        out = run_checked(git, [*pre, "ls-remote", "--symref", "--", url, "HEAD"],
                          git_dir=path, env_extra=env, timeout=NETWORK_TIMEOUT,
                          what="ls-remote", secrets=secrets)
    except GitFailed as exc:
        raise CloneError(redact(str(exc), secrets)) from None
    for line in out.decode("utf-8", "replace").splitlines():
        head, _, name = line.partition("\t")
        if name.strip() == "HEAD" and head.startswith("ref: refs/heads/"):
            return _check_branch(head[len("ref: refs/heads/"):].strip())
    raise CloneError("the remote names no default branch")


def fetch_base(path: Path, url: str, branch: str, ref: str, *, token: str | None,
               username: str = "x-access-token", schemes: frozenset[str] = PUSH_SCHEMES,
               git: SafeGit | None = None) -> str:
    """Fetch ``branch`` of ``url`` into ``ref`` of the bare clone at ``path``
    and return the commit it points at."""
    git = git or get_safe_git()
    check_remote(url, schemes=schemes)
    _check_branch(branch)
    if not ref.startswith(BASE_REF_PREFIX):
        raise CloneError("the factory fetches into its own base refs only")
    ensure_clone(path, git=git)
    pre, env, secrets = _network(token, username)
    try:
        run_checked(git, [*pre, "fetch", "--no-tags", "--quiet", "--no-recurse-submodules",
                          "--", url, f"+refs/heads/{branch}:{ref}"],
                    git_dir=path, env_extra=env, timeout=NETWORK_TIMEOUT, what="fetch",
                    secrets=secrets)
    except GitFailed as exc:
        raise CloneError(redact(str(exc), secrets)) from None
    sha = commit_of(path, ref, git=git)
    if sha is None:
        raise CloneError(f"{branch} was fetched and names no commit")
    return sha


def commit_of(path: Path, rev: str, *, git: SafeGit | None = None) -> str | None:
    """The commit ``rev`` (a base ref or a full commit id) names, or None."""
    git = git or get_safe_git()
    if not (rev.startswith(BASE_REF_PREFIX) or _SHA.fullmatch(rev)):
        raise CloneError("not a ref the factory reads")
    proc = git.run(["rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}"],
                   git_dir=path, timeout=LOCAL_TIMEOUT)
    sha = (proc.stdout or b"").decode("ascii", "replace").strip()
    return sha if proc.returncode == 0 and _SHA.fullmatch(sha) else None


def bundle(path: Path, ref: str, dest: Path, *, git: SafeGit | None = None) -> None:
    """Write a `git bundle` of ``ref`` (a base ref) and its history to
    ``dest``, a file that does not exist yet (``run_files.put_with``). Git
    writes it there itself, so the bundle never passes through memory."""
    git = git or get_safe_git()
    if not ref.startswith(BASE_REF_PREFIX):
        raise CloneError("the factory bundles its own base refs only")
    dest = Path(dest)
    if not dest.is_absolute() or dest.exists():
        raise CloneError("a bundle is written to a new file, by its absolute path")
    try:
        run_checked(git, ["bundle", "create", str(dest), ref], git_dir=path,
                    timeout=LOCAL_TIMEOUT, what="bundle")
    except GitFailed as exc:
        raise CloneError(str(exc)) from None


@dataclass(frozen=True)
class DiffView:
    """What a person is shown of a diff: every changed file by name, the
    diff itself with each file cut at :data:`MAX_FILE_DIFF_CHARS` and the whole
    at :data:`MAX_DIFF_CHARS`, and the files whose diff is not shown in full."""

    #: ``(status, path)`` for every changed file, A, D, M or T, in git's order.
    files: tuple[tuple[str, str], ...]
    text: str
    #: Files whose diff is cut or not shown at all.
    not_shown: tuple[str, ...]


_RAW_LINE = re.compile(r"^:(\d{6}) (\d{6}) ([0-9a-f]+) ([0-9a-f]+) ([A-Z])\d*$")


def _changed_files(git: SafeGit, path: Path, base_sha: str,
                   head_sha: str) -> tuple[tuple[str, str], ...]:
    out = run_checked(git, ["diff-tree", "-r", "-z", "--no-renames", "--raw",
                            "--end-of-options", base_sha, head_sha],
                      git_dir=path, timeout=LOCAL_TIMEOUT, what="diff-tree")
    fields = out.split(b"\0")
    if fields and fields[-1] == b"":
        fields.pop()
    if len(fields) % 2:
        raise CloneError("diff-tree output does not pair up")
    files = []
    for meta, name in zip(fields[::2], fields[1::2], strict=True):
        m = _RAW_LINE.match(meta.decode("ascii", "replace"))
        if not m:
            raise CloneError("diff-tree printed a line it does not print")
        files.append((m[5], name.decode("utf-8", "replace")))
    return tuple(files)


def section_path(header: str) -> str | None:
    """The path a ``diff --git a/<p> b/<p>`` line names, when both sides are
    the same unquoted path (always so with ``--no-renames``); else None."""
    rest = header[len("diff --git "):] if header.startswith("diff --git ") else ""
    if '"' in rest or not rest.startswith("a/") or (len(rest) - 5) % 2:
        return None
    half = (len(rest) - 5) // 2
    old, new = rest[2:2 + half], rest[2 + half:]
    return old if new == f" b/{old}" else None


def diff_sections(text: str) -> list[tuple[str | None, str]]:
    """``text`` (a diff or a `format-patch` series) as ``(path, section)``, one
    per ``diff --git`` header; what comes before the first header has path
    None and so does a section whose header names no single plain path."""
    out: list[tuple[str | None, str]] = []
    current: list[str] = []
    name: str | None = None
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current:
                out.append((name, "".join(current)))
            current, name = [line], section_path(line.rstrip("\n"))
            if name is None:
                name = line.rstrip("\n")[len("diff --git "):] or None
        else:
            current.append(line)
    if current:
        out.append((name, "".join(current)))
    return out


def cut_sections(sections: list[tuple[str, str]], *, per_file: int = 0,
                 total: int = 0) -> tuple[str, tuple[str, ...]]:
    """The sections joined, each cut at ``per_file`` and all at ``total``
    characters, and the names of the ones not shown in full."""
    per_file = per_file or MAX_FILE_DIFF_CHARS
    total = total or MAX_DIFF_CHARS
    parts: list[str] = []
    not_shown: list[str] = []
    used = 0
    for name, section in sections:
        room = min(per_file, total - used)
        if room <= 0:
            not_shown.append(name)
            parts.append(f"\n… the diff of {name} is not shown here (the diff is too long).\n")
            continue
        if len(section) > room:
            not_shown.append(name)
            section = (section[:room] + f"\n… {len(section) - room} more characters of the "
                       f"diff of {name} are not shown here.\n")
        parts.append(section)
        used += min(len(section), room)
    return "".join(parts), tuple(dict.fromkeys(not_shown))


def diff_view(path: Path, base_sha: str, head_sha: str, *, per_file: int = 0, total: int = 0,
              git: SafeGit | None = None) -> DiffView:
    """The diff ``base_sha..head_sha`` as git reads it from the objects, with
    no external diff program and no text conversion, for a person to read:
    every changed file named, each one's diff cut on its own (a large file
    first in the order cannot push a small one out of sight unnamed)."""
    git = git or get_safe_git()
    for sha in (base_sha, head_sha):
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise CloneError("not a full commit id")
    try:
        files = _changed_files(git, path, base_sha, head_sha)
        out = run_checked(git, ["diff-tree", "-r", "-p", "--no-ext-diff", "--no-textconv",
                                "--no-color", "--no-renames", "--end-of-options",
                                base_sha, head_sha],
                          git_dir=path, timeout=LOCAL_TIMEOUT, what="diff-tree")
    except GitFailed as exc:
        raise CloneError(str(exc)) from None
    sections = [(name or "(an unnamed part of the diff)", text)
                for name, text in diff_sections(out.decode("utf-8", "replace"))]
    text, not_shown = cut_sections(sections, per_file=per_file, total=total)
    return DiffView(files=files, text=text, not_shown=not_shown)


def diff_text(path: Path, base_sha: str, head_sha: str, *, git: SafeGit | None = None) -> str:
    """The diff as :func:`diff_view` shows it."""
    return diff_view(path, base_sha, head_sha, git=git).text


__all__ = [
    "BASE_REF_PREFIX",
    "DIRNAME",
    "MAX_DIFF_CHARS",
    "MAX_FILE_DIFF_CHARS",
    "CloneError",
    "DiffView",
    "base_ref",
    "bundle",
    "clone_dir",
    "commit_of",
    "default_branch",
    "cut_sections",
    "diff_sections",
    "diff_text",
    "diff_view",
    "ensure_clone",
    "fetch_base",
    "mark_applied",
    "pushed_ref",
    "root",
    "section_path",
    "set_root",
    "verify_ref",
]
