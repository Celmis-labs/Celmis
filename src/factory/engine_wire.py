"""What the runner and engine-host say to each other, spelled once (§17.3).

Both sides import this: the routes, the two headers, the path the run volume
is mounted at inside an engine container, and the framing of a program's
output.

THE OUTPUT FRAMING is Docker's own for a non-TTY attach, plus one frame type of
ours: an 8-byte header ``[type, 0, 0, 0, size (uint32, big-endian)]`` and
``size`` bytes. Type 1 is stdout, 2 is stderr, :data:`EXIT` (3) is the last
frame of a stream, a JSON object ``{"exit_code": int | null}``. engine-host
reads Docker's frames one by one and writes them out again, so a stream that
Docker ended in the middle of a frame cannot make the exit frame part of a
payload; and what runs in the container writes only payloads, never headers.

Starts no program.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass
from typing import Any

#: Where the run volume (the worktree) is mounted in every engine container.
ENGINE_WORKDIR = "/work"

#: ``Authorization: Bearer <the shared secret>`` on every request.
AUTH_HEADER = "authorization"
#: The run's lease, on every request about a run after the one that creates it.
LEASE_HEADER = "x-celmis-run-lease"

STDIN, STDOUT, STDERR, EXIT = 0, 1, 2, 3
HEADER = struct.Struct(">BxxxI")
#: Largest frame either side accepts.
MAX_FRAME = 8 * 1024 * 1024

#: A run id as engine-host names its container, network and volume after it.
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def health_path() -> str:
    return "/v1/health"


def runs_path() -> str:
    return "/v1/runs"


def run_path(run_id: str) -> str:
    return f"/v1/runs/{run_id}"


def tree_path(run_id: str) -> str:
    return f"/v1/runs/{run_id}/tree"


def file_path(run_id: str) -> str:
    return f"/v1/runs/{run_id}/file"


def egress_path(run_id: str) -> str:
    return f"/v1/runs/{run_id}/egress"


def execs_path(run_id: str) -> str:
    return f"/v1/runs/{run_id}/execs"


def exec_output_path(run_id: str, exec_id: str) -> str:
    return f"/v1/runs/{run_id}/execs/{exec_id}/output"


def exec_stdin_path(run_id: str, exec_id: str) -> str:
    return f"/v1/runs/{run_id}/execs/{exec_id}/stdin"


def exec_stdin_close_path(run_id: str, exec_id: str) -> str:
    return f"/v1/runs/{run_id}/execs/{exec_id}/stdin/close"


def exec_signal_path(run_id: str, exec_id: str) -> str:
    return f"/v1/runs/{run_id}/execs/{exec_id}/signal"


def encode_frame(kind: int, payload: bytes) -> bytes:
    if len(payload) > MAX_FRAME:
        raise ValueError("frame too large")
    return HEADER.pack(kind, len(payload)) + payload


def exit_frame(exit_code: int | None) -> bytes:
    return encode_frame(EXIT, json.dumps({"exit_code": exit_code}).encode())


class FrameError(ValueError):
    """Bytes that are not a stream of frames."""


@dataclass(frozen=True)
class Frame:
    kind: int
    payload: bytes

    def exit_code(self) -> int | None:
        data: Any = json.loads(self.payload)
        code = data.get("exit_code") if isinstance(data, dict) else None
        return code if isinstance(code, int) and not isinstance(code, bool) else None


class FrameReader:
    """Frames out of bytes that arrive in pieces of any size."""

    def __init__(self, *, kinds: frozenset[int] = frozenset({STDIN, STDOUT, STDERR, EXIT}),
                 max_frame: int = MAX_FRAME) -> None:
        self._buf = bytearray()
        self._kinds = kinds
        self._max = max_frame

    def feed(self, data: bytes) -> list[Frame]:
        self._buf += data
        frames = []
        while len(self._buf) >= HEADER.size:
            kind, size = HEADER.unpack_from(self._buf)
            if kind not in self._kinds or self._buf[1:4] != b"\x00\x00\x00":
                raise FrameError(f"not a frame header: {bytes(self._buf[:8])!r}")
            if size > self._max:
                raise FrameError(f"a frame of {size} bytes")
            if len(self._buf) < HEADER.size + size:
                break
            frames.append(Frame(kind, bytes(self._buf[HEADER.size:HEADER.size + size])))
            del self._buf[:HEADER.size + size]
        return frames

    @property
    def pending(self) -> int:
        """Bytes of an unfinished frame."""
        return len(self._buf)


__all__ = [
    "AUTH_HEADER",
    "ENGINE_WORKDIR",
    "EXIT",
    "LEASE_HEADER",
    "MAX_FRAME",
    "RUN_ID",
    "STDERR",
    "STDIN",
    "STDOUT",
    "Frame",
    "FrameError",
    "FrameReader",
    "encode_frame",
    "exit_frame",
]
