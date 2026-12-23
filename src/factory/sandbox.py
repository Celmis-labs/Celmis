"""The commands an agent runs in a server IMPLEMENT run: a sandbox of their own.

The agent's container runs no command the agent asks for: its processes hold
the run's model key, and its network reaches the model forwarder. A command
(``terminal/create``) runs instead in the run's sandbox, a second engine-host
run made at the first command (``checks`` and ``sandbox``: the checks image
and uid, no forwarder, no key in any environment), in that order:

1. the agent's tree is copied out of its container and over the sandbox's,
   whose files are removed first, all but what installs put there
   (:data:`KEPT_DIRS`): the command sees the tree as the agent left it;
2. the command runs as ``argv``, never through a shell of the agent's, in the
   directory it named, with the environment the checks have
   (src/factory/checks.py ``PATH_PREFIX``: its PATH, ``CI=true`` and
   ``CELMIS_RUN=1``) and nothing of the agent's. Offline, but for an
   install command (:func:`is_install`: ``npm install``/``ci``, ``uv
   lock``/``sync``/``add`` with plain package names), for which the egress
   proxy joins the sandbox's network and leaves it again when it exits: it
   reaches the package registries of its allowlist
   (deploy/egress-proxy/squid.conf) and nothing else, and npm runs no
   package's install scripts then (:data:`INSTALL_ENV`): ``npm rebuild``
   runs them afterwards, offline;
3. after an install command, the manifests and lock files it changed
   (:data:`BROUGHT_BACK`, in the projects up to two directories down) are
   written into the agent's tree, and the output says which. Nothing else a
   command changes leaves the sandbox.

One command runs at a time. A command a kill did not stop within
:data:`~src.factory.acp_engine.KILL_GRACE` takes its sandbox with it: the next
command runs in a new one. A sandbox whose egress could not be closed runs
nothing more. The sandbox goes with the run (:meth:`SandboxedLauncher.close`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path, PurePath, PurePosixPath
from typing import Any, Protocol

from src.factory.acp_engine import KILL_GRACE, CommandAsk, CommandPolicy
from src.factory.checks import PATH_PREFIX, PROXY_ENV, _projects
from src.factory.engine_launch import EngineProcess, RunLauncher
from src.factory.engine_wire import ENGINE_WORKDIR

logger = logging.getLogger(__name__)

#: What installs put in the sandbox's tree, kept from one command to the next.
KEPT_DIRS = ("node_modules", ".venv", ".celmis-venv", ".celmis-uv-cache")
#: The files an install command may change in the agent's tree.
BROUGHT_BACK = ("package.json", "package-lock.json", "pyproject.toml", "uv.lock")
#: Removes the sandbox's files before the agent's tree is copied over them.
CLEAR = ("find . -mindepth 1 \\( " + " -o ".join(f"-name {d}" for d in KEPT_DIRS)
         + " \\) -prune -o \\( -type f -o -type l \\) -exec rm -f {} +")
#: An install command's environment: the proxy, and no package's lifecycle
#: script while the network is open.
INSTALL_ENV: Mapping[str, str] = {**PROXY_ENV, "npm_config_ignore_scripts": "true"}
#: Runs ``"$@"``, the command as the agent gave it, with stderr in stdout.
RUN = PATH_PREFIX + 'exec "$@" 2>&1'

_NPM_SPEC = re.compile(r"(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*(@[A-Za-z0-9.^~<>=*+-]+)?")
_PEP508 = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9._,-]+\])?"
                     r"((~=|===|==|!=|<=|>=|<|>)[A-Za-z0-9.*+!-]+"
                     r"(,(~=|===|==|!=|<=|>=|<|>)[A-Za-z0-9.*+!-]+)*)?")
_NPM_FLAGS = frozenset({"-D", "--save-dev", "-E", "--save-exact", "--no-audit", "--no-fund"})
_UV_SYNC_FLAGS = frozenset({"--locked", "--all-extras", "--dev"})


def sandbox_run_id(run_id: str) -> str:
    return f"{run_id}-sandbox"


def is_install(argv: Sequence[str]) -> bool:
    """An install command, the only kind that reaches the network: npm or uv
    with the registries' own package names (no URL, path or git spec)."""
    match list(argv):
        case ["npm", "ci", *flags]:
            return all(f in _NPM_FLAGS for f in flags)
        case ["npm", ("install" | "i"), *rest]:
            return all(a in _NPM_FLAGS or _NPM_SPEC.fullmatch(a) for a in rest)
        case ["uv", "lock"]:
            return True
        case ["uv", "sync", *flags]:
            return all(f in _UV_SYNC_FLAGS for f in flags)
        case ["uv", "add", *rest]:
            specs = [a for a in rest if a != "--dev"]
            return bool(specs) and all(_PEP508.fullmatch(a) for a in specs)
    return False


