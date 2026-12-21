"""The one way factory code runs git (design §17.2).

Factory code works on repositories whose contents an agent wrote: a patch
series from a server runner, a tree with the agent's `.gitattributes` in it,
a bare clone whose objects came from the agent's commits. Git reads a great
deal of configuration on its own (system and user config, hooks, attribute
files, filter drivers, the file system monitor), and several of those run
programs. So nothing in `src/factory/` starts git itself. It asks a
:class:`SafeGit` for it, and a guard test fails the build on any module there
that imports ``subprocess`` or names ``git`` on a command line of its own
(tests/factory/test_factory_git_goes_through_safe_git.py).

WHAT AN IMPLEMENTATION MUST DO, every call, whatever the caller passes:

    environment   GIT_CONFIG_NOSYSTEM=1, GIT_CONFIG_GLOBAL=/dev/null,
                  GIT_ATTR_NOSYSTEM=1, GIT_LFS_SKIP_SMUDGE=1,
                  GIT_TERMINAL_PROMPT=0 (:data:`REQUIRED_ENV`), set AFTER
                  ``env_extra`` so a caller cannot override them, and nothing
                  inherited from the process beyond PATH and the locale
    config        ``-c`` for each of :data:`REQUIRED_CONFIG`: no hooks, no
                  fsmonitor, no attributes file outside the repository, and a
                  protocol allowlist that refuses every transport but https
                  and ssh
    location      ``--git-dir=<git_dir>`` always, ``--work-tree=<work_tree>``
                  when given, both explicit; never the current directory and
                  never a ``.git`` found by walking up from it
    env_extra     only the names in :data:`ENV_EXTRA_ALLOWED`
                  (:func:`check_env_extra`); a credential arrives here and
                  nowhere else, never in ``args``
    result        whatever git exited with; a non-zero exit is the caller's to
                  judge (:func:`run_checked`), a timeout may raise

The implementation is injected (:func:`set_safe_git`). This build ships none:
the default refuses every call with :data:`NOT_WIRED`, so a factory path that
reaches git before one is wired fails loudly instead of falling back to a git
nobody configured. Tests inject a subprocess one that applies exactly the
rules above (tests/factory/_safe_git_for_tests.py).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

# The credential helper is the one the existing product code already uses for
# `ls-remote` (src/repos/freshness.py): the token travels in the environment
# and the helper list is reset first. One definition, not a third copy.
from src.repos.freshness import _CREDENTIAL_ARGS

#: Environment every factory git call runs with.
REQUIRED_ENV: Mapping[str, str] = MappingProxyType({
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_LFS_SKIP_SMUDGE": "1",
    "GIT_TERMINAL_PROMPT": "0",
})

#: ``-c`` options every factory git call carries, in this order, before the
#: caller's arguments.
REQUIRED_CONFIG: tuple[str, ...] = (
    "core.hooksPath=/dev/null",
    "core.fsmonitor=false",
    "core.attributesFile=/dev/null",
    "protocol.allow=never",
    "protocol.https.allow=always",
    "protocol.ssh.allow=always",
)

#: The only variables a caller may add to that environment.
ENV_EXTRA_ALLOWED: frozenset[str] = frozenset({
    # A temporary index, so that a commit is built without a working tree.
    "GIT_INDEX_FILE",
    # The bot identity on a commit.
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE",
    "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE",
    # Read by the credential helper in CREDENTIAL_ARGS.
    "CELMIS_GIT_USER", "CELMIS_GIT_PW",
})

#: Global options that hand git a credential without putting it in argv.
CREDENTIAL_ARGS: tuple[str, ...] = tuple(_CREDENTIAL_ARGS)

NOT_WIRED = "factory git runs only through safe_git, which is not wired in this build"

#: How much of git's stderr an error carries.
_STDERR_TAIL = 600


class GitCompleted(Protocol):
    """What a call returns. ``subprocess.CompletedProcess[bytes]`` is one."""

    returncode: int
    stdout: bytes
    stderr: bytes


class SafeGit(Protocol):
    """Runs one git command under the rules in the module docstring.

    ``args`` is everything after the implementation's own options: global
    options of the caller's (``-c credential.helper=…``), the subcommand and
    its arguments. Never ``git`` itself, never ``--git-dir``.
    """

    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
            timeout: float) -> GitCompleted: ...


class GitFailed(RuntimeError):
    """Git exited non-zero. The message carries a redacted tail of stderr."""

    def __init__(self, what: str, returncode: int, stderr: str) -> None:
        super().__init__(f"{what} failed (exit {returncode}): {stderr}" if stderr
                         else f"{what} failed (exit {returncode})")
        self.what = what
        self.returncode = returncode
        self.stderr = stderr


class _NotWired:
    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
            timeout: float) -> GitCompleted:
        raise NotImplementedError(NOT_WIRED)


_current: SafeGit = _NotWired()


def get_safe_git() -> SafeGit:
    return _current


def set_safe_git(git: SafeGit | None) -> SafeGit:
    """Install ``git`` (None puts the refusing default back); returns the
    previous one, so a caller can restore it."""
    global _current
    previous = _current
    _current = git if git is not None else _NotWired()
    return previous


def check_env_extra(env_extra: Mapping[str, str] | None) -> None:
    """Refuse a variable outside :data:`ENV_EXTRA_ALLOWED`. An implementation
    calls this before it builds the environment."""
    for name, value in (env_extra or {}).items():
        if name not in ENV_EXTRA_ALLOWED:
            raise ValueError(f"{name} is not a variable factory git may be given")
        if "\0" in value or "\n" in value:
            raise ValueError(f"{name} has a NUL or a newline in it")


def credential_env(username: str, token: str) -> dict[str, str]:
    """The variables :data:`CREDENTIAL_ARGS` reads."""
    return {"CELMIS_GIT_USER": username, "CELMIS_GIT_PW": token}


_URL_USERINFO = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)[^/@\s]+@")


def redact(text: str, secrets: Iterable[str | None] = ()) -> str:
    """``text`` without any of ``secrets`` and without userinfo in a URL."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return _URL_USERINFO.sub(r"\g<scheme>***@", text)


def run_checked(git: SafeGit, args: list[str], *, git_dir: Path, what: str,
                timeout: float, work_tree: Path | None = None,
                env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
                secrets: Iterable[str | None] = ()) -> bytes:
    """Run, and raise :class:`GitFailed` on a non-zero exit. Returns stdout."""
    proc = git.run(args, git_dir=git_dir, work_tree=work_tree, env_extra=env_extra,
                   input=input, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip()[-_STDERR_TAIL:]
        raise GitFailed(what, proc.returncode, redact(tail, secrets))
    return proc.stdout or b""


__all__ = [
    "CREDENTIAL_ARGS",
    "ENV_EXTRA_ALLOWED",
    "NOT_WIRED",
    "REQUIRED_CONFIG",
    "REQUIRED_ENV",
    "GitCompleted",
    "GitFailed",
    "SafeGit",
    "check_env_extra",
    "credential_env",
    "get_safe_git",
    "redact",
    "run_checked",
    "set_safe_git",
]
