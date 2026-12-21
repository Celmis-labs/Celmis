"""Running git in a repository's working tree without running its config.

A working tree under ``repos_dir`` holds what a customer committed or uploaded.
Git reads the repository's own ``.git/config`` on every command, and several of
its keys name a program to run: ``core.fsmonitor`` on any command that reads
the index (``ls-files``, ``status``), ``gpg.program`` with
``log.showSignature``, ``diff.external``, a textconv driver. An archive that
carries its own ``.git/config`` would hand that choice to whoever made the
archive, and the command would run as the API, with its environment.

So:

  * an UPLOADED tree is never given to git at all (:func:`git_allowed`); the
    extractor drops ``.git`` from archives, and a tree unpacked before it did
    is still recognised by its upload record;
  * every other call goes through :func:`run_git`: an explicit ``--git-dir`` and
    ``--work-tree`` (no discovery, so a parent directory or a gitdir-shaped
    tree is never picked up), the program-running keys switched off on the
    command line, which outranks the repository's config, no system or global
    config, and a minimal environment instead of the API's own.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: Command-line config, which outranks the repository's own.
_HARDENING = (
    "core.fsmonitor=false",
    "core.hooksPath=/dev/null",
    "core.pager=cat",
    "core.sshCommand=false",
    "core.askPass=false",
    "diff.external=",
    "log.showSignature=false",
    "gpg.program=false",
    "safe.bareRepository=explicit",
    "protocol.allow=never",
    "core.quotepath=off",
)


#: The keys of :data:`_HARDENING` that only switch programs off. A git that has
#: to reach a remote (the agent session's clone and push) takes these and pins
#: its protocols itself.
PROGRAMS_OFF = tuple(k for k in _HARDENING if not k.startswith("protocol."))


def git_env() -> dict[str, str]:
    """The whole environment a git child gets: nothing of the API's secrets."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
    }


def git_allowed(root: Path) -> bool:
    """May git run in ``root`` at all? Only a clone's own, real ``.git``
    directory, and never an uploaded tree, whatever it carries."""
    from src.repos.upload import upload_revision

    gitdir = root / ".git"
    if gitdir.is_symlink() or not gitdir.is_dir():
        return False
    return upload_revision(root.name) is None


def run_git(root: Path, args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    """``git <args>`` in ``root``, hardened as the module says. The caller
    checks :func:`git_allowed` first; this refuses on its own too."""
    if not git_allowed(root):
        raise PermissionError(f"git does not run in {root}")
    cmd = ["git"]
    for item in _HARDENING:
        cmd += ["-c", item]
    cmd += [f"--git-dir={root / '.git'}", f"--work-tree={root}", *args]
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        cmd, cwd=root, capture_output=True, text=True, timeout=timeout, check=True,
        env=git_env())


def tracked_files(root: Path, *, timeout: float = 30) -> list[str] | None:
    """What git tracks in ``root``; None when git may not or could not say,
    so the caller walks the tree instead."""
    if not git_allowed(root):
        return None
    try:
        run = run_git(root, ["ls-files"], timeout=timeout)
    except (subprocess.SubprocessError, OSError, PermissionError):
        return None
    return [ln.strip() for ln in run.stdout.splitlines() if ln.strip()]


__all__ = ["git_allowed", "git_env", "run_git", "tracked_files"]
