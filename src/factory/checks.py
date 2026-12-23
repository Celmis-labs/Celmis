"""The checks of a VERIFY run, on the server runner's side (design §4.3, §9.3, D9).

The runner runs none of them itself: every command runs in the run's checks
container behind engine-host (src/factory/engine_container.py
``ContainerLauncher.open(checks=True)``), as the checks uid (not the engine's),
on the tree of the commit the API applied (the claim's bundle, unpacked by
src/factory/runner_work.py). In that order:

1. The install step, only when the tree's root has a ``requirements.txt`` or a
   ``package-lock.json``: the egress proxy joins the run's network, the
   install commands run with ``HTTP(S)_PROXY`` pointing at it (the proxy lets
   through the package registries of its allowlist and nothing else,
   deploy/egress-proxy/squid.conf), and the proxy leaves the network again. A
   run reopens it never (engine-host refuses).
2. Each of the claim's verify commands, in order, offline: ``sh -c`` in the
   tree, with what the install step put in ``.celmis-venv/bin`` and
   ``node_modules/.bin`` first on the PATH.

Each gives a :class:`~src.factory.protocol.CheckResult`: passed (exit 0) or
failed, its exit code and the end of what it printed. A command still running
at :data:`CHECK_SECONDS` is killed and failed. Once the run is asked to stop,
the commands not started yet are ``not_run``.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePath
from typing import Any, Protocol

from src.factory.protocol import CheckResult

#: The egress proxy as a checks container reaches it (engine-host's alias).
PROXY_URL = "http://factory-egress-proxy:3128"
PROXY_ENV: Mapping[str, str] = {
    name: PROXY_URL for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
                                 "npm_config_proxy", "npm_config_https_proxy")}
INSTALL_SECONDS = 900
CHECK_SECONDS = 900
#: Bytes of a command's output kept, from its end.
OUTPUT_TAIL = 8000
#: uv keeps its cache in the tree's copy, the same for the install step and
#: the checks, and never downloads a Python (the image's is the one there is).
#: Every command Celmis runs on the server (the install step, the checks, the
#: agent's commands in its sandbox) has the same environment: ``CI=true``, so
#: tools ask nothing and watch nothing, and ``CELMIS_RUN=1``, so a repository
#: can tell a Celmis run from its own CI (a test that needs what only the CI
#: has skips on it).
PATH_PREFIX = ('PATH="$PWD/.celmis-venv/bin:$PWD/node_modules/.bin:$PATH"; '
               'UV_CACHE_DIR="$PWD/.celmis-uv-cache"; UV_PYTHON_DOWNLOADS=never; '
               'CI=true; CELMIS_RUN=1; '
               'export PATH UV_CACHE_DIR UV_PYTHON_DOWNLOADS CI CELMIS_RUN; ')
#: A directory whose uv.lock asks for ``uv sync``: a plain name, nothing to quote.
_DIR_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


class ChecksLauncher(Protocol):
    def tree(self, workdir: Path) -> Any: ...

    async def set_egress(self, open_: bool) -> None: ...

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> Any: ...


#: How deep below the tree's root a project's lock file is looked for.
PROJECT_DEPTH = 2


def install_steps(tree: Path) -> list[str]:
    """The install commands the tree's lock files ask for: a ``uv sync
    --locked`` for each uv project (a uv.lock beside its pyproject.toml) and
    an ``npm ci`` for each package-lock.json, at the root or up to
    :data:`PROJECT_DEPTH` directories down (``editors/vscode``), and the
    root's requirements.txt, as the companion's prepare step looks for them."""
    steps = []
    for project in _projects(tree, _uv_project):
        steps.append("uv sync --locked" + ("" if project == "." else f" --directory {project}"))
    if _plain_file(tree / "requirements.txt"):
        steps.append("python3 -m venv .celmis-venv && .celmis-venv/bin/pip install "
                     "--no-input --disable-pip-version-check -r requirements.txt")
    for project in _projects(tree, lambda p: _plain_file(p / "package-lock.json")):
        steps.append("npm ci --no-audit --no-fund"
                     + ("" if project == "." else f" --prefix {project}"))
    return steps


def _projects(tree: Path, is_project: Callable[[Path], bool]) -> list[str]:
    """The tree's root (``.``) and its directories up to
    :data:`PROJECT_DEPTH` down that ``is_project``, as relative paths of
    plain names only (no dot directory, no node_modules, no link)."""
    found = ["."] if is_project(tree) else []
    level = [(tree, "")]
    for _ in range(PROJECT_DEPTH):
        below = []
        for path, rel in level:
            try:
                children = sorted(path.iterdir())
            except OSError:
                continue
            for child in children:
                if (_DIR_NAME.fullmatch(child.name) and child.name != "node_modules"
                        and child.is_dir() and not child.is_symlink()):
                    name = f"{rel}/{child.name}" if rel else child.name
                    below.append((child, name))
                    if is_project(child):
                        found.append(name)
        level = below
    return found


def _uv_project(path: Path) -> bool:
    return _plain_file(path / "uv.lock") and _plain_file(path / "pyproject.toml")


def _plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


#: The shell's exit codes for a program it cannot find (127) or cannot run (126).
NOT_THERE = frozenset({126, 127})


async def _run(launcher: ChecksLauncher, cwd: PurePath, kind: str, command: str,
               env: Mapping[str, str], timeout: float) -> CheckResult:
    proc = await launcher.start_terminal(["/bin/sh", "-c", PATH_PREFIX + command], env=env,
                                         cwd=cwd)
    tail = bytearray()

    async def pump(stream: asyncio.StreamReader | None) -> None:
        while stream is not None and (chunk := await stream.read(65536)):
            tail.extend(chunk)
            del tail[:-OUTPUT_TAIL]

    try:
        async with asyncio.timeout(timeout):
            await asyncio.gather(pump(proc.stdout), pump(proc.stderr))
            code = await proc.wait()
    except TimeoutError:
        await proc.kill()
        return CheckResult(kind=kind, command=command, outcome="failed",
                           output=_text(tail) + f"\n(stopped after {int(timeout)} s)")
    if code in NOT_THERE:
        # The shell could not find or run the program: the check says nothing
        # of the change, only that this place lacks the tool.
        return CheckResult(kind=kind, command=command, outcome="not_run", exit_code=code,
                           output=_text(tail) + "\n(the program is not installed where Celmis "
                           "runs the checks)")
    return CheckResult(kind=kind, command=command, outcome="passed" if code == 0 else "failed",
                       exit_code=code, output=_text(tail))


def _text(data: bytes) -> str:
    # Without NUL: the result and its evidence are stored as JSONB, which
    # refuses one, and the run's report would never be taken.
    return bytes(data).decode("utf-8", "replace").replace("\x00", "")


async def run_checks(launcher: ChecksLauncher, tree: Path, commands: Sequence[str], *,
                     stopped: Callable[[], bool] = lambda: False) -> list[CheckResult]:
    """The install step (when the tree asks for one), then each command."""
    cwd = launcher.tree(tree).root
    results: list[CheckResult] = []
    steps = install_steps(tree)
    if steps:
        await launcher.set_egress(True)
        try:
            for step in steps:
                if stopped():
                    break
                results.append(await _run(launcher, cwd, "install", step, PROXY_ENV,
                                          INSTALL_SECONDS))
        finally:
            # Closed before any check starts; if it cannot be, nothing runs.
            await launcher.set_egress(False)
    for command in commands:
        if stopped():
            results.append(CheckResult(kind="check", command=command, outcome="not_run"))
            continue
        results.append(await _run(launcher, cwd, "check", command, {}, CHECK_SECONDS))
    return results


__all__ = ["CHECK_SECONDS", "PROXY_ENV", "PROXY_URL", "install_steps", "run_checks"]
