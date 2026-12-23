"""engine-host's HTTP API and the runs it holds (design §17.3).

Every route needs ``Authorization: Bearer <shared secret>`` (compared in
constant time). Every route about a run after the one that creates it also
needs the run's lease in ``X-Celmis-Run-Lease``: the runner that created the
run gave it, engine-host keeps only its SHA-256 and compares in constant
time, so a run id alone opens nothing.

Routes (spelled in :mod:`src.factory.engine_wire`):

``GET    /v1/health``                         runs held, Docker reachable
``POST   /v1/runs``                           create: volume, network (+ forwarder), container;
                                             with ``checks``: a checks run (offline, its own uid);
                                             with ``sandbox`` too: an agent's commands' sandbox
``DELETE /v1/runs/{run}``                     remove all three
``PUT    /v1/runs/{run}/egress``              a checks run's install step: the egress proxy
                                             joins its network (once; a sandbox's: for each
                                             install command), then leaves it
``PUT    /v1/runs/{run}/tree``                a tar of the worktree into the run volume
``GET    /v1/runs/{run}/tree``                the run volume as a tar
``GET    /v1/runs/{run}/file?path=``          one file of the run volume (fs/read_text_file)
``PUT    /v1/runs/{run}/file?path=``          one file into it (fs/write_text_file)
``POST   /v1/runs/{run}/execs``               start a program in the container
``GET    /v1/runs/{run}/execs/{id}/output``   its stdout/stderr and exit, framed
``POST   /v1/runs/{run}/execs/{id}/stdin``    bytes to its stdin
``POST   /v1/runs/{run}/execs/{id}/stdin/close``
``POST   /v1/runs/{run}/execs/{id}/signal``   TERM / KILL / INT to its process group

A run is removed by ``DELETE``, at its deadline (the runner's, capped by
``CELMIS_ENGINE_MAX_RUN_SECONDS``), and, when engine-host starts, anything a
previous engine-host left with its label. A run whose removal fails stays
held, marked as being removed, and every sweep tries again; every sweep also
removes what carries this engine-host's label and belongs to no run it holds
(a create that failed half-way and could not clear up after itself).

What crosses has a size: a run volume is a tmpfs of ``CELMIS_ENGINE_VOLUME_MB``,
the tree read back from it is cut off past what a tree within
``CELMIS_ENGINE_MAX_TREE_MB`` can take as a tar, and one tree at a time is
spooled in engine-host's /tmp on the way in.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import hmac
import io
import logging
import secrets
import tarfile
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.engine_host import spec as S
from src.engine_host.config import EngineHostConfig
from src.engine_host.docker import DockerApi, DockerError, RawStream
from src.factory.engine_launch import MAX_READ_BYTES, MAX_WRITE_BYTES
from src.factory.engine_wire import (
    ENGINE_WORKDIR,
    MAX_FRAME,
    STDERR,
    STDOUT,
    FrameError,
    FrameReader,
    encode_frame,
    exit_frame,
)
from src.factory.worktree_tar import UnsafeArchive, max_archive_bytes, repack

log = logging.getLogger("engine_host")

#: Seconds past the runner's own deadline before a run is removed anyway.
DEADLINE_GRACE = 300
#: How often expired runs are looked for.
SWEEP_SECONDS = 15.0
#: Execs one run may have running at once.
MAX_EXECS = 16
#: Finished execs a run remembers (for a late signal to their group).
MAX_FINISHED_EXECS = 256
#: How long the exit status of a finished exec is waited for.
EXIT_WAIT = 10.0


# ─── requests: no field names an image, a mount, a user or a capability ─


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(pattern=S.RUN_ID.pattern)
    lease: str = Field(min_length=16, max_length=512)
    deadline_seconds: int = Field(ge=1, le=7 * 24 * 3600)
    #: A checks run (VERIFY): the checks image and uid, no forwarder, offline
    #: but for its install step (:meth:`RunRegistry.set_egress`).
    checks: bool = False
    #: With ``checks``: the sandbox of an agent's commands
    #: (src/factory/sandbox.py), whose egress opens again for each install
    #: command and is closed for every other.
    sandbox: bool = False

    @model_validator(mode="after")
    def _sandbox_is_a_checks_run(self) -> RunCreate:
        if self.sandbox and not self.checks:
            raise ValueError("a sandbox is a checks run")
        return self


class EgressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open: bool


class ExecCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    argv: list[str] = Field(min_length=1, max_length=S.MAX_ARGV)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str = ENGINE_WORKDIR
    stdin: bool = False


class SignalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal: str


# ─── the runs ────────────────────────────────────────────────────────


@dataclass
class Exec:
    id: str
    tag: str
    docker_id: str
    stream: RawStream
    stdin: bool
    read_taken: bool = False
    stdin_closed: bool = False
    #: Its stream ended. Kept, so a signal still reaches what it left running.
    finished: bool = False
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass
class Run:
    run_id: str
    lease_sha: bytes
    names: S.RunNames
    container_id: str
    expires_at: float
    execs: dict[str, Exec] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    #: Its removal began. It stays held until Docker confirms all three gone.
    removing: bool = False
    checks: bool = False
    sandbox: bool = False
    #: A checks run's install step: the proxy joined once (``egress_used``)
    #: and is in the network now (``egress_open``).
    egress_used: bool = False
    egress_open: bool = False


def _sha(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


class RunRegistry:
    """The runs this engine-host holds, and what Docker does for each."""

    def __init__(self, cfg: EngineHostConfig, docker: DockerApi, *,
                 clock: Any = time.monotonic) -> None:
        self.cfg = cfg
        self.docker = docker
        self.runs: dict[str, Run] = {}
        self._clock = clock
        self._creating: set[str] = set()
        #: One tree spooled in /tmp at a time (raw and re-owned: twice its size).
        self._spool = asyncio.Semaphore(1)
        #: The most bytes a tree's tar may take on the wire, either way.
        self.tree_archive_limit = max_archive_bytes(cfg.max_tree_bytes)

    # ── create / destroy ──────────────────────────────────────────

    async def create(self, req: RunCreate) -> Run:
        run_id = S.check_run_id(req.run_id)
        if run_id in self.runs or run_id in self._creating:
            raise HTTPException(409, "that run already has a container")
        if len(self.runs) + len(self._creating) >= self.cfg.max_runs:
            raise HTTPException(429, "engine-host holds as many runs as it may")
        self._creating.add(run_id)
        names = S.names(self.cfg, run_id)
        try:
            # What an earlier attempt of this run id left under these names is
            # nobody's now: Docker would hand back the same volume, files and
            # all. Cleared first; if it cannot be, no run starts on top of it.
            try:
                await self._remove(names)
            except DockerError as exc:
                raise HTTPException(
                    503, f"what an earlier run {run_id} left cannot be removed yet: "
                    f"{exc.message}") from exc
            await self.docker.create_volume(S.volume_spec(self.cfg, run_id, checks=req.checks))
            await self.docker.create_network(S.network_spec(self.cfg, run_id))
            if not req.checks:
                try:
                    await self.docker.connect(names.network, S.forwarder_connect_spec(self.cfg))
                except DockerError as exc:
                    raise HTTPException(
                        503, f"the forwarder ({self.cfg.forwarder_container}) cannot join the "
                        f"run's network: {exc.message}") from exc
            cid = await self.docker.create_container(
                names.container, S.container_spec(self.cfg, run_id, checks=req.checks))
            await self.docker.start(cid)
        except BaseException:
            with contextlib.suppress(Exception):
                await self._remove(names)
            raise
        finally:
            self._creating.discard(run_id)
        lifetime = min(req.deadline_seconds + DEADLINE_GRACE, self.cfg.max_run_seconds)
        run = Run(run_id=run_id, lease_sha=_sha(req.lease), names=names, container_id=cid,
                  expires_at=self._clock() + lifetime, checks=req.checks, sandbox=req.sandbox)
        self.runs[run_id] = run
        log.info("run %s: container %s up for at most %ss", run_id, cid[:12], lifetime)
        return run

    def get(self, run_id: str, lease: str | None, *, removing_too: bool = False) -> Run:
        run = self.runs.get(run_id)
        given = _sha(lease or "")
        # Compared even when there is no run, so the answer takes the same time.
        expected = run.lease_sha if run is not None else _sha(secrets.token_hex(16))
        if not hmac.compare_digest(given, expected) or run is None:
            raise HTTPException(404, "no such run for this lease")
        if run.removing and not removing_too:
            raise HTTPException(409, "this run is being removed")
        return run

    async def destroy(self, run: Run) -> None:
        """Remove the run's container, network and volume. The run stays held
        (refusing all but another removal) until Docker has removed all three;
        when it fails, the next sweep tries again."""
        run.removing = True
        for ex in list(run.execs.values()):
            with contextlib.suppress(Exception):
                await ex.stream.close()
        run.execs.clear()
        try:
            await self._remove(run.names)
        except BaseException:
            run.expires_at = min(run.expires_at, self._clock())
            log.warning("run %s: removal failed; the next sweep tries again", run.run_id)
            raise
        self.runs.pop(run.run_id, None)
        log.info("run %s: removed", run.run_id)

    async def _remove(self, names: S.RunNames) -> None:
        await self.docker.kill(names.container)
        await self.docker.remove_container(names.container)
        await self._remove_network(names.network)
        await self.docker.remove_volume(names.volume)

    async def _remove_network(self, network: str) -> None:
        info = await self.docker.inspect_network(network)
        if info is None:
            return
        members = set((info.get("Containers") or {}).keys())
        members.update((self.cfg.forwarder_container, self.cfg.proxy_container))
        for member in members:
            with contextlib.suppress(DockerError):
                await self.docker.disconnect(network, member)
        await self.docker.remove_network(network)

    async def set_egress(self, run: Run, open_: bool) -> None:
        """A checks run's install step: the egress proxy joins the run's
        network, once; closing takes it out again, and the run stays offline
        for good. A sandbox's opens again for each install command its runner
        starts. An agent's run never gets it."""
        if not run.checks:
            raise HTTPException(409, "only a checks run's install step reaches the egress proxy")
        async with run.lock:
            if open_:
                if run.egress_used and not run.sandbox:
                    raise HTTPException(409, "the install step is over: the run stays offline")
                run.egress_used = True
                try:
                    await self.docker.connect(run.names.network, S.proxy_connect_spec(self.cfg))
                except DockerError as exc:
                    raise HTTPException(
                        503, f"the egress proxy ({self.cfg.proxy_container}) cannot join the "
                        f"run's network: {exc.message}") from exc
                run.egress_open = True
            elif run.egress_open:
                await self.docker.disconnect(run.names.network, self.cfg.proxy_container)
                run.egress_open = False

    def _held(self, labels: Any) -> bool:
        run_id = labels.get(S.LABEL_RUN) if isinstance(labels, dict) else None
        return run_id is not None and (run_id in self.runs or run_id in self._creating)

    async def reap_leftovers(self, *, all_of_them: bool = True) -> int:
        """Remove every container, network and volume with this engine-host's
        label: what a previous engine-host (or a crash) left. Run at start;
        with ``all_of_them=False`` (every sweep), only what belongs to no run
        this engine-host holds or is creating."""
        filters = S.label_filter(self.cfg)
        count = 0

        def leftover(obj: dict[str, Any]) -> bool:
            return all_of_them or not self._held(obj.get("Labels") or {})

        for c in await self.docker.list_containers(filters):
            if leftover(c):
                with contextlib.suppress(DockerError):
                    await self.docker.remove_container(str(c["Id"]))
                    count += 1
        for n in await self.docker.list_networks(filters):
            if leftover(n):
                with contextlib.suppress(DockerError):
                    await self._remove_network(str(n.get("Name") or n["Id"]))
                    count += 1
        for v in await self.docker.list_volumes(filters):
            if leftover(v):
                with contextlib.suppress(DockerError):
                    await self.docker.remove_volume(str(v["Name"]))
                    count += 1
        if count:
            log.warning("removed %d leftover engine object(s)", count)
        return count

    async def sweep(self) -> int:
        """Remove the runs past their deadline, try again for those whose
        removal failed, and remove what belongs to no run."""
        now = self._clock()
        expired = [r for r in self.runs.values() if r.expires_at <= now]
        for run in expired:
            if not run.removing:
                log.warning("run %s passed its deadline: removing its container", run.run_id)
            with contextlib.suppress(Exception):
                await self.destroy(run)
        with contextlib.suppress(DockerError):
            await self.reap_leftovers(all_of_them=False)
        return len(expired)

    async def destroy_all(self) -> None:
        for run in list(self.runs.values()):
            with contextlib.suppress(Exception):
                await self.destroy(run)

    # ── the tree ──────────────────────────────────────────────────

    async def put_tree(self, run: Run, body: AsyncIterator[bytes]) -> dict[str, int]:
        try:
            async with self._spool:
                return await self._put_tree(run, body)
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise HTTPException(507, "engine-host has no room to spool the tree") from exc
            raise

    async def _put_tree(self, run: Run, body: AsyncIterator[bytes]) -> dict[str, int]:
        limit = self.tree_archive_limit
        with tempfile.TemporaryFile() as raw, tempfile.TemporaryFile() as clean:
            size = 0
            async for chunk in body:
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "the tree is too large")
                await asyncio.to_thread(raw.write, chunk)
            raw.seek(0)
            uid, gid = S.user_of(self.cfg, run.checks)
            try:
                members = await asyncio.to_thread(
                    repack, raw, clean, uid=uid, gid=gid, max_bytes=self.cfg.max_tree_bytes)
            except (UnsafeArchive, tarfile.TarError) as exc:
                raise HTTPException(422, f"refused the tree: {exc}") from exc
            clean.seek(0)
            await self.docker.put_archive(run.container_id, ENGINE_WORKDIR,
                                          _file_chunks(clean))
        return {"members": members}

    @contextlib.asynccontextmanager
    async def get_tree(self, run: Run) -> AsyncIterator[AsyncIterator[bytes]]:
        """The run volume as Docker archives it, cut off (the stream breaks,
        so the reader sees no end of the tar) past what a tree within the
        limits can take: a sparse file the agent made reads as all its zeros."""
        limit = self.tree_archive_limit

        async with self.docker.get_archive(run.container_id, ENGINE_WORKDIR) as chunks:
            async def capped() -> AsyncIterator[bytes]:
                sent = 0
                async for chunk in chunks:
                    sent += len(chunk)
                    if sent > limit:
                        log.warning("run %s: its tree is larger than %d bytes; cut off",
                                    run.run_id, limit)
                        raise TreeTooLarge(f"the run's tree is larger than {limit} bytes")
                    yield chunk

            yield capped()

    async def read_file(self, run: Run, rel: PurePosixPath) -> bytes:
        path = f"{ENGINE_WORKDIR}/{rel}"
        buf = io.BytesIO()
        try:
            async with self.docker.get_archive(run.container_id, path) as chunks:
                async for chunk in chunks:
                    buf.write(chunk)
                    if buf.tell() > MAX_READ_BYTES + 64 * 1024:
                        raise HTTPException(413, f"larger than {MAX_READ_BYTES} bytes")
        except DockerError as exc:
            if exc.status == 404:
                raise HTTPException(404, "no such file") from exc
            raise
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r:") as tar:
            members = tar.getmembers()
            if len(members) != 1 or not members[0].isreg():
                raise HTTPException(422, "not a regular file")
            if members[0].size > MAX_READ_BYTES:
                raise HTTPException(413, f"larger than {MAX_READ_BYTES} bytes")
            data = tar.extractfile(members[0])
            return data.read() if data is not None else b""

    async def write_file(self, run: Run, rel: PurePosixPath, data: bytes) -> None:
        if ".git" in rel.parts:
            raise HTTPException(422, "nothing is written under .git")
        if len(data) > MAX_WRITE_BYTES:
            raise HTTPException(413, f"larger than {MAX_WRITE_BYTES} bytes")
        buf = io.BytesIO()
        uid, gid = S.user_of(self.cfg, run.checks)
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for i in range(1, len(rel.parts)):
                d = tarfile.TarInfo("/".join(rel.parts[:i]))
                d.type, d.mode = tarfile.DIRTYPE, 0o755
                d.uid, d.gid = uid, gid
                tar.addfile(d)
            f = tarfile.TarInfo(str(rel))
            f.size, f.mode = len(data), 0o644
            f.uid, f.gid = uid, gid
            f.mtime = int(time.time())
            tar.addfile(f, io.BytesIO(data))
        try:
            await self.docker.put_archive(run.container_id, ENGINE_WORKDIR, buf.getvalue())
        except DockerError as exc:
            raise HTTPException(422, f"not written: {exc.message}") from exc

    # ── execs ─────────────────────────────────────────────────────

    async def start_exec(self, run: Run, req: ExecCreate) -> Exec:
        if sum(1 for e in run.execs.values() if not e.finished) >= MAX_EXECS:
            raise HTTPException(429, "too many programs running in this run")
        finished = [k for k, e in run.execs.items() if e.finished]
        for key in finished[:max(0, len(finished) - MAX_FINISHED_EXECS)]:
            run.execs.pop(key, None)
        tag = secrets.token_hex(8)
        try:
            argv = S.exec_argv(tag, req.argv)
            env = S.check_env(req.env)
            cwd = S.check_cwd(req.cwd)
        except S.SpecError as exc:
            raise HTTPException(422, str(exc)) from exc
        docker_id = await self.docker.exec_create(
            run.container_id, S.exec_spec(self.cfg, argv, env, cwd, stdin=req.stdin,
                                          checks=run.checks))
        stream = await self.docker.exec_start(docker_id, stdin=req.stdin)
        ex = Exec(id=tag, tag=tag, docker_id=docker_id, stream=stream, stdin=req.stdin)
        run.execs[tag] = ex
        return ex

    def exec_of(self, run: Run, exec_id: str) -> Exec:
        ex = run.execs.get(exec_id)
        if ex is None:
            raise HTTPException(404, "no such program in this run")
        return ex

    async def output(self, run: Run, ex: Exec) -> AsyncIterator[bytes]:
        """Docker's frames, re-framed one by one, then the exit frame."""
        reader = FrameReader(kinds=frozenset({STDOUT, STDERR}), max_frame=MAX_FRAME)
        try:
            while True:
                chunk = await ex.stream.read(65536)
                if not chunk:
                    break
                try:
                    frames = reader.feed(chunk)
                except FrameError:
                    log.warning("run %s: Docker's stream for %s is not framed", run.run_id,
                                ex.id)
                    break
                for frame in frames:
                    yield encode_frame(frame.kind, frame.payload)
            yield exit_frame(await self._exit_code(ex))
        finally:
            ex.finished = True
            with contextlib.suppress(Exception):
                await ex.stream.close()

    async def _exit_code(self, ex: Exec) -> int | None:
        deadline = time.monotonic() + EXIT_WAIT
        while True:
            try:
                info = await self.docker.exec_inspect(ex.docker_id)
            except DockerError:
                return None
            if not info.get("Running"):
                code = info.get("ExitCode")
                return code if isinstance(code, int) else None
            if time.monotonic() > deadline:
                return None
            await asyncio.sleep(0.05)

    async def write_stdin(self, ex: Exec, data: bytes) -> None:
        if not ex.stdin or ex.stdin_closed or ex.finished:
            raise HTTPException(409, "this program's stdin is closed")
        async with ex.write_lock:
            try:
                ex.stream.write(data)
                await ex.stream.drain()
            except (ConnectionError, RuntimeError, OSError) as exc:
                ex.stdin_closed = True
                raise HTTPException(409, "this program's stdin is closed") from exc

    async def close_stdin(self, ex: Exec) -> None:
        if ex.stdin and not ex.stdin_closed:
            ex.stdin_closed = True
            async with ex.write_lock:
                await ex.stream.close_write()

    async def signal(self, run: Run, ex: Exec, sig: str) -> None:
        try:
            argv = S.signal_argv(ex.tag, sig)
        except S.SpecError as exc:
            raise HTTPException(422, str(exc)) from exc
        kid = await self.docker.exec_create(
            run.container_id, S.exec_spec(self.cfg, argv, [], ENGINE_WORKDIR, stdin=False,
                                          checks=run.checks))
        await self.docker.exec_run_detached(kid)


