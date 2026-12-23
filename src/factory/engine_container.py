"""The runner's side of the engine container (design §17.3, server mode).

:class:`ContainerLauncher` is an :class:`~src.factory.engine_launch.EngineLauncher`
whose agent, ``fs/*`` reads and writes and ``terminal/create`` commands all
happen in the run's own engine container, behind ``engine-host``. The runner
never gets the Docker socket and runs none of the agent's programs: it talks
HTTP to engine-host with a shared secret and the run's lease.

How the runner uses it, per run::

    client = EngineHostClient.from_env(os.environ)
    await client.health()                     # at start: no engine-host, no runner
    launcher = await ContainerLauncher.open(
        client, run_id=claim.run_id, lease=claim.lease, worktree=workdir,
        deadline_seconds=claim.deadline_seconds, spool_dir=run_dir / "spool")
    try:
        engine = AcpEngine(spec, launcher=launcher, ...)
        session = await engine.start(EngineStart(claim=claim, workdir=workdir, env=env))
        ...                                   # events, answers, stop
        report = await launcher.copy_out(new_dir)   # the tree the agent left
    finally:
        await launcher.close()                # container, network, volume: gone

``workdir`` stays the runner's own copy (its git directory is never copied);
the agent sees the copy in its container at :data:`ENGINE_WORKDIR`.
:meth:`ContainerLauncher.copy_out` unpacks what the agent left into a NEW
directory, refusing every member that would leave it
(:func:`src.factory.worktree_tar.extract_worktree`); the patch is built from
that directory, through SafeGit, like any other untrusted output (§17.2).

Configuration (environment of the runner):

``CELMIS_ENGINE_HOST_URL``          engine-host's address (default ``http://engine-host:8910``)
``CELMIS_ENGINE_HOST_SECRET_FILE``  the shared secret's file (default
                                    ``/workspace/engine-host/secret``)

Inside the container ``HOME``, ``PATH``, ``TMPDIR``, ``CLAUDE_CONFIG_DIR`` and
the ``XDG_*`` directories are the image's: engine-host drops those names from
the environment it is given (the runner's paths mean nothing there, and a path
into the run volume would put the engine's own state into the patch).

Starts no program and opens no file of the agent's.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import tempfile
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path, PurePath, PurePosixPath
from typing import IO, Any

import httpx

from src.factory.acp import INVALID_PARAMS, RpcRefusal
from src.factory.engine_launch import (
    MAX_READ_BYTES,
    MAX_WRITE_BYTES,
    check_raw_path,
    check_writable,
    slice_lines,
)
from src.factory.engine_wire import (
    ENGINE_WORKDIR,
    EXIT,
    LEASE_HEADER,
    RUN_ID,
    STDERR,
    STDOUT,
    FrameError,
    FrameReader,
    egress_path,
    exec_output_path,
    exec_signal_path,
    exec_stdin_close_path,
    exec_stdin_path,
    execs_path,
    file_path,
    health_path,
    run_path,
    runs_path,
    tree_path,
)
from src.factory.worktree_tar import (
    MAX_TREE_BYTES,
    ExtractReport,
    UnsafeArchive,
    extract_worktree,
    max_archive_bytes,
    pack_worktree,
)

DEFAULT_URL = "http://engine-host:8910"
DEFAULT_SECRET_FILE = "/workspace/engine-host/secret"
#: Exit code reported when engine-host's stream ended without saying how the
#: program did (read as killed: ``exit_status`` names SIGKILL).
LOST = -9


class EngineHostError(OSError):
    """engine-host refused or failed a request. An OSError, so a terminal that
    cannot start is refused to the agent like a local one that cannot."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


# ─── the HTTP client ─────────────────────────────────────────────────


