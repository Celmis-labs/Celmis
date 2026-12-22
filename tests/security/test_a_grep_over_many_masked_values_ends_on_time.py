"""A grep over many masked values costs one bounded re-check, not one per line.

The dev `grep` re-checks every line that redaction changed with the caller's
pattern, so a hit that exists only inside a masked value is dropped. It did
that in a fresh child interpreter per line, two seconds each, one after the
other; a dropped line did not count toward `max_hits` and nothing bounded the
whole, so a regex that backtracks on a repository full of masked literals kept
a worker and a CPU busy for minutes per call. Now every line read counts toward
the cap, the redacted ones go to one child together, and that child gets what
is left of a fixed budget.
"""

from __future__ import annotations

import subprocess
import time

import pytest

from src.mcp_server.dev_profile import git_io, safe_regex

#: Several seconds of backtracking on each line, against a two-second budget.
#: Written so Python and git read it alike: only then is it re-checked at all.
EVIL = r"Xk9vQ2|([A-Za-z0-9_]+[A-Za-z0-9_]+)+!"
SECRET = "Xk9vQ2mLp8Rt4wZy7nB3"
LINES = 200


@pytest.fixture
def masked_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    body = "".join(f'DB_PASSWORD_{"a" * 15}_{n} = "{SECRET}"\n' for n in range(LINES))
    (repo / "settings.py").write_text(body + 'GREETING = "hello world"\n')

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


@pytest.fixture
def children(monkeypatch) -> list[int]:
    """The number of lines each child interpreter of the re-check was given."""
    given: list[int] = []
    real = safe_regex.matching_indexes

    def counted(pattern, flags, texts, timeout=safe_regex.DEFAULT_TIMEOUT):  # noqa: ANN001
        given.append(len(texts))
        return real(pattern, flags, texts, timeout=timeout)

    monkeypatch.setattr(safe_regex, "matching_indexes", counted)
    return given


def test_a_backtracking_regex_over_many_masked_lines_ends_within_one_budget(
        masked_repo, children) -> None:
    timed_out: list[str] = []
    t0 = time.monotonic()
    hits = git_io.grep("acme", masked_repo, EVIL, regex=True, per_file=LINES,
                       max_hits=60, timed_out=timed_out)
    took = time.monotonic() - t0
    assert hits == [], "a line whose check never finished must not count as a match"
    assert len(children) == 1, f"{len(children)} child interpreters for one grep"
    # each line is re-checked as its two visible pieces, around the placeholder
    assert children[0] <= 2 * 60, "lines the re-check drops count toward max_hits"
    assert took < git_io.RECHECK_SECONDS + 4, f"the grep took {took:.1f}s"
    assert timed_out == ["acme"], "the caller is told that hits may be missing"


def test_the_re_check_never_gets_more_than_its_budget(masked_repo, monkeypatch) -> None:
    budgets: list[float] = []

    def slow_child(pattern, flags, texts, timeout=safe_regex.DEFAULT_TIMEOUT):  # noqa: ANN001
        budgets.append(timeout)
        raise safe_regex.RegexTimeout("the pattern took too long")

    monkeypatch.setattr(safe_regex, "matching_indexes", slow_child)
    assert git_io.grep("acme", masked_repo, r"DB_PASSWORD_[a-z0-9_]+", regex=True,
                       per_file=LINES, max_hits=LINES) == []
    assert len(budgets) == 1
    assert 0 < budgets[0] <= git_io.RECHECK_SECONDS


def test_a_fixed_string_is_re_checked_without_a_child(masked_repo, children) -> None:
    hits = git_io.grep("acme", masked_repo, "DB_PASSWORD_", per_file=LINES, max_hits=LINES)
    assert len(hits) == LINES, "the visible name still matches on every line"
    assert git_io.grep("acme", masked_repo, "Xk9vQ2", per_file=LINES, max_hits=LINES) == []
    assert children == []


def test_a_regex_that_matches_what_is_visible_still_finds_it(masked_repo, children) -> None:
    hits = git_io.grep("acme", masked_repo, r"DB_PASSWORD_a+_1 ", regex=True,
                       per_file=LINES, max_hits=LINES)
    assert [h.line for h in hits] == [2]
    assert len(children) == 1
    assert git_io.grep("acme", masked_repo, "hello wor+ld", regex=True) != []
