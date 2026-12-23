"""Which files of a clone an audit may read: its own, never through a link.

Every repository is cloned into one shared directory, a sibling of every other
tenant's clone. A repository may commit `package.json -> ../<other>/package.json`
(or a lock file, a requirements file, go.sum, …), and the audit followed it:
another tenant's package names and exact versions became findings, an SBOM and
an export of the linking repository. Nothing an audit reads is a symlink, and a
directory whose files link out of the clone is not handed to a native tool.
"""

from __future__ import annotations

import os
from pathlib import Path


def regular_file(path: Path) -> bool:
    """A file, and not a symlink to one."""
    try:
        return path.is_file() and not path.is_symlink()
    except OSError:
        return False


def read_regular(path: Path) -> str | None:
    """The text of ``path``, or None when it is a link or cannot be read.

    Opened with O_NOFOLLOW where the platform has it, so a link swapped in
    after the check is refused by the kernel too.
    """
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        if path.is_symlink():
            return None
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def links_outside(repo_path: Path, directory: Path) -> bool:
    """Does any entry of ``directory`` link to a place outside the clone?

    A native tool run in that directory (npm, go, cargo, composer, bundler)
    reads its lock files itself and follows them.
    """
    root = repo_path.resolve()
    try:
        entries = list(directory.iterdir())
    except OSError:
        return True
    for entry in entries:
        if not entry.is_symlink():
            continue
        try:
            target = entry.resolve()
        except (OSError, RuntimeError):
            return True
        if target != root and root not in target.parents:
            return True
    return False


__all__ = ["links_outside", "read_regular", "regular_file"]
