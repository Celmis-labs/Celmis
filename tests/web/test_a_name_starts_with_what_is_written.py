"""axe reported label-content-name-mismatch on every page: the logo link was
named "Celmis" while it shows "Cl", the account row "Account" while it shows a
name and an email, the theme button "Theme" while it shows "Light" or "Dark".
WCAG 2.5.3 asks that the name a screen reader or voice control hears starts
with the words on the control, so each is now named by what it shows."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web" / "components"
CLASSIC = (WEB / "app-shell.tsx").read_text(encoding="utf-8")
V2 = (WEB / "app-shell-v2.tsx").read_text(encoding="utf-8")
MARK = (WEB / "brand-mark.tsx").read_text(encoding="utf-8")
THEME = (WEB / "theme-toggle.tsx").read_text(encoding="utf-8")


def test_no_logo_is_labelled_over_its_monogram() -> None:
    for source in (CLASSIC, V2, MARK):
        assert 'aria-label="Celmis"' not in source
    assert "aria-hidden" in MARK.split("function BrandMark(")[1].split("function BrandWord(")[0]


def test_each_logo_link_still_has_a_name() -> None:
    # The classic link holds the word; the new shell's link only the mark.
    link = CLASSIC[CLASSIC.index('<Link\n        href="/dashboard"'):]
    assert "<BrandWord" in link[:link.index("</Link>")]
    link = V2[V2.index('<Link href="/dashboard"'):]
    assert '<span className="sr-only">Celmis</span>' in link[:link.index("</Link>")]


def test_the_account_button_is_named_by_what_it_shows() -> None:
    menu = CLASSIC[CLASSIC.index("export function RailAccount("):]
    menu = menu[:menu.index("\nexport async function endSession")]
    assert 'aria-label={t("shell.account")}\n' not in menu.split("data-account-trigger")[1][:400]
    assert "aria-label={expanded ? undefined : name}" in menu
    # The initial is taken from the name, so the round button's name starts
    # with the letter written on it.
    assert "const initial = name.trim().charAt(0).toUpperCase()" in menu


def test_the_theme_button_with_a_word_is_named_by_the_word() -> None:
    # The word on the button ("Light" or "Dark") is part of its name, so the
    # name holds what is written (axe label-content-name-mismatch, WCAG 2.5.3).
    assert 'const current = dark ? t("shell.dark") : t("shell.light");' in THEME
    assert "aria-label={`${t(\"shell.theme\")}: ${current}`}" in THEME
    assert "{!compact && current}" in THEME
