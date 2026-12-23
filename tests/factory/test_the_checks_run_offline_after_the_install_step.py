"""A VERIFY run's commands (src/factory/checks.py, design §4.3, §9.3, D9).

With a launcher that records what reaches the run's checks container: the
install step runs only when the tree has a requirements.txt or a
package-lock.json, with the egress proxy in the run's network and the proxy's
address in its environment; the proxy leaves before the first check, which
runs offline with no proxy in its environment; when the proxy cannot leave,
no check runs. Each command comes back passed or failed with its exit code and
the end of its output (not run when the shell cannot find or run its program), a command past its time is killed and failed, and after
a stop the rest are not run.
"""

from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath

import pytest

from src.factory import checks
from src.factory.checks import PROXY_ENV, install_steps, run_checks


class _Proc:
    def __init__(self, code: int, output: bytes, *, hang: bool = False) -> None:
        self.stdout = asyncio.StreamReader()
        self.stderr = None
        self.killed = False
        self._code, self._hang = code, hang
        self.stdout.feed_data(output)
        if not hang:
            self.stdout.feed_eof()

    async def wait(self) -> int:
        if self._hang:
            await asyncio.sleep(3600)
        return self._code

    async def kill(self) -> None:
        self.killed = True
        self.stdout.feed_eof()


class _Tree:
    root = PurePosixPath("/work")


class Launcher:
    """Records the egress switches and the commands, in order."""

    def __init__(self, *, fail_close: bool = False, hang: str = "") -> None:
        self.log: list[tuple] = []
        self.fail_close, self.hang = fail_close, hang
        self.procs: list[_Proc] = []

    def tree(self, workdir: Path) -> _Tree:
        return _Tree()

    async def set_egress(self, open_: bool) -> None:
        self.log.append(("egress", open_))
        if not open_ and self.fail_close:
            raise OSError("engine-host answered 502: docker: cannot disconnect")

    async def start_terminal(self, argv, *, env, cwd):
        script = argv[2]
        self.log.append(("run", script.removeprefix(checks.PATH_PREFIX), dict(env), str(cwd)))
        assert argv[:2] == ["/bin/sh", "-c"] and script.startswith(checks.PATH_PREFIX)
        code = 127 if "missing" in script else 1 if "fail" in script else 0
        proc = _Proc(code, b"x" * 9000 + f"\nend of {script[-12:]}".encode(),
                     hang=bool(self.hang) and self.hang in script)
        self.procs.append(proc)
        return proc


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "app.py").write_text("x = 1\n")
    return tmp_path


async def test_verify_runs_with_network_none_after_install(tree: Path):
    (tree / "requirements.txt").write_text("requests\n")
    (tree / "package-lock.json").write_text("{}\n")
    launcher = Launcher()
    results = await run_checks(launcher, tree, ["pytest -q", "make fail"])
    kinds = [entry[0] if entry[0] == "egress" else entry[1].split()[0]
             for entry in launcher.log]
    assert kinds == ["egress", "python3", "npm", "egress", "pytest", "make"]
    assert launcher.log[0] == ("egress", True) and launcher.log[3] == ("egress", False)
    for _, _, env, cwd in launcher.log[1:3]:
        assert env == dict(PROXY_ENV) and cwd == "/work"
        assert env["HTTPS_PROXY"] == "http://factory-egress-proxy:3128"
    for _, _, env, cwd in launcher.log[4:]:
        assert env == {} and cwd == "/work"
    assert [(r.kind, r.outcome, r.exit_code) for r in results] == [
        ("install", "passed", 0), ("install", "passed", 0),
        ("check", "passed", 0), ("check", "failed", 1)]
    assert results[2].command == "pytest -q"
    # The end of the output, not all of it.
    assert len(results[3].output) == checks.OUTPUT_TAIL
    assert results[3].output.endswith("; make fail")


async def test_no_install_step_and_no_proxy_without_a_lockfile(tree: Path):
    assert install_steps(tree) == []
    launcher = Launcher()
    results = await run_checks(launcher, tree, ["pytest -q"])
    assert [e[0] for e in launcher.log] == ["run"]
    assert [r.outcome for r in results] == ["passed"]


