"""A section opens with its own tab in view.

On a phone the section tab strip is wider than the screen. A page whose tab
sits past the fold used to open with that tab hidden. SectionTabs now scrolls
the strip itself to the current tab. It must not use scrollIntoView, which
would also move the page.
"""

from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "web" / "components" / "section-tabs.tsx").read_text(encoding="utf-8")


def test_the_strip_scrolls_to_the_current_tab():
    assert "ref={stripRef}" in SRC
    assert "querySelector<HTMLElement>('[aria-current=\"page\"]')" in SRC
    assert "strip.scrollLeft" in SRC


def test_the_page_itself_does_not_scroll():
    assert "scrollIntoView" not in SRC