class EngineHostClient:
    """engine-host's API, authenticated by the shared secret."""

    def __init__(self, base_url: str, secret: str, *,
                 transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 120.0) -> None:
        if not secret:
            raise ValueError("engine-host's shared secret is empty")
        self._http = httpx.AsyncClient(
            base_url=base_url, transport=transport,
            timeout=httpx.Timeout(timeout, read=None),
            headers={"authorization": f"Bearer {secret}"},
            follow_redirects=False)

    @classmethod
    def from_env(cls, environ: Mapping[str, str], **kwargs: Any) -> EngineHostClient:
        url = environ.get("CELMIS_ENGINE_HOST_URL") or DEFAULT_URL
        secret_file = Path(environ.get("CELMIS_ENGINE_HOST_SECRET_FILE") or DEFAULT_SECRET_FILE)
        secret = secret_file.read_text(encoding="utf-8").strip()
        return cls(url, secret, **kwargs)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, url: str, *, lease: str | None, **kwargs: Any
                    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if lease is not None:
            headers[LEASE_HEADER] = lease
        try:
            response = await self._http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise EngineHostError(f"engine-host unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise EngineHostError(_detail(response), response.status_code)
        return response

    async def health(self) -> dict[str, Any]:
        """engine-host's own answer that it is up and reaches Docker; raises
        :class:`EngineHostError` when it is not (or the secret is wrong)."""
        r = await self._call("GET", health_path(), lease=None)
        try:
            data = r.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise EngineHostError("engine-host answered its health check without ok")
        return data

    async def create_run(self, run_id: str, lease: str, deadline_seconds: int, *,
                         checks: bool = False, sandbox: bool = False) -> dict[str, Any]:
        body: dict[str, Any] = {"run_id": run_id, "lease": lease,
                                "deadline_seconds": int(deadline_seconds)}
        if checks or sandbox:
            body["checks"] = True
        if sandbox:
            body["sandbox"] = True
        r = await self._call("POST", runs_path(), lease=None, json=body)
        return r.json()

    async def set_egress(self, run_id: str, lease: str, open_: bool) -> None:
        await self._call("PUT", egress_path(run_id), lease=lease, json={"open": open_})

    async def destroy_run(self, run_id: str, lease: str) -> None:
        await self._call("DELETE", run_path(run_id), lease=lease)

    async def put_tree(self, run_id: str, lease: str, tar: Path) -> dict[str, Any]:
        async def body() -> AsyncIterator[bytes]:
            with tar.open("rb") as fh:
                while chunk := await asyncio.to_thread(fh.read, 1024 * 1024):
                    yield chunk
        r = await self._call("PUT", tree_path(run_id), lease=lease, content=body(),
                             headers={"content-type": "application/x-tar"})
        return r.json()

    async def get_tree(self, run_id: str, lease: str, out: IO[bytes], *,
                       max_bytes: int = max_archive_bytes()) -> None:
        """The run volume's tar into ``out``. Past ``max_bytes`` (what a tree
        within the limits takes as a tar) it stops reading and raises
        :class:`~src.factory.worktree_tar.UnsafeArchive`: a sparse file in the
        volume would otherwise fill the runner's disk with its zeros."""
        try:
            async with self._http.stream("GET", tree_path(run_id),
                                         headers={LEASE_HEADER: lease}) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise EngineHostError(_detail(response), response.status_code)
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise UnsafeArchive(f"the run's tree is larger than {max_bytes} bytes "
                                            "as a tar")
                    await asyncio.to_thread(out.write, chunk)
        except httpx.HTTPError as exc:
            raise EngineHostError(f"engine-host unreachable: {type(exc).__name__}") from exc

    async def read_file(self, run_id: str, lease: str, rel: PurePosixPath) -> bytes:
        r = await self._call("GET", file_path(run_id), lease=lease, params={"path": str(rel)})
        return r.content

    async def write_file(self, run_id: str, lease: str, rel: PurePosixPath, data: bytes) -> None:
        await self._call("PUT", file_path(run_id), lease=lease, params={"path": str(rel)},
                         content=data, headers={"content-type": "application/octet-stream"})

    async def start_exec(self, run_id: str, lease: str, argv: Sequence[str],
                         env: Mapping[str, str], cwd: str, *, stdin: bool) -> str:
        r = await self._call("POST", execs_path(run_id), lease=lease, json={
            "argv": list(argv), "env": dict(env), "cwd": cwd, "stdin": stdin})
        return str(r.json()["exec_id"])

    @contextlib.asynccontextmanager
    async def output(self, run_id: str, lease: str, exec_id: str
                     ) -> AsyncIterator[AsyncIterator[bytes]]:
        try:
            async with self._http.stream("GET", exec_output_path(run_id, exec_id),
                                         headers={LEASE_HEADER: lease}) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise EngineHostError(_detail(response), response.status_code)
                yield response.aiter_bytes()
        except httpx.HTTPError as exc:
            raise EngineHostError(f"engine-host stream broke: {type(exc).__name__}") from exc

    async def write_stdin(self, run_id: str, lease: str, exec_id: str, data: bytes) -> None:
        await self._call("POST", exec_stdin_path(run_id, exec_id), lease=lease, content=data,
                         headers={"content-type": "application/octet-stream"})

    async def close_stdin(self, run_id: str, lease: str, exec_id: str) -> None:
        await self._call("POST", exec_stdin_close_path(run_id, exec_id), lease=lease)

    async def signal(self, run_id: str, lease: str, exec_id: str, sig: str) -> None:
        await self._call("POST", exec_signal_path(run_id, exec_id), lease=lease,
                         json={"signal": sig})


def _detail(response: httpx.Response) -> str:
    """What engine-host said, for a log line or the run's row. A validation
    error is told by where and why only: what was sent (a lease, a key in an
    exec's environment) is never repeated, whatever the answer carries."""
    try:
        data = response.json()
    except (ValueError, json.JSONDecodeError):
        return f"engine-host answered {response.status_code}"
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, list):
        parts = []
        for item in detail[:10]:
            if isinstance(item, dict):
                loc = ".".join(str(x) for x in item.get("loc") or ())
                parts.append(f"{loc[:100]}: {str(item.get('msg', ''))[:200]}")
        detail = "; ".join(parts) or "a refused request"
    return f"engine-host answered {response.status_code}: {str(detail)[:500]}"


