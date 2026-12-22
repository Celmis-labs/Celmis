"""A fake Docker Engine API for engine-host's tests: no Docker needed.

The REST calls go through an ``httpx.MockTransport`` and are RECORDED, so a
test reads back the exact container, network and volume specs engine-host
sent. An exec's stdio is the one thing Docker serves on a hijacked socket;
:meth:`FakeDocker.hijack` stands in for it and runs the exec's command as a
LOCAL process, its working directory the volume's data directory (laid out as
Docker lays it out: ``vol/<name>/_data``), and speaks Docker's multiplexed
framing back.

What the fake cannot be is a container: a process it starts is a process on
this machine. The tests that use it hold what crosses the TAR boundary (what
engine-host copies in and out of a volume) and the specs; the container's own
walls are the real Docker's, checked by hand (scripts/engine_nightcheck.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import shutil
import signal
import struct
import tarfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

API_PREFIX = "/v1.44"
#: What the image would put on PATH; the fake's exec adds it like Docker does.
IMAGE_PATH = "/usr/bin:/bin"


@dataclass
class FakeExec:
    id: str
    container: str
    spec: dict[str, Any]
    proc: asyncio.subprocess.Process | None = None
    tag: str = ""
    detached: bool = False
    exit_code: int | None = None


@dataclass
class FakeContainer:
    id: str
    name: str
    spec: dict[str, Any]
    running: bool = False
    killed: bool = False


@dataclass
class FakeDocker:
    root: Path
    forwarder: str = "celmis-factory-forwarder"
    forwarder_exists: bool = True
    calls: list[tuple[str, str]] = field(default_factory=list)
    containers: dict[str, FakeContainer] = field(default_factory=dict)
    networks: dict[str, dict[str, Any]] = field(default_factory=dict)
    volumes: dict[str, dict[str, Any]] = field(default_factory=dict)
    execs: dict[str, FakeExec] = field(default_factory=dict)
    archives_in: list[tuple[str, str, list[tarfile.TarInfo]]] = field(default_factory=list)
    #: Calls that answer 500 while their key is here: ``(method, kind)``, the
    #: kind being the path's first part and its action (``containers/kill``,
    #: ``containers/``, ``volumes/``, ``networks/``, ``containers/create`` …).
    fail: set[tuple[str, str]] = field(default_factory=set)
    _n: int = 0

    # ── helpers ───────────────────────────────────────────────────

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n:060d}"[:64]

    def data_dir(self, volume: str) -> Path:
        return self.root / "vol" / volume / "_data"

    def container(self, ref: str) -> FakeContainer | None:
        if ref in self.containers:
            return self.containers[ref]
        return next((c for c in self.containers.values() if c.name == ref), None)

    def volume_of(self, c: FakeContainer) -> str:
        mounts = c.spec["HostConfig"]["Mounts"]
        assert len(mounts) == 1 and mounts[0]["Target"] == "/work"
        return mounts[0]["Source"]

    def host_path(self, c: FakeContainer, path: str) -> Path:
        """A container path under /work, on this machine."""
        assert path == "/work" or path.startswith("/work/"), path
        rel = path[len("/work"):].lstrip("/")
        return self.data_dir(self.volume_of(c)) / rel if rel else self.data_dir(self.volume_of(c))

    def _labels_match(self, labels: dict[str, str], filters: str | None) -> bool:
        if not filters:
            return True
        wanted = json.loads(filters).get("label", [])
        for item in wanted:
            k, _, v = item.partition("=")
            if labels.get(k) != v:
                return False
        return True

    # ── the REST API ──────────────────────────────────────────────

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        assert path.startswith(API_PREFIX), path
        path = path[len(API_PREFIX):]
        method = request.method
        self.calls.append((method, path))
        q = dict(request.url.params)
        parts = path.strip("/").split("/")
        body = request.content
        data = json.loads(body) if body and request.headers.get(
            "content-type", "").startswith("application/json") else None

        def ok(payload: Any = None, status: int = 200) -> httpx.Response:
            if payload is None:
                return httpx.Response(status)
            return httpx.Response(status, json=payload)

        def missing(what: str) -> httpx.Response:
            return httpx.Response(404, json={"message": f"No such {what}"})

        kind = f"{parts[0]}/{parts[2] if len(parts) > 2 else ''}"
        if path.endswith("/create"):
            kind = path.strip("/")
        if (method, kind) in self.fail:
            return httpx.Response(500, json={"message": f"the fake fails {method} {kind}"})

        if path == "/_ping":
            return httpx.Response(200, text="OK")
        # volumes
        if path == "/volumes/create" and method == "POST":
            # As Docker does: a volume of that name is handed back, files and all.
            if data["Name"] not in self.volumes:
                self.volumes[data["Name"]] = data
                self.data_dir(data["Name"]).mkdir(parents=True)
            return ok({"Name": data["Name"]}, 201)
        if path == "/volumes" and method == "GET":
            return ok({"Volumes": [{"Name": n, **v} for n, v in self.volumes.items()
                                   if self._labels_match(v.get("Labels", {}), q.get("filters"))]})
        if parts[0] == "volumes" and method == "DELETE":
            name = parts[1]
            if name not in self.volumes:
                return missing("volume")
            if any(self.volume_of(c) == name for c in self.containers.values()):
                return httpx.Response(409, json={"message": "volume is in use"})
            del self.volumes[name]
            shutil.rmtree(self.root / "vol" / name)
            return ok(status=204)
        # networks
        if path == "/networks/create" and method == "POST":
            nid = self._id("n")
            self.networks[data["Name"]] = {**data, "Id": nid, "Containers": {}}
            return ok({"Id": nid}, 201)
        if path == "/networks" and method == "GET":
            return ok([{"Name": n, **v} for n, v in self.networks.items()
                       if self._labels_match(v.get("Labels", {}), q.get("filters"))])
        if parts[0] == "networks" and len(parts) == 2:
            net = self.networks.get(parts[1])
            if net is None:
                return missing("network")
            if method == "GET":
                return ok(net)
            if method == "DELETE":
                if net["Containers"]:
                    return httpx.Response(403, json={"message": "has active endpoints"})
                del self.networks[parts[1]]
                return ok(status=204)
        if parts[0] == "networks" and len(parts) == 3:
            net = self.networks.get(parts[1])
            if net is None:
                return missing("network")
            who = data["Container"]
            if parts[2] == "connect":
                if who == self.forwarder and not self.forwarder_exists:
                    return missing("container: " + who)
                net["Containers"][who] = data.get("EndpointConfig", {})
                return ok(status=200)
            if parts[2] == "disconnect":
                if who not in net["Containers"]:
                    return missing("endpoint")
                del net["Containers"][who]
                return ok(status=200)
        # containers
        if path == "/containers/create" and method == "POST":
            cid = self._id("c")
            self.containers[cid] = FakeContainer(cid, q["name"], data)
            net = data["HostConfig"]["NetworkMode"]
            if net in self.networks:
                self.networks[net]["Containers"][cid] = {}
            return ok({"Id": cid}, 201)
        if path == "/containers/json" and method == "GET":
            return ok([{"Id": c.id, "Names": ["/" + c.name], "Labels": c.spec["Labels"]}
                       for c in self.containers.values()
                       if self._labels_match(c.spec.get("Labels", {}), q.get("filters"))])
        if parts[0] == "containers" and len(parts) >= 2:
            c = self.container(parts[1])
            if c is None:
                return missing("container")
            action = parts[2] if len(parts) > 2 else ""
            if action == "start":
                c.running = True
                return ok(status=204)
            if action == "kill":
                c.running, c.killed = False, True
                self._kill_execs(c.id)
                return ok(status=204)
            if action == "" and method == "DELETE":
                assert q.get("force") == "true"
                self._kill_execs(c.id)
                del self.containers[c.id]
                for net in self.networks.values():
                    net["Containers"].pop(c.id, None)
                return ok(status=204)
            if action == "archive" and method == "PUT":
                return self._put_archive(c, q["path"], body)
            if action == "archive" and method == "GET":
                return self._get_archive(c, q["path"])
            if action == "exec" and method == "POST":
                eid = self._id("e")
                self.execs[eid] = FakeExec(eid, c.id, data)
                return ok({"Id": eid}, 201)
        # execs
        if parts[0] == "exec" and len(parts) == 3:
            ex = self.execs.get(parts[1])
            if ex is None:
                return missing("exec")
            if parts[2] == "json":
                running = ex.proc is not None and ex.proc.returncode is None
                code = ex.proc.returncode if ex.proc is not None else ex.exit_code
                if code is not None and code < 0:
                    code = 128 - code          # as Docker reports a signalled exit
                return ok({"Running": running, "ExitCode": code})
            if parts[2] == "start" and data and data.get("Detach"):
                ex.detached = True
                self._run_signal(ex)
                return ok(status=200)
        return httpx.Response(500, json={"message": f"the fake has no {method} {path}"})

    def _put_archive(self, c: FakeContainer, path: str, body: bytes) -> httpx.Response:
        if path != "/work":
            return httpx.Response(400, json={"message": "the fake unpacks into /work only"})
        dest = self.host_path(c, path)
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:") as tar:
            members = tar.getmembers()
            self.archives_in.append((c.id, path, members))
            tar.extractall(dest, filter="tar")
        return httpx.Response(200)

    def _get_archive(self, c: FakeContainer, path: str) -> httpx.Response:
        src = self.host_path(c, path)
        if not src.exists() and not src.is_symlink():
            return httpx.Response(404, json={"message": "Could not find the file"})
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            # Docker names the archive's top entry after the path's last part.
            tar.add(src, arcname=Path(path).name, recursive=True)
        return httpx.Response(200, content=buf.getvalue(),
                              headers={"content-type": "application/x-tar"})

    # ── execs ─────────────────────────────────────────────────────

    def _unwrap(self, cmd: list[str]) -> tuple[str, list[str]]:
        """engine-host's wrapper: setsid --wait /bin/sh -c SCRIPT TAG ARGV…"""
        assert cmd[:4] == ["setsid", "--wait", "/bin/sh", "-c"], cmd
        return cmd[5], cmd[6:]

    async def hijack(self, exec_id: str, stdin: bool) -> FakeStream:
        ex = self.execs[exec_id]
        c = self.containers[ex.container]
        assert c.running, "an exec in a container that is not running"
        spec = ex.spec
        assert spec["AttachStdin"] is stdin and spec["Tty"] is False
        ex.tag, argv = self._unwrap(spec["Cmd"])
        env = {"PATH": IMAGE_PATH}
        env.update(item.split("=", 1) for item in spec["Env"])
        cwd = self.host_path(c, spec["WorkingDir"])
        ex.proc = await asyncio.create_subprocess_exec(
            *argv, env=env, cwd=str(cwd),
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        return FakeStream(ex.proc)

    def _run_signal(self, ex: FakeExec) -> None:
        cmd = ex.spec["Cmd"]
        assert cmd[:3] == ["/bin/sh", "-c", cmd[2]] and len(cmd) == 5, cmd
        tag, sig = cmd[3], cmd[4]
        target = next((e for e in self.execs.values() if e.tag == tag and e.proc), None)
        ex.exit_code = 0
        if target is not None and target.proc is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(target.proc.pid, getattr(signal, "SIG" + sig))

    def _kill_execs(self, container: str) -> None:
        for e in self.execs.values():
            if e.container == container and e.proc is not None and e.proc.returncode is None:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(e.proc.pid, signal.SIGKILL)

    def running_processes(self) -> list[int]:
        return [e.proc.pid for e in self.execs.values()
                if e.proc is not None and e.proc.returncode is None]


class FakeStream:
    """A hijacked exec stream: Docker's multiplexed frames out, stdin in."""

    def __init__(self, proc: asyncio.subprocess.Process) -> None:
        self._proc = proc
        self._out: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._pumps = [asyncio.create_task(self._pump(proc.stdout, 1)),
                       asyncio.create_task(self._pump(proc.stderr, 2))]
        self._ended = asyncio.create_task(self._end())
        self._buf = b""
        #: Pieces smaller than a frame and out of step with it, as a socket hands them.
        self.piece = 997

    async def _pump(self, reader: asyncio.StreamReader | None, kind: int) -> None:
        assert reader is not None
        while chunk := await reader.read(4096):
            await self._out.put(struct.pack(">BxxxI", kind, len(chunk)) + chunk)

    async def _end(self) -> None:
        await asyncio.gather(*self._pumps, return_exceptions=True)
        await self._proc.wait()
        await self._out.put(None)

    async def read(self, n: int) -> bytes:
        if not self._buf:
            item = await self._out.get()
            if item is None:
                self._out.put_nowait(None)
                return b""
            self._buf = item
        size = min(n, self.piece)
        piece, self._buf = self._buf[:size], self._buf[size:]
        return piece

    def write(self, data: bytes) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(data)

    async def drain(self) -> None:
        assert self._proc.stdin is not None
        await self._proc.stdin.drain()

    async def close_write(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()

    async def close(self) -> None:
        await self.close_write()
