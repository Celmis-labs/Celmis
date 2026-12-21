"""A toast must not sit on a SidePanel's header.

The panel is the right-hand 480px column from 768px and a full-screen sheet
below it; either way its header (title, previous / next, close) is at the top,
and on the right. A top or right toast covered that header, close button
included, until it timed out. So toasts open at the bottom-left, lifted clear
of the panel's footer and the agent launcher, on a phone as on a desktop.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
PROVIDERS = (WEB / "components" / "providers.tsx").read_text(encoding="utf-8")
PANEL = (WEB / "components" / "ui" / "side-panel.tsx").read_text(encoding="utf-8")


def _toaster() -> str:
    found = re.findall(r"<Toaster\b[^>]*/>", PROVIDERS)
    assert len(found) == 1, found
    return found[0]


def test_the_panel_is_where_the_toasts_must_not_be():
    # The reason for bottom-left: the panel's header is on top, on the right.
    assert "md:right-0" in PANEL
    assert "fixed inset-0" in PANEL


def test_toasts_open_at_the_bottom_left():
    position = re.search(r'position="([a-z-]+)"', _toaster())
    assert position and position.group(1) == "bottom-left", _toaster()


def test_toasts_are_lifted_clear_of_the_panel_footer_on_every_width():
    toaster = _toaster()
    assert "offset={TOAST_OFFSET}" in toaster
    assert "mobileOffset={TOAST_OFFSET}" in toaster
    lift = re.search(r"const TOAST_OFFSET = \{ bottom: \"calc\((\d+(?:\.\d+)?)rem \+ env\(safe-area-inset-bottom\)\)\" \};", PROVIDERS)
    assert lift, "TOAST_OFFSET lifts the toasts by a rem value plus the safe area"
    # The panel footer is about 61px and the launcher 64px from the bottom.
    assert float(lift.group(1)) * 16 >= 72
