"""On a phone the classic shell had no way into search at all: the command
palette opens on Cmd+K / Ctrl+K, and there is no keyboard for that. Its drawer
now has the search row the new shell's sidebar has, opening the same palette
the same way; above md, where the shortcut is at hand, it is not drawn."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
SHELL = (WEB / "components" / "app-shell.tsx").read_text(encoding="utf-8")


def _row() -> str:
    i = SHELL.index('data-slot="classic-search"')
    return SHELL[i:SHELL.index("</div>", i)]


def test_the_drawer_has_a_search_row_on_a_phone_only() -> None:
    start = SHELL.index("export function ClassicSidebar(")
    assert SHELL.index('data-slot="classic-search"') > start
    assert "md:hidden" in SHELL[SHELL.index('data-slot="classic-search"'):][:120]


def test_it_opens_the_one_palette_in_place_of_the_drawer() -> None:
    row = _row()
    assert 'import { openCommandPalette } from "@/components/command-palette";' in SHELL
    assert "setMobileOpen(false);" in row and "openCommandPalette();" in row
    assert 'aria-keyshortcuts="Meta+K Control+K"' in row
    assert '{t("nav.search")}' in row
    assert "metaKey" not in row and 'href="/search"' not in row