# ─── a program in the container ──────────────────────────────────────


class _RemoteStdin:
    """The agent's stdin: what is written goes to engine-host in order."""

    def __init__(self, proc: ContainerProcess) -> None:
        self._proc = proc
        self._pending: list[bytes] = []
        self._lock = asyncio.Lock()
        self._closing = False
        self._close_task: asyncio.Task[None] | None = None

    def write(self, data: bytes) -> None:
        if self._closing:
            raise ConnectionResetError("the agent's stdin is closed")
        self._pending.append(bytes(data))

    async def drain(self) -> None:
        async with self._lock:
            if not self._pending:
                return
            data, self._pending = b"".join(self._pending), []
            try:
                await self._proc._client.write_stdin(self._proc._run, self._proc._lease,
                                                     self._proc.exec_id, data)
            except EngineHostError as exc:
                self._closing = True
                raise ConnectionResetError(str(exc)) from exc

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._close_task = asyncio.ensure_future(self._close())

    async def _close(self) -> None:
        async with self._lock:
            with contextlib.suppress(EngineHostError):
                await self._proc._client.close_stdin(self._proc._run, self._proc._lease,
                                                     self._proc.exec_id)

    def is_closing(self) -> bool:
        return self._closing


class ContainerProcess:
    """A program engine-host started in the run's container."""

    def __init__(self, client: EngineHostClient, run_id: str, lease: str, exec_id: str, *,
                 stdin: bool) -> None:
        self._client, self._run, self._lease = client, run_id, lease
        self.exec_id = exec_id
        self._stdin = _RemoteStdin(self) if stdin else None
        self._stdout = asyncio.StreamReader()
        self._stderr = asyncio.StreamReader()
        self._returncode: int | None = None
        self._exited = asyncio.Event()
        self._pump = asyncio.create_task(self._read(), name=f"engine-exec-{exec_id}")

    @property
    def stdin(self) -> _RemoteStdin | None:
        return self._stdin

    @property
    def stdout(self) -> asyncio.StreamReader:
        return self._stdout

    @property
    def stderr(self) -> asyncio.StreamReader:
        return self._stderr

    @property
    def pid(self) -> None:
        return None

    @property
    def returncode(self) -> int | None:
        return self._returncode

    async def _read(self) -> None:
        code: int | None = LOST
        reader = FrameReader(kinds=frozenset({STDOUT, STDERR, EXIT}))
        try:
            async with self._client.output(self._run, self._lease, self.exec_id) as chunks:
                done = False
                async for chunk in chunks:
                    for frame in reader.feed(chunk):
                        if frame.kind == STDOUT:
                            self._stdout.feed_data(frame.payload)
                        elif frame.kind == STDERR:
                            self._stderr.feed_data(frame.payload)
                        else:
                            exit_code = frame.exit_code()
                            code = LOST if exit_code is None else exit_code
                            done = True
                    if done:
                        break
        except (EngineHostError, FrameError, ValueError):
            code = LOST
        finally:
            self._stdout.feed_eof()
            self._stderr.feed_eof()
            self._returncode = code
            self._exited.set()

    async def wait(self) -> int:
        await self._exited.wait()
        assert self._returncode is not None
        return self._returncode

    async def _signal(self, sig: str) -> None:
        with contextlib.suppress(EngineHostError):
            await self._client.signal(self._run, self._lease, self.exec_id, sig)

    async def terminate(self) -> None:
        await self._signal("TERM")

    async def kill(self) -> None:
        await self._signal("KILL")

    async def aclose(self) -> None:
        if not self._pump.done():
            self._pump.cancel()
            with contextlib.suppress(BaseException):
                await self._pump