def sandbox_commands() -> CommandPolicy:
    """Every command of a stage that may write, since each runs in the sandbox."""

    def policy(ask: CommandAsk) -> bool:
        return not ask.read_only

    return policy


class SandboxLauncher(Protocol):
    """The sandbox's run, as engine-host holds it (ContainerLauncher)."""

    async def put_tree(self, worktree: Path) -> None: ...

    async def read_file(self, rel: PurePosixPath) -> bytes: ...

    async def set_egress(self, open_: bool) -> None: ...

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> EngineProcess: ...

    async def close(self) -> None: ...


class AgentLauncher(RunLauncher, Protocol):
    async def write_file(self, rel: PurePosixPath, data: bytes) -> None: ...


#: Makes the sandbox from the agent's tree, copied out into the given path.
SandboxFactory = Callable[[Path], Awaitable[SandboxLauncher]]


class SandboxError(OSError):
    """The sandbox cannot run the command (an OSError: the agent is told it
    could not start)."""


class SandboxedLauncher:
    """The agent's launcher, with its commands sent to the sandbox."""

    def __init__(self, agent: AgentLauncher, open_sandbox: SandboxFactory,
                 spool: Path) -> None:
        self.agent, self._open, self._spool = agent, open_sandbox, spool
        self._sandbox: SandboxLauncher | None = None
        self._lock = asyncio.Lock()
        self._broken: str | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    # Everything but the commands is the agent's container.
    def tree(self, workdir: Path) -> Any:
        return self.agent.tree(workdir)

    async def start_agent(self, argv: Sequence[str], *, env: Mapping[str, str],
                          cwd: PurePath) -> EngineProcess:
        return await self.agent.start_agent(argv, env=env, cwd=cwd)

    async def copy_out(self, dest: Path) -> Any:
        return await self.agent.copy_out(dest)

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> EngineProcess:
        """``env`` is the agent's, with its key: the sandbox gets none of it."""
        del env
        await self._lock.acquire()
        try:
            if self._broken is not None:
                raise SandboxError(self._broken)
            workdir = PurePosixPath(ENGINE_WORKDIR)
            if PurePosixPath(cwd) != workdir and workdir not in PurePosixPath(cwd).parents:
                raise SandboxError("the command's directory is outside the tree")
            install = is_install(argv)
            sandbox, before = await self._sync()
            if install:
                await sandbox.set_egress(True)
            try:
                inner = await sandbox.start_terminal(
                    ["/bin/sh", "-c", RUN, "sh", *argv],
                    env=INSTALL_ENV if install else {}, cwd=cwd)
            except BaseException:
                if install:
                    await self._close_egress(sandbox)
                raise
        except BaseException:
            self._lock.release()
            raise
        proc = _SandboxProcess(inner, self._stuck)
        task = asyncio.create_task(self._finish(proc, sandbox, install, before))
        proc.finisher = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return proc

    async def _stuck(self, proc: _SandboxProcess) -> None:
        """A command a kill did not stop: its sandbox goes, so the command
        ends and the next one runs in a new sandbox, not after it."""
        logger.warning("factory_sandbox_command_not_killed")
        sandbox, self._sandbox = self._sandbox, None
        proc.note = ("\n(the command did not stop when it was killed: Celmis removed the "
                     "sandbox, and the next command runs in a new one, so installs run "
                     "again)\n")
        if sandbox is not None:
            with contextlib.suppress(Exception):
                await sandbox.close()
        if proc.finisher is not None and not proc.finisher.done():
            proc.finisher.cancel()

    async def _sync(self) -> tuple[SandboxLauncher, dict[str, bytes]]:
        """The agent's tree over the sandbox's; what :data:`BROUGHT_BACK` held."""
        self._spool.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix="celmis-sandbox-", dir=self._spool) as tmp:
            tree = Path(tmp) / "tree"
            await self.agent.copy_out(tree)
            if self._sandbox is None:
                self._sandbox = await self._open(tree)
            else:
                await _wait(await self._sandbox.start_terminal(
                    ["/bin/sh", "-c", CLEAR], env={}, cwd=PurePosixPath(ENGINE_WORKDIR)))
                await self._sandbox.put_tree(tree)
            before = await asyncio.to_thread(_manifests, tree)
        return self._sandbox, before

    async def _close_egress(self, sandbox: SandboxLauncher) -> None:
        try:
            await sandbox.set_egress(False)
        except Exception as exc:  # noqa: BLE001 — the sandbox then runs nothing more
            self._broken = f"the sandbox's network could not be closed: {type(exc).__name__}"
            logger.warning("factory_sandbox_egress_not_closed err=%s", type(exc).__name__)

    async def _finish(self, proc: _SandboxProcess, sandbox: SandboxLauncher, install: bool,
                      before: dict[str, bytes]) -> None:
        note = ""
        try:
            await proc.pump()
            if install:
                await self._close_egress(sandbox)
                if self._broken is None:
                    note = await self._bring_back(sandbox, before)
        except Exception as exc:  # noqa: BLE001 — the command's end still reaches the agent
            note = f"\n(Celmis could not finish the command: {type(exc).__name__})\n"
        finally:
            proc.end(note or proc.note)
            self._lock.release()

    async def _bring_back(self, sandbox: SandboxLauncher, before: dict[str, bytes]) -> str:
        """The manifests and lock files the install changed, into the agent's tree."""
        changed = []
        for rel in sorted(set(before) | _candidates(before)):
            try:
                data = await sandbox.read_file(PurePosixPath(rel))
            except OSError:
                continue
            if before.get(rel) != data:
                await self.agent.write_file(PurePosixPath(rel), data)
                changed.append(rel)
        if not changed:
            return ""
        return ("\n(Celmis copied these files from the sandbox into your tree: "
                + ", ".join(changed) + ")\n")

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        try:
            if self._sandbox is not None:
                await self._sandbox.close()
        finally:
            await self.agent.close()


