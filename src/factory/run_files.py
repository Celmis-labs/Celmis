"""Files that belong to one factory run, kept by the API: the `git bundle` of
each repository a server runner works from, the `git format-patch` series a
server runner reports for each repository it changed, and the engine's
transcript for resume (design §15.2, §17.4 item 6).

One directory per run under ``<data_dir>/factory-runs/<run_id>/``. The pipeline
writes a bundle with :func:`put_with` (git writes it to the file, so a large
repository never passes through memory); the runner API serves it to the
runner that holds the run's lease and stores the patch series and the
transcript the runner sends. Nothing here checks who may read: the routes do.
One file goes with :func:`discard` once nothing needs it (a bundle when its run
is over, a series once it was applied), all of a run's with :func:`remove`.

Names are fixed shapes, never a path from a client: ``bundle/<slug>`` (the
slug of a repository of the run), ``patch/<slug>`` (the `git format-patch`
series a server runner made on that repository, named by ``PatchFile`` in its
result) and ``transcript``.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path

#: A run id is a UUID; anything else is refused before it becomes a path.
_RUN_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: ``bundle/<slug>``, ``patch/<slug>`` or ``transcript``; a slug is what the
#: registry stores.
_NAME = re.compile(r"^(?:(?:bundle|patch)/[A-Za-z0-9][A-Za-z0-9._-]{0,199}|transcript)$")
#: Largest file one run may store (a bundle of a large repository).
MAX_BYTES = 2 * 1024 * 1024 * 1024


class RunFileError(ValueError):
    """A run id or a file name that is not one of the fixed shapes."""


_root_override: Path | None = None


def set_root(path: Path | None) -> None:
    """Tests point the store at a temporary directory; None restores the default."""
    global _root_override
    _root_override = path


def root() -> Path:
    if _root_override is not None:
        return _root_override
    from src.config import get_settings

    return get_settings().data_dir / "factory-runs"


def _check_run(run_id: str) -> None:
    if not _RUN_ID.fullmatch(run_id or ""):
        raise RunFileError("not a run id")


def _check_name(name: str) -> None:
    if not _NAME.fullmatch(name or "") or ".." in name:
        raise RunFileError("not a run file name")


def _dir(run_id: str) -> Path:
    _check_run(run_id)
    return root() / run_id


def path(run_id: str, name: str) -> Path:
    """Where ``name`` of ``run_id`` is (or would be) stored."""
    _check_name(name)
    return _dir(run_id) / name


def put(run_id: str, name: str, data: bytes) -> str:
    """Store ``data`` as ``name`` of ``run_id``, replacing it whole (a reader
    never sees half a file); returns its sha256."""
    if len(data) > MAX_BYTES:
        raise RunFileError("too large")
    target = path(run_id, name)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, prefix=".part-") as fh:
        fh.write(data)
        tmp = Path(fh.name)
    tmp.replace(target)
    return hashlib.sha256(data).hexdigest()


def put_with(run_id: str, name: str, write: Callable[[Path], None]) -> str:
    """Store as ``name`` of ``run_id`` what ``write`` writes to the path it is
    given (a file that does not exist yet, in the same directory), replacing
    the old file whole; returns its sha256. Nothing is kept when ``write``
    raises or the file is larger than :data:`MAX_BYTES`."""
    target = path(run_id, name)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = (target.parent / f".part-{secrets.token_hex(8)}").resolve()
    try:
        write(tmp)
        if not tmp.is_file() or tmp.is_symlink():
            raise RunFileError("nothing was written")
        if tmp.stat().st_size > MAX_BYTES:
            raise RunFileError("too large")
        digest = hashlib.sha256()
        with tmp.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        tmp.replace(target)
    finally:
        if tmp.is_file() and not tmp.is_symlink():
            tmp.unlink()
    return digest.hexdigest()


def read(run_id: str, name: str) -> bytes | None:
    """The bytes of ``name`` of ``run_id``, or None when there are none."""
    target = path(run_id, name)
    return target.read_bytes() if target.is_file() else None


def sha256(run_id: str, name: str) -> str | None:
    data = read(run_id, name)
    return hashlib.sha256(data).hexdigest() if data is not None else None


def run_ids() -> list[str]:
    """The runs that have files here."""
    base = root()
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir()
                  if p.is_dir() and not p.is_symlink() and _RUN_ID.fullmatch(p.name))


def names(run_id: str) -> list[str]:
    """The names of the files ``run_id`` has (bundles, series, transcript)."""
    base = _dir(run_id)
    if not base.is_dir() or base.is_symlink():
        return []
    out = []
    for item in base.rglob("*"):
        rel = item.relative_to(base).as_posix()
        if item.is_file() and not item.is_symlink() and _NAME.fullmatch(rel):
            out.append(rel)
    return sorted(out)


def discard(run_id: str, name: str) -> None:
    """``name`` of ``run_id``; nothing when it is not there."""
    target = path(run_id, name)
    if target.is_file() and not target.is_symlink():
        target.unlink()


def remove(run_id: str) -> None:
    """Every file of ``run_id``; nothing when there are none."""
    target = _dir(run_id)
    if not target.is_dir() or target.is_symlink() or target.parent != root():
        return
    for item in sorted(target.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if item.is_dir() and not item.is_symlink():
            item.rmdir()
        else:
            item.unlink()
    target.rmdir()


def bundle_route(run_id: str, slug: str) -> str:
    """The path of the runner API route that serves ``bundle/<slug>`` of
    ``run_id`` to the runner holding the run's lease: what the pipeline puts
    in a claim's ``bundle_url``, what the runner API answers, and the only
    place a runner fetches a bundle from. The same checks as the file itself,
    without reading where the files are kept (a runner has no data directory)."""
    _check_run(run_id)
    _check_name(f"bundle/{slug}")
    return f"/api/factory/runner/runs/{run_id}/bundles/{slug}"


def patch_route(run_id: str, slug: str) -> str:
    """The path of the runner API route a server runner uploads
    ``patch/<slug>`` of ``run_id`` to, before it reports its result. The same
    checks as the file itself, without reading where the files are kept."""
    _check_run(run_id)
    _check_name(f"patch/{slug}")
    return f"/api/factory/runner/runs/{run_id}/patches/{slug}"
