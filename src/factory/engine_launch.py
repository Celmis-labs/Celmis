"""Where an ACP engine's programs run: the launcher seam (design §17.3 item 2).

An ACP engine asks for three things that touch the world: its own agent
program started with a given environment, ``fs/*`` reads and writes in the
working tree, and ``terminal/create`` commands. :class:`EngineLauncher` is the
one place each of them is carried out, so the boundary is where the launcher
puts them and never a choice made in :mod:`src.factory.acp_engine`.

Two launchers:

:class:`LocalLauncher` (the default)
    The agent and its commands are local processes, each in its own process
    group, with exactly the environment given; files are read and written in
    the working tree on this machine, component by component without following
    a symlink. This is the developer's machine (mode (a)) and the tests.
:class:`src.factory.engine_container.ContainerLauncher`
    Server mode: the agent, its commands and its files live in a per-run
    engine container behind ``engine-host``; nothing of them runs or is
    written in the runner's process.

A process from a launcher is an :class:`EngineProcess`: byte streams, a
``wait``, and ``terminate``/``kill`` that reach everything it started (its
process group here, its process group inside the container there).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePath, PurePosixPath
from typing import Any, Protocol, runtime_checkable

from src.factory.acp import INVALID_PARAMS, RpcRefusal

#: Largest file served to ``fs/read_text_file``.
MAX_READ_BYTES = 4 * 1024 * 1024
#: Largest content accepted by ``fs/write_text_file``.
MAX_WRITE_BYTES = 4 * 1024 * 1024


# ─── the contract ────────────────────────────────────────────────────


@runtime_checkable
class ByteWriter(Protocol):
    """An engine program's stdin, as :class:`asyncio.StreamWriter` has it."""

    def write(self, data: bytes) -> None: ...

    async def drain(self) -> None: ...

    def close(self) -> None: ...

    def is_closing(self) -> bool: ...


@runtime_checkable
class ByteReader(Protocol):
    async def read(self, n: int = -1) -> bytes: ...


@runtime_checkable
class EngineProcess(Protocol):
    """One program a launcher started."""

    @property
    def stdin(self) -> ByteWriter | None: ...

    @property
    def stdout(self) -> ByteReader | None: ...

    @property
    def stderr(self) -> ByteReader | None: ...

    @property
    def pid(self) -> int | None:
        """The process (and group) id where it runs; None when not known."""
        ...

    @property
    def returncode(self) -> int | None: ...

    async def wait(self) -> int: ...

    async def terminate(self) -> None:
        """SIGTERM to its process group."""
        ...

    async def kill(self) -> None:
        """SIGKILL to its process group, also after it exited: whatever it
        left running goes too."""
        ...


@runtime_checkable
class EngineTree(Protocol):
    """The working tree as the agent names it, held to its root."""

    #: The tree's root as the agent sees it: its ``cwd`` and ``session/new`` cwd.
    root: PurePath

    def locate(self, raw: Any) -> PurePosixPath:
        """The path relative to the root, or :class:`RpcRefusal`."""
        ...

    def inside(self, raw: Any) -> bool: ...

    async def read_text(self, rel: PurePosixPath, line: int | None, limit: int | None) -> str: ...

    async def write_text(self, rel: PurePosixPath, content: str) -> None: ...


@runtime_checkable
class EngineLauncher(Protocol):
    def tree(self, workdir: Path) -> EngineTree:
        """The tree the agent works in; ``workdir`` is the runner's own copy."""
        ...

    async def start_agent(self, argv: Sequence[str], *, env: Mapping[str, str],
                          cwd: PurePath) -> EngineProcess:
        """Start the agent with ``env`` as its environment: stdin, stdout and
        stderr are pipes."""
        ...

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> EngineProcess:
        """Start a command the agent asked for: no stdin, stderr merged into
        stdout."""
        ...


@runtime_checkable
class RunLauncher(EngineLauncher, Protocol):
    """One run's launcher, as the server runner holds it: an
    :class:`EngineLauncher` that also hands back the tree the agent left and
    removes everything it made. :class:`src.factory.engine_container.ContainerLauncher`
    is the one the runner uses (design §17.3); there is no local one in
    production."""

    async def copy_out(self, dest: Path) -> Any:
        """Unpack the tree the agent left into ``dest`` (new or empty),
        refusing every member that would leave it. The patch is built from
        ``dest``, never from the tree the agent was given."""
        ...

    async def close(self) -> None:
        """Remove what the run's launcher made (container, network, volume).
        Idempotent; nothing starts after it."""
        ...


# ─── shared path rules ───────────────────────────────────────────────


def check_raw_path(raw: Any) -> PurePath:
    """The rules every tree applies before resolving anything: a non-empty
    string, no NUL, no ``..`` anywhere (even where it would land back inside)."""
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise RpcRefusal("not a path", INVALID_PARAMS)
    path = PurePosixPath(raw)
    if ".." in path.parts:
        raise RpcRefusal("refused: a path with '..'")
    return path


def check_writable(rel: PurePath) -> None:
    if not rel.parts:
        raise RpcRefusal("refused: a directory")
    if ".git" in rel.parts:
        raise RpcRefusal("refused: nothing is written under .git")


def slice_lines(text: str, line: int | None, limit: int | None) -> str:
    if line is None and limit is None:
        return text
    lines = text.splitlines(keepends=True)
    start = max((line or 1) - 1, 0)
    end = start + limit if limit is not None else None
    return "".join(lines[start:end])