# ─── the tree in the container ───────────────────────────────────────


class RemoteTree:
    """The run volume as the agent names it, held to :data:`ENGINE_WORKDIR`
    lexically; reads and writes happen in the container."""

    def __init__(self, launcher: ContainerLauncher) -> None:
        self._launcher = launcher
        self.root: PurePosixPath = PurePosixPath(ENGINE_WORKDIR)

    def locate(self, raw: Any) -> PurePosixPath:
        path = PurePosixPath(check_raw_path(raw))
        if not path.is_absolute():
            path = self.root / path
        if path != self.root and not path.is_relative_to(self.root):
            raise RpcRefusal("refused: outside the working tree")
        return path.relative_to(self.root)

    def inside(self, raw: Any) -> bool:
        try:
            self.locate(raw)
        except RpcRefusal:
            return False
        return True

    async def read_text(self, rel: PurePosixPath, line: int | None, limit: int | None) -> str:
        if not rel.parts:
            raise RpcRefusal("refused: a directory")
        try:
            data = await self._launcher._client.read_file(
                self._launcher.run_id, self._launcher._lease, rel)
        except EngineHostError as exc:
            if exc.status == 404:
                raise RpcRefusal("no such file", INVALID_PARAMS) from exc
            raise RpcRefusal("refused: not a regular file inside the working tree") from exc
        if len(data) > MAX_READ_BYTES:
            raise RpcRefusal(f"refused: larger than {MAX_READ_BYTES} bytes")
        return slice_lines(data.decode("utf-8", "replace"), line, limit)

    async def write_text(self, rel: PurePosixPath, content: str) -> None:
        check_writable(rel)
        data = content.encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise RpcRefusal(f"refused: larger than {MAX_WRITE_BYTES} bytes")
        try:
            await self._launcher._client.write_file(
                self._launcher.run_id, self._launcher._lease, rel, data)
        except EngineHostError as exc:
            raise RpcRefusal("refused: not a plain path inside the working tree") from exc


# ─── the launcher ────────────────────────────────────────────────────


