"""A closed tooltip adds nothing to the width of the page.

The shared CSS tooltip hid its bubble with opacity only. An invisible
absolutely positioned box still counts toward the document's scrollWidth, so
a bubble near the right edge made /projects scroll sideways by 78px at 768px.
Closed, the bubble is now `display: none`; hover or keyboard focus shows it.
It still fades both ways: opacity runs 0 -> 1 on the way in and 1 -> 0 on the
way out while `display` waits for the transition (allow-discrete).
"""

from __future__ import annotations

import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "web" / "components" / "ui" / "tooltip.tsx").read_text(encoding="utf-8")
CODE = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", SRC, flags=re.S), flags=re.M)
TOOLTIP = CODE[CODE.index("export function Tooltip("):CODE.index("export function FloatingTooltip(")]
CLASSES = set(" ".join(re.findall(r'"([^"]*)"', TOOLTIP)).split())


def test_the_closed_bubble_is_not_laid_out() -> None:
    assert "hidden" in CLASSES, "opacity alone leaves the box in the layout"


def test_hover_and_keyboard_focus_still_show_it() -> None:
    assert "group-hover/tip:block" in CLASSES
    assert "group-focus-within/tip:block" in CLASSES
    assert 'role="tooltip"' in TOOLTIP


def test_display_waits_for_the_fade() -> None:
    assert "transition-discrete" in CLASSES
    assert "transition-[opacity,display]" in CLASSES


def test_it_fades_out_when_it_closes() -> None:
    # Closed is transparent and open is opaque, so leaving runs 1 -> 0. A
    # bubble that is opacity-100 in both states just vanishes after 100ms.
    assert "opacity-0" in CLASSES
    assert "opacity-100" not in CLASSES
    assert "group-hover/tip:opacity-100" in CLASSES
    assert "group-focus-within/tip:opacity-100" in CLASSES


def test_it_fades_in_when_it_opens() -> None:
    # The starting rule needs the same group variant as the open rule; a bare
    # `starting:opacity-0` loses to it on specificity and the bubble pops in.
    assert "group-hover/tip:starting:opacity-0" in CLASSES
    assert "group-focus-within/tip:starting:opacity-0" in CLASSES
    assert "starting:opacity-0" not in CLASSES
