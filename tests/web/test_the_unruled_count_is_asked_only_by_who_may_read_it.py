"""Teams and Code access asked /api/access/unruled for every visitor, and the
endpoint answers workspace administrators only, so every member and editor
who opened either page got a 403 in the console. The banner both pages draw
now asks only when the person can manage the workspace."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
BANNER = (WEB / "components" / "unruled-banner.tsx").read_text(encoding="utf-8")


def test_the_banner_waits_for_the_right_to_read_the_count() -> None:
    assert "useCanManageWorkspace() === true" in BANNER
    assert "enabled: !!token && canManage," in BANNER, "the request goes out for everybody"


def test_it_draws_nothing_for_anybody_else() -> None:
    assert "if (!canManage || !q.data" in BANNER


def test_both_pages_still_draw_the_banner() -> None:
    for page in ("teams", "access"):
        text = (WEB / "app" / "(app)" / "admin" / page / "page.tsx").read_text(encoding="utf-8")
        assert "<UnruledBanner />" in text, f"/admin/{page} lost the banner"