class ContainerLauncher:
    """One run's engine container, through engine-host."""

    def __init__(self, client: EngineHostClient, *, run_id: str, lease: str,
                 spool_dir: Path | None = None) -> None:
        if not RUN_ID.match(run_id):
            raise ValueError(f"not a run id engine-host takes: {run_id[:80]!r}")
        self._client = client
        self.run_id = run_id
        self._lease = lease
        #: Where a tree's tar is spooled on its way in and out. The runner
        #: passes a directory on its work volume: its ``/tmp`` is a small
        #: tmpfs, and a tree near the limit would not fit there.
        self._spool_dir = spool_dir
        self._procs: list[ContainerProcess] = []
        self._closed = False
        self._removed = False

    @classmethod
    async def open(cls, client: EngineHostClient, *, run_id: str, lease: str, worktree: Path,
                   deadline_seconds: int, spool_dir: Path | None = None,
                   checks: bool = False, sandbox: bool = False) -> ContainerLauncher:
        """Create the run's container and copy ``worktree`` (not its git
        directory) into its volume. On failure nothing is left behind. With
        ``checks``, a checks run's: offline but for its install step
        (:meth:`set_egress`), under a uid that is not the engine's. With
        ``sandbox``, the same, for an agent's commands (src/factory/sandbox.py):
        its egress opens for each install command.

        A run handed out again after the runner restarted finds the container
        its first delivery made (409): that one is removed with the same
        lease and the container is made once more, once. Under another lease
        the removal is refused, and the run fails here; engine-host removes
        the old container at its deadline."""
        launcher = cls(client, run_id=run_id, lease=lease, spool_dir=spool_dir)
        try:
            await client.create_run(run_id, lease, deadline_seconds, checks=checks,
                                    sandbox=sandbox)
        except EngineHostError as exc:
            if exc.status != 409:
                raise
            try:
                await client.destroy_run(run_id, lease)
            except EngineHostError:
                raise exc from None
            await client.create_run(run_id, lease, deadline_seconds, checks=checks,
                                    sandbox=sandbox)
        try:
            await launcher.put_tree(worktree)
        except BaseException:
            await launcher.close()
            raise
        return launcher

    async def put_tree(self, worktree: Path) -> None:
        """Copy ``worktree`` (not its git directory) into the run volume, over
        what is there."""
        if self._spool_dir is not None:
            self._spool_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix="celmis-engine-in-", dir=self._spool_dir) as tmp:
            tar = Path(tmp) / "tree.tar"
            with tar.open("wb") as fh:
                await asyncio.to_thread(pack_worktree, worktree, fh)
            await self._client.put_tree(self.run_id, self._lease, tar)

    async def read_file(self, rel: PurePosixPath) -> bytes:
        """One file of the run volume, ``rel`` below its root."""
        return await self._client.read_file(self.run_id, self._lease, rel)

    async def write_file(self, rel: PurePosixPath, data: bytes) -> None:
        await self._client.write_file(self.run_id, self._lease, rel, data)

    async def __aenter__(self) -> ContainerLauncher:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def tree(self, workdir: Path) -> RemoteTree:
        return RemoteTree(self)

    async def _start(self, argv: Sequence[str], env: Mapping[str, str], cwd: PurePath, *,
                     stdin: bool) -> ContainerProcess:
        if self._closed:
            raise EngineHostError("the run's container is gone")
        if not argv:
            raise EngineHostError("no command to start")
        exec_id = await self._client.start_exec(self.run_id, self._lease, argv, env,
                                                str(PurePosixPath(cwd)), stdin=stdin)
        proc = ContainerProcess(self._client, self.run_id, self._lease, exec_id, stdin=stdin)
        self._procs.append(proc)
        return proc

    async def start_agent(self, argv: Sequence[str], *, env: Mapping[str, str],
                          cwd: PurePath) -> ContainerProcess:
        return await self._start(argv, env, cwd, stdin=True)

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> ContainerProcess:
        return await self._start(argv, env, cwd, stdin=False)

    async def set_egress(self, open_: bool) -> None:
        """A checks run's install step: the egress proxy joins its network
        (once) or leaves it, after which the run is offline for good."""
        await self._client.set_egress(self.run_id, self._lease, open_)

    async def copy_out(self, dest: Path, *, max_tree_bytes: int = MAX_TREE_BYTES
                       ) -> ExtractReport:
        """Unpack the run volume into ``dest`` (new or empty). Raises
        :class:`~src.factory.worktree_tar.UnsafeArchive` when a member would
        leave it, or the tree is larger than ``max_tree_bytes`` (read no
        further than its tar can take): build no patch from ``dest`` then."""
        if self._spool_dir is not None:
            self._spool_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix="celmis-engine-out-", dir=self._spool_dir) as tmp:
            tar = Path(tmp) / "tree.tar"
            with tar.open("wb") as fh:
                await self._client.get_tree(self.run_id, self._lease, fh,
                                            max_bytes=max_archive_bytes(max_tree_bytes))
            with tar.open("rb") as fh:
                return await asyncio.to_thread(
                    extract_worktree, fh, dest, strip=PurePosixPath(ENGINE_WORKDIR).name,
                    max_bytes=max_tree_bytes)

    async def close(self) -> None:
        """Remove the container, its network and its volume. Nothing starts
        after the first call; a call after one whose removal failed asks
        again (engine-host keeps the run until it is gone, and its sweeper
        tries on its own as well)."""
        self._closed = True
        if self._removed:
            return
        try:
            await self._client.destroy_run(self.run_id, self._lease)
        except EngineHostError as exc:
            if exc.status != 404:
                raise
        finally:
            for proc in self._procs:
                await proc.aclose()
        self._removed = True


__all__ = [
    "DEFAULT_SECRET_FILE",
    "DEFAULT_URL",
    "ContainerLauncher",
    "ContainerProcess",
    "EngineHostClient",
    "EngineHostError",
    "RemoteTree",
]
