"""AcpEngine starts no program and opens no file itself: its launcher does (§17.3 item 2).

A launcher here whose tree is in memory and whose terminals are recorded: the
fake agent's "full" scenario reads, writes and asks for a command, and every
one of those reaches the launcher while the directory the runner named stays
as it was. On code that served fs/* or terminal/create in the runner's own
process, the directory changes and the launcher records nothing.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

from src.factory.acp import RpcRefusal
from src.factory.acp_engine import AcpEngine, allow_commands
from src.factory.engine_launch import (
    EngineLauncher,
    LocalLauncher,
    LocalProcess,
    check_raw_path,
    check_writable,
    slice_lines,
)
from src.factory.engines import EngineSpec, EngineStart, Launch
from src.factory.protocol import EventType, Placement, Stage
from tests.factory.test_the_acp_engine import FAKE, GIVEN, _claim


class MemoryTree:
    def __init__(self) -> None:
        self.root = PurePosixPath("/virtual/tree")
        self.files = {PurePosixPath("README.md"): "line one\nline two\n"}
        self.ops: list[tuple[str, str]] = []

    def locate(self, raw: Any) -> PurePosixPath:
        path = PurePosixPath(check_raw_path(raw))
        if not path.is_absolute():
            path = self.root / path
        if not path.is_relative_to(self.root):
            raise RpcRefusal("refused: outside the working tree")
        return path.relative_to(self.root)

    def inside(self, raw: Any) -> bool:
        try:
            self.locate(raw)
        except RpcRefusal:
            return False
        return True

    async def read_text(self, rel: PurePosixPath, line: int | None, limit: int | None) -> str:
        self.ops.append(("read", str(rel)))
        if rel not in self.files:
            raise RpcRefusal("no such file")
        return slice_lines(self.files[rel], line, limit)

    async def write_text(self, rel: PurePosixPath, content: str) -> None:
        check_writable(rel)
        self.ops.append(("write", str(rel)))
        self.files[rel] = content


class RecordingLauncher:
    def __init__(self, scratch: Path) -> None:
        self.memory = MemoryTree()
        self.agents: list[tuple[str, ...]] = []
        self.terminals: list[tuple[tuple[str, ...], str]] = []
        self._local = LocalLauncher()
        self._scratch = scratch

    def tree(self, workdir: Path) -> MemoryTree:
        return self.memory

    async def start_agent(self, argv: Sequence[str], *, env: Mapping[str, str],
                          cwd: PurePath) -> LocalProcess:
        self.agents.append(tuple(argv))
        return await self._local.start_agent(argv, env=env, cwd=self._scratch)

    async def start_terminal(self, argv: Sequence[str], *, env: Mapping[str, str],
                             cwd: PurePath) -> LocalProcess:
        self.terminals.append((tuple(argv), str(cwd)))
        return await self._local.start_terminal(argv, env=env, cwd=self._scratch)


def _spec() -> EngineSpec:
    return EngineSpec(name="opencode", title="Fake agent",
                      launch={Placement.LOCAL: Launch.ACP, Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE), "full"))


def test_the_default_launcher_is_the_local_one():
    engine = AcpEngine(_spec())
    assert isinstance(engine.launcher, LocalLauncher)
    assert isinstance(engine.launcher, EngineLauncher)


async def test_files_and_commands_go_to_the_launcher_and_never_to_the_runner_s_tree(
        tmp_path: Path):
    workdir = tmp_path / "runner-tree"
    workdir.mkdir()
    (workdir / "README.md").write_text("the runner's copy\n")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    launcher = RecordingLauncher(scratch)
    assert isinstance(launcher, EngineLauncher)
    engine = AcpEngine(_spec(), launcher=launcher,
                       commands=allow_commands([(sys.executable, "-c")]),
                       session_meta={"claudeCode": {"options": {"settingSources": []}}})
    session = await engine.start(EngineStart(claim=_claim(Stage.IMPLEMENT), workdir=workdir,
                                             env=dict(GIVEN)))
    events = []
    async for event in session.events():
        events.append(event)
        if event.type is EventType.PERMISSION:
            await session.answer("allow")
    await asyncio.wait_for(session.stop(), 20)
    report = next(json.loads(e.text.split("REPORT ", 1)[1]) for e in events
                  if e.type is EventType.MESSAGE and "REPORT " in e.text)

    assert report["read_inside"] == ["ok", {"content": "line one\nline two\n"}]
    assert report["write_inside"] == ["ok", {}]
    assert launcher.memory.files[PurePosixPath("new/out.txt")] == "written"
    assert ("read", "README.md") in launcher.memory.ops
    assert ("write", "new/out.txt") in launcher.memory.ops
    # The runner's directory is exactly as it was.
    assert sorted(p.name for p in workdir.iterdir()) == ["README.md"]
    assert (workdir / "README.md").read_text() == "the runner's copy\n"
    # The command went to the launcher, with the tree's own path as its cwd.
    assert [cwd for _, cwd in launcher.terminals] == ["/virtual/tree"]
    assert launcher.agents == [_spec().acp_command]
