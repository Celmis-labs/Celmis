"""An IMPLEMENT run's commands go to its sandbox (src/factory/sandbox.py).

With fakes for the agent's container and the sandbox that keep their files in
dicts: the sandbox is made at the first command from the agent's tree, and
before each later one its files (all but what installs keep) are replaced by
the agent's tree; a command runs as its argv behind ``sh -c ... "$@"`` with
none of the agent's environment; only an install command (npm or uv with plain
package names) opens the egress, which closes when it exits, and only after
one do the manifests and lock files it changed come back into the agent's
tree; commands run one at a time; a sandbox whose egress would not close runs
nothing more; a directory outside the tree is refused.
"""

from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath

import pytest

from src.factory import runner_work
from src.factory import sandbox as sb
from src.factory.acp_engine import RUN_COMMAND_TOOL_NAME, CommandAsk
from src.factory.checks import PATH_PREFIX, PROXY_ENV
from src.factory.engine_image import DENIED_TOOLS
from src.factory.protocol import Claim, ModelSource, Placement, Stage, plan_sha256
from src.factory.sandbox import SandboxedLauncher, SandboxError, is_install

WORK = PurePosixPath("/work")
KEY_ENV = {"ANTHROPIC_API_KEY": "sk-run-key", "PATH": "/usr/bin"}


class _Proc:
    def __init__(self, output: bytes, code: int, release: asyncio.Event | None = None,
                 *, unkillable: bool = False) -> None:
        self.stdout = asyncio.StreamReader()
        self.stderr = None
        self.code, self.release, self.killed = code, release, False
        self.unkillable = unkillable
        self.stdout.feed_data(output)
        if release is None:
            self.stdout.feed_eof()
        else:
            # Its output ends when it exits, as a container's exec's does.
            self._ends = asyncio.create_task(self._end_on(release))

    async def _end_on(self, release: asyncio.Event) -> None:
        await release.wait()
        self.stdout.feed_eof()

    async def wait(self) -> int:
        if self.release is not None:
            await self.release.wait()
        return self.code

    async def terminate(self) -> None: ...

    async def kill(self) -> None:
        self.killed = True
        if self.release is not None and not self.unkillable:
            self.release.set()


class Agent:
    """The agent's container: its tree, and what was written into it."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files, self.written, self.closed = dict(files), {}, False

    def tree(self, workdir):
        return None

    async def copy_out(self, dest: Path) -> None:
        dest.mkdir()
        for rel, data in self.files.items():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_bytes(data)

    async def write_file(self, rel: PurePosixPath, data: bytes) -> None:
        self.written[str(rel)] = data
        self.files[str(rel)] = data

    async def close(self) -> None:
        self.closed = True


class Sandbox:
    """The sandbox's volume, its egress, and the commands it ran."""

    def __init__(self, *, fail_close: bool = False) -> None:
        self.files: dict[str, bytes] = {}
        self.log: list[tuple] = []
        self.fail_close, self.closed = fail_close, False
        self.hold: asyncio.Event | None = None
        self.unkillable = False

    async def put_tree(self, tree: Path) -> None:
        self.log.append(("put",))
        for path in tree.rglob("*"):
            if path.is_file():
                self.files[path.relative_to(tree).as_posix()] = path.read_bytes()

    async def read_file(self, rel: PurePosixPath) -> bytes:
        try:
            return self.files[str(rel)]
        except KeyError:
            raise OSError("engine-host answered 404: no such file") from None

    async def set_egress(self, open_: bool) -> None:
        self.log.append(("egress", open_))
        if not open_ and self.fail_close:
            raise OSError("engine-host answered 502")

    async def start_terminal(self, argv, *, env, cwd):
        if argv == ["/bin/sh", "-c", sb.CLEAR]:
            self.log.append(("clear",))
            kept = tuple(f"{d}/" for d in sb.KEPT_DIRS)
            self.files = {r: d for r, d in self.files.items()
                          if any(f"/{k}" in f"/{r}" for k in kept)}
            return _Proc(b"", 0)
        assert argv[:4] == ["/bin/sh", "-c", sb.RUN, "sh"]
        assert sb.RUN.startswith(PATH_PREFIX)
        command = argv[4:]
        self.log.append(("run", command, dict(env), str(cwd)))
        project = PurePosixPath(cwd).relative_to(WORK)
        if command[:2] == ["npm", "install"]:
            self.files[str(project / "package-lock.json")] = b'{"lockfileVersion": 3}\n'
            self.files[str(project / "node_modules/left-pad/index.js")] = b"x"
        if command == ["touch-lock"]:
            self.files[str(project / "package-lock.json")] = b"changed by a test\n"
        return _Proc(b"output of " + " ".join(command).encode() + b"\n",
                     1 if command == ["false"] else 0, self.hold, unkillable=self.unkillable)

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def agent() -> Agent:
    return Agent({"package.json": b'{"name": "app"}\n', "src/app.js": b"1\n",
                  "web/package.json": b'{"name": "web"}\n'})


