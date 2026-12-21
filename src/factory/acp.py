"""A JSON-RPC 2.0 client over an Agent Client Protocol agent's stdio.

Followed: ACP protocol version 1, schema release ``schema-v1.39.0``
(agentclientprotocol/agent-client-protocol, 2026-12-16), and the transport page
(https://agentclientprotocol.com/protocol/transports): one UTF-8 JSON-RPC
message per line, delimited by ``\\n``, never containing an embedded newline;
the agent writes nothing but ACP messages to stdout and MAY log to stderr.

This module knows framing and correlation, nothing about sessions: what the
messages mean is :mod:`src.factory.acp_engine`.

What it promises:

* the child gets EXACTLY the environment passed in (no inheritance from the
  runner), in its own process group, with ``cwd`` as given;
* a line longer than ``max_line`` is discarded up to its newline, and a line
  that is not a JSON-RPC message is skipped; neither stops the connection;
* a request waits at most its timeout; when the agent exits, every waiting
  request fails with :class:`AcpClosed` instead of hanging;
* :meth:`AcpConnection.close` is idempotent: terminate the group, wait, kill.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

#: The ACP major version this client speaks.
PROTOCOL_VERSION = 1

#: A line from the agent longer than this is dropped (bytes, without the newline).
MAX_LINE = 4 * 1024 * 1024
#: How much of the agent's stderr is kept for a person reading a failure.
STDERR_TAIL = 16_000
#: Seconds between SIGTERM to the agent's process group and SIGKILL.
TERMINATE_GRACE = 3.0
#: Requests from the agent served at once; past this the agent gets an error.
MAX_IN_FLIGHT = 64
#: Requests from the agent served at once; past this the agent gets an error.
MAX_IN_FLIGHT = 64

# JSON-RPC 2.0 error codes (and ACP's, which use the server-error range).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
#: ACP-specific errors live in -32000..-32099; a refusal by policy is one.
REFUSED = -32000

Handler = Callable[[dict[str, Any]], Awaitable[Any]]
#: Called inline by the reader, so notifications are seen in the order they came.
#: It must not block: anything slow belongs in a task of its own.
NotificationHandler = Callable[[str, dict[str, Any]], None]


class AcpError(RuntimeError):
    """Something went wrong talking to the agent."""


class AcpClosed(AcpError):
    """The agent's process is gone; nothing more will arrive."""


class AcpTimeout(AcpError):
    """The agent did not answer a request in time."""


