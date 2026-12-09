"""``celmis_hook.py --client claude|codex|cursor``: payload in, that client's output out.

The Claude Code behaviour is pinned by ``tests/plugin``; here is what is new: the
payload fields each client sends (event, tool name, tool input, tool result, folder,
session id), the format each client reads back, and the one promise all three share,
that the hook fails open. Real git and real subprocesses where the contract is about
the process, in-process calls where it is about the logic.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "src" / "client_plugins" / "assets" / "celmis_hook.py"

_spec = importlib.util.spec_from_file_location("celmis_hook_clients_under_test", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


@pytest.fixture(autouse=True)
def _no_plugin_options(monkeypatch):
    """Nothing this machine exports reaches a test."""
    for name in (hook.URL_OPTION, hook.TOKEN_OPTION, "CURSOR_PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


@pytest.fixture
def checkout(tmp_path):
    """A clone of acme/shop with two committed files; returns (path, indexed sha)."""
    repo = tmp_path / "shop"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "develop")
    _git(repo, "remote", "add", "origin", "https://github.com/acme/shop.git")
    (repo / "app").mkdir()
    (repo / "app" / "orders.py").write_text("def create_order():\n    pass\n")
    (repo / "app" / "users.py").write_text("def get_user():\n    pass\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo, _git(repo, "rev-parse", "HEAD")


def _answer(sha: str, hits: list[str], slug: str = "github_acme-shop") -> str:
    lines = [f"idx: {slug} develop@{sha[:8]} 2h fresh"]
    lines += [f"{slug} {h} function x()" for h in hits]
    return "\n".join(lines)


def _process(client: str, sub: str, stdin: str, cwd: Path, env_extra: dict | None = None,
             flag_style: str = "separate"):
    flag = ["--client", client] if flag_style == "separate" else [f"--client={client}"]
    return subprocess.run([sys.executable, "-I", str(HOOK), *flag, sub], input=stdin,
                          capture_output=True, text=True, cwd=cwd, timeout=20,
                          env={**os.environ, **(env_extra or {})})


# ─── the arguments ────────────────────────────────────────────────────


@pytest.mark.parametrize("argv, expected", [
    ([], ("", "claude")),
    (["session"], ("session", "claude")),
    (["--client", "codex", "session"], ("session", "codex")),
    (["session", "--client", "cursor"], ("session", "cursor")),
    (["--client=codex", "postmcp"], ("postmcp", "codex")),
    (["--client"], ("--client", "claude")),
])
def test_the_client_flag_is_read_in_any_position(argv, expected) -> None:
    assert hook._parse_args(argv) == expected


def test_an_unknown_client_prints_nothing_and_exits_zero(tmp_path) -> None:
    done = _process("vim", "session", "{}", tmp_path)
    assert done.returncode == 0 and done.stdout == ""


def test_claude_output_is_the_same_with_or_without_the_flag(checkout) -> None:
    repo, _ = checkout
    raw = json.dumps({"cwd": str(repo)})
    assert hook.run("session", raw) == hook.run("session", raw, "claude")
    assert "hookSpecificOutput" in json.loads(hook.run("session", raw))


# ─── Codex ────────────────────────────────────────────────────────────

CODEX_TOOL = "mcp__celmis__find"


def _codex_post(cwd: Path, text, tool: str = CODEX_TOOL) -> str:
    event = {"hook_event_name": "PostToolUse", "session_id": "s", "cwd": str(cwd),
             "tool_name": tool, "tool_input": {"query": "x"}, "tool_response": text}
    return hook.run("postmcp", json.dumps(event), "codex")


def _ctx(out: str) -> str:
    return json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_codex_session_start_names_its_tools_and_how_to_sign_in(checkout) -> None:
    repo, _ = checkout
    out = json.loads(hook.run("session", json.dumps({"hook_event_name": "SessionStart",
                                                    "cwd": str(repo)}), "codex"))
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    text = out["hookSpecificOutput"]["additionalContext"]
    assert "mcp__celmis__*" in text and "codex mcp login celmis" in text
    assert "local checkout: acme/shop develop@" in text
    assert len(text.splitlines()) <= 3


def test_codex_needs_no_plugin_options_to_speak(tmp_path) -> None:
    out = hook.run("session", json.dumps({"cwd": str(tmp_path)}), "codex")
    assert "Celmis code search" in _ctx(out)


@pytest.mark.parametrize("shape", ["list", "dict", "string", "json_string"])
def test_codex_tool_response_in_any_envelope_gives_the_dirty_guard(checkout, shape) -> None:
    repo, sha = checkout
    (repo / "app" / "orders.py").write_text("changed\n")
    answer = _answer(sha, ["app/orders.py:1"])
    response = {
        "list": [{"type": "text", "text": answer}],
        "dict": {"content": [{"type": "text", "text": answer}]},
        "string": answer,
        "json_string": json.dumps({"content": [{"type": "text", "text": answer}]}),
    }[shape]
    out = _codex_post(repo, response)
    assert json.loads(out)["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "[stale-locally] app/orders.py" in _ctx(out)


def test_codex_ignores_other_servers_and_unchanged_files(checkout) -> None:
    repo, sha = checkout
    answer = _answer(sha, ["app/orders.py:1"])
    assert _codex_post(repo, answer) == ""  # nothing changed locally
    (repo / "app" / "orders.py").write_text("changed\n")
    assert _codex_post(repo, answer, tool="mcp__github__find") == ""
    assert _codex_post(repo, answer, tool="Bash") == ""


def _codex_pre(command, session: str, tool: str = "Bash") -> str:
    event = {"hook_event_name": "PreToolUse", "session_id": session, "cwd": "/tmp",
             "tool_name": tool, "tool_input": {"command": command}}
    return hook.run("pregrep", json.dumps(event), "codex")


@pytest.mark.parametrize("command", [
    "rg -n load_config src/",
    "rg --glob '*.py' OrderService",
    "grep -rn --include=*.py create_order .",
    "cd app && rg getUserById",
    "git grep OrderService",
    "rg -e load_config -g '!tests'",
    ["bash", "-lc", "rg load_config"],
])
def test_codex_nudges_once_per_session_when_the_shell_searches_for_a_symbol(command) -> None:
    session = uuid.uuid4().hex
    first = json.loads(_codex_pre(command, session))
    assert first["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in first["hookSpecificOutput"] and "decision" not in first
    assert "find / refs" in first["hookSpecificOutput"]["additionalContext"]
    assert _codex_pre(command, session) == ""


@pytest.mark.parametrize("command", [
    "ls -la", "rg 'two words' .", "grep -rn 'def ' .", "rg 'a.*b' src", "cat README.md",
    "echo rg load_config", "pytest -k load_config", "rg", "",
])
def test_codex_stays_silent_for_commands_that_are_not_a_symbol_search(command) -> None:
    assert _codex_pre(command, uuid.uuid4().hex) == ""


def test_codex_stays_silent_for_tools_that_are_not_the_shell() -> None:
    assert _codex_pre("rg load_config", uuid.uuid4().hex, tool="apply_patch") == ""


# ─── Cursor ───────────────────────────────────────────────────────────


def _cursor_post(cwd: Path, output, tool: str = "MCP:find", **more) -> str:
    event = {"hook_event_name": "postToolUse", "conversation_id": "c1", "cwd": str(cwd),
             "tool_name": tool, "tool_input": {}, "tool_output": output, **more}
    return hook.run("postmcp", json.dumps(event), "cursor")


def _cursor_ctx(out: str) -> str:
    return json.loads(out)["additional_context"]


def test_cursor_session_start_uses_the_workspace_root_not_the_plugin_folder(checkout, tmp_path) -> None:
    repo, _ = checkout
    plugin_folder = tmp_path / "plugin"
    plugin_folder.mkdir()
    event = {"hook_event_name": "sessionStart", "session_id": "s1", "workspace_roots": [str(repo)]}
    done = _process("cursor", "session", json.dumps(event), plugin_folder)
    assert done.returncode == 0
    text = _cursor_ctx(done.stdout)
    assert "local checkout: acme/shop develop@" in text
    assert "hookSpecificOutput" not in done.stdout


def test_cursor_never_falls_back_to_the_folder_it_runs_in(checkout) -> None:
    """Cursor runs a plugin hook from the plugin's folder. With no workspace in the
    payload that folder must not be taken for the checkout."""
    repo, _ = checkout
    done = _process("cursor", "session", json.dumps({"session_id": "s"}), repo)
    assert "local checkout" not in _cursor_ctx(done.stdout)


def test_cursor_takes_the_workspace_from_the_environment_as_a_last_resort(checkout, monkeypatch) -> None:
    repo, _ = checkout
    monkeypatch.setenv("CURSOR_PROJECT_DIR", str(repo))
    out = hook.run("session", json.dumps({"session_id": "s"}), "cursor")
    assert "local checkout: acme/shop" in _cursor_ctx(out)


@pytest.mark.parametrize("shape", ["json_string", "plain_string", "double_encoded"])
def test_cursor_tool_output_is_a_string_and_is_read_as_one(checkout, shape) -> None:
    repo, sha = checkout
    (repo / "app" / "orders.py").write_text("changed\n")
    answer = _answer(sha, ["app/orders.py:1"])
    output = {
        "json_string": json.dumps({"content": [{"type": "text", "text": answer}]}),
        "plain_string": answer,
        "double_encoded": json.dumps(json.dumps({"content": [{"type": "text", "text": answer}]})),
    }[shape]
    assert "[stale-locally] app/orders.py" in _cursor_ctx(_cursor_post(repo, output))


@pytest.mark.parametrize("tool", ["MCP:find", "MCP:read_symbol", "MCP:celmis-find",
                                  "MCP:celmis_read_symbol", "mcp:refs"])
def test_cursor_mcp_tool_names_are_understood(checkout, tool) -> None:
    repo, sha = checkout
    (repo / "app" / "orders.py").write_text("changed\n")
    assert "app/orders.py" in _cursor_ctx(_cursor_post(repo, _answer(sha, ["app/orders.py:1"]), tool))


def test_cursor_result_json_of_the_after_event_is_read_too(checkout) -> None:
    repo, sha = checkout
    (repo / "app" / "orders.py").write_text("changed\n")
    event = {"cwd": str(repo), "tool_name": "MCP:find", "mcp_server_name": "celmis",
             "result_json": json.dumps({"content": [{"type": "text",
                                                      "text": _answer(sha, ["app/orders.py:1"])}]})}
    assert "app/orders.py" in _cursor_ctx(hook.run("postmcp", json.dumps(event), "cursor"))


def test_cursor_ignores_other_servers_native_tools_and_answers_without_hits(checkout) -> None:
    repo, sha = checkout
    answer = _answer(sha, ["app/orders.py:1"])
    assert _cursor_post(repo, answer) == ""  # unchanged locally
    (repo / "app" / "orders.py").write_text("changed\n")
    assert _cursor_post(repo, answer, mcp_server_name="github") == ""
    assert _cursor_post(repo, answer, tool="Grep") == ""
    assert _cursor_post(repo, answer, tool="Shell") == ""
    assert _cursor_post(repo, "no idx line here\nrepo a.py:1") == ""


def _cursor_pre(tool: str, tool_input, session: str) -> dict:
    event = {"hook_event_name": "preToolUse", "conversation_id": session, "cwd": "/tmp",
             "tool_name": tool, "tool_input": tool_input}
    return json.loads(hook.run("pregrep", json.dumps(event), "cursor"))


def test_cursor_pre_tool_use_nudges_once_and_always_allows() -> None:
    session = uuid.uuid4().hex
    first = _cursor_pre("Grep", {"pattern": "OrderService"}, session)
    assert first["permission"] == "allow" and "find / refs" in first["agent_message"]
    assert set(first) == {"permission", "agent_message"}
    assert _cursor_pre("Grep", {"pattern": "create_order"}, session) == {"permission": "allow"}


def test_cursor_reads_the_shell_command_and_a_json_string_tool_input() -> None:
    session = uuid.uuid4().hex
    out = _cursor_pre("Shell", {"command": "rg -n load_config src"}, session)
    assert out["permission"] == "allow" and "load_config" in out["agent_message"]
    session = uuid.uuid4().hex
    out = _cursor_pre("Grep", json.dumps({"pattern": "OrderService"}), session)
    assert "OrderService" in out["agent_message"]


@pytest.mark.parametrize("tool, tool_input", [
    ("Grep", {"pattern": "two words"}), ("Shell", {"command": "ls"}), ("Read", {"path": "a"}),
    ("Grep", {}), ("Grep", "not json"),
])
def test_cursor_allows_everything_that_is_not_a_symbol_search(tool, tool_input) -> None:
    assert _cursor_pre(tool, tool_input, uuid.uuid4().hex) == {"permission": "allow"}


# ─── fail open, for every client and subcommand ───────────────────────

GARBAGE = ["", "not json", "[1,2,3]", "null", '{"tool_name": 5}', "\x00\xff garbage",
           '{"cwd": "/does/not/exist", "tool_name": "MCP:find", "tool_output": "idx: x"}',
           '{"tool_input": 7, "tool_output": [[[[[[[[[1]]]]]]]]], "workspace_roots": 3}']


@pytest.mark.parametrize("client", ["claude", "codex", "cursor"])
@pytest.mark.parametrize("sub", ["session", "pregrep", "postmcp", "nonsense", ""])
@pytest.mark.parametrize("stdin", GARBAGE)
def test_garbage_on_stdin_exits_zero_and_never_blocks(client, sub, stdin, tmp_path) -> None:
    done = _process(client, sub, stdin, tmp_path)
    assert done.returncode == 0
    if client == "cursor" and sub == "pregrep":
        # A permission hook that prints nothing is blocked by Cursor: it must say allow.
        assert json.loads(done.stdout) == {"permission": "allow"}
    elif sub in {"pregrep", "postmcp", "nonsense", ""}:
        assert done.stdout == ""
    else:
        assert done.stdout == "" or json.loads(done.stdout)


@pytest.mark.parametrize("client", ["codex", "cursor"])
def test_an_exception_inside_a_command_is_swallowed(client, monkeypatch) -> None:
    monkeypatch.setitem(hook.COMMANDS, "postmcp", lambda e: 1 / 0)
    monkeypatch.setitem(hook.COMMANDS, "pregrep", lambda e: 1 / 0)
    assert hook.run("postmcp", "{}", client) == ""
    expected = json.dumps({"permission": "allow"}) if client == "cursor" else ""
    assert hook.run("pregrep", "{}", client) == expected


@pytest.mark.parametrize("client", ["codex", "cursor"])
def test_without_git_every_hook_still_exits_zero(client, checkout, tmp_path) -> None:
    repo, sha = checkout
    event = json.dumps({"tool_name": "MCP:find" if client == "cursor" else CODEX_TOOL,
                        "cwd": str(repo), "tool_output": _answer(sha, ["app/orders.py:1"]),
                        "tool_response": _answer(sha, ["app/orders.py:1"])})
    done = _process(client, "postmcp", event, repo, {"PATH": str(tmp_path)})
    assert done.returncode == 0 and done.stdout == ""


# ─── the search-command parser ────────────────────────────────────────


@pytest.mark.parametrize("command, pattern", [
    ("rg foo", "foo"),
    ("rg -n --glob '*.py' foo src", "foo"),
    ("rg -e bar baz", "bar"),
    ("rg --regexp=bar baz", "bar"),
    ("rg -- -x", "-x"),
    ("grep -rn --include=*.py 'a b' .", "a b"),
    ("git grep Thing", "Thing"),
    ("cd x && rg Thing | head", "Thing"),
    ("ls | rg Thing", "Thing"),
    ("FOO=1 rg Thing", ""),
    ("echo 'unterminated", ""),
    ("git log", ""),
])
def test_the_search_pattern_is_found_in_a_shell_line_which_is_never_run(command, pattern) -> None:
    assert hook.search_pattern_of_command(command) == pattern