def _manifests(tree: Path) -> dict[str, bytes]:
    """The :data:`BROUGHT_BACK` files of the tree's projects, by relative path."""
    found = {}
    for project in _projects(tree, lambda p: any((p / n).is_file() for n in BROUGHT_BACK)):
        for name in BROUGHT_BACK:
            path = tree / project / name
            if path.is_file() and not path.is_symlink():
                found[str(PurePosixPath(project) / name)] = path.read_bytes()
    return found


def _candidates(before: Mapping[str, bytes]) -> set[str]:
    """The lock files an install may have made beside a project's manifest."""
    made = set()
    for rel in before:
        path = PurePosixPath(rel)
        if path.name == "package.json":
            made.add(str(path.parent / "package-lock.json"))
        elif path.name == "pyproject.toml":
            made.add(str(path.parent / "uv.lock"))
    return made


async def _wait(proc: EngineProcess) -> int:
    async def drain(stream: Any) -> None:
        while stream is not None and await stream.read(65536):
            pass

    await asyncio.gather(drain(proc.stdout), drain(proc.stderr))
    return await proc.wait()


class _SandboxProcess:
    """A command in the sandbox, as the agent's terminal sees it: its output,
    then what Celmis did after it; its exit once that is done."""

    def __init__(self, inner: EngineProcess,
                 on_stuck: Callable[[_SandboxProcess], Awaitable[None]] | None = None) -> None:
        self._inner, self._on_stuck = inner, on_stuck
        self._stdout = asyncio.StreamReader()
        self._code: int | None = None
        self._done = asyncio.Event()
        #: The task that pumps it and then frees the sandbox.
        self.finisher: asyncio.Task[None] | None = None
        #: What the agent is told when a kill did not stop it.
        self.note = ""

    async def pump(self) -> None:
        stdout = self._inner.stdout
        while stdout is not None and (chunk := await stdout.read(65536)):
            self._stdout.feed_data(chunk)
        self._code = await self._inner.wait()

    def end(self, note: str) -> None:
        if note:
            self._stdout.feed_data(note.encode())
        self._stdout.feed_eof()
        if self._code is None:
            self._code = -9
        self._done.set()

    @property
    def stdin(self) -> None:
        return None

    @property
    def stdout(self) -> asyncio.StreamReader:
        return self._stdout

    @property
    def stderr(self) -> None:
        return None

    @property
    def pid(self) -> None:
        return None

    @property
    def returncode(self) -> int | None:
        return self._code if self._done.is_set() else None

    async def wait(self) -> int:
        await self._done.wait()
        assert self._code is not None
        return self._code

    async def terminate(self) -> None:
        await self._inner.terminate()

    async def kill(self) -> None:
        with contextlib.suppress(Exception):
            await self._inner.kill()
        if self._on_stuck is None or self._done.is_set():
            return
        try:
            await asyncio.wait_for(asyncio.shield(self._done.wait()), KILL_GRACE)
        except TimeoutError:
            await self._on_stuck(self)


__all__ = ["BROUGHT_BACK", "KEPT_DIRS", "SandboxFactory", "SandboxedLauncher", "is_install",
           "sandbox_commands", "sandbox_run_id"]