class TreeTooLarge(RuntimeError):
    """The run volume's archive passed its limit while it was being sent."""


async def _file_chunks(fh: Any) -> AsyncIterator[bytes]:
    while chunk := await asyncio.to_thread(fh.read, 1024 * 1024):
        yield chunk


# ─── the app ─────────────────────────────────────────────────────────


async def require_secret(request: Request,
                         authorization: Annotated[str | None, Header()] = None) -> None:
    sent = (authorization or "").encode("utf-8", "replace")
    if not hmac.compare_digest(sent, request.app.state.expected_auth):
        raise HTTPException(401, "no valid engine-host credential")


def run_of(request: Request, run_id: str,
           x_celmis_run_lease: Annotated[str | None, Header()] = None,
           _auth: Annotated[None, Depends(require_secret)] = None) -> Run:
    # The secret first (FastAPI solves it once per request), then the lease.
    registry: RunRegistry = request.app.state.registry
    return registry.get(run_id, x_celmis_run_lease)


def run_to_remove(request: Request, run_id: str,
                  x_celmis_run_lease: Annotated[str | None, Header()] = None,
                  _auth: Annotated[None, Depends(require_secret)] = None) -> Run:
    """As :func:`run_of`, and also a run whose removal failed: DELETE again."""
    registry: RunRegistry = request.app.state.registry
    return registry.get(run_id, x_celmis_run_lease, removing_too=True)


