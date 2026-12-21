"""`search_project` scored a line on its raw text and showed it redacted.

The snippet came back as `DB_PASSWORD = "[REDACTED:literal]"`, but whether the
line matched, and how well, was computed on the unredacted line: the query
`password = "x` scored 4 and `password = "a` scored 1, so a masked value could
be read out one character at a time from the scores alone.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.qa.text_search import search_text

SECRET = "Xk9vQ2mLp8Rt4wZy7nB3"


@pytest.fixture
def repo(tmp_path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "settings.py").write_text(
        f'DEBUG = False\nDB_PASSWORD = "{SECRET}"\nTIMEOUT = 30\n')
    return tmp_path


def _score(repo: Path, query: str) -> list[tuple[str, int, int]]:
    hits, _ = search_text(repo, query)
    return [(h.path, h.line, h.score) for h in hits]


@pytest.mark.parametrize("guess", ["x", "xk", "xk9vq2mlp8", "a", "xl"])
def test_a_right_and_a_wrong_guess_get_the_same_answer(repo, guess) -> None:
    assert _score(repo, f'password = "{guess}') == _score(repo, 'password = "zz')


def test_the_masked_value_itself_finds_nothing(repo) -> None:
    assert _score(repo, SECRET) == []


def test_a_search_for_what_is_visible_still_finds_it(repo) -> None:
    hits, _ = search_text(repo, "password")
    assert [(h.path, h.line) for h in hits] == [("app/settings.py", 2)]
    assert SECRET not in hits[0].snippet
