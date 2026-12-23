"""A run launcher for tests, in place of engine-host's container.

:class:`CopyingLauncher` is what :class:`src.factory.engine_container.ContainerLauncher`
is to the runner, without Docker: the tree is copied (as a tar, through
:mod:`src.factory.worktree_tar`, the way it crosses into the run volume) into a
directory of its own, the agent runs as a local process in that copy, and
``copy_out`` hands the copy back the same way. So a test sees what the runner
does with a container: the agent never works in the runner's own tree, and the
patch is built from what was copied out.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from src.factory.engine_launch import LocalLauncher, LocalTree
from src.factory.protocol import Claim
from src.factory.worktree_tar import ExtractReport, extract_worktree, pack_worktree


def _copy(src: Path, dest: Path) -> ExtractReport:
    with tempfile.TemporaryFile() as fh:
        pack_worktree(src, fh)
        fh.seek(0)
        return extract_worktree(fh, dest)


class CopyingLauncher(LocalLauncher):
    """The agent as a local process, in a copy of the tree it was given."""

    def __init__(self, volume: Path, *, claim: Claim, given: Path, spool: Path) -> None:
        self.volume = volume
        self.claim, self.given, self.spool = claim, given, spool
        self.closed = 0
        self.copied_out: list[Path] = []

    def tree(self, workdir: Path) -> LocalTree:
        return LocalTree(self.volume)

    async def copy_out(self, dest: Path) -> ExtractReport:
        if self.closed:
            raise OSError("the run's container is gone")
        self.copied_out.append(dest)
        return _copy(self.volume, dest)

    async def close(self) -> None:
        self.closed += 1


def copying_launcher(made: list[CopyingLauncher] | None = None
                     ) -> Callable[[Claim, Path, Path], object]:
    """A ``WorkConfig.launcher``; each launcher it makes is appended to ``made``."""

    async def launch(claim: Claim, tree: Path, spool: Path) -> CopyingLauncher:
        spool.mkdir(parents=True, exist_ok=True, mode=0o700)
        volume = spool / "volume"
        _copy(tree, volume)
        launcher = CopyingLauncher(volume, claim=claim, given=tree, spool=spool)
        if made is not None:
            made.append(launcher)
        return launcher

    return launch


__all__ = ["CopyingLauncher", "copying_launcher"]
