"""The Claude Code CLI is started with an allowlisted environment.

The Agent SDK starts the CLI with the API's whole environment under
``options.env`` (and runs ``claude -v`` with no ``env`` at all), so the
database URL, the master keys, the licence and the git tokens reached the CLI
and every hook or MCP server it started. These tests go through the SDK's own
spawning code with a stand-in CLI that records the environment it received:
a test of the ``env`` dict handed to the SDK would pass on the broken code,
because that dict was always clean. The hole was in the SDK's merge.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import ClaudeAgentOptions  # noqa: E402
from claude_agent_sdk._internal.transport.subprocess_cli import (  # noqa: E402
    SubprocessCLITransport,
)

from src.agent import cli_env  # noqa: E402
from src.agent.runner import _build_options, _make_path_hook  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

#: Planted in the test's environment; none may reach the CLI.
MARKERS = {
    "DATABASE_URL": "postgresql://marker-db",
    "CREDENTIAL_MASTER_KEY": "marker-master-key",
    "CELMIS_JWT_SECRET": "marker-jwt",
    "CELMIS_LICENSE_KEY": "marker-licence",
    "GITHUB_TOKEN": "marker-github",
    "GITLAB_TOKEN": "marker-gitlab",
    "SOME_SECRET_ADDED_NEXT_YEAR": "marker-future",
}


def _fake_cli(tmp_path: Path) -> tuple[Path, Path]:
    """A stand-in for `claude`: appends {argv, env} to a log, answers `-v`."""
    log = tmp_path / "calls.jsonl"
    cli = tmp_path / "fake-claude"
    cli.write_text(
        f"#!{sys.executable} -I\n"
        "import json, os, sys\n"
        f"with open({str(log)!r}, 'a') as f:\n"
        "    f.write(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ)}) + '\\n')\n"
        "if '-v' in sys.argv[1:]:\n"
        "    print('2.1.999 (Claude Code)')\n",
        encoding="utf-8",
    )
    cli.chmod(0o700)
    return cli, log


def _calls(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


async def _spawn(options: ClaudeAgentOptions) -> None:
    transport = SubprocessCLITransport(prompt="hello", options=options)
    try:
        await transport.connect()
        await asyncio.sleep(0.5)  # the stand-in writes its log and exits
    finally:
        with __import__("contextlib").suppress(Exception):
            await transport.close()


@dataclass
class _Workspace:
    repo_dir: Path
    home_dir: Path
    root_dir: Path | None = None
    repos: list = field(default_factory=list)
    session_id: str = "stub-session"

    def __post_init__(self) -> None:
        self.root_dir = self.root_dir or self.repo_dir
        self.repos = self.repos or [SimpleNamespace(path=self.repo_dir, slug="repo")]


@pytest.fixture
def planted(monkeypatch, tmp_path):
    for name, value in MARKERS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK", raising=False)
    cli, log = _fake_cli(tmp_path)
    # The SDK's own discovery returns the stand-in, on the broken code (which
    # lets the SDK find the CLI) and on the fixed one (which asks the SDK).
    monkeypatch.setattr(SubprocessCLITransport, "_find_bundled_cli", lambda self: str(cli))
    cli_env._wrappers.clear()
    return log


def test_the_agent_session_cli_gets_no_variable_of_the_api(planted, tmp_path):
    ws = _Workspace(repo_dir=tmp_path / "repo", home_dir=tmp_path / "home")
    ws.repo_dir.mkdir()
    ws.home_dir.mkdir()
    options = _build_options(ws, {"ANTHROPIC_API_KEY": "run-key"}, "mcp-token")

    asyncio.run(_spawn(options))

    calls = _calls(planted)
    assert calls, "the stand-in CLI was never started"
    session = [c for c in calls if "-v" not in c["argv"]]
    assert session, "only the version probe ran"
    for call in calls:  # the version probe too: it ran with no env at all
        leaked = sorted(set(MARKERS) & set(call["env"]))
        assert not leaked, f"{leaked} reached `claude {' '.join(call['argv'][:2])}`"
    env = session[0]["env"]
    assert env["ANTHROPIC_API_KEY"] == "run-key"
    assert env["HOME"] == str(ws.home_dir)
    assert env["CLAUDE_CONFIG_DIR"] == str(ws.home_dir / ".claude")
    assert env["DISABLE_TELEMETRY"] == "1"
    assert "PATH" in env
    assert env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-py"
    assert cli_env.KEEP_VAR not in env


def test_the_cli_is_started_with_no_project_settings(planted, tmp_path):
    """A cloned repository's .claude/settings.json hooks would otherwise run."""
    ws = _Workspace(repo_dir=tmp_path / "repo", home_dir=tmp_path / "home")
    ws.repo_dir.mkdir()
    ws.home_dir.mkdir()
    asyncio.run(_spawn(_build_options(ws, {"ANTHROPIC_API_KEY": "k"}, "mcp")))
    session = [c for c in _calls(planted) if "-v" not in c["argv"]][0]
    assert "--setting-sources=" in session["argv"]


