"""A regex that sees the placeholder cannot tell a right guess from a wrong one.

git chooses the lines of a `grep` from the raw text; the re-check then keeps a
redacted line when the caller's pattern still matches it. It ran on the
redacted line as a whole, so a pattern with a second branch that matches the
placeholder (``GUESS|REDACTED``), the text next to it (``GUESS|= "[^a-z]``,
``GUESS|= "$``) or something Python reads differently from git
(``GUESS|_V\\d``) kept the line exactly when git had chosen it for the guess:
a yes/no answer about the masked value. Now the re-check runs on the visible
pieces of the line one by one, and a regex only when Python and git read it
alike.
"""

from __future__ import annotations

import subprocess

import pytest

from src.mcp_server.dev_profile import git_io

SECRET = "Xk9vQ2mLp8Rt4wZy7nB3"
RIGHT, WRONG = SECRET[:5], "Qq7Zw"


@pytest.fixture
def masked_repo(tmp_path, monkeypatch) -> str:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "settings.py").write_text(
        f'DB_PASSWORD = "{SECRET}"\nAPI_KEY_V2 = "{SECRET}"\nGREETING = "hello"\n')

    def git(*a: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t",
             "-c", "commit.gpgsign=false", *a],
            capture_output=True, text=True, check=True).stdout.strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "x")
    monkeypatch.setattr(git_io, "clone_path", lambda slug: repo)
    monkeypatch.setattr(git_io, "_unpacked_at", lambda slug, sha: None)
    monkeypatch.setattr(git_io, "form_modules", lambda slug, sha: None)
    return git("rev-parse", "HEAD")


@pytest.mark.parametrize("tail", [
    "REDACTED", 'D = "[^A-Za-z0-9]', r'"\[', 'D = "$', r"_V\d", "(?=x)|x",
])
def test_a_guess_with_a_placeholder_branch_answers_nothing(masked_repo, tail) -> None:
    def lines(guess: str) -> list[int]:
        return [h.line for h in git_io.grep("acme", masked_repo, f"{guess}|{tail}", regex=True)]

    assert lines(RIGHT) == lines(WRONG) == []


@pytest.mark.parametrize("word", [False, True])
def test_a_fixed_string_guess_answers_nothing(masked_repo, word) -> None:
    for guess in (RIGHT, WRONG):
        assert git_io.grep("acme", masked_repo, guess, word=word) == []


def test_what_is_visible_is_still_found(masked_repo) -> None:
    def lines(pattern: str, **kw) -> list[int]:  # noqa: ANN003
        return [h.line for h in git_io.grep("acme", masked_repo, pattern, **kw)]

    assert lines("DB_PASSWORD", regex=True) == [1]
    assert lines("api_key_v[0-9]", regex=True, ignore_case=True) == [2]
    assert lines("API_KEY_V2", word=True) == [2]
    assert lines("API_KEY_V", word=True) == []
    assert lines(r'(DB|API)_[A-Z_]+[0-9]* = "', regex=True) == [1, 2]
    assert lines("^GREETING", regex=True) == [3], "a line with nothing masked is not re-checked"


@pytest.mark.parametrize(("rx", "portable"), [
    ("DB_PASSWORD", True), (r"a\.b|c+", True), ('[^"]+x', True), ("[]a]", True),
    ("^x", False), ("x$", False), (r"\d", False), (r"\bx", False), (r"\<x", False),
    (r"(a)\1", False), ("a{2}", False), ("(?=a)", False), ("(?i)a", False),
    ("[[:alpha:]]", False), (r"[\]]", False), (r"[]\]]", False), ("[a", False), ("é", False),
])
def test_only_a_regex_both_dialects_read_alike_is_re_checked(rx, portable) -> None:
    assert git_io._portable(rx) is portable
