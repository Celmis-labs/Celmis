"""A page header's description may take two lines between 768 and 1279px.

The description used to be one line everywhere from 768px, cut with an
ellipsis. Beside two or three header buttons that left a few words of it at
768-1279px (/dependencies, /review-settings). The rule is now: hidden on a
phone, at most two lines at md-lg, one line from xl with the full text in the
tooltip.
"""

from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "web" / "components" / "page-shell.tsx").read_text(encoding="utf-8")


def test_two_lines_at_md_one_line_from_xl():
    assert "md:line-clamp-2 xl:block xl:truncate" in SRC


def test_the_full_text_is_in_the_tooltip():
    assert 'title={typeof description === "string" ? description : undefined}' in SRC
