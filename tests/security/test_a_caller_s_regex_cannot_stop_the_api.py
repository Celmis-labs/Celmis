"""A pattern a caller sends is run where it cannot stop the API.

The dev `grep` tool re-checked each redacted line with the caller's pattern in
Python `re`, the uploaded-archive `grep` searched every line with it, and the
exploration agent's in-file grep ran the model's pattern the same way. `re`
backtracks: a pattern with nested repetition runs for minutes on a short line,
in a C loop that holds the GIL, so every other thread of the single API process
(the event loop that serves every tenant, and the timers that would have
stopped the search) waited with it.

Each test runs the search in a thread and checks that the main thread keeps
running: a few short sleeps must finish on time while it works.
"""

from __future__ import annotations

import threading
import time

import pytest

#: Finite, so the test ends without the fix too: about five seconds of
#: backtracking on the redacted line, against a two-second limit with it.
EVIL = r"Xk9vQ2|(\w+\w+)+!"
LINE = "DB_PASSWORD_" + "a" * 15 + ' = "Xk9vQ2mLp8Rt4wZy7nB3"'


def _main_thread_keeps_running(work) -> float:
    """Run ``work`` in a thread; return the longest a 50 ms sleep took meanwhile."""
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worst = 0.0
    for _ in range(10):
        t0 = time.monotonic()
        time.sleep(0.05)
        worst = max(worst, time.monotonic() - t0)
    worker.join(timeout=30)
    assert not worker.is_alive(), "the search never ended"
    return worst


def test_the_redaction_recheck_does_not_hold_the_process() -> None:
    from src.mcp_server.dev_profile import git_io

    hit = git_io.GrepHit("app/settings.py", 2, LINE)
    out: list = []
    worst = _main_thread_keeps_running(
        lambda: out.append(git_io._match_survives_redaction(hit, EVIL, True, False, False)))
    assert worst < 1.0, f"the main thread stalled for {worst:.1f}s"
    assert out == [False], "a check that never finished must not count as a match"


def test_the_uploaded_archive_search_does_not_hold_the_process(monkeypatch) -> None:
    from src.mcp_server.dev_profile import emit, tools_external

    monkeypatch.setattr(tools_external.common, "begin", lambda: None)
    monkeypatch.setattr(tools_external, "_load", lambda _s, _h: (object(), object(), None))
    monkeypatch.setattr(tools_external, "_entry", lambda _saved: {})
    monkeypatch.setattr(tools_external, "_handle", lambda repo: repo)
    monkeypatch.setattr(tools_external, "PREFIX", "ext/")
    monkeypatch.setattr(tools_external, "_tree", lambda _ext: {"a.txt": ["x" * 26] * 3})
    monkeypatch.setattr(emit, "error", lambda _e, msg: f"ERROR {msg}")
    monkeypatch.setattr(emit, "render_text", lambda _n, _e, lines: "\n".join(lines))

    class _Saved:
        handle = "h1"

    monkeypatch.setattr(tools_external, "_load", lambda _s, _h: (_Saved(), object(), None))
    out: list = []
    worst = _main_thread_keeps_running(
        lambda: out.append(tools_external.grep(r"(x+x+)+y", "h1", regex=True)))
    assert worst < 1.0, f"the main thread stalled for {worst:.1f}s"
    assert out and "took too long" in out[0]


@pytest.mark.parametrize(("pattern", "expected"), [("Xk9v", False), ("DB_PASS", True)])
def test_an_ordinary_pattern_still_answers(pattern, expected) -> None:
    from src.mcp_server.dev_profile import git_io

    hit = git_io.GrepHit("app/settings.py", 2, LINE)
    assert git_io._match_survives_redaction(hit, pattern, False, False, False) is expected


def test_the_exploration_agent_s_file_grep_does_not_hold_the_process(tmp_path) -> None:
    from src.qa.exploration_agent import ExplorationAgent

    (tmp_path / "notes.txt").write_text(("x" * 26 + "\n") * 3)
    agent = ExplorationAgent.__new__(ExplorationAgent)
    agent.repo_path = tmp_path
    out: list = []
    worst = _main_thread_keeps_running(
        lambda: out.append(agent._tool_grep_in_file({"file": "notes.txt",
                                                      "pattern": r"(x+x+)+y"})))
    assert worst < 1.0, f"the main thread stalled for {worst:.1f}s"
    assert out and "too long" in out[0].get("error", "")
    assert agent._tool_grep_in_file({"file": "notes.txt", "pattern": "x{3}"})["count"] == 3
