"""The /review-settings layout (package S2a): what must stay true of it.

  * the hydration warning (React #418) came from a block element, the loading
    Skeleton (a div), inside a <p>: the browser closes the paragraph while
    parsing the server HTML and the client tree no longer matches. No <p> in
    the page shell may hold a Skeleton;
  * one SaveBar owns Save, Cmd/Ctrl+S and the leave guard: the page has no
    key or beforeunload handler of its own;
  * the sections are not links (the SaveBar would ask before every move
    between sections of one scope);
  * the Delivery section reuses the Insights panel instead of copying it.
"""

from __future__ import annotations

import re

from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    WEB,
    _strip_comments,
)

SETTINGS = WEB / "components" / "review-settings"


def _code(name: str) -> str:
    return _strip_comments((SETTINGS / name).read_text(encoding="utf-8"))


def test_no_paragraph_holds_a_skeleton():
    for name in ("review-settings.tsx", "section-delivery.tsx", "section-nav.tsx", "scope-picker.tsx"):
        for para in re.findall(r"<p\b[^>]*>(.*?)</p>", _code(name), re.S):
            assert "<Skeleton" not in para, f"{name}: a <div> Skeleton inside a <p> breaks hydration"


def test_the_save_bar_owns_save_and_the_leave_guard():
    code = _code("review-settings.tsx")
    assert "<SaveBar" in code
    assert "beforeunload" not in code and 'addEventListener("keydown"' not in code
    assert "dirty={changeCount}" in code


def test_section_entries_are_buttons_not_links():
    code = _code("section-nav.tsx")
    assert "<Link" not in code and "<a " not in code
    assert 'aria-current={current ? "page" : undefined}' in code


def test_delivery_reuses_the_insights_panel_and_stays_at_the_workspace():
    code = _code("section-delivery.tsx")
    assert "SyncPanel" in code and "useSyncOverview" in code
    routes = _strip_comments((WEB / "lib" / "review-settings-routes.ts").read_text(encoding="utf-8"))
    assert 'WORKSPACE_ONLY_SECTIONS: readonly SectionId[] = ["delivery", "models"]' in routes


def test_the_origin_note_is_the_shared_inherit_note_and_a_blocked_save_says_why():
    field = _code("field.tsx")
    assert "<InheritNote" in field and "reviewSettings.layout.sameAs" not in field
    assert "<button" not in _code("section-nav.tsx") and "<button" not in field
    shell = _code("review-settings.tsx")
    assert "toast.error(blockers[0])" in shell
    # Delivery reads its own data: it is rendered outside the defaults gate.
    assert 'section === "delivery"' in shell and "standalone ? (" in shell
