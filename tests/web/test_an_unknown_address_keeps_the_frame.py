"""An address that matches no route keeps the app around it.

/nope or /repositories/x/y used to show the framework's bare "404 | This page
could not be found": no sidebar, no header, no way back. The only not-found
page was app/(app)/not-found.tsx, and Next.js uses a route group's not-found
for `notFound()` calls inside that group, never for an unmatched address. The
root app/not-found.tsx now answers those: inside the app frame for a person
who is signed in, a plain card with a sign-in link for one who is not.

Read with comments stripped, so a sentence about the frame is not the frame.
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


def _code(*parts: str) -> str:
    source = WEB.joinpath(*parts).read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


ROOT = _code("app", "not-found.tsx")
GROUP = _code("app", "(app)", "not-found.tsx")
PAGES = _code("components", "not-found-page.tsx")
STATE = _code("components", "ui", "not-found-state.tsx")


def test_the_root_has_a_not_found_page() -> None:
    assert "export default async function NotFound()" in ROOT


def test_a_signed_in_person_gets_it_inside_the_app_frame() -> None:
    assert 'import AppLayout from "./(app)/layout";' in ROOT, (
        "the same layout as every app page, not a copy of it"
    )
    assert "await auth()" in ROOT
    assert "session?.celmisToken" in ROOT
    assert "<AppLayout>" in ROOT and "<AppNotFoundPage />" in ROOT


def test_it_gets_the_same_template_as_a_page_in_the_group() -> None:
    # The group's template.tsx (fade-in, flex column) wraps pages inside the
    # group only; outside it the root not-found has to add it itself.
    assert 'import AppTemplate from "./(app)/template";' in ROOT
    layout = ROOT.index("<AppLayout>")
    template = ROOT.index("<AppTemplate>")
    page = ROOT.index("<AppNotFoundPage />")
    assert layout < template < page < ROOT.index("</AppTemplate>") < ROOT.index("</AppLayout>")


def test_a_signed_out_visitor_gets_a_sign_in_link() -> None:
    assert "return <PublicNotFoundPage />;" in ROOT
    public = PAGES[PAGES.index("export function PublicNotFoundPage"):]
    assert 'backHref="/login"' in public
    assert 't("login.signIn")' in public


def test_both_show_the_shared_not_found_state_with_a_way_back() -> None:
    assert PAGES.count('<NotFoundState titleAs="h1"') == 2
    assert 'backHref = "/dashboard"' in STATE, "the default way back is the Overview"
    assert "<Link href={backHref}" in STATE


def test_not_found_inside_the_group_still_works() -> None:
    assert "export default function AppNotFound()" in GROUP
    assert "<AppNotFoundPage />" in GROUP
