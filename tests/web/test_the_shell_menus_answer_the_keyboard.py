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
    assert "openingFocus(itemsOf(menu), menu).focus();" in code
    assert "triggerRef.current?.focus();" in code
    assert "menuTakesEscape(e.key, e.defaultPrevented, targetMenu, menuRef.current)" in code
    assert 'e.key === "Tab"' in code
    # The items of a menu inside this one (the language list) are its own.
    assert "el.closest('[role=\"menu\"]') === menu" in code


def test_the_keys_are_the_menu_pattern() -> None:
    for key in ('"ArrowDown"', '"ArrowUp"', '"Home"', '"End"'):
        assert key in KEYS


def test_escape_in_a_menu_in_the_phone_drawer_closes_the_menu_not_the_drawer() -> None:
    """Both menus sit in the drawer on a phone. The drawer hears Escape on the
    document while it bubbles, registered first because it opens first, and
    marks the press done. The menu listened the same way, saw the press done
    and did nothing: the drawer closed and the menu stayed on the page with
    focus nowhere. The menu now hears it first, in the capture phase, and
    marks it done itself, so the drawer leaves it."""
    code = _code(HOOK)
    assert 'document.addEventListener("keydown", onKey, true);' in code
    assert 'document.removeEventListener("keydown", onKey, true);' in code
    i = code.index("const onKey = (e: globalThis.KeyboardEvent)")
    handler = code[i:code.index("};", i)]
    assert handler.index("menuTakesEscape(") < handler.index("e.preventDefault();") < handler.index("close();")
    drawer = _code((WEB / "lib" / "drawer-focus.ts").read_text(encoding="utf-8"))
    assert "if (e.defaultPrevented) return;" in drawer, "the drawer no longer leaves a press a menu took"
    assert 'document.addEventListener("keydown", onKey);' in drawer, "the drawer moved to the capture phase"


def test_a_menu_with_no_item_yet_is_still_a_menu_and_holds_focus() -> None:
    """Opened before the workspace list arrived, the switcher had only the
    "no workspaces" text: a menu with no item (axe aria-required-children),
    and nothing to focus, so focus stayed on the button."""
    body = _switcher()
    i = body.index("list.length === 0 && (")
    empty = body[i:body.index("{list.map(", i)]
    assert 'role="menuitem"' in empty and 'aria-disabled="true"' in empty
    assert "itemsKey: list.length," in body
    for menu in (_switcher(), _account()):
        j = menu.index('role="menu"')
        assert "tabIndex={-1}" in menu[j:menu.index("onKeyDownCapture={onMenuKey}", j)]
    assert "[shown, menuRef, itemsKey]" in _code(HOOK)