# ─── local ───────────────────────────────────────────────────────────


class LocalTree:
    """Paths the agent names, held to the working tree on this machine."""

    def __init__(self, workdir: Path) -> None:
        self.root: Path = Path(os.path.realpath(workdir))

    def locate(self, raw: Any) -> PurePosixPath:
        path = Path(check_raw_path(raw))
        if not path.is_absolute():
            path = self.root / path
        real = Path(os.path.realpath(path))
        if real != self.root and not real.is_relative_to(self.root):
            raise RpcRefusal("refused: outside the working tree")
        return PurePosixPath(*real.relative_to(self.root).parts)

    def inside(self, raw: Any) -> bool:
        try:
            self.locate(raw)
        except RpcRefusal:
            return False
        return True

    def open(self, rel: PurePath, *, write: bool) -> int:
        """Open ``rel`` from the tree's own directory, one component at a time,
        following no symlink. Returns a file descriptor."""
        parts = rel.parts
        if not parts:
            raise RpcRefusal("refused: a directory")
        if write:
            check_writable(rel)
        dirflags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        dfd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            for name in parts[:-1]:
                try:
                    nfd = os.open(name, dirflags, dir_fd=dfd)
                except FileNotFoundError:
                    if not write:
                        raise
                    os.mkdir(name, 0o755, dir_fd=dfd)
                    nfd = os.open(name, dirflags, dir_fd=dfd)
                os.close(dfd)
                dfd = nfd
            flags = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            flags |= (os.O_WRONLY | os.O_CREAT) if write else os.O_RDONLY
            fd = os.open(parts[-1], flags, 0o644, dir_fd=dfd)
        except OSError as exc:
            if isinstance(exc, FileNotFoundError):
                raise RpcRefusal("no such file", INVALID_PARAMS) from exc
            raise RpcRefusal("refused: not a plain path inside the working tree") from exc
        finally:
            os.close(dfd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            os.close(fd)
            raise RpcRefusal("refused: not a regular file with a single link")
        os.set_blocking(fd, True)
        return fd

    def read(self, rel: PurePath, line: int | None, limit: int | None) -> str:
        fd = self.open(rel, write=False)
        with os.fdopen(fd, "rb") as fh:
            if os.fstat(fh.fileno()).st_size > MAX_READ_BYTES:
                raise RpcRefusal(f"refused: larger than {MAX_READ_BYTES} bytes")
            text = fh.read(MAX_READ_BYTES + 1).decode("utf-8", "replace")
        return slice_lines(text, line, limit)

    def write(self, rel: PurePath, content: str) -> None:
        data = content.encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise RpcRefusal(f"refused: larger than {MAX_WRITE_BYTES} bytes")
        fd = self.open(rel, write=True)
        with os.fdopen(fd, "wb") as fh:
            fh.truncate(0)
            fh.write(data)

    async def read_text(self, rel: PurePosixPath, line: int | None, limit: int | None) -> str:
        return await asyncio.to_thread(self.read, rel, line, limit)

    async def write_text(self, rel: PurePosixPath, content: str) -> None:
        await asyncio.to_thread(self.write, rel, content)


class LocalProcess:
    """A local program in its own process group."""

    def __init__(self, proc: asyncio.subprocess.Process) -> None:
        self._proc = proc

    @property
    def stdin(self) -> asyncio.StreamWriter | None:
        return self._proc.stdin

    @property
    def stdout(self) -> asyncio.StreamReader | None:
        return self._proc.stdout

    @property
    def stderr(self) -> asyncio.StreamReader | None:
        return self._proc.stderr

    @property
    def pid(self) -> int:
        return self._proc.pid

    @property
    def returncode(self) -> int | None:
        return self._proc.returncode

    async def wait(self) -> int:
        return await self._proc.wait()

    async def terminate(self) -> None:
        _signal_group(self._proc.pid, signal.SIGTERM)

    async def kill(self) -> None:
        _signal_group(self._proc.pid, signal.SIGKILL)


class LocalLauncher:
    """The agent and its commands as local processes (mode (a), tests)."""

    def tree(self, workdir: Path) -> LocalTree:
        return LocalTree(workdir)

    async def start_agent(self, argv: Sequence[str], *, env: Mapping[str, str],
                          cwd: PurePath) -> LocalProcess:
        """``argv[0]`` is looked up on the ``PATH`` in ``env``, not the runner's."""
        proc = await asyncio.create_subprocess_exec(
            *argv, env={str(k): str(v) for k, v in env.items()}, cwd=str(cwd),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # Its own group: stopping it stops what it started, too.
            start_new_session=True,
        )
        return LocalProcess(proc)

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> LocalProcess:
        proc = await asyncio.create_subprocess_exec(
            *argv, env={str(k): str(v) for k, v in env.items()}, cwd=str(cwd),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        return LocalProcess(proc)


def _signal_group(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


__all__ = [
    "MAX_READ_BYTES",
    "MAX_WRITE_BYTES",
    "ByteReader",
    "ByteWriter",
    "EngineLauncher",
    "EngineProcess",
    "EngineTree",
    "LocalLauncher",
    "LocalProcess",
    "LocalTree",
    "RunLauncher",
    "check_raw_path",
    "check_writable",
    "slice_lines",
]
