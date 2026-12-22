"""A form that carries a secret must not be able to submit it as a GET.

Found on production: the login URL read

    /login?email=someone%40example.com&password=<their actual password>

The handler calls preventDefault, so this never happens once React has
hydrated. Before that it is a plain HTML form — and a form with no `method`
submits GET, putting every named field in the query string. A slow first paint
is the whole exploit. The password then lives in the browser history, the
reverse proxy's access log and the Referer header of the next request, and this
deployment is plain HTTP on a bare IP.

`method="post"` costs nothing and closes it: the fields travel in a body the
browser never records, hydrated or not.

The test scans the source rather than driving a browser, because the failure is
a missing attribute, and a browser test would only catch it in the narrow
window before hydration — the same window that made this hard to notice.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web" / "app"

#: A field whose value must never appear in a URL.
SECRET_FIELDS = re.compile(
    r'\b(?:name|id)=["\'](?:password|new_password|token|api_key|secret|'
    r'client_secret|webhook_url)["\']',
    re.IGNORECASE,
)

FORM_OPEN = re.compile(r"<form\b[^>]*>", re.S)


def _pages() -> list[Path]:
    # A page that reads server env renders its form from a sibling client
    # component (`login/login-form.tsx`); those carry the <form> now.
    return sorted([*WEB.rglob("page.tsx"), *WEB.rglob("*-form.tsx")])


def test_there_are_pages_to_scan() -> None:
    """Guards the guard — a bad glob would pass everything silently."""
    assert len(_pages()) > 10, len(_pages())


@pytest.mark.parametrize("page", _pages(), ids=lambda p: str(p.relative_to(WEB)))
def test_a_form_holding_a_secret_posts(page: Path) -> None:
    text = page.read_text()
    if not SECRET_FIELDS.search(text):
        return  # nothing sensitive on this page

    forms = FORM_OPEN.findall(text)
    assert forms, f"{page.name} names a secret field but has no <form>"
    missing = [f for f in forms if 'method="post"' not in f.lower()]
    assert not missing, (
        f"{page.relative_to(WEB)} has a form without method=\"post\" while the "
        f"page carries a secret input — a pre-hydration submit would put it in "
        f"the URL:\n" + "\n".join(m[:120] for m in missing)
    )


COMPONENTS = WEB.parent / "components"

#: Something that would send the form, or a field of it, anywhere but a POST
#: body: a submit button that overrides the form's method or target, or the
#: page building a URL by hand out of what was typed.
OVERRIDES_METHOD = re.compile(r"\b(?:formMethod|formAction|formTarget)\b")
PASSWORD_IN_URL = re.compile(
    r"URLSearchParams|searchParams\.(?:set|append)|[?&]password=",
    re.IGNORECASE,
)


def test_the_login_form_specifically() -> None:
    """The page this was found on, pinned by name so it cannot regress quietly.

    The sign-in and the sign-up form used to be two <form> elements in
    login-form.tsx. Since the redesign they are one component drawn in either
    mode (`login/_components/credentials-form.tsx`, also used by the invitation
    card), and its password box is `PasswordInput` from
    `components/auth-layout.tsx`. So the guard follows the <form> there and
    checks that the login page draws it for both modes, rather than counting
    tags in a file that no longer has any.
    """
    page = (WEB / "login" / "login-form.tsx").read_text()
    form_src = (WEB / "login" / "_components" / "credentials-form.tsx").read_text()
    layout = (COMPONENTS / "auth-layout.tsx").read_text()

    # The one form both modes submit through posts.
    forms = FORM_OPEN.findall(form_src)
    assert forms, "credentials-form.tsx draws no <form>"
    for form in forms:
        assert 'method="post"' in form.lower(), form[:120]
    assert re.search(r'\bname=["\']password["\']', form_src), (
        "the password field moved out of the form that posts"
    )
    # It is the sign-in form and the sign-up form: both modes are drawn by it.
    assert re.search(r'mode\s*:\s*"login"\s*\|\s*"signup"', form_src), (
        "CredentialsForm no longer takes both modes"
    )
    assert '"new-password"' in form_src and '"current-password"' in form_src, (
        "CredentialsForm no longer draws both the sign-in and the sign-up fields"
    )

    # The login page draws that form, in whichever mode the person picked,
    # and draws no other form that could submit a GET.
    assert "./_components/credentials-form" in page
    assert re.search(r"<CredentialsForm\b[^>]*\bmode=\{mode\}", page, re.S), (
        "login-form.tsx no longer draws the credentials form in the chosen mode"
    )
    assert '"signup"' in page, "login-form.tsx no longer offers sign-up"
    for form in FORM_OPEN.findall(page):
        assert 'method="post"' in form.lower(), form[:120]

    # Nothing on the way sends the password anywhere but the POST body.
    for name, text in (
        ("login-form.tsx", page),
        ("credentials-form.tsx", form_src),
        ("auth-layout.tsx", layout),
    ):
        assert not OVERRIDES_METHOD.search(text), (
            f"{name} overrides the form's method or target on a submit control"
        )
        assert not PASSWORD_IN_URL.search(text), (
            f"{name} builds a URL out of form fields"
        )
    for form in FORM_OPEN.findall(layout):
        assert 'method="post"' in form.lower(), form[:120]
