"""Files that belong to one factory run, kept by the API: the `git bundle` of
each repository a server runner works from, and the engine's transcript for
resume (design §15.2, §17.4 item 6).

One directory per run under ``<data_dir>/factory-runs/<run_id>/``. The pipeline
writes a bundle with :func:`put`; the runner API serves it to the runner that
holds the run's lease and stores the transcript the runner sends. Nothing here
checks who may read: the routes do. A run's files are removed with
:func:`remove` when the run is over and nothing needs them.

Names are fixed shapes, never a path from a client: ``bundle/<slug>`` (the
slug of a repository of the run) and ``transcript``.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path

#: A run id is a UUID; anything else is refused before it becomes a path.
_RUN_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: ``bundle/<slug>`` or ``transcript``; a slug is what the registry stores.
_NAME = re.compile(r"^(?:bundle/[A-Za-z0-9][A-Za-z0-9._-]{0,199}|transcript)$")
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


def _dir(run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id or ""):
        raise RunFileError("not a run id")
    return root() / run_id


def path(run_id: str, name: str) -> Path:
    """Where ``name`` of ``run_id`` is (or would be) stored."""
    if not _NAME.fullmatch(name or "") or ".." in name:
        raise RunFileError("not a run file name")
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


def read(run_id: str, name: str) -> bytes | None:
    """The bytes of ``name`` of ``run_id``, or None when there are none."""
    target = path(run_id, name)
    return target.read_bytes() if target.is_file() else None


def sha256(run_id: str, name: str) -> str | None:
    data = read(run_id, name)
    return hashlib.sha256(data).hexdigest() if data is not None else None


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
    in a claim's ``bundle_url``, and what the runner API answers."""
    path(run_id, f"bundle/{slug}")  # the same checks as the file itself
    return f"/api/factory/runner/runs/{run_id}/bundles/{slug}"