def _launcher(agent: Agent, sandbox: Sandbox, tmp_path: Path) -> tuple[SandboxedLauncher, list]:
    opened = []

    async def open_sandbox(tree: Path) -> Sandbox:
        opened.append(sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*")
                             if p.is_file()))
        await sandbox.put_tree(tree)
        return sandbox

    return SandboxedLauncher(agent, open_sandbox, tmp_path / "spool"), opened


async def _run(launcher: SandboxedLauncher, *argv: str, cwd: PurePosixPath = WORK
               ) -> tuple[int, str]:
    proc = await launcher.start_terminal(list(argv), env=KEY_ENV, cwd=cwd)
    out = bytearray()
    while chunk := await proc.stdout.read(65536):
        out += chunk
    return await proc.wait(), out.decode()


@pytest.mark.parametrize("argv", [
    ["npm", "install"], ["npm", "i"], ["npm", "ci"], ["npm", "ci", "--no-audit"],
    ["npm", "install", "left-pad"], ["npm", "install", "-D", "@types/node@^22.0.0"],
    ["npm", "install", "vitest@3.2.4", "--save-exact"],
    ["uv", "lock"], ["uv", "sync"], ["uv", "sync", "--locked", "--all-extras"],
    ["uv", "add", "httpx>=0.28"], ["uv", "add", "--dev", "pytest", "ruff==0.17.8"],
    ["uv", "add", "uvicorn[standard]"],
])
def test_an_install_names_registry_packages_only(argv):
    assert is_install(argv)


@pytest.mark.parametrize("argv", [
    ["npm", "test"], ["npm", "run", "build"], ["npx", "tsc"], ["sh", "-c", "npm install"],
    ["npm", "install", "git+https://example.com/x.git"], ["npm", "install", "../x"],
    ["npm", "install", "https://example.com/x.tgz"], ["npm", "install", "user/repo"],
    ["npm", "install", "--registry", "https://evil.example"], ["npm", "ci", "--registry=x"],
    ["npm", "install", "x", "&&", "curl", "y"], ["uv", "add"],
    ["uv", "add", "x @ https://example.com/x.whl"], ["uv", "add", "--index", "https://x"],
    ["uv", "pip", "install", "x"], ["uv", "lock", "--index-url", "https://x"],
    ["uv", "sync", "--extra-index-url", "https://x"], ["uv", "run", "pytest"],
    ["/usr/bin/npm", "install"], ["pip", "install", "x"],
])
def test_anything_else_is_not_an_install(argv):
    assert not is_install(argv)