def test_a_uv_project_at_the_root_or_one_level_down_is_synced_from_its_lock(tree: Path):
    for where in (tree, tree / "companion", tree / "web", tree / ".hidden", tree / "bad name"):
        where.mkdir(exist_ok=True)
        (where / "uv.lock").write_text("version = 1\n")
        (where / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    (tree / "web" / "pyproject.toml").unlink()          # a lock without its project
    (tree / "deep").mkdir()
    (tree / "deep" / "inner").mkdir()
    (tree / "deep" / "inner" / "uv.lock").write_text("version = 1\n")
    assert install_steps(tree) == ["uv sync --locked", "uv sync --locked --directory companion"]
    assert "UV_CACHE_DIR=" in checks.PATH_PREFIX and "UV_PYTHON_DOWNLOADS=never" in (
        checks.PATH_PREFIX)


async def test_a_lockfile_that_is_a_symlink_asks_for_nothing(tree: Path):
    (tree / "elsewhere.txt").write_text("requests\n")
    (tree / "requirements.txt").symlink_to(tree / "elsewhere.txt")
    assert install_steps(tree) == []


async def test_when_the_proxy_cannot_leave_no_check_runs(tree: Path):
    (tree / "requirements.txt").write_text("requests\n")
    launcher = Launcher(fail_close=True)
    with pytest.raises(OSError):
        await run_checks(launcher, tree, ["pytest -q"])
    assert [e[1].split()[0] for e in launcher.log if e[0] == "run"] == ["python3"]


async def test_a_failing_install_is_reported_and_the_checks_still_run(tree: Path,
                                                                     monkeypatch):
    (tree / "requirements.txt").write_text("requests\n")
    monkeypatch.setattr(checks, "install_steps", lambda _tree: ["pip fail"])
    results = await run_checks(Launcher(), tree, ["pytest -q"])
    assert [(r.kind, r.outcome) for r in results] == [("install", "failed"),
                                                      ("check", "passed")]


async def test_a_program_this_place_lacks_is_not_run_not_failed(tree: Path):
    results = await run_checks(Launcher(), tree, ["missing-tool test", "pytest -q"])
    assert [(r.outcome, r.exit_code) for r in results] == [("not_run", 127), ("passed", 0)]
    assert "not installed where Celmis runs the checks" in results[0].output


async def test_a_command_past_its_time_is_killed_and_failed(tree: Path, monkeypatch):
    monkeypatch.setattr(checks, "CHECK_SECONDS", 0.2)
    launcher = Launcher(hang="sleep")
    results = await run_checks(launcher, tree, ["sleep 100", "pytest -q"])
    assert [(r.outcome, r.exit_code) for r in results] == [("failed", None), ("passed", 0)]
    assert "stopped after" in results[0].output and launcher.procs[0].killed


async def test_after_a_stop_the_rest_are_not_run(tree: Path):
    launcher = Launcher()
    seen: list[str] = []

    def stopped() -> bool:
        seen.append("asked")
        return len(seen) > 1

    results = await run_checks(launcher, tree, ["pytest -q", "make test"], stopped=stopped)
    assert [r.outcome for r in results] == ["passed", "not_run"]
    assert len([e for e in launcher.log if e[0] == "run"]) == 1


async def test_an_output_with_nul_bytes_comes_back_without_them(tree: Path):
    class NulLauncher(Launcher):
        async def start_terminal(self, argv, *, env, cwd):
            return _Proc(1, b"binary\x00out\x00put")

    [result] = await run_checks(NulLauncher(), tree, ["cat blob"])
    assert result.outcome == "failed" and result.output == "binaryoutput"


def test_a_package_lock_up_to_two_levels_down_is_installed_with_npm_ci(tree: Path):
    """`editors/vscode` gets its own `npm ci`, as a uv project gets its sync;
    node_modules, dot directories and anything deeper are not looked in."""
    for where in ("", "web", "editors/vscode", "node_modules/x", ".hidden/x", "a/b/c"):
        path = tree / where
        path.mkdir(parents=True, exist_ok=True)
        (path / "package-lock.json").write_text("{}\n")
    (tree / "tools" / "py").mkdir(parents=True)
    (tree / "tools" / "py" / "uv.lock").write_text("version = 1\n")
    (tree / "tools" / "py" / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    assert install_steps(tree) == [
        "uv sync --locked --directory tools/py",
        "npm ci --no-audit --no-fund",
        "npm ci --no-audit --no-fund --prefix web",              # a level at a time
        "npm ci --no-audit --no-fund --prefix editors/vscode"]


def test_every_command_celmis_runs_says_it_is_a_celmis_run_and_ci():
    """The checks, the install step and the agent's sandbox share one
    environment: CI=true, and CELMIS_RUN=1 for a repository to tell a Celmis
    run from its own CI."""
    import subprocess

    from src.factory import checks, sandbox

    out = subprocess.run(["/bin/sh", "-c", checks.PATH_PREFIX + 'echo "$CI $CELMIS_RUN"'],
                         capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"},
                         check=True).stdout
    assert out == "true 1\n"
    assert sandbox.RUN.startswith(checks.PATH_PREFIX)
