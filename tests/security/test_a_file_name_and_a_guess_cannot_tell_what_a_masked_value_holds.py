"""A file-level answer of the text search cannot be asked what a masked value is.

The line hits were already judged on the redacted line, but two decisions above
them still read the raw file. `search_text` gave a file its "(file name
matches)" hit only when the raw text matched no query word; when a guess
matched only inside a masked value, the line loop then dropped every line and
the file came back with nothing. So `settings xk9vq2` (right) returned nothing
and `settings xk9vq3` (wrong) returned the file-name hit: a yes or no for each
guess. `rank_files`, which picks the files a Q&A prompt reads, counted words on
the raw text, so a guess in the secret moved the file up the ranking.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.qa.text_search import rank_files, search_text

SECRET = "Xk9vQ2mLp8Rt4wZy7nB3"
PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIEpAIBAAKCAQEA1234567890abcdefghij\n"
    "qwertyuiopasdfghjklzxcvbnm0987654321\n"
    "-----END RSA PRIVATE KEY-----"
)


@pytest.fixture
def repo(tmp_path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "settings.py").write_text(
        f'DEBUG = False\nDB_PASSWORD = "{SECRET}"\nTIMEOUT = 30\n')
    return tmp_path


def _answer(repo: Path, query: str) -> list[tuple[str, int, str, int]]:
    hits, _ = search_text(repo, query)
    return [(h.path, h.line, h.snippet, h.score) for h in hits]


@pytest.mark.parametrize("guess", ["xk9vq2", "xk9vq2m", "Xk9vQ2mLp8Rt4wZy7nB3", "p8rt"])
def test_a_file_name_word_and_a_right_guess_answer_like_a_wrong_guess(repo, guess) -> None:
    wrong = _answer(repo, "settings zz99")
    assert wrong == [("app/settings.py", 0, "(file name matches)", 2)]
    assert _answer(repo, f"settings {guess}") == wrong


def test_the_words_of_the_placeholder_find_nothing(repo) -> None:
    assert _answer(repo, "redacted") == []
    assert _answer(repo, "settings literal") == _answer(repo, "settings zz99")


def test_a_visible_word_beside_the_file_name_still_finds_its_line(repo) -> None:
    got = _answer(repo, "settings password")
    assert [(p, n) for p, n, _s, _sc in got] == [("app/settings.py", 2)]
    assert SECRET not in got[0][2]


def test_a_line_after_a_folded_key_keeps_its_own_number(tmp_path) -> None:
    (tmp_path / "keys.py").write_text(f'a = 1\nKEY = """{PEM}"""\nflag_after_the_key = 2\n')
    hits, _ = search_text(tmp_path, "flag_after_the_key")
    assert [(h.path, h.line) for h in hits] == [("keys.py", 6)]
    hits, _ = search_text(tmp_path, "mIIEpAIBAAKCAQEA")
    assert hits == []


def _ranking(root: Path, question: str) -> list[str]:
    return rank_files(root, question)


@pytest.fixture
def two_files(tmp_path) -> Path:
    # Both name the same visible words; only config.py holds the masked value.
    (tmp_path / "config.py").write_text(f'DB_PASSWORD = "{SECRET}"\nretries = 3\n')
    (tmp_path / "other.py").write_text('DB_PASSWORD = "[REDACTED:literal]"\nretries = 3\n')
    return tmp_path


@pytest.mark.parametrize("guess", ["xk9vq2mlp8rt4wzy7nb3", "xk9vq2"])
def test_a_guess_at_a_masked_value_does_not_move_a_file_in_the_ranking(two_files, guess) -> None:
    assert _ranking(two_files, f"retries {guess}") == _ranking(two_files, "retries zzqq99")
    assert _ranking(two_files, guess) == []


def test_the_ranking_still_counts_what_is_visible(two_files) -> None:
    assert _ranking(two_files, "retries password") == ["config.py", "other.py"]


def test_a_key_among_many_repeated_lines_is_numbered_quickly(tmp_path) -> None:
    """A general diff of the raw and the redacted lines was quadratic on a file
    of repeated lines: seconds for 25 KB, minutes for the size the search reads."""
    import time

    filler = "x = 1\n" * 20000
    (tmp_path / "big.py").write_text(f'{filler}KEY = """{PEM}"""\n{filler}marker_line = 2\n')
    t0 = time.monotonic()
    hits, complete = search_text(tmp_path, "marker_line")
    assert time.monotonic() - t0 < 3
    assert complete
    assert [(h.path, h.line) for h in hits] == [("big.py", 40005)]


def test_lines_around_a_one_line_mask_and_a_folded_key_keep_their_numbers() -> None:
    from src.qa.text_search import _raw_line_numbers

    raw = ["a", 'p = "[x]"', "KEY = '''---", "q1", "q2", "---'''", "b", "c"]
    shown = ["a", 'p = "[REDACTED:literal]"', "KEY = '''[REDACTED:private-key]'''", "b", "c"]
    assert _raw_line_numbers(raw, shown) == [1, 2, 3, 7, 8]
