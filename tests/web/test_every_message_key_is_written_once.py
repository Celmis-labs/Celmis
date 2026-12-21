"""Every key of a message file appears in it once.

A JSON object with the same key twice still parses: the last value wins and
the first is silently lost. Branches that each add or move keys in the same
file are merged by keeping both sides, which is exactly how a key ends up
twice, and then a translation or an old meaning disappears without any error.
"""

import json
from pathlib import Path

import pytest

MESSAGES = Path(__file__).resolve().parents[2] / "web" / "lib" / "i18n" / "messages"
FILES = sorted(MESSAGES.glob("*.json"))


def test_there_are_message_files():
    assert len(FILES) >= 2


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_key_is_written_twice(path: Path):
    pairs = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=lambda kv: kv)
    seen: set[str] = set()
    twice = sorted({k for k, _ in pairs if k in seen or seen.add(k)})
    assert twice == [], f"{path.name} has these keys more than once: {twice}"