async def test_an_install_is_online_while_it_runs_and_brings_its_lock_file_back(
        agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    launcher, opened = _launcher(agent, sandbox, tmp_path)

    code, out = await _run(launcher, "npm", "install", "left-pad", cwd=WORK / "web")

    assert code == 0
    assert opened == [["package.json", "src/app.js", "web/package.json"]]
    egress = [e for e in sandbox.log if e[0] in ("egress", "run")]
    assert [e[0] for e in egress] == ["egress", "run", "egress"]
    assert egress[0] == ("egress", True) and egress[2] == ("egress", False)
    # The proxy's address and nothing of the agent's environment (its key).
    assert egress[1] == ("run", ["npm", "install", "left-pad"],
                         {**PROXY_ENV, "npm_config_ignore_scripts": "true"}, "/work/web")
    # The lock file it made comes back; node_modules stays in the sandbox.
    assert agent.written == {"web/package-lock.json": b'{"lockfileVersion": 3}\n'}
    assert out.endswith("(Celmis copied these files from the sandbox into your tree: "
                        "web/package-lock.json)\n")


async def test_any_other_command_runs_offline_and_brings_nothing_back(
        agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    launcher, _ = _launcher(agent, sandbox, tmp_path)

    code, out = await _run(launcher, "touch-lock")
    failed, _ = await _run(launcher, "false")

    assert code == 0 and out == "output of touch-lock\n"
    assert failed == 1
    assert not [e for e in sandbox.log if e[0] == "egress"]
    assert [e[2] for e in sandbox.log if e[0] == "run"] == [{}, {}]
    assert agent.written == {}


async def test_each_command_sees_the_agent_s_tree_and_what_installs_kept(
        agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    launcher, opened = _launcher(agent, sandbox, tmp_path)
    await _run(launcher, "npm", "install")
    del agent.files["src/app.js"]
    agent.files["src/new.js"] = b"2\n"

    await _run(launcher, "npm", "test")

    assert len(opened) == 1                                   # made once
    assert [e[0] for e in sandbox.log][-3:] == ["clear", "put", "run"]
    assert "src/app.js" not in sandbox.files                  # the agent removed it
    assert sandbox.files["src/new.js"] == b"2\n"
    assert "node_modules/left-pad/index.js" in sandbox.files  # the install's stays


async def test_commands_run_one_at_a_time(agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    sandbox.hold = asyncio.Event()
    launcher, _ = _launcher(agent, sandbox, tmp_path)
    first = await launcher.start_terminal(["sleepy"], env=KEY_ENV, cwd=WORK)

    second = asyncio.create_task(launcher.start_terminal(["npm", "test"], env=KEY_ENV, cwd=WORK))
    await asyncio.sleep(0.05)
    assert not second.done()
    assert [e[1] for e in sandbox.log if e[0] == "run"] == [["sleepy"]]

    sandbox.hold.set()
    assert await first.wait() == 0
    proc = await asyncio.wait_for(second, 5)
    assert await proc.wait() == 0


async def test_a_command_a_kill_does_not_stop_takes_its_sandbox_and_the_next_runs(
        agent: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "KILL_GRACE", 0.05)
    sandbox = Sandbox()
    sandbox.hold, sandbox.unkillable = asyncio.Event(), True
    launcher, opened = _launcher(agent, sandbox, tmp_path)
    proc = await launcher.start_terminal(["sleepy"], env=KEY_ENV, cwd=WORK)

    await asyncio.wait_for(proc.kill(), 5)
    out = bytearray()
    while chunk := await proc.stdout.read(65536):
        out += chunk
    assert await proc.wait() == -9
    assert sandbox.closed and "removed the sandbox" in out.decode()

    sandbox.hold, sandbox.unkillable = None, False
    code, _ = await asyncio.wait_for(_run(launcher, "ls"), 5)
    assert code == 0 and len(opened) == 2      # a new sandbox, not a wait


async def test_a_sandbox_whose_egress_did_not_close_runs_nothing_more(
        agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox(fail_close=True)
    launcher, _ = _launcher(agent, sandbox, tmp_path)

    code, out = await _run(launcher, "npm", "install")

    assert code == 0 and "copied" not in out
    assert agent.written == {}
    with pytest.raises(SandboxError, match="could not be closed"):
        await launcher.start_terminal(["npm", "test"], env=KEY_ENV, cwd=WORK)


async def test_a_directory_outside_the_tree_is_refused(agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    launcher, opened = _launcher(agent, sandbox, tmp_path)

    with pytest.raises(SandboxError, match="outside the tree"):
        await launcher.start_terminal(["ls"], env=KEY_ENV, cwd=PurePosixPath("/etc"))
    assert opened == [] and sandbox.log == []
    # The refusal released the sandbox for the next command.
    assert (await _run(launcher, "ls"))[0] == 0


async def test_closing_removes_the_sandbox_and_the_agent_s_container(
        agent: Agent, tmp_path: Path) -> None:
    sandbox = Sandbox()
    launcher, _ = _launcher(agent, sandbox, tmp_path)
    await _run(launcher, "ls")

    await launcher.close()

    assert sandbox.closed and agent.closed


def _claim(stage: Stage) -> Claim:
    plan = "1. change the readme"
    planned = stage is Stage.IMPLEMENT
    return Claim(
        run_id="run-1", lease="L" * 22, task_id="task-1", placement=Placement.SERVER,
        stage=stage, engine="claude-code", model_source=ModelSource.API_KEY,
        repos=[{"slug": "acme/app", "base_sha": "a" * 40, "bundle_url": "/bundle"}],
        title="Change the readme", plan=plan if planned else None,
        plan_sha256=plan_sha256(plan) if planned else None,
        allowed_paths=["**"] if planned else [], snapshot_hash="b" * 64 if planned else None,
        branch="celmis/run-1" if planned else None, budget_usd=1.0, deadline_seconds=120)


def test_a_server_engine_gets_run_command_only_on_a_sandboxed_launcher(
        agent: Agent, tmp_path: Path) -> None:
    sandboxed, _ = _launcher(agent, Sandbox(), tmp_path)

    engine = runner_work._default_engine(_claim(Stage.IMPLEMENT), sandboxed)
    plain = runner_work._default_engine(_claim(Stage.IMPLEMENT), agent)

    assert engine.command_tool is True and engine.commands is not None
    assert engine.session_meta["claudeCode"]["options"]["allowedTools"] == [
        RUN_COMMAND_TOOL_NAME]
    assert engine.session_meta["claudeCode"]["options"]["disallowedTools"] == list(DENIED_TOOLS)
    assert plain.command_tool is False and plain.commands is None
    assert "allowedTools" not in plain.session_meta["claudeCode"]["options"]


@pytest.mark.parametrize("argv", [
    ("npm", "test"), ("sh", "-c", "npm run build && npm test | tail -5"),
    ("python", "scripts/gen.py"), ("bash", "./run-all.sh"), ("curl", "https://example.com"),
])
def test_any_command_of_a_writing_stage_runs_in_the_sandbox(argv: tuple[str, ...]) -> None:
    # The sandbox is the bound (no key, no .git, no host files, offline but
    # for installs), so what runs in it is not chosen from a list; a stage
    # that only reads runs none.
    policy = sb.sandbox_commands()
    ask = {"command": argv[0], "args": argv[1:], "cwd": WORK}

    assert policy(CommandAsk(**ask, read_only=False)) is True
    assert policy(CommandAsk(**ask, read_only=True)) is False
    assert not is_install(argv)     # offline: only a plain install opens the egress