RunDep = Annotated[Run, Depends(run_of)]
RunToRemoveDep = Annotated[Run, Depends(run_to_remove)]


def create_app(cfg: EngineHostConfig, docker: DockerApi, secret: str, *,
               reap_at_start: bool = True, sweep_every: float = SWEEP_SECONDS) -> FastAPI:
    if len(secret) < 32:
        raise ValueError("the shared secret is shorter than 32 characters")
    registry = RunRegistry(cfg, docker)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if reap_at_start:
            await registry.reap_leftovers()

        async def sweeper() -> None:
            while True:
                await asyncio.sleep(sweep_every)
                try:
                    await registry.sweep()
                except Exception:  # noqa: BLE001 — the next sweep tries again
                    log.exception("sweeping expired runs failed")

        task = asyncio.create_task(sweeper(), name="engine-host-sweeper")
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
            await registry.destroy_all()
            await docker.aclose()

    # The secret is the app's own dependency: every route has it, the
    # catch-all included, and no route can be added without it.
    app = FastAPI(title="Celmis engine-host", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan,
                  dependencies=[Depends(require_secret)])
    app.state.registry = registry
    app.state.expected_auth = f"Bearer {secret}".encode()

    @app.exception_handler(DockerError)
    async def docker_failed(request: Request, exc: DockerError) -> JSONResponse:
        log.warning("docker refused %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse({"detail": f"docker: {exc.message}"}, status_code=502)

    # A refused body is described by where and why, never echoed: a lease of
    # the wrong length would otherwise come back in the answer, and from
    # there into the runner's logs and the run's row.
    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", ""))[:200],
                   "type": str(e.get("type", ""))} for e in exc.errors()[:20]]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.get("/v1/health")
    async def health() -> dict[str, Any]:
        await docker.ping()
        return {"ok": True, "runs": len(registry.runs)}

    @app.post("/v1/runs", status_code=201)
    async def create_run(req: RunCreate) -> dict[str, Any]:
        run = await registry.create(req)
        return {"run_id": run.run_id, "workdir": ENGINE_WORKDIR}

    @app.delete("/v1/runs/{run_id}", status_code=204)
    async def delete_run(run: RunToRemoveDep) -> Response:
        await registry.destroy(run)
        return Response(status_code=204)

    @app.put("/v1/runs/{run_id}/tree")
    async def put_tree(run: RunDep, request: Request) -> dict[str, Any]:
        return await registry.put_tree(run, request.stream())

    @app.get("/v1/runs/{run_id}/tree")
    async def get_tree(run: RunDep) -> StreamingResponse:
        cm = registry.get_tree(run)
        chunks = await cm.__aenter__()

        async def body() -> AsyncIterator[bytes]:
            try:
                async for chunk in chunks:
                    yield chunk
            finally:
                await cm.__aexit__(None, None, None)

        return StreamingResponse(body(), media_type="application/x-tar")

    @app.get("/v1/runs/{run_id}/file")
    async def read_file(run: RunDep, path: Annotated[str, Query(max_length=4096)]) -> Response:
        try:
            rel = S.check_rel(path)
        except S.SpecError as exc:
            raise HTTPException(422, str(exc)) from exc
        data = await registry.read_file(run, rel)
        return Response(data, media_type="application/octet-stream")

    @app.put("/v1/runs/{run_id}/file", status_code=204)
    async def write_file(run: RunDep, request: Request,
                         path: Annotated[str, Query(max_length=4096)]) -> Response:
        try:
            rel = S.check_rel(path)
        except S.SpecError as exc:
            raise HTTPException(422, str(exc)) from exc
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_WRITE_BYTES:
                raise HTTPException(413, f"larger than {MAX_WRITE_BYTES} bytes")
        await registry.write_file(run, rel, bytes(data))
        return Response(status_code=204)

    @app.put("/v1/runs/{run_id}/egress", status_code=204)
    async def set_egress(run: RunDep, req: EgressRequest) -> Response:
        await registry.set_egress(run, req.open)
        return Response(status_code=204)

    @app.post("/v1/runs/{run_id}/execs", status_code=201)
    async def start_exec(run: RunDep, req: ExecCreate) -> dict[str, Any]:
        ex = await registry.start_exec(run, req)
        return {"exec_id": ex.id}

    @app.get("/v1/runs/{run_id}/execs/{exec_id}/output")
    async def exec_output(run: RunDep, exec_id: str) -> StreamingResponse:
        ex = registry.exec_of(run, exec_id)
        if ex.read_taken:
            raise HTTPException(409, "this program's output is already being read")
        ex.read_taken = True
        return StreamingResponse(registry.output(run, ex),
                                 media_type="application/vnd.celmis.frames")

    @app.post("/v1/runs/{run_id}/execs/{exec_id}/stdin", status_code=204)
    async def exec_stdin(run: RunDep, exec_id: str, request: Request) -> Response:
        ex = registry.exec_of(run, exec_id)
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_FRAME:
                raise HTTPException(413, "too much at once")
        await registry.write_stdin(ex, bytes(data))
        return Response(status_code=204)

    @app.post("/v1/runs/{run_id}/execs/{exec_id}/stdin/close", status_code=204)
    async def exec_stdin_close(run: RunDep, exec_id: str) -> Response:
        await registry.close_stdin(registry.exec_of(run, exec_id))
        return Response(status_code=204)

    @app.post("/v1/runs/{run_id}/execs/{exec_id}/signal", status_code=204)
    async def exec_signal(run: RunDep, exec_id: str, req: SignalRequest) -> Response:
        await registry.signal(run, registry.exec_of(run, exec_id), req.signal)
        return Response(status_code=204)

    # Anything else: the same 401 without the secret, 404 with it.
    @app.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
                   include_in_schema=False)
    async def nothing_here(rest: str) -> Response:
        raise HTTPException(404, "not found")

    return app


__all__ = ["EgressRequest", "ExecCreate", "RunCreate", "RunRegistry", "SignalRequest",
           "create_app"]
