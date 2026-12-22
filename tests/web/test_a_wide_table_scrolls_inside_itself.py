"""A wide table scrolls inside its own box, never the page.

The Table wrapper scrolls sideways. Anything absolutely positioned inside the
table (a visually hidden header label: `sr-only` is `position: absolute`) is
placed against the nearest positioned ancestor. Without one that is the page,
so the hidden label sat at its spot in the wide table and the page grew a
sideways scroll at 768-1279px wherever a table had a row menu.
"""

import re
from pathlib import Path

TABLE = Path(__file__).resolve().parents[2] / "web" / "components" / "ui" / "table.tsx"


def test_the_scroll_box_is_a_positioned_ancestor():
    src = TABLE.read_text(encoding="utf-8")
    m = re.search(r'<div className="([^"]*\boverflow-x-auto\b[^"]*)"', src)
    assert m, "the Table wrapper no longer scrolls sideways"
    assert "relative" in m.group(1).split(), m.group(1)
