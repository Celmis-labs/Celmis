"""A section opens with its own tab in view.

On a phone the section tab strip is wider than the screen. A page whose tab
sits past the fold used to open with that tab hidden. SectionTabs now scrolls
the strip itself to the current tab. It must not use scrollIntoView, which
would also move the page.

The first version ran once per route, and on a real page that was too early:
the tabs gated by role or capability (Memories, Usage & cost) are not in the
row until those answers arrive, and often the row is not drawn at all on the
first render. The strip stayed at scrollLeft 0. So the effect also depends on
the tabs it draws. The arithmetic is tested in
web/components/section-tabs-scroll.test.ts.
"""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web" / "components"
SRC = (WEB / "section-tabs.tsx").read_text(encoding="utf-8")
CODE = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", SRC, flags=re.S), flags=re.M)


def test_the_strip_scrolls_to_the_current_tab():
    assert "ref={stripRef}" in SRC
    assert "querySelector<HTMLElement>('[aria-current=\"page\"]')" in SRC
    assert "strip.scrollLeft = next" in CODE
    assert "scrollLeftToReveal(" in CODE


def test_it_runs_again_when_the_tabs_arrive():
    assert "const tabsKey = tabs.map(" in CODE
    assert "}, [pathname, tabsKey]);" in CODE
    assert "document.fonts?.ready.then(" in CODE


def test_the_effect_comes_before_the_row_may_return_null():
    assert CODE.index("useEffect(") < CODE.index("if (tabs.length === 0")


def test_the_page_itself_does_not_scroll():
    assert "scrollIntoView" not in SRC
