"""Operations offered a member or an editor the Audit log, which then showed
them the locked state, while it hid Usage and cost from the same person. Both
pages are locked for anyone who cannot manage the workspace, so both tabs are
offered only to someone who can — in the new navigation and in the old one."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


def _entry(path: str, href: str) -> str:
    text = (WEB / path).read_text(encoding="utf-8")
    found = re.findall(r'\{[^{}]*href: "' + re.escape(href) + r'"[^{}]*\}', text)
    assert found, f"{href} is not listed in {path}"
    return " ".join(found)


def test_the_new_navigation_offers_both_to_the_same_people() -> None:
    assert "workspaceAdminOnly: true" in _entry("lib/navigation.ts", "/admin/audit")
    assert "workspaceAdminOnly: true" in _entry("lib/navigation.ts", "/admin/usage")


def test_the_section_tabs_do_not_offer_the_audit_log_to_a_member() -> None:
    assert "workspaceAdminOnly: true" in _entry("components/section-tabs.tsx", "/admin/audit")


def test_the_audit_page_is_still_locked_for_them() -> None:
    page = (WEB / "app" / "(app)" / "admin" / "audit" / "page.tsx").read_text(encoding="utf-8")
    assert "canManage === false" in page