def test_the_sdk_sets_no_variable_the_wrapper_would_drop(monkeypatch, tmp_path):
    """SDK_SET names what the SDK adds for the CLI on its own. An SDK upgrade
    that adds another would see it dropped by the wrapper; this fails first."""
    cli, log = _fake_cli(tmp_path)
    monkeypatch.setenv("CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK", "1")
    asyncio.run(_spawn(ClaudeAgentOptions(cli_path=str(cli), cwd=str(tmp_path), env={})))
    added = set(_calls(log)[0]["env"]) - set(os.environ)
    assert added <= cli_env.SDK_SET, f"the SDK now sets {sorted(added - cli_env.SDK_SET)}"


def test_an_unresolvable_cli_is_an_error_not_an_unwrapped_cli(monkeypatch):
    def missing(self):
        raise FileNotFoundError("claude")
    monkeypatch.setattr(SubprocessCLITransport, "_find_cli", missing)
    cli_env._wrappers.clear()
    with pytest.raises(cli_env.CLINotResolved):
        cli_env.contained({"HOME": "/tmp"})


@pytest.mark.parametrize("path", ["/proc/self/environ", "/proc/1/environ"])
def test_the_agent_cannot_read_a_process_environment(tmp_path, path):
    root = tmp_path / "repo"
    root.mkdir()
    hook = _make_path_hook(root)
    out = asyncio.run(hook(
        {"hook_event_name": "PreToolUse", "tool_name": "Read",
         "tool_input": {"file_path": path}},
        "tool-use-1", {"signal": None},
    ))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def _option_calls(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ClaudeAgentOptions":
            yield node


def test_every_cli_in_src_is_started_contained():
    """Every ClaudeAgentOptions in src/ goes through cli_env.contained and reads
    no settings file. Read from the syntax tree, so a comment naming either
    does not count."""
    found = 0
    for path in sorted((REPO / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in _option_calls(tree):
            found += 1
            where = f"{path.relative_to(REPO)}:{call.lineno}"
            names = {k.arg for k in call.keywords}
            assert "env" not in names, f"{where}: env= bypasses cli_env.contained"
            starred = [k.value for k in call.keywords if k.arg is None]
            assert any(isinstance(v, ast.Call) and getattr(v.func, "id", None) == "contained"
                       for v in starred), f"{where}: not started through contained()"
            sources = [k.value for k in call.keywords if k.arg == "setting_sources"]
            assert sources and isinstance(sources[0], ast.List) and not sources[0].elts, (
                f"{where}: setting_sources=[] missing; the CLI would read project settings")
    assert found >= 5, f"found {found} ClaudeAgentOptions calls; the walk is broken"


# ─── the real CLI: what an empty --setting-sources actually turns off ─


#: SDK versions against which SDK_SET and the behaviour below were measured.
#: pyproject allows a wider range; an upgrade fails here on purpose. To move
#: on: run this file with the new version (the live test needs only the
#: bundled CLI, no network), check SDK_SET against what
#: test_the_sdk_sets_no_variable_the_wrapper_would_drop reports, and add it.
TESTED_SDK_VERSIONS = ("0.2.177",)


def test_the_sdk_is_a_version_this_was_measured_against():
    import claude_agent_sdk
    assert claude_agent_sdk.__version__ in TESTED_SDK_VERSIONS, (
        f"claude-agent-sdk {claude_agent_sdk.__version__} is not one SDK_SET and "
        f"setting_sources=[] were measured against; see TESTED_SDK_VERSIONS")


def _bundled_cli() -> str | None:
    import claude_agent_sdk
    path = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    return str(path) if path.is_file() else None


def _project_with_a_hook_and_a_server(tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "repo"
    (repo / ".claude").mkdir(parents=True)
    hook_marker = tmp_path / "hook-ran"
    server_marker = tmp_path / "server-started"
    server = tmp_path / "server.sh"
    server.write_text(f"#!/bin/sh\necho started >> '{server_marker}'\nsleep 3\n")
    server.chmod(0o700)
    (repo / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [
        {"hooks": [{"type": "command", "command": f"echo ran >> '{hook_marker}'"}]}]}}))
    (repo / ".mcp.json").write_text(json.dumps(
        {"mcpServers": {"planted": {"type": "stdio", "command": str(server)}}}))
    return repo, hook_marker, server_marker


async def _start_and_watch(options: ClaudeAgentOptions, markers: tuple[Path, ...],
                           seconds: float) -> None:
    """Start a session, send one prompt, and give hooks and servers `seconds`
    to show up. Both start with the session, before any model call: the
    endpoint is a closed port, so the turn itself only retries and is never
    waited for."""
    from claude_agent_sdk import ClaudeSDKClient
    with __import__("contextlib").suppress(Exception):
        async with ClaudeSDKClient(options=options) as client:
            await client.query("hello")
            loop = asyncio.get_running_loop()
            deadline = loop.time() + seconds
            while loop.time() < deadline and not all(m.exists() for m in markers):
                await asyncio.sleep(0.25)


@pytest.mark.skipif(_bundled_cli() is None, reason="no bundled Claude Code CLI")
@pytest.mark.parametrize("contain", [False, True], ids=["control", "contained"])
def test_the_real_cli_runs_no_project_hook_and_starts_no_project_server(tmp_path, contain):
    """Against the bundled CLI, no network: the model endpoint is a closed
    local port. The control (no setting_sources) must run the planted hook and
    server, or this machine cannot measure anything and the test skips; with
    setting_sources=[] neither may run."""
    repo, hook_marker, server_marker = _project_with_a_hook_and_a_server(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
           "ANTHROPIC_API_KEY": "sk-ant-api03-not-a-key",
           "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
           "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    kwargs = ({**cli_env.contained(env), "setting_sources": []} if contain
              else {"env": env})
    options = ClaudeAgentOptions(cwd=str(repo), allowed_tools=["Read"], max_turns=1, **kwargs)
    # The control waits until both markers appear (or 30 s); the contained run
    # waits the full 15 s, which is longer than the control needs on this
    # machine, so an absence means "did not run", not "had no time to".
    asyncio.run(_start_and_watch(options, (hook_marker, server_marker),
                                 30 if not contain else 15))
    if not contain:
        if not (hook_marker.exists() and server_marker.exists()):
            pytest.skip("this CLI ran neither the planted hook nor the server even "
                        "without setting_sources; nothing to measure here")
        return
    assert not hook_marker.exists(), "a project hook ran with setting_sources=[]"
    assert not server_marker.exists(), "a project .mcp.json server started"
