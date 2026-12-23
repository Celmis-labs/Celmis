"""The Docker Engine API, over its unix socket: the calls engine-host makes.

Plain HTTP through httpx's UDS transport for everything but one thing: an
exec's stdio. Docker serves that by taking the HTTP connection over ("hijack",
``Upgrade: tcp``) and speaking its multiplexed stream on the bare socket, both
ways, which no HTTP client models; :class:`SocketStream` does it with asyncio's
unix connection. Both are injected, so the tests drive engine-host against a
fake Docker without one (tests/engine_host/fake_docker.py).

No third-party Docker SDK: the calls are few, and each is visible here.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from src.engine_host.config import EngineHostConfig


class DockerError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"docker {status}: {message}")
        self.status = status
        self.message = message


class RawStream(Protocol):
    """A hijacked connection: Docker's multiplexed stream out, raw stdin in."""

    async def read(self, n: int) -> bytes: ...

    def write(self, data: bytes) -> None: ...

    async def drain(self) -> None: ...

    async def close_write(self) -> None: ...

    async def close(self) -> None: ...


#: Starts an exec and returns its stream: (exec id, attach stdin) → stream.
Hijacker = Callable[[str, bool], Awaitable[RawStream]]


class SocketStream:
    """A hijacked unix-socket connection to the Docker daemon."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader, self._writer = reader, writer

    async def read(self, n: int) -> bytes:
        return await self._reader.read(n)

    def write(self, data: bytes) -> None:
        self._writer.write(data)

    async def drain(self) -> None:
        await self._writer.drain()

    async def close_write(self) -> None:
        # Half-close: Docker reads EOF and closes the exec's stdin.
        with contextlib.suppress(OSError, RuntimeError):
            if self._writer.can_write_eof():
                self._writer.write_eof()

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(OSError, RuntimeError):
            await self._writer.wait_closed()


def socket_hijacker(cfg: EngineHostConfig) -> Hijacker:
    """``POST /exec/{id}/start`` with ``Upgrade: tcp`` on a new connection."""

    async def start(exec_id: str, stdin: bool) -> RawStream:
        reader, writer = await asyncio.open_unix_connection(cfg.docker_socket,
                                                            limit=1024 * 1024)
        body = json.dumps({"Detach": False, "Tty": False}).encode()
        head = (f"POST /{cfg.docker_api}/exec/{quote(exec_id, safe='')}/start HTTP/1.1\r\n"
                "Host: docker\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\n")
        writer.write(head.encode("ascii") + body)
        await writer.drain()
        status_line = await reader.readline()
        parts = status_line.decode("latin-1").split(" ", 2)
        status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        length = 0
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
            key, _, value = line.decode("latin-1").partition(":")
            if key.strip().lower() == "content-length" and value.strip().isdigit():
                length = int(value.strip())
        if status not in (101, 200):
            detail = await reader.read(min(length, 65536)) if length else b""
            writer.close()
            raise DockerError(status, detail.decode("utf-8", "replace")[:500])
        return SocketStream(reader, writer)

    return start


class DockerApi:
    """The Docker calls engine-host makes, and nothing else."""

    def __init__(self, cfg: EngineHostConfig, *,
                 transport: httpx.AsyncBaseTransport | None = None,
                 hijacker: Hijacker | None = None) -> None:
        self.cfg = cfg
        self._http = httpx.AsyncClient(
            transport=transport or httpx.AsyncHTTPTransport(uds=cfg.docker_socket),
            base_url=f"http://docker/{cfg.docker_api}",
            timeout=httpx.Timeout(60.0, read=None))
        self._hijack = hijacker or socket_hijacker(cfg)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, *, ok: tuple[int, ...] = (200, 201, 204),
                    **kwargs: Any) -> httpx.Response:
        response = await self._http.request(method, path, **kwargs)
        if response.status_code not in ok:
            raise DockerError(response.status_code, _message(response))
        return response

    # ── objects ───────────────────────────────────────────────────

    async def ping(self) -> None:
        await self._call("GET", "/_ping")

    async def create_volume(self, spec: dict[str, Any]) -> None:
        await self._call("POST", "/volumes/create", json=spec)

    async def remove_volume(self, name: str) -> None:
        await self._call("DELETE", f"/volumes/{_q(name)}", ok=(204, 404))

    async def create_network(self, spec: dict[str, Any]) -> str:
        r = await self._call("POST", "/networks/create", json=spec)
        return str(r.json()["Id"])

    async def inspect_network(self, name: str) -> dict[str, Any] | None:
        r = await self._call("GET", f"/networks/{_q(name)}", ok=(200, 404))
        return r.json() if r.status_code == 200 else None

    async def connect(self, network: str, spec: dict[str, Any]) -> None:
        await self._call("POST", f"/networks/{_q(network)}/connect", json=spec)

    async def disconnect(self, network: str, container: str) -> None:
        await self._call("POST", f"/networks/{_q(network)}/disconnect",
                         json={"Container": container, "Force": True}, ok=(200, 404))

    async def remove_network(self, name: str) -> None:
        await self._call("DELETE", f"/networks/{_q(name)}", ok=(204, 404))

    async def create_container(self, name: str, spec: dict[str, Any]) -> str:
        r = await self._call("POST", "/containers/create", params={"name": name}, json=spec)
        return str(r.json()["Id"])

    async def start(self, container: str) -> None:
        await self._call("POST", f"/containers/{_q(container)}/start", ok=(204, 304))

    async def kill(self, container: str) -> None:
        await self._call("POST", f"/containers/{_q(container)}/kill", ok=(204, 404, 409))

    async def remove_container(self, container: str) -> None:
        await self._call("DELETE", f"/containers/{_q(container)}",
                         params={"force": "true", "v": "false"}, ok=(204, 404))

    async def list_containers(self, filters: dict[str, list[str]]) -> list[dict[str, Any]]:
        r = await self._call("GET", "/containers/json",
                             params={"all": "true", "filters": json.dumps(filters)})
        return list(r.json())

    async def list_networks(self, filters: dict[str, list[str]]) -> list[dict[str, Any]]:
        r = await self._call("GET", "/networks", params={"filters": json.dumps(filters)})
        return list(r.json())

    async def list_volumes(self, filters: dict[str, list[str]]) -> list[dict[str, Any]]:
        r = await self._call("GET", "/volumes", params={"filters": json.dumps(filters)})
        return list(r.json().get("Volumes") or [])

    # ── archives ──────────────────────────────────────────────────

    async def put_archive(self, container: str, path: str,
                          body: bytes | AsyncIterator[bytes]) -> None:
        await self._call("PUT", f"/containers/{_q(container)}/archive",
                         params={"path": path, "noOverwriteDirNonDir": "true"},
                         content=body, headers={"content-type": "application/x-tar"})

    @contextlib.asynccontextmanager
    async def get_archive(self, container: str, path: str) -> AsyncIterator[AsyncIterator[bytes]]:
        async with self._http.stream("GET", f"/containers/{_q(container)}/archive",
                                     params={"path": path}) as response:
            if response.status_code != 200:
                await response.aread()
                raise DockerError(response.status_code, _message(response))
            yield response.aiter_bytes()

    # ── execs ─────────────────────────────────────────────────────

    async def exec_create(self, container: str, spec: dict[str, Any]) -> str:
        r = await self._call("POST", f"/containers/{_q(container)}/exec", json=spec)
        return str(r.json()["Id"])

    async def exec_start(self, exec_id: str, *, stdin: bool) -> RawStream:
        return await self._hijack(exec_id, stdin)

    async def exec_run_detached(self, exec_id: str) -> None:
        await self._call("POST", f"/exec/{_q(exec_id)}/start",
                         json={"Detach": True, "Tty": False})

    async def exec_inspect(self, exec_id: str) -> dict[str, Any]:
        r = await self._call("GET", f"/exec/{_q(exec_id)}/json")
        return dict(r.json())


def _q(value: str) -> str:
    return quote(value, safe="")


def _message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:500]
    return str(data.get("message", ""))[:500] if isinstance(data, dict) else str(data)[:500]


__all__ = ["DockerApi", "DockerError", "Hijacker", "RawStream", "SocketStream",
           "socket_hijacker"]