class RemoteError(AcpError):
    """The agent answered a request with a JSON-RPC error."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.data = code, message, data


class RpcRefusal(Exception):  # noqa: N818 — raised by a handler, becomes an error response
    """Raised by a request handler: answer the agent with this JSON-RPC error."""

    def __init__(self, message: str, code: int = REFUSED) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class AcpConnection:
    """One agent process and the JSON-RPC conversation with it."""

    def __init__(self, process: asyncio.subprocess.Process, *, max_line: int = MAX_LINE) -> None:
        self._proc = process
        self._max_line = max_line
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._handlers: dict[str, Handler] = {}
        self._on_notification: NotificationHandler | None = None
        self._write_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._stderr: deque[str] = deque()
        self._stderr_len = 0
        self._closed = asyncio.Event()
        self._closing = False
        #: Lines dropped as oversized or malformed; for tests and diagnostics.
        self.dropped = 0
        self._reader = asyncio.create_task(self._read_stdout(), name="acp-stdout")
        self._err_reader = asyncio.create_task(self._read_stderr(), name="acp-stderr")

    # ── start / stop ──────────────────────────────────────────────

    @classmethod
    async def spawn(cls, argv: Sequence[str], *, env: Mapping[str, str], cwd: Path,
                    max_line: int = MAX_LINE) -> AcpConnection:
        """Start ``argv`` with ``env`` as its WHOLE environment and talk ACP to it.

        ``argv[0]`` is looked up on the ``PATH`` in ``env``, not the runner's."""
        if not argv:
            raise AcpError("no command to start")
        env = {str(k): str(v) for k, v in env.items()}
        process = await asyncio.create_subprocess_exec(
            *argv, env=env, cwd=str(cwd),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # Its own group: closing kills what the agent started, too.
            start_new_session=True,
        )
        return cls(process, max_line=max_line)

    @property
    def pid(self) -> int:
        return self._proc.pid

    @property
    def returncode(self) -> int | None:
        return self._proc.returncode

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def stderr_tail(self) -> str:
        return "".join(self._stderr)[-STDERR_TAIL:]

    async def wait_closed(self) -> None:
        await self._closed.wait()

    async def close(self, grace: float | None = None) -> None:
        """Terminate the agent's process group, then kill it. Idempotent."""
        grace = TERMINATE_GRACE if grace is None else grace
        if self._closing:
            await self._closed.wait()
            return
        self._closing = True
        with contextlib.suppress(Exception):
            if self._proc.stdin and not self._proc.stdin.is_closing():
                self._proc.stdin.close()
        if self._proc.returncode is None:
            _signal_group(self._proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(self._proc.wait(), grace)
            except TimeoutError:
                _signal_group(self._proc.pid, signal.SIGKILL)
                await self._proc.wait()
        # Whatever the agent left behind in its group goes too.
        _signal_group(self._proc.pid, signal.SIGKILL)
        me = asyncio.current_task()
        tasks = [t for t in (self._reader, self._err_reader, *self._tasks) if t is not me]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(BaseException):
                await task
        self._fail_pending(AcpClosed("the agent was stopped"))
        self._closed.set()

    # ── handlers ──────────────────────────────────────────────────

    def on_request(self, method: str, handler: Handler) -> None:
        """Serve ``method`` when the agent calls it. Unregistered methods get
        "method not found"."""
        self._handlers[method] = handler

    def on_notification(self, handler: NotificationHandler) -> None:
        self._on_notification = handler

    # ── outgoing ──────────────────────────────────────────────────

    async def request(self, method: str, params: dict[str, Any], *,
                      timeout: float | None = 60.0) -> Any:
        """Call ``method`` on the agent and wait for its result."""
        if self._closed.is_set() or self._closing:
            raise AcpClosed("the agent is not running")
        self._next_id += 1
        rid = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[rid] = future
        try:
            await self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            if timeout is None:
                return await future
            try:
                return await asyncio.wait_for(future, timeout)
            except TimeoutError as exc:
                raise AcpTimeout(f"{method}: no answer in {timeout:g}s") from exc
        finally:
            self._pending.pop(rid, None)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _send(self, message: dict[str, Any]) -> None:
        # json.dumps escapes every newline inside strings, so one message is one line.
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        stdin = self._proc.stdin
        if stdin is None or stdin.is_closing():
            raise AcpClosed("the agent's stdin is closed")
        async with self._write_lock:
            try:
                stdin.write(line.encode("utf-8"))
                await stdin.drain()
            except (ConnectionError, RuntimeError) as exc:
                raise AcpClosed("the agent's stdin is closed") from exc

    # ── incoming ──────────────────────────────────────────────────

    async def _read_stdout(self) -> None:
        stdout = self._proc.stdout
        assert stdout is not None
        buf = bytearray()
        skipping = False   # inside an oversized line: drop until its newline
        try:
            while True:
                chunk = await stdout.read(65536)
                if not chunk:
                    break
                buf += chunk
                while True:
                    nl = buf.find(b"\n")
                    if nl < 0:
                        if len(buf) > self._max_line:
                            if not skipping:
                                self.dropped += 1
                                log.warning("acp: dropped a line over %d bytes", self._max_line)
                            skipping = True
                            buf.clear()
                        break
                    line = bytes(buf[:nl])
                    del buf[:nl + 1]
                    if skipping:
                        skipping = False
                        continue
                    if len(line) > self._max_line:
                        self.dropped += 1
                        log.warning("acp: dropped a line over %d bytes", self._max_line)
                        continue
                    if self._dispatch(line):
                        # A request handler was started: let it run up to its
                        # first await, so whatever it reports comes before what
                        # the next line reports.
                        await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — a broken pipe ends the conversation, not the runner
            log.exception("acp: reading the agent's stdout failed")
        finally:
            self._fail_pending(AcpClosed("the agent exited"))
            if not self._closing:
                # The agent went away on its own; reap it so nothing is left.
                self._spawn(self._reap())

    async def _reap(self) -> None:
        with contextlib.suppress(Exception):
            await self._proc.wait()
        if not self._closing:
            await self.close(grace=0.5)

    async def _read_stderr(self) -> None:
        stderr = self._proc.stderr
        assert stderr is not None
        while True:
            chunk = await stderr.read(8192)
            if not chunk:
                return
            text = chunk.decode("utf-8", "replace")
            self._stderr.append(text)
            self._stderr_len += len(text)
            while self._stderr_len > STDERR_TAIL and len(self._stderr) > 1:
                self._stderr_len -= len(self._stderr.popleft())

    def _dispatch(self, line: bytes) -> bool:
        """Handle one line. True when it started a request handler."""
        if not line.strip():
            return False
        try:
            message = json.loads(line)
        except (ValueError, UnicodeDecodeError, RecursionError):
            self.dropped += 1
            log.warning("acp: skipped a line that is not JSON")
            return False
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self.dropped += 1
            log.warning("acp: skipped a message that is not JSON-RPC 2.0")
            return False
        method = message.get("method")
        if isinstance(method, str):
            params = message.get("params")
            if not isinstance(params, dict):
                params = {}
            rid = message.get("id")
            if "id" in message and isinstance(rid, int | str) and not isinstance(rid, bool):
                if len(self._tasks) >= MAX_IN_FLIGHT:
                    self._spawn(self._reply_error(rid, INTERNAL_ERROR, "too many requests at once"))
                    return False
                self._spawn(self._serve(rid, method, params))
                return True
            if "id" in message:
                self.dropped += 1
                return False
            if self._on_notification is not None:
                try:
                    self._on_notification(method, params)
                except Exception:  # noqa: BLE001 — one bad notification is not the end of the run
                    log.exception("acp: handling %s failed", method)
            return False
        rid = message.get("id")
        future = self._pending.get(rid) if isinstance(rid, int) else None
        if future is None or future.done():
            self.dropped += 1
            return False
        if "error" in message:
            err = message["error"] if isinstance(message["error"], dict) else {}
            code = err.get("code")
            future.set_exception(RemoteError(
                code if isinstance(code, int) else INTERNAL_ERROR,
                str(err.get("message", ""))[:2000], err.get("data")))
        else:
            future.set_result(message.get("result"))
        return False

    async def _serve(self, rid: Any, method: str, params: dict[str, Any]) -> None:
        handler = self._handlers.get(method)
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": rid}
        if handler is None:
            reply["error"] = {"code": METHOD_NOT_FOUND, "message": f"{method} is not served"}
        else:
            try:
                reply["result"] = await handler(params)
            except RpcRefusal as exc:
                reply["error"] = {"code": exc.code, "message": exc.message}
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — the agent gets an error, the runner goes on
                log.exception("acp: serving %s failed", method)
                reply["error"] = {"code": INTERNAL_ERROR, "message": "internal error"}
        with contextlib.suppress(AcpClosed):
            await self._send(reply)

    async def _reply_error(self, rid: Any, code: int, message: str) -> None:
        with contextlib.suppress(AcpClosed):
            await self._send({"jsonrpc": "2.0", "id": rid,
                              "error": {"code": code, "message": message}})

    async def _reply_error(self, rid: Any, code: int, message: str) -> None:
        with contextlib.suppress(AcpClosed):
            await self._send({"jsonrpc": "2.0", "id": rid,
                              "error": {"code": code, "message": message}})

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _fail_pending(self, exc: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)


def _signal_group(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


__all__ = [
    "INVALID_PARAMS",
    "MAX_LINE",
    "METHOD_NOT_FOUND",
    "PROTOCOL_VERSION",
    "REFUSED",
    "AcpClosed",
    "AcpConnection",
    "AcpError",
    "AcpTimeout",
    "RemoteError",
    "RpcRefusal",
]

