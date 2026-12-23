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
    directory, and never an uploaded tree, whatever it carries.

    An agent session's workspace is the exception to the upload test, and only
    to that one. Every ``.git`` in there is the session's own: a clone, or the
    fresh ``git init`` an upload's copy is given (the archive's ``.git`` is
    never copied). The upload record is looked up by directory name, and a
    multi-repo session names each copy after its slug, so an upload's copy
    looked like the upload itself and the verification run refused the whole
    session.
    """
    from src.repos.upload import upload_revision

    gitdir = root / ".git"
    if gitdir.is_symlink() or not gitdir.is_dir():
        return False
    return _in_agent_workspace(root) or upload_revision(root.name) is None


def _in_agent_workspace(root: Path) -> bool:
    from src.agent.workspace import agent_workspaces_root

    try:
        return root.resolve().is_relative_to(agent_workspaces_root().resolve())
    except (OSError, RuntimeError):
        return False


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


class FactoryGit:
    """The product's :class:`src.factory.gitops.SafeGit`.

    Software Factory code never starts git itself; it asks the SafeGit that
    :func:`src.factory.gitops.set_safe_git` installed, and the API and the
    factory runner install this one at startup (:func:`install_factory_git`).
    It applies the factory's own rules (``REQUIRED_CONFIG``, ``REQUIRED_ENV``,
    the argument and environment allowlists) and, on top of them, the keys of
    :data:`PROGRAMS_OFF` that the factory list does not already set, so a
    factory git switches off every program a repository's config could name,
    exactly as every other git here does. ``core.sshCommand`` is left to the
    factory's protocol allowlist, which permits ssh.
    """

    def __init__(self, role: str = "runner") -> None:
        if role not in ("api", "runner"):
            raise ValueError(f"factory git role is 'api' or 'runner', not {role!r}")
        self.role = role

    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra=None, input: bytes | None = None,
            timeout: float) -> subprocess.CompletedProcess[bytes]:
        from src.factory import gitops

        _check_args(gitops, args, self.role)
        gitops.check_env_extra(env_extra)
        argv = ["git"]
        factory_keys = {item.split("=", 1)[0] for item in gitops.REQUIRED_CONFIG}
        for item in gitops.REQUIRED_CONFIG:
            argv += ["-c", item]
        for item in PROGRAMS_OFF:
            key = item.split("=", 1)[0]
            if key in factory_keys or key == "core.sshCommand":
                continue
            argv += ["-c", item]
        argv.append(f"--git-dir={git_dir}")
        if work_tree is not None:
            argv.append(f"--work-tree={work_tree}")
        argv += list(args)
        # REQUIRED_ENV last, so a caller's extras cannot override it.
        env = {**git_env(), **dict(env_extra or {}), **gitops.REQUIRED_ENV}
        # From the git directory, never the API's own working directory, so no
        # repository is discovered by walking up. ``git init`` names a git
        # directory that does not exist yet: it runs from that directory's
        # parent, which must exist (--git-dir is explicit either way).
        cwd = Path(git_dir)
        if not cwd.is_dir():
            cwd = cwd.parent
            if not cwd.is_dir():
                raise ValueError("factory git: neither the git directory nor its parent exists")
        return subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv, input=input, capture_output=True, timeout=timeout, env=env,
            cwd=cwd, check=False)


def _check_args(gitops, args: list[str], role: str) -> None:
    """The factory's argument check for this process's role. A gitops with one
    table for every role (no ``role`` parameter) is called without it."""
    import inspect

    if "role" in inspect.signature(gitops.check_args).parameters:
        gitops.check_args(args, role=role)
    else:
        gitops.check_args(args)


def install_factory_git(role: str = "runner") -> None:
    """Install :class:`FactoryGit` for this process's ``role`` (``"api"`` in
    the API, ``"runner"`` in the factory runner, the narrower list when none is
    given) as the factory's SafeGit, unless something (a test) already
    installed one."""
    import inspect

    from src.factory import gitops

    if isinstance(gitops.get_safe_git(), gitops._NotWired):  # noqa: SLF001 - the refusing default
        if "role" in inspect.signature(gitops.set_safe_git).parameters:
            gitops.set_safe_git(FactoryGit(role), role=role)
        else:
            gitops.set_safe_git(FactoryGit(role))


__all__ = ["FactoryGit", "git_allowed", "git_env", "install_factory_git", "run_git", "tracked_files"]
