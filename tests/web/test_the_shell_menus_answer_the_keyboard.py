"""The workspace switcher and the account menu are menus from the keyboard.

Both panels are portals at the end of <body>, so from the button that opened
them their first row was some thirty (the switcher) and twenty (the account
menu) Tab presses away; the switcher did not close on Escape and had no
role="menu"; neither moved on the arrow keys. They cannot be the Radix menu
the rest of the app uses (the switcher's hand-measured portal is pinned in
test_first_run_affordances.py, the account menu holds the language menu), so
both use one small hook that does what the Radix menu does: focus into the
menu when it appears, Up, Down, Home and End between its rows, Escape and Tab
back to the button."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
SHELL = (WEB / "components" / "app-shell.tsx").read_text(encoding="utf-8")
HOOK = (WEB / "components" / "ui" / "use-menu-keyboard.ts").read_text(encoding="utf-8")
KEYS = (WEB / "components" / "ui" / "menu-keys.ts").read_text(encoding="utf-8")


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"\{/\*.*?\*/\}", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _switcher() -> str:
    i = SHELL.index("function WorkspaceSwitcher(")
    return _code(SHELL[i:SHELL.index("\nfunction ", i + 10)])


def _account() -> str:
    i = SHELL.index("export function RailAccount(")
    return _code(SHELL[i:SHELL.index("\nexport async function endSession", i)])


def test_the_workspace_switcher_is_a_menu() -> None:
    body = _switcher()
    assert 'role="menu"' in body
    assert 'role="menuitemradio"' in body and "aria-checked={w.id === me?.active_id}" in body
    assert 'role="menuitem"' in body, "New workspace is not an item of the menu"
    assert "onKeyDownCapture={onMenuKey}" in body
    assert "ref={triggerRef}" in body
    assert "shown: open && anchor !== null, menuRef, triggerRef," in body


def test_the_switcher_calls_the_hook_before_the_session_guard() -> None:
    body = _switcher()
    assert body.index("useMenuKeyboard(") < body.index("if (!jwt) return null;")


def test_the_account_menu_answers_the_keyboard() -> None:
    body = _account()
    assert 'role="menu"' in body
    assert "onKeyDownCapture={onMenuKey}" in body
    assert "triggerRef: boxRef" in body
    # One Escape handler, the hook's, which also gives focus back.
    assert '"keydown"' not in body


def test_focus_goes_in_and_comes_back() -> None:
    code = _code(HOOK)
    assert "initialMenuItem(itemsOf(menu))?.focus();" in code
    assert "triggerRef.current?.focus();" in code
    assert 'e.key !== "Escape"' in code
    assert 'e.key === "Tab"' in code
    # The items of a menu inside this one (the language list) are its own.
    assert "el.closest('[role=\"menu\"]') === menu" in code


def test_the_keys_are_the_menu_pattern() -> None:
    for key in ('"ArrowDown"', '"ArrowUp"', '"Home"', '"End"'):
        assert key in KEYS
