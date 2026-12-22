"""The public pages share one frame, and the frame keeps its promises.

Sign in, reset password, an invitation, the consent screen and "ask to join a
workspace" are the first thing a person meets. They used to be five different
bare cards. This pins what the redesign made true so a later edit cannot quietly
put one of them back on an empty ground:

  * each page renders inside `AuthLayout` (mark, language, theme, trust line);
  * the sign-in fields keep the ids the visual-test login relies on;
  * the access-request page covers the shell instead of showing its navigation;
  * the brand panel moves only for people who have not asked for less motion.

The source is read, not rendered: web/ has no DOM test runner.
"""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"

PAGES = [
    WEB / "app" / "login" / "login-form.tsx",
    WEB / "app" / "forgot-password" / "page.tsx",
    WEB / "app" / "reset-password" / "page.tsx",
    WEB / "app" / "invite" / "[token]" / "invite-view.tsx",
    WEB / "app" / "oauth" / "consent" / "consent-view.tsx",
    WEB / "app" / "(app)" / "access-request" / "page.tsx",
]


def test_every_public_page_uses_the_auth_layout() -> None:
    for page in PAGES:
        src = page.read_text(encoding="utf-8")
        assert 'from "@/components/auth-layout"' in src, page.name
        assert "<AuthLayout" in src, page.name


def test_the_sign_in_fields_keep_the_ids_the_visual_login_uses() -> None:
    form = (WEB / "app" / "login" / "_components" / "credentials-form.tsx").read_text(encoding="utf-8")
    assert '{ email: "email", password: "password" }' in form
    setup = (WEB / "e2e" / "visual" / "auth.setup.ts").read_text(encoding="utf-8")
    assert '#email' in setup and '#password' in setup


def test_the_access_request_page_covers_the_shell() -> None:
    page = (WEB / "app" / "(app)" / "access-request" / "page.tsx").read_text(encoding="utf-8")
    assert "<AuthLayout cover>" in page
    assert "PageShell" not in page
    layout = (WEB / "components" / "auth-layout.tsx").read_text(encoding="utf-8")
    assert "sibling.inert = true" in layout


def test_the_brand_panel_moves_only_without_a_reduced_motion_request() -> None:
    layout = (WEB / "components" / "auth-layout.tsx").read_text(encoding="utf-8")
    assert "(prefers-reduced-motion: no-preference)" in layout
    # The server render and the first client render are still pictures.
    assert "() => false," in layout
