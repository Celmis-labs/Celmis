"""A toast must not sit on a SidePanel's header, nor on the agent's chat.

The panel is the right-hand 480px column from 768px and a full-screen sheet
below it; either way its header (title, previous / next, close) is at the top,
and on the right. A top-right toast covered that header, close button
included, until it timed out. The agent launcher and its chat panel are at the
bottom-right (the whole bottom of a phone), and the agent's own errors are
toasts, so a bottom toast covered its composer. So toasts are top-right, and
move to the bottom-left, just above the panel's measured footer, only while a
SidePanel is open (it covers the agent's corner then).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
PROVIDERS = (WEB / "components" / "providers.tsx").read_text(encoding="utf-8")
PLACEMENT = (WEB / "lib" / "toast-placement.ts").read_text(encoding="utf-8")
PANEL = (WEB / "components" / "ui" / "side-panel.tsx").read_text(encoding="utf-8")
AGENT = (WEB / "components" / "agent-widget.tsx").read_text(encoding="utf-8")


def _toaster() -> str:
    found = re.findall(r"<Toaster\b[^>]*/>", PROVIDERS)
    assert len(found) == 1, found
    return found[0]


def test_the_panel_and_the_agent_are_where_the_toasts_must_not_be():
    # The panel's header is on top, on the right; it is above the agent (z-40 over z-25).
    assert "md:right-0" in PANEL
    assert "fixed inset-0 z-40" in PANEL
    # The agent's chat panel and launcher are at the bottom-right.
    assert "fixed inset-x-2 bottom-" in AGENT and "z-[25]" in AGENT


def test_the_toaster_takes_its_place_from_the_open_panel():
    toaster = _toaster()
    assert "useToastPlacement()" in PROVIDERS
    for prop in ("position={toasts.position}", "offset={toasts.offset}", "mobileOffset={toasts.mobileOffset}"):
        assert prop in toaster, toaster


def test_top_right_with_no_panel_and_bottom_left_above_its_footer_with_one():
    body = re.search(r"export function toastPlacement\(.*?\n\}", PLACEMENT, re.S)
    assert body, "toastPlacement is in lib/toast-placement.ts"
    code = body.group(0)
    assert 'if (footer === null) return { position: "top-right" };' in code
    assert 'position: "bottom-left", offset: bottom, mobileOffset: bottom' in code
    assert "Math.ceil(footer) + TOAST_GAP" in code


def test_the_panel_reports_its_footer_as_it_wraps():
    assert "useReportOpenPanel(open && !inline, hasFooter ? footerRef : null);" in PANEL
    assert "<footer ref={footerRef}" in PANEL
    assert "new ResizeObserver(measure)" in PLACEMENT
