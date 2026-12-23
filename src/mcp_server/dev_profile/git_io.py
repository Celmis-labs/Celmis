"""Reading code from the clone, at the revision the index was built from.

Every read goes through `git show <sha>:<path>` and `git grep <sha>`, never the
working tree: the clone can be ahead of the index (or have uncommitted edits
from some other tool), and a line number is only worth printing when it is a
line number of the revision named on the idx line. Committed files only, so an
untracked `.env` lying around in the clone cannot be read either.

An uploaded archive has no git. Its one revision is the archive's sha-256, and
its unpacked files are that revision for as long as they are still the archive
the sha names (`_unpacked_at`); a newer upload leaves the older revision with
nothing on disk, like a commit missing from a clone.

Searching that tree with `git grep --no-index` walks every path through the
secret-file pathspecs before the first line is read, which on a large archive
outlasts the call. So a search index is kept beside the archive (never inside
the tree): a git dir of intent-to-add entries, made once per archive sha, that
lets `git grep` run in work-tree mode. Without it (it could not be built) the
search falls back to `--no-index`.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from src.mcp_server.dev_profile.paths import git_excludes, is_unsafe_rel_path

logger = logging.getLogger(__name__)

_SHA = re.compile(r"^[0-9a-f]{7,40}$")
#: A UTF-8 locale: under `C` git grep folds case and finds word edges byte by
#: byte, so `-i` and `-w` fail for Cyrillic (and any other non-ASCII text).
#: `C.UTF-8` is built into glibc 2.35+ (the Debian trixie image); where it is
#: missing git quietly falls back to `C`, the old behaviour.
_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C.UTF-8"}
_INDEX_DIR = "grep-index.git"
_INDEX_REV = "grep-index.sha"
_INDEX_BUILD_SECONDS = 120.0
#: Bounds of the time one `git grep` may take, whatever the caller still has.
MIN_GREP_SECONDS = 3.0
MAX_GREP_SECONDS = 20.0
#: A whole file held in memory (the preview cache, the outline): kept small.
_MAX_FILE_BYTES = 2_000_000
#: A line span is streamed, never held whole, so its file may be far larger.
_DEFAULT_SPAN_FILE_BYTES = 64_000_000
SPAN_READ_SECONDS = 20.0
_BINARY_PROBE = 8000


def clone_path(slug: str) -> Path | None:
    from src.config import InvalidRepoSlug, get_settings

    try:
        path = get_settings().repo_path(slug)
    except InvalidRepoSlug:
        return None
    return path if (path / ".git").exists() else None


def _unpacked_at(slug: str, sha: str) -> Path | None:
    """The files of the uploaded archive ``slug`` when ``sha`` is its revision."""
    from src.config import InvalidRepoSlug, get_settings
    from src.repos.upload import upload_revision

    if not sha or upload_revision(slug) != sha:
        return None
    try:
        path = get_settings().repo_path(slug)
    except InvalidRepoSlug:
        return None
    return path if path.is_dir() else None


def _read_unpacked(tree: Path, rel_path: str) -> list[str] | None:
    """`show_file` in an unpacked archive: a regular file inside ``tree`` only."""
    try:
        target = (tree / rel_path).resolve(strict=True)
        if not target.is_relative_to(tree.resolve()) or not target.is_file():
            return None
        if target.stat().st_size > _MAX_FILE_BYTES:
            return None
        data = target.read_bytes()
    except (OSError, ValueError):
        return None
    if b"\0" in data[:8000]:
        return None
    return data.decode("utf-8", errors="replace").split("\n")


def _run(path: Path, args: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", "-C", str(path), *args],
            capture_output=True, timeout=timeout, check=False,
            env={**os.environ, **_ENV},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("dev_git_failed args=%s err=%s", args[:2], exc)
        return None


def head_sha(slug: str) -> str | None:
    path = clone_path(slug)
    if path is None:
        return None
    proc = _run(path, ["rev-parse", "HEAD"], 10)
    out = proc.stdout.decode().strip() if proc and proc.returncode == 0 else ""
    return out if _SHA.match(out) else None


def head_branch(slug: str) -> str | None:
    path = clone_path(slug)
    if path is None:
        return None
    proc = _run(path, ["rev-parse", "--abbrev-ref", "HEAD"], 10)
    name = proc.stdout.decode().strip() if proc and proc.returncode == 0 else ""
    return name if name and name != "HEAD" else None


def has_commit(slug: str, sha: str) -> bool:
    if _unpacked_at(slug, sha) is not None:
        return True
    path = clone_path(slug)
    if path is None or not _SHA.match(sha or ""):
        return False
    proc = _run(path, ["cat-file", "-e", f"{sha}^{{commit}}"], 10)
    return bool(proc and proc.returncode == 0)


# ─── a file inside a 1C container (an ordinary form's `Form.bin`) ─────
#
# The indexer files the module of an ordinary form under `<...>/Form.bin/module`
# (see `BslFormBinExtractor`). Reading that path reads the container blob at the
# revision and takes the module out of it, so a body shown here is the text the
# index was built from, line for line.

_MEMBER_CACHE: dict[tuple[str, str, str], tuple[list[str] | None, str, int]] = {}
_MEMBER_CACHE_SIZE = 16
_MEMBER_LOCK = threading.Lock()


def _member_split(rel_path: str) -> tuple[str, str] | None:
    from src.indexing.graph.languages.onec import container_member

    return container_member(rel_path)


def _blob(slug: str, sha: str, rel_path: str, limit: int) -> tuple[bytes | None, str]:
    """(bytes, "") of the committed file ``rel_path`` at ``sha``, or (None, problem)."""
    tree = _unpacked_at(slug, sha)
    if tree is not None:
        try:
            target = (tree / rel_path).resolve(strict=True)
            if not target.is_relative_to(tree.resolve()) or not target.is_file():
                return None, MISSING
            if target.stat().st_size > limit:
                return None, TOO_BIG
            return target.read_bytes(), ""
        except (OSError, ValueError):
            return None, MISSING
    path = clone_path(slug)
    if path is None or not _SHA.match(sha or ""):
        return None, NO_REVISION
    probe = _run(path, ["cat-file", "-s", f"{sha}:{rel_path}"], 10)
    if probe is None:
        return None, TIMEOUT
    if probe.returncode != 0:
        return None, MISSING
    try:
        if int(probe.stdout.decode().strip()) > limit:
            return None, TOO_BIG
    except ValueError:
        return None, MISSING
    proc = _run(path, ["cat-file", "blob", f"{sha}:{rel_path}"], SPAN_READ_SECONDS)
    if proc is None:
        return None, TIMEOUT
    return (proc.stdout, "") if proc.returncode == 0 else (None, MISSING)


def _member_lines(slug: str, sha: str, rel_path: str) -> tuple[list[str] | None, str, int]:
    """(lines, problem, size in bytes) of the file ``rel_path`` inside a container."""
    from src.indexing.graph.languages.onec import FORM_BIN_MODULE
    from src.onec.container import form_module

    key = (slug, sha, rel_path)
    with _MEMBER_LOCK:
        hit = _MEMBER_CACHE.get(key)
    if hit is not None:
        return hit
    container, member = _member_split(rel_path) or ("", "")
    data, problem = _blob(slug, sha, container, max_span_file_bytes())
    if data is None:
        out: tuple[list[str] | None, str, int] = (None, problem, 0)
    else:
        text = form_module(data) if member == FORM_BIN_MODULE else None
        out = ((None, MISSING, len(data)) if text is None
               else (text.split("\n"), "", len(text.encode("utf-8"))))
    with _MEMBER_LOCK:
        if len(_MEMBER_CACHE) >= _MEMBER_CACHE_SIZE:
            _MEMBER_CACHE.pop(next(iter(_MEMBER_CACHE)))
        _MEMBER_CACHE[key] = out
    return out


def show_file(slug: str, sha: str, rel_path: str) -> list[str] | None:
    """The lines of `rel_path` at `sha`, or None (missing, binary, too big)."""
    if _member_split(rel_path) is not None:
        if is_unsafe_rel_path(rel_path):
            return None
        lines, problem, size = _member_lines(slug, sha, rel_path)
        return None if problem or size > _MAX_FILE_BYTES else lines
    tree = _unpacked_at(slug, sha)
    if tree is not None:
        return None if is_unsafe_rel_path(rel_path) else _read_unpacked(tree, rel_path)
    path = clone_path(slug)
    if path is None or not _SHA.match(sha or "") or is_unsafe_rel_path(rel_path):
        return None
    proc = _run(path, ["show", f"{sha}:{rel_path}"], 10)
    if proc is None or proc.returncode != 0 or len(proc.stdout) > _MAX_FILE_BYTES:
        return None
    if b"\0" in proc.stdout[:8000]:
        return None
    return proc.stdout.decode("utf-8", errors="replace").split("\n")


def max_span_file_bytes() -> int:
    """The largest file `show_span` reads; `CELMIS_MAX_READ_FILE_BYTES` overrides."""
    try:
        value = int(os.environ.get("CELMIS_MAX_READ_FILE_BYTES", ""))
    except ValueError:
        return _DEFAULT_SPAN_FILE_BYTES
    return value if value > 0 else _DEFAULT_SPAN_FILE_BYTES


#: Why a span could not be read: `Span.problem`.
MISSING, BINARY, TOO_BIG, NO_REVISION, TIMEOUT, UNSAFE = (
    "missing", "binary", "too_big", "no_revision", "timeout", "unsafe")


@dataclass(frozen=True)
class Span:
    """Lines ``start..end`` (1-based, inclusive) of a file, or the reason there are none."""
    lines: list[str] | None = None
    problem: str = ""
    size: int = 0


def _take(stream, start: int, end: int) -> list[str] | None:  # noqa: ANN001
    """Lines ``start..end`` of a binary stream, read up to ``end`` only; None for
    binary (a NUL in the first 8000 bytes, as `show_file` judges it)."""
    out: list[str] = []
    seen = 0
    for n, raw in enumerate(stream, 1):
        if seen < _BINARY_PROBE:
            if b"\0" in raw[: _BINARY_PROBE - seen]:
                return None
            seen += len(raw)
        if n >= start:
            out.append(raw.rstrip(b"\n").decode("utf-8", errors="replace"))
        if n >= end:
            break
    return out


def _span_unpacked(tree: Path, rel_path: str, start: int, end: int) -> Span:
    try:
        target = (tree / rel_path).resolve(strict=True)
        if not target.is_relative_to(tree.resolve()) or not target.is_file():
            return Span(problem=MISSING)
        size = target.stat().st_size
        if size > max_span_file_bytes():
            return Span(problem=TOO_BIG, size=size)
        with target.open("rb") as fh:
            lines = _take(fh, start, end)
    except (OSError, ValueError):
        return Span(problem=MISSING)
    return Span(problem=BINARY, size=size) if lines is None else Span(lines, size=size)


def _span_clone(path: Path, sha: str, rel_path: str, start: int, end: int) -> Span:
    spec = f"{sha}:{rel_path}"
    probe = _run(path, ["cat-file", "-s", spec], 10)
    if probe is None:
        return Span(problem=TIMEOUT)
    if probe.returncode != 0:
        gone = _run(path, ["cat-file", "-e", f"{sha}^{{commit}}"], 10)
        if gone is None:
            return Span(problem=TIMEOUT)
        return Span(problem=MISSING if gone.returncode == 0 else NO_REVISION)
    try:
        size = int(probe.stdout.decode().strip())
    except ValueError:
        return Span(problem=MISSING)
    if size > max_span_file_bytes():
        return Span(problem=TOO_BIG, size=size)
    try:
        proc = subprocess.Popen(
            ["git", "-c", "core.quotepath=off", "-C", str(path), "cat-file", "blob", spec],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, **_ENV})
    except OSError:
        return Span(problem=TIMEOUT)
    timed_out = threading.Event()

    def _expire() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(SPAN_READ_SECONDS, _expire)
    timer.start()
    try:
        lines = _take(proc.stdout, start, end)
    finally:
        timer.cancel()
        proc.kill()
        proc.stdout.close()
        proc.wait()
    if timed_out.is_set():
        return Span(problem=TIMEOUT, size=size)
    return Span(problem=BINARY, size=size) if lines is None else Span(lines, size=size)


def show_span(slug: str, sha: str, rel_path: str, start: int, end: int) -> Span:
    """Lines ``start..end`` of `rel_path` at `sha`, streamed: the file is read only
    up to ``end`` and may be far bigger than `show_file` takes (64 MB by default)."""
    start, end = max(int(start), 1), max(int(end), 1)
    if _member_split(rel_path) is not None:
        if is_unsafe_rel_path(rel_path):
            return Span(problem=UNSAFE)
        lines, problem, size = _member_lines(slug, sha, rel_path)
        if lines is None:
            return Span(problem=problem, size=size)
        return Span(lines[start - 1:end], size=size)
    tree = _unpacked_at(slug, sha)
    if tree is not None:
        if is_unsafe_rel_path(rel_path):
            return Span(problem=UNSAFE)
        return _span_unpacked(tree, rel_path, start, end)
    path = clone_path(slug)
    if path is None or not _SHA.match(sha or ""):
        return Span(problem=NO_REVISION)
    if is_unsafe_rel_path(rel_path):
        return Span(problem=UNSAFE)
    return _span_clone(path, sha, rel_path, start, end)


def _index_ready(gitdir: Path, sha: str) -> bool:
    try:
        return (gitdir / _INDEX_REV).read_text(encoding="ascii").strip() == sha
    except OSError:
        return False


def _build_index(tree: Path, gitdir: Path, sha: str) -> bool:
    """Make ``gitdir`` hold intent-to-add entries for ``tree`` (``git add -A``
    keeps the archive's own `.gitignore`s, nested ones included) and record
    ``sha``. Built next to its place and renamed in, so a reader never sees a
    half-made index."""
    gitdir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{_INDEX_DIR}.tmp-", dir=gitdir.parent))
    try:
        env = {**os.environ, **_ENV, "GIT_DIR": str(tmp), "GIT_WORK_TREE": str(tree)}
        for args, limit in ((["init", "-q"], 30.0),
                            (["add", "-A", "--intent-to-add"], _INDEX_BUILD_SECONDS)):
            proc = subprocess.run(  # noqa: S603
                ["git", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false", *args],
                cwd=tree, capture_output=True, timeout=limit, check=False, env=env)
            if proc.returncode != 0:
                logger.warning("dev_grep_index_failed step=%s rc=%s", args[0], proc.returncode)
                return False
        (tmp / _INDEX_REV).write_text(sha, encoding="ascii")
        old = gitdir.with_name(f".{gitdir.name}.old-{os.getpid()}")
        if gitdir.exists():
            os.replace(gitdir, old)
        os.replace(tmp, gitdir)
        shutil.rmtree(old, ignore_errors=True)
        return True
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("dev_grep_index_failed err=%s", exc)
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def upload_index(slug: str, tree: Path, sha: str) -> Path | None:
    """The search index of the uploaded archive ``sha``, built when it is
    missing or belongs to another archive. None when it cannot be built.

    Safe under concurrent calls (threads and processes): the builder holds a
    file lock, and whoever waits for it finds the index ready.
    """
    from src.config import InvalidRepoSlug, get_settings

    try:
        data = get_settings().repo_data_path(slug)
    except InvalidRepoSlug:
        return None
    gitdir = data / _INDEX_DIR
    if _index_ready(gitdir, sha):
        return gitdir
    try:
        import fcntl

        data.mkdir(parents=True, exist_ok=True)
        with open(data / ".grep-index.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if _index_ready(gitdir, sha):
                return gitdir
            return gitdir if _build_index(tree, gitdir, sha) else None
    except (OSError, ImportError) as exc:
        logger.warning("dev_grep_index_failed err=%s", exc)
        return None


def build_upload_index(slug: str) -> bool:
    """Build the search index right after an archive is unpacked (best effort)."""
    from src.repos.upload import upload_revision

    sha = upload_revision(slug)
    tree = _unpacked_at(slug, sha or "")
    return bool(sha and tree and upload_index(slug, tree, sha))


def build_index_at(tree: Path, data_dir: Path, sha: str) -> bool:
    """The search index of the archive ``sha`` unpacked at ``tree``, written into
    ``data_dir`` (a staging copy of the repository's data directory) so it can be
    swapped in with the files. Same index `upload_index` makes."""
    return _build_index(tree, data_dir / _INDEX_DIR, sha)


_MEMBERS_DIR = "form-modules"
_MEMBERS_REV = ".rev"


def _form_bins(slug: str, sha: str, tree: Path | None) -> list[str] | None:
    """Paths of every `Form.bin` at ``sha``, or None when they cannot be listed."""
    if tree is not None:
        out = []
        for base, dirs, files in os.walk(tree):
            dirs[:] = [d for d in dirs if d != ".git"]
            if "Form.bin" in files:
                out.append(Path(base, "Form.bin").relative_to(tree).as_posix())
        return out
    path = clone_path(slug)
    if path is None:
        return None
    proc = _run(path, ["ls-tree", "-r", "-z", "--name-only", sha], 60)
    if proc is None or proc.returncode != 0:
        return None
    names = proc.stdout.decode("utf-8", errors="replace").split("\0")
    return [n for n in names if n == "Form.bin" or n.endswith("/Form.bin")]


def _blobs(slug: str, sha: str, tree: Path | None, paths: list[str]):  # noqa: ANN202
    """(path, bytes or None) for each of ``paths`` at ``sha``: one `git cat-file
    --batch` for a clone, plain reads for an unpacked archive."""
    limit = max_span_file_bytes()
    if tree is not None:
        for rel in paths:
            yield rel, _blob(slug, sha, rel, limit)[0]
        return
    path = clone_path(slug)
    if path is None:
        return
    proc = subprocess.Popen(  # noqa: S603
        ["git", "-c", "core.quotepath=off", "-C", str(path), "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, **_ENV})

    def _ask() -> None:
        try:
            for rel in paths:
                proc.stdin.write(f"{sha}:{rel}\n".encode())
            proc.stdin.close()
        except OSError:
            pass

    writer = threading.Thread(target=_ask, daemon=True)
    writer.start()
    try:
        for rel in paths:
            head = proc.stdout.readline().split()
            if len(head) != 3 or head[1] != b"blob":
                yield rel, None
                continue
            size = int(head[2])
            data = proc.stdout.read(size)
            proc.stdout.read(1)
            yield rel, data if size <= limit else None
    finally:
        proc.kill()
        proc.wait()
        writer.join(timeout=5)


def _build_members(slug: str, sha: str, tree: Path | None, root: Path) -> bool:
    """Write the module of every ordinary form at ``sha`` under ``root`` at its
    indexed path (`<...>/Form.bin/module`), built aside and renamed in."""
    from src.indexing.graph.languages.onec import FORM_BIN_MODULE
    from src.onec.container import form_module

    paths = _form_bins(slug, sha, tree)
    if paths is None:
        return False
    import time

    began = time.monotonic()
    root.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{root.name}.tmp-", dir=root.parent))
    try:
        for rel, data in _blobs(slug, sha, tree, paths):
            if time.monotonic() - began > _INDEX_BUILD_SECONDS:
                logger.warning("dev_form_modules_timeout repo=%s forms=%d", slug, len(paths))
                return False
            text = form_module(data) if data else None
            if text is None:
                continue
            target = tmp / rel / FORM_BIN_MODULE
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        (tmp / _MEMBERS_REV).write_text(sha, encoding="ascii")
        old = root.with_name(f".{root.name}.old-{os.getpid()}")
        if root.exists():
            os.replace(root, old)
        os.replace(tmp, root)
        shutil.rmtree(old, ignore_errors=True)
        return True
    except OSError as exc:
        logger.warning("dev_form_modules_failed repo=%s err=%s", slug, exc)
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def form_modules(slug: str, sha: str) -> Path | None:
    """The directory holding the ordinary-form modules of ``slug`` at ``sha``,
    built on first use (one per revision). None when there is nothing to search
    or it cannot be built."""
    from src.config import InvalidRepoSlug, get_settings

    tree = _unpacked_at(slug, sha)
    if tree is None and (clone_path(slug) is None or not _SHA.match(sha or "")):
        return None
    try:
        data = get_settings().repo_data_path(slug)
    except InvalidRepoSlug:
        return None
    root = data / _MEMBERS_DIR
    if _index_ready_at(root, sha):
        return root if _has_members(root) else None
    try:
        import fcntl

        data.mkdir(parents=True, exist_ok=True)
        with open(data / ".form-modules.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not _index_ready_at(root, sha) and not _build_members(slug, sha, tree, root):
                return None
    except (OSError, ImportError) as exc:
        logger.warning("dev_form_modules_failed repo=%s err=%s", slug, exc)
        return None
    return root if _has_members(root) else None


def _has_members(root: Path) -> bool:
    """Whether the built directory holds any module (a repository with no
    ordinary form gets an empty one, which is not worth a second search)."""
    try:
        return any(p.name != _MEMBERS_REV for p in root.iterdir())
    except OSError:
        return False


def _index_ready_at(root: Path, sha: str) -> bool:
    try:
        return (root / _MEMBERS_REV).read_text(encoding="ascii").strip() == sha
    except OSError:
        return False


@dataclass(frozen=True)
class GrepHit:
    path: str
    line: int
    text: str


_HIT_LINE = re.compile(r"^(?P<path>.+?):(?P<line>\d+):(?P<text>.*)$")


#: Seconds the redaction re-check of one grep call may take, all its lines
#: together. It starts when git's own time ends, whatever git left over.
RECHECK_SECONDS = 2.0


def _redacted(text: str) -> str | None:
    """``text`` as the caller is shown it, or None when redaction fails."""
    try:
        from src.mcp_server.dev_profile import emit

        # The same chain the caller's output goes through (central + literal
        # floor): a line only the floor masks must not keep a hit either.
        return emit.redact_text(text)
    except Exception:  # noqa: BLE001 — fail closed: the line is dropped
        return None


#: What redaction puts in place of a value (``[REDACTED:literal]``).
_PLACEHOLDER = re.compile(r"\[REDACTED:[^\]\n]*\]")


def _portable(rx: str) -> bool:
    """Is ``rx`` written in the part of the syntax where Python's ``re`` and git's
    ERE mean the same, without anchors, word boundaries or lookaround?

    Literals, ``\\`` before punctuation, ``.``, ``|``, groups, ``* + ?`` and
    bracket expressions of plain ASCII characters. Not: ``^``/``$`` outside a
    bracket, ``\\`` before a letter or digit (``\\d`` is a digit in Python and a
    ``d`` in git; ``\\b``, ``\\<``, backreferences), ``{}``, ``(?`` and ``[`` or
    ``\\`` inside a bracket (``[[:alpha:]]``, ``[\\]]`` read differently)."""
    i, n = 0, len(rx)
    while i < n:
        c = rx[i]
        if not c.isascii():
            return False
        if c == "\\":
            nxt = rx[i + 1:i + 2]
            if not nxt or not nxt.isascii() or nxt.isalnum() or nxt in "<>`'":
                return False
            i += 2
            continue
        if c in "^${}" or (c == "(" and rx[i + 1:i + 2] in ("?", "*")):
            return False
        if c == "[":
            j = i + 1
            if rx[j:j + 1] == "^":
                j += 1
            if rx[j:j + 1] == "]":
                j += 1  # a leading ] is a member, in both dialects
            while j < n and rx[j] != "]":
                if rx[j] in "[\\" or not rx[j].isascii():
                    return False
                j += 1
            if j >= n:
                return False
            i = j + 1
            continue
        i += 1
    return True


def _visible_hits(
    entries: list[tuple[GrepHit, str | None]], pattern: str, regex: bool,
    ignore_case: bool, word: bool, *, finish: float,
    slug: str = "", timed_out: list | None = None,
) -> list[GrepHit]:
    """The hits whose match is still there once their line is redacted.

    ``entries`` pairs each hit with its redacted line (None: redaction failed).
    The line a caller is shown is redacted, but WHETHER a line matched is not
    redactable: a pattern that is a guess at a masked secret (``password = "Q``)
    answers yes or no for each guess, and a client can walk a literal out one
    character at a time. So a redacted line counts only when the pattern
    matches its VISIBLE text, in a way that git, which chose the line from the
    raw text, would have matched whatever the masked value holds. A pattern
    that could only see the placeholder (``Q|REDACTED``, ``Q|= "[^a-z]``,
    ``Q|= "$``) or that git reads differently (``Q|_\\d``) proves nothing:
    git kept the line for the guess.

    So the check runs on each visible piece of the line on its own (the text
    between placeholders): a fixed string here (escaped, it cannot backtrack;
    ``-w`` needs a non-word, non-placeholder character on each side); a regex
    only when :func:`_portable`, without ``-w``, on pieces of plain ASCII, in
    ONE child interpreter for all the pieces (see safe_regex), given what is
    left until ``finish`` and never more than :data:`RECHECK_SECONDS`. One child
    per line let a repository with many masked values keep a worker and a CPU
    busy for minutes. Fails closed: when the check does not finish (the
    repository is then reported in ``timed_out``) or cannot be made, every
    redacted line is dropped.
    """
    pending = [i for i, (hit, shown) in enumerate(entries)
               if shown is not None and shown != hit.text]
    kept: set[int] = set()
    if pending:
        flags = re.ASCII | (re.IGNORECASE if ignore_case else 0)
        from src.mcp_server.dev_profile.safe_regex import RegexTimeout, matching_indexes

        try:
            if not regex:
                lit = re.escape(pattern)
                if word:  # git -w: no word character next to the match
                    lit = rf"(?<![\w\0])(?:{lit})(?![\w\0])"
                compiled = re.compile(lit, flags)
                kept = {i for i in pending
                        if compiled.search(_PLACEHOLDER.sub("\0", entries[i][1] or ""))}
            elif not word and _portable(pattern):  # the caller's pattern: never in this process
                owner: list[int] = []
                texts: list[str] = []
                for i in pending:
                    for piece in _PLACEHOLDER.split(entries[i][1] or ""):
                        if piece and piece.isascii():
                            owner.append(i)
                            texts.append(piece)
                left = min(RECHECK_SECONDS, finish - time.monotonic())
                if texts and left <= 0:
                    raise RegexTimeout("no time left for the re-check")
                kept = {owner[k] for k in matching_indexes(pattern, flags, texts, timeout=left)}
        except re.error:
            pass  # git's regex dialect, not Python's: the redacted lines are dropped
        except RegexTimeout:
            if timed_out is not None and slug:
                timed_out.append(slug)  # the redacted lines are dropped: hits may be missing
    return [hit for i, (hit, shown) in enumerate(entries)
            if shown is not None and (shown == hit.text or i in kept)]


def _match_survives_redaction(
    hit: GrepHit, pattern: str, regex: bool, ignore_case: bool, word: bool,
) -> bool:
    """One hit through :func:`_visible_hits`."""
    return bool(_visible_hits([(hit, _redacted(hit.text))], pattern, regex, ignore_case, word,
                              finish=time.monotonic() + RECHECK_SECONDS))


def grep(
    slug: str, sha: str, pattern: str, *, regex: bool = False,
    path_glob: str = "", max_hits: int = 60, timeout: float = 5.0,
    ignore_case: bool = False, per_file: int = 8, first_only: bool = False,
    word: bool = False, timed_out: list | None = None,
    deadline: float | None = None,
) -> list[GrepHit]:
    """`git grep` at `sha`, secret files excluded by git itself. In an uploaded
    archive it searches the unpacked files, leaving out what the archive's own
    `.gitignore` names, as a clone would not have it.

    ``deadline`` (a `time.monotonic()` value) is the end of the caller's call:
    git gets what is left of it, within MIN/MAX_GREP_SECONDS; without it,
    ``timeout``.

    Output is read as a stream and the process is stopped at `max_hits`, so a
    pattern that matches a million lines costs a few thousand.
    """
    tree = _unpacked_at(slug, sha)
    path = tree or clone_path(slug)
    if path is None or not pattern or (tree is None and not _SHA.match(sha or "")):
        return []
    spec: list[str] = []
    if path_glob:
        if is_unsafe_rel_path(path_glob.replace("*", "x")):
            return []
        spec.append(f":(glob){path_glob}")
    else:
        spec.append(".")
    spec.extend(git_excludes())
    gitdir = upload_index(slug, tree, sha) if tree is not None else None
    if deadline is not None:
        timeout = min(MAX_GREP_SECONDS, max(MIN_GREP_SECONDS, deadline - time.monotonic()))
    # An index makes the archive an ordinary work tree for git; the archive's
    # symlinks (extraction refuses them) would be skipped there, not followed.
    base = ["--git-dir", str(gitdir), "--work-tree", str(path)] if gitdir else []
    args = ["grep", *(["--no-index", "--exclude-standard"] if tree and not gitdir else []),
            "-n", "-I", "--no-color", "--no-recurse-submodules",
            "-E" if regex else "-F", f"--max-count={1 if first_only else per_file}"]
    if ignore_case:
        args.append("-i")
    if word:
        args.append("-w")
    flags = [a for a in args[1:] if a not in ("--no-index", "--exclude-standard")]
    args += ["-e", pattern, *([] if tree else [sha]), "--", *spec]
    prefix = "" if tree else f"{sha}:"
    entries = _stream_hits(
        ["git", "-c", "core.quotepath=off", *base, "-C", str(path), *args],
        prefix, slug, max_hits, timeout, timed_out)
    if len(entries) < max_hits and not (timed_out and slug in timed_out):
        members = form_modules(slug, sha)
        if members is not None:
            if deadline is not None:
                timeout = min(MAX_GREP_SECONDS, max(MIN_GREP_SECONDS, deadline - time.monotonic()))
            entries += _stream_hits(
                ["git", "-c", "core.quotepath=off", "-C", str(members), "grep", "--no-index",
                 *flags, "-e", pattern, "--", *spec],
                "", slug, max_hits - len(entries), timeout, timed_out)
    return _visible_hits(entries, pattern, regex, ignore_case, word,
                         finish=time.monotonic() + RECHECK_SECONDS, slug=slug,
                         timed_out=timed_out)


def _stream_hits(cmd: list[str], prefix: str, slug: str, room: int, timeout: float,
                 timed_out: list | None) -> list[tuple[GrepHit, str | None]]:
    """Run a `git grep` and read at most ``room`` hits off its output, each with
    its redacted line (see :func:`_visible_hits`).

    Every line read counts toward ``room``, the ones the re-check will drop as
    well: otherwise a repository full of masked values is read to its end (git
    is stopped by the timer, but what is already in the pipe is not), and each
    of those lines is one more for the re-check."""
    try:
        proc = subprocess.Popen(  # noqa: S603
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, **_ENV})
    except OSError:
        return []
    entries: list[tuple[GrepHit, str | None]] = []

    def _expire() -> None:
        if timed_out is not None:
            timed_out.append(slug)  # git was killed: the hits may be partial
        proc.kill()

    timer = threading.Timer(timeout, _expire)
    timer.start()
    try:
        assert proc.stdout is not None  # noqa: S101
        for raw in proc.stdout:
            if len(entries) >= room:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            if prefix and line.startswith(prefix):
                line = line[len(prefix):]
            m = _HIT_LINE.match(line)
            if m is None:
                continue
            hit = GrepHit(m["path"], int(m["line"]), m["text"])
            entries.append((hit, _redacted(hit.text)))
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    return entries
