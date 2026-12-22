"""The one way factory code runs git (design §17.2).

Factory code works on repositories whose contents an agent wrote: a patch
series from a server runner, a tree with the agent's `.gitattributes` in it,
a bare clone whose objects came from the agent's commits. Git reads a great
deal of configuration on its own (system and user config, hooks, attribute
files, filter drivers, the file system monitor), and several of those run
programs. So nothing in `src/factory/` starts git itself. It asks a
:class:`SafeGit` for it, and a guard test fails the build on any module there
that imports anything outside an allowlist of modules that start no program,
imports by name, reaches into a module's internals, or writes a git command
line of its own (tests/factory/test_factory_git_goes_through_safe_git.py).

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
    args          checked by :func:`check_args` before anything else, with
                  the implementation's role ("api" or "runner"), so a caller
                  cannot override the options above: before the subcommand
                  only ``-c`` pairs from :data:`CALLER_CONFIG`; the
                  subcommand one of that role's table (:data:`API_OPTIONS`,
                  :data:`RUNNER_OPTIONS`), and after it only the options
                  listed there for it (an allowlist, so no ``-c``, ``-C``,
                  ``--git-dir``, ``--upload-pack`` or any abbreviation git
                  would expand to one); the runner's has no transport
    env_extra     only the names in :data:`ENV_EXTRA_ALLOWED`
                  (:func:`check_env_extra`); a credential arrives here and
                  nowhere else, never in ``args``
    result        whatever git exited with; a non-zero exit is the caller's to
                  judge (:func:`run_checked`), a timeout may raise

The implementation is injected (:func:`set_safe_git`), for one process role:
the API's (``install_factory_git(role="api")`` in the pipeline) or the server
runner's (``role="runner"`` in ``analyzer factory runner``). This build ships none:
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
from urllib.parse import quote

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

#: Global options every call that crosses the network carries: a redirect
#: would send the credential helper's answer to a host nobody checked.
NETWORK_ARGS: tuple[str, ...] = ("-c", "http.followRedirects=false")

#: The only ``-c`` values a caller may put before the subcommand.
CALLER_CONFIG: frozenset[str] = frozenset(
    value for flag, value in zip(CREDENTIAL_ARGS[::2], CREDENTIAL_ARGS[1::2], strict=True)
    if flag == "-c") | frozenset(NETWORK_ARGS[1::2])

_SHA_VALUE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class _Options:
    """What may follow one subcommand: flags taken as they are, options that
    take the next argument as their value (each value checked), and the
    separators after which every argument is an operand. ``verbs``, when
    given, are the only first operands it takes (``bundle verify``), and
    ``max_operands`` the most operands it takes in all."""

    def __init__(self, flags: Iterable[str] = (), valued: Mapping[str, re.Pattern[str]] | None = None,
                 separators: Iterable[str] = (), verbs: Iterable[str] | None = None,
                 max_operands: int | None = None) -> None:
        self.flags = frozenset(flags)
        self.valued: Mapping[str, re.Pattern[str]] = MappingProxyType(dict(valued or {}))
        self.separators = frozenset(separators)
        self.verbs = None if verbs is None else frozenset(verbs)
        self.max_operands = max_operands


#: The process roles factory git serves, each with its own table below: the
#: API (the pipeline: src/factory/clones.py and src/factory/patches.py) and the
#: server runner (src/factory/runner_work.py), which works next to an agent
#: and gets no network transport and no command that writes a file wherever an
#: operand says. The role is chosen when SafeGit is installed
#: (:func:`set_safe_git`, ``install_factory_git(role=...)``).
ROLES: tuple[str, ...] = ("api", "runner")
#: The role a check takes when neither the caller nor the installed SafeGit
#: names one: the runner's, which has no transport.
DEFAULT_ROLE = "runner"

# What both roles run, the same way.
_REV_PARSE = _Options(flags=("--verify", "--quiet"), separators=("--end-of-options",))
_WRITE_TREE = _Options()
_COMMIT_TREE = _Options(flags=("--no-gpg-sign",), valued={"-p": _SHA_VALUE, "-F": re.compile("-")},
                        separators=("--end-of-options",))

#: For each subcommand the API's factory git runs, exactly the options
#: src/factory/patches.py and src/factory/clones.py pass it. Nothing else is
#: accepted, so an option git would read as an abbreviation of one it knows
#: (``--upload-pa=``, ``--rece=``, ``--exe=``) is refused like any other
#: option nobody listed. An argument that does not start with ``-`` is an
#: operand; ``-`` alone is one where a subcommand reads standard input.
API_OPTIONS: Mapping[str, _Options] = MappingProxyType({
    # inspect(): --numstat --summary -z -; _apply_series(): --cached --whitespace=nowarn -
    "apply": _Options(flags=("--numstat", "--summary", "-z", "--cached", "--whitespace=nowarn",
                             "-")),
    # _apply_series(): read-tree --end-of-options <commit>, into a temporary index.
    "read-tree": _Options(separators=("--end-of-options",)),
    "write-tree": _WRITE_TREE,
    "commit-tree": _COMMIT_TREE,
    # _tree_changes(): -r -z --no-renames --raw; clones.diff_text(): -r -p
    # --no-ext-diff --no-textconv --no-color --no-renames, so no diff driver
    # or conversion program configured anywhere runs on the agent's files.
    "diff-tree": _Options(flags=("-r", "-z", "--no-renames", "--raw", "-p", "--no-ext-diff",
                                 "--no-textconv", "--no-color"),
                          separators=("--end-of-options",)),
    "cat-file": _Options(),
    "rev-parse": _REV_PARSE,
    "push": _Options(flags=("--porcelain", "--no-verify", "--recurse-submodules=no"),
                     separators=("--",)),
    # push_commits(): -- url ref; clones.default_branch(): --symref -- url HEAD.
    "ls-remote": _Options(flags=("--symref",), separators=("--",)),
    # clones.ensure_clone(): the factory's own bare clone, in the git
    # directory SafeGit is given (no directory operand).
    "init": _Options(flags=("--bare", "--quiet"), max_operands=0),
    # clones.fetch_base(): one branch into the task's base ref, no tags, no
    # submodules.
    "fetch": _Options(flags=("--no-tags", "--quiet", "--no-recurse-submodules"),
                      separators=("--",)),
    # clones.bundle(): `bundle create <file> <base ref>`, straight to the
    # run's file, never through memory; `bundle verify <file>`.
    "bundle": _Options(verbs=("create", "verify"), max_operands=3),
    # clones.mark_applied(): `update-ref <ref> <sha>`, the applied commit under
    # the task's own verify ref, so a VERIFY run's bundle can be made of it.
    "update-ref": _Options(max_operands=2),
})

#: For each subcommand the server runner's factory git runs, exactly the
#: options src/factory/runner_work.py passes it (design §15.2, §17.2): a git
#: directory of its own for each repository of a run, the base commit from the
#: bundle the API made (`bundle verify <file>`, `bundle unbundle <file>`: no
#: transport, so no `file://` in the protocol allowlist), the base checked out
#: into the tree (`read-tree --reset -u`), what the agent wrote taken into the
#: index (`add -A`) and the series of base..commit as `format-patch` prints
#: it, the shape src/factory/patches.py reads. Never `fetch`, `ls-remote`,
#: `push` or `bundle create`.
RUNNER_OPTIONS: Mapping[str, _Options] = MappingProxyType({
    # `init --quiet` in the git directory SafeGit is given, nothing else: no
    # directory operand that would make a repository somewhere else.
    "init": _Options(flags=("--quiet",), max_operands=0),
    # `bundle verify <file>` and `bundle unbundle <file>` only: never
    # `bundle create`, which writes a file wherever its operand says.
    "bundle": _Options(verbs=("verify", "unbundle"), max_operands=2),
    "rev-parse": _REV_PARSE,
    "read-tree": _Options(flags=("--reset", "-u"), separators=("--end-of-options",)),
    "add": _Options(flags=("-A",)),
    "write-tree": _WRITE_TREE,
    "commit-tree": _COMMIT_TREE,
    "format-patch": _Options(flags=("--stdout", "--binary", "--no-signature"),
                             separators=("--end-of-options",)),
})

OPTIONS_BY_ROLE: Mapping[str, Mapping[str, _Options]] = MappingProxyType({
    "api": API_OPTIONS, "runner": RUNNER_OPTIONS,
})
#: The API's table, by its earlier name.
SUBCOMMAND_OPTIONS: Mapping[str, _Options] = API_OPTIONS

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
    its arguments. Never ``git`` itself, never ``--git-dir``. An
    implementation calls :func:`check_args` and :func:`check_env_extra` before
    it does anything else.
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
#: The role given to :func:`set_safe_git` itself, if one was.
_role: str | None = None


def get_safe_git() -> SafeGit:
    return _current


def installed_role() -> str | None:
    """The installed SafeGit's role: the one given to :func:`set_safe_git`,
    else the SafeGit's own ``role``, else None (and None while nothing is
    installed)."""
    if isinstance(_current, _NotWired):
        return None
    if _role is not None:
        return _role
    own = getattr(_current, "role", None)
    return own if isinstance(own, str) else None


def _check_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"factory git's role is one of {', '.join(ROLES)}, not {role!r}")
    return role


def is_wired() -> bool:
    """Whether a SafeGit is installed (the default refuses every call)."""
    return not isinstance(_current, _NotWired)


def set_safe_git(git: SafeGit | None, *, role: str | None = None) -> SafeGit:
    """Install ``git`` for this process's ``role`` ("api" or "runner"; when
    not given, ``git.role`` if it has one); None puts the refusing default
    back. Returns the previous one, so a caller can restore it (its role
    comes back with it when it carries one)."""
    global _current, _role
    previous = _current
    if git is None:
        _current, _role = _NotWired(), None
        return previous
    if role is None and getattr(git, "role", None) is not None:
        _check_role(git.role)
    _role = _check_role(role) if role is not None else None
    _current = git
    return previous


def check_env_extra(env_extra: Mapping[str, str] | None) -> None:
    """Refuse a variable outside :data:`ENV_EXTRA_ALLOWED`. An implementation
    calls this before it builds the environment."""
    for name, value in (env_extra or {}).items():
        if name not in ENV_EXTRA_ALLOWED:
            raise ValueError(f"{name} is not a variable factory git may be given")
        if "\0" in value or "\n" in value:
            raise ValueError(f"{name} has a NUL or a newline in it")


def check_args(args: list[str], *, role: str | None = None) -> None:
    """Refuse ``args`` that would override what an implementation sets, or
    ask git for anything the factory does not do in ``role``'s process.

    Every implementation calls this first, before it builds argv, with its
    own role; without one, the installed SafeGit's, else
    :data:`DEFAULT_ROLE`. Before the subcommand: only ``-c <value>`` pairs
    with a value in :data:`CALLER_CONFIG` (the credential helper,
    :data:`NETWORK_ARGS`). The subcommand is one of the role's table
    (:data:`API_OPTIONS`, :data:`RUNNER_OPTIONS`), and after it every option
    is one listed there for that subcommand, until a listed separator. No NUL
    anywhere.
    """
    table = OPTIONS_BY_ROLE[_check_role(role or installed_role() or DEFAULT_ROLE)]
    if not isinstance(args, list | tuple) or not all(isinstance(a, str) for a in args):
        raise ValueError("git arguments are a list of strings")
    if any("\0" in a for a in args):
        raise ValueError("a git argument has a NUL in it")
    at = 0
    while at < len(args) and args[at].startswith("-"):
        if args[at] != "-c" or at + 1 >= len(args) or args[at + 1] not in CALLER_CONFIG:
            raise ValueError(f"{args[at]!r} before the subcommand is not an option a caller "
                             "may give factory git")
        at += 2
    if at >= len(args):
        raise ValueError("factory git needs a subcommand")
    sub = args[at]
    allowed = table.get(sub)
    if allowed is None:
        raise ValueError(f"{sub[:40]!r} is not a subcommand factory git runs here")
    rest = iter(args[at + 1:])
    operands = 0

    def operand(arg: str) -> None:
        nonlocal operands
        if operands == 0 and allowed.verbs is not None and arg not in allowed.verbs:
            raise ValueError(f"git {sub} {arg[:40]!r} is not what factory git runs")
        operands += 1
        if allowed.max_operands is not None and operands > allowed.max_operands:
            raise ValueError(f"git {sub} takes at most {allowed.max_operands} operand(s) here")

    for arg in rest:
        if arg in allowed.separators:
            for after in rest:
                operand(after)
            break
        if not arg.startswith("-"):
            operand(arg)
            continue
        if arg in allowed.flags:
            continue
        if (pattern := allowed.valued.get(arg)) is not None:
            value = next(rest, None)
            if value is None or not pattern.fullmatch(value):
                raise ValueError(f"{arg!r} of git {sub} needs a value of the form it is "
                                 "given by the factory")
            continue
        raise ValueError(f"{arg.split('=', 1)[0][:40]!r} is not an option factory git passes "
                         f"to {sub}")


def credential_env(username: str, token: str) -> dict[str, str]:
    """The variables :data:`CREDENTIAL_ARGS` reads."""
    return {"CELMIS_GIT_USER": username, "CELMIS_GIT_PW": token}


_URL_USERINFO = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)[^/@\s]+@")


def redact(text: str, secrets: Iterable[str | None] = ()) -> str:
    """``text`` without any of ``secrets`` (as given and percent-encoded) and
    without userinfo in a URL."""
    for secret in secrets:
        if secret:
            for form in dict.fromkeys((secret, quote(secret, safe=""))):
                text = text.replace(form, "***")
    return _URL_USERINFO.sub(r"\g<scheme>***@", text)


def stderr_tail(stderr: bytes | None, secrets: Iterable[str | None] = ()) -> str:
    """The end of git's stderr for an error message: redacted first, cut after,
    so the cut cannot leave half a secret that no longer matches."""
    text = redact((stderr or b"").decode("utf-8", "replace").strip(), secrets)
    return text[-_STDERR_TAIL:]


def run_checked(git: SafeGit, args: list[str], *, git_dir: Path, what: str,
                timeout: float, work_tree: Path | None = None,
                env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
                secrets: Iterable[str | None] = ()) -> bytes:
    """Run, and raise :class:`GitFailed` on a non-zero exit. Returns stdout."""
    proc = git.run(args, git_dir=git_dir, work_tree=work_tree, env_extra=env_extra,
                   input=input, timeout=timeout)
    if proc.returncode != 0:
        raise GitFailed(what, proc.returncode, stderr_tail(proc.stderr, secrets))
    return proc.stdout or b""


__all__ = [
    "API_OPTIONS",
    "CALLER_CONFIG",
    "CREDENTIAL_ARGS",
    "DEFAULT_ROLE",
    "ENV_EXTRA_ALLOWED",
    "NETWORK_ARGS",
    "NOT_WIRED",
    "OPTIONS_BY_ROLE",
    "REQUIRED_CONFIG",
    "REQUIRED_ENV",
    "ROLES",
    "RUNNER_OPTIONS",
    "SUBCOMMAND_OPTIONS",
    "GitCompleted",
    "GitFailed",
    "SafeGit",
    "check_args",
    "check_env_extra",
    "credential_env",
    "get_safe_git",
    "installed_role",
    "is_wired",
    "redact",
    "run_checked",
    "set_safe_git",
    "stderr_tail",
]
