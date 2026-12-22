"""The new navigation is a second shell a person turns on, and can turn off.

Seven destinations and one settings context replace eleven flat sections, and
a change of that size is not made under people's hands: the classic shell
stays whole, the new one is the default but anybody can go back to the
classic one, and the way back is in the same menu as the way in.

What is pinned here is the switch and the separation. What the new model
holds, and that nobody sees more or fewer pages through it, is checked where
it can be run (`web/lib/navigation.test.ts`, Vitest); the role flags of the
restricted pages are pinned next to their classic counterparts in
`test_every_restricted_page_is_hidden_from_who_cannot_open_it.py`.

Read with comments stripped: both shells explain themselves at length, and a
sentence about the toggle is not the toggle.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
MESSAGES = WEB / "lib" / "i18n" / "messages"
LOCALES = sorted(p.stem for p in MESSAGES.glob("*.json"))


def _code(*parts: str) -> str:
    source = WEB.joinpath(*parts).read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


LAYOUT = _code("app", "(app)", "layout.tsx")
CLASSIC = _code("components", "app-shell.tsx")
V2 = _code("components", "app-shell-v2.tsx")
PICKER = _code("components", "ui-shell.tsx")
FRAME = _code("components", "shell-frame.tsx")
VERSION = _code("components", "ui-version.tsx")
FLAG = _code("lib", "ui-v2.ts")
MODEL = _code("lib", "navigation.ts")


# ─── the switch ──────────────────────────────────────────────────────


def test_the_server_picks_the_shell_from_the_cookie_and_the_operator_default() -> None:
    """Before the first byte, like the sidebar's width: nobody watches one
    navigation paint and turn into the other."""
    assert "resolveUiV2(jar.get(UI_V2_COOKIE)?.value, uiV2OperatorDefault())" in LAYOUT
    assert "initialV2={v2}" in LAYOUT


def test_the_new_navigation_is_on_until_somebody_turns_it_off() -> None:
    resolve = FLAG[FLAG.index("export function resolveUiV2"):]
    resolve = resolve[:resolve.index("\n}")]
    assert 'if (cookie === "on") return true;' in resolve
    assert 'if (cookie === "off") return false;' in resolve
    assert "return operatorDefault;" in resolve
    default = FLAG[FLAG.index("export function uiV2OperatorDefault"):]
    default = default[:default.index("\n}")]
    assert "process.env.CELMIS_UI_V2" in default
    assert "NEXT_PUBLIC" not in default
    parse = FLAG[FLAG.index("export function parseUiV2Default"):]
    parse = parse[:parse.index("\n}")]
    assert '?? ""' in parse, "an unset variable is no longer read as the default"
    assert 'return !(v === "0" || v === "false" || v === "off");' in parse, (
        "only an explicit 0, false or off turns the new navigation off"
    )
    assert "initialV2 = true" in PICKER


def test_the_choice_is_a_cookie_like_the_sidebars() -> None:
    assert 'export const UI_V2_COOKIE = "celmis-ui-v2";' in FLAG
    write = FLAG[FLAG.index("export function writeUiV2Cookie"):]
    assert "path=/; max-age=31536000; SameSite=Lax" in write
    assert "writeUiV2Cookie(on);" in PICKER


def test_an_operator_can_turn_it_on_for_a_published_image() -> None:
    """The image is built once, by us, without the variable. A build argument
    could not be set by anybody who only runs it, so the default is read when
    the server renders, from the container's environment."""
    dockerfile = (WEB / "Dockerfile").read_text(encoding="utf-8")
    assert "CELMIS_UI_V2" not in dockerfile, "frozen at build time again"
    assert "NEXT_PUBLIC_CELMIS_UI_V2" not in FLAG
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    web = compose[compose.index("\n  web:\n"):]
    web = web[:web.index("\n  sandbox:")]
    assert 'CELMIS_UI_V2: "${CELMIS_UI_V2:-}"' in web
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^# ?CELMIS_UI_V2=", env, flags=re.M) or re.search(r"^CELMIS_UI_V2=", env, flags=re.M)


def test_the_toggle_is_in_the_account_menu_of_both_shells() -> None:
    """The classic shell shows the account in two shapes (the footer of the
    open sidebar, the menu of the rail), so the toggle is in both. The new
    shell's footer IS that menu, at either width."""
    assert CLASSIC.count("<UiVersionToggle") == 2
    menu = CLASSIC[CLASSIC.index("export function RailAccount("):]
    menu = menu[:menu.index("\nexport async function endSession")]
    assert "<UiVersionToggle" in menu
    assert "<RailAccount expanded={expanded} />" in V2
    assert "RailAccount" in re.search(
        r'import \{([^}]*)\} from "@/components/app-shell";', V2).group(1)


def test_the_toggle_in_the_open_sidebar_is_the_size_of_sign_out_next_to_it() -> None:
    """The toggle's own size is text-xs (the menu's rows are that size); the
    footer's Sign out is a small Button, text-sm. The footer says so."""
    footer = CLASSIC[CLASSIC.index("<UiVersionToggle className"):]
    footer = footer[:footer.index("</Button>")]
    assert '<UiVersionToggle className="text-sm" />' in footer
    assert 'variant="ghost"' in footer and 'size="sm"' in footer
    assert "text-xs" not in footer


@pytest.mark.parametrize("locale", [code for code in LOCALES if code != "en"])
def test_the_palette_names_the_codebase_section_in_the_language(locale: str) -> None:
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    assert data["nav.codebase"] != en["nav.codebase"], f"{locale}.json :: nav.codebase"


def test_the_palette_is_inside_the_provider_that_says_which_navigation_is_on() -> None:
    assert "overlay={<CommandPalette />}" in LAYOUT
    shell = _code("components", "ui-shell.tsx")
    provider = shell[shell.index("<UiVersionContext.Provider"):shell.index("</UiVersionContext.Provider>")]
    assert "{overlay}" in provider


def test_the_toggle_says_which_way_it_goes_and_does_it() -> None:
    assert 't(v2 ? "nav2.backToClassic" : "nav2.tryNew")' in VERSION
    assert "onClick={() => setV2(!v2)}" in VERSION


@pytest.mark.parametrize("locale", LOCALES)
def test_the_toggle_speaks_every_language(locale: str) -> None:
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    forward, back = data.get("nav2.tryNew", ""), data.get("nav2.backToClassic", "")
    assert forward.strip() and back.strip(), f"{locale} has no toggle label"
    assert forward != back
    if locale != "en":
        assert forward != "Try the new navigation", f"{locale} left the label in English"
        assert back != "Back to the classic navigation", f"{locale} left the label in English"


# ─── two shells, not one and a half ──────────────────────────────────


def test_the_classic_sidebar_keeps_its_eleven_sections_and_their_names() -> None:
    block = CLASSIC[CLASSIC.index("const NAV_SECTIONS: NavSection[] = ["):]
    block = block[:block.index("\n];")]
    assert re.findall(r'labelKey: "([^"]+)"', block) == [
        "nav.dashboard", "nav.repositories", "nav.codeReview", "nav.qa", "nav.agent",
        "nav.monitoring", "nav.usage", "nav.team", "nav.codebase", "nav.settings",
        "nav.adminSection",
    ]


def test_the_classic_shell_reads_nothing_from_the_new_model() -> None:
    assert "@/lib/navigation" not in CLASSIC
    assert "nav2." not in CLASSIC, "an approved name leaked into the classic labels"


def test_the_new_shell_draws_the_model_and_no_list_of_its_own() -> None:
    names = re.search(r'import \{([^}]*)\} from "@/lib/navigation";', V2, flags=re.S)
    assert names, "the new shell does not import the model"
    for name in ("visibleDestinations", "visibleSettingsGroups", "breadcrumbFor", "locate"):
        assert name in names.group(1), f"the new shell does not use {name}"
    # A route literal in the shell is a link the model does not know about.
    # One is allowed: the brand mark and the fallback of "Back" go to the
    # dashboard. The search row opens the command palette, not a page.
    hrefs = set(re.findall(r'href="(/[^"]*)"', V2))
    assert hrefs == {"/dashboard"}, hrefs


def test_the_new_shell_reuses_the_switcher_the_account_menu_and_the_sign_out() -> None:
    names = re.search(r'import \{([^}]*)\} from "@/components/app-shell";', V2, flags=re.S).group(1)
    for name in ("WorkspaceSwitcher", "RailAccount", "useShortcutLabel"):
        assert name in names, f"the new shell rewrote {name}"
    assert "signOut(" not in V2, "a second sign-out that the agent-session guard does not read"
    assert "<AgentWidget />" not in V2 and "<AccessDecisionNotifier />" not in V2, "drawn twice"


def test_the_sidebar_state_and_the_shortcut_are_one_implementation() -> None:
    """Both shells collapse to the same cookie on the same key. Two copies
    would drift, and the one that drifted would be the one nobody has on."""
    hook = CLASSIC[CLASSIC.index("export function useShellChrome("):]
    hook = hook[:hook.index("\nexport type ShellChrome")]
    assert "writeSidebarCookie(value);" in hook
    assert 'e.key.toLowerCase() !== "b"' in hook
    assert "localStorage.getItem(LEGACY_SIDEBAR_KEY)" in hook
    assert PICKER.count("= useShellChrome({") == 1
    assert "useShellChrome(" not in V2 and CLASSIC.count("useShellChrome(") == 1  # its definition
    assert "writeSidebarCookie" not in V2 and "addEventListener" not in V2


def test_the_new_sidebar_has_the_parts_the_spec_names() -> None:
    assert 'placement={expanded ? "sidebar" : "rail"}' in V2, "no workspace switcher on top"
    assert 'data-slot="command-palette-trigger"' in V2, "the slot for the search entry is gone"
    assert "{settingsOpen ? (" in V2, "Settings has no sidebar of its own"
    assert 'label={t("nav2.backToProduct")}' in V2, "the settings context has no way back"
    assert 'count={destination.id === "factory" ? waitingCount : undefined}' in V2


def test_the_counter_is_drawn_only_when_there_is_something_to_count() -> None:
    assert 'const counted = typeof count === "number" && count > 0;' in V2
    assert "{counted && expanded && (" in V2
    assert "waitingCount={" not in PICKER, (
        "something feeds the counter now: say where the number comes from and update this test"
    )


def test_the_search_row_opens_the_command_palette_and_does_not_rebuild_it() -> None:
    """The palette is one component, mounted once in the layout, with its own
    ⌘K binding. The new shell's search row only opens it."""
    assert 'import { openCommandPalette } from "@/components/command-palette";' in V2
    slot = V2[V2.index('data-slot="command-palette-trigger"'):]
    slot = slot[:slot.index("</FloatingTooltip>")]
    assert "openCommandPalette();" in slot
    # Opened from the phone drawer, the palette takes the drawer's place.
    assert "if (mobileOpen) setMobileOpen(false);" in slot
    assert 'aria-keyshortcuts="Meta+K Control+K"' in slot
    assert 'href="/search"' not in slot
    for source in (V2, PICKER, VERSION):
        assert "metaKey" not in source and "ctrlKey" not in source, "a second ⌘K binding"
        assert "cmdk" not in source.lower()


def test_the_tab_row_follows_the_new_model_only_when_it_is_on() -> None:
    tabs = _code("components", "section-tabs.tsx")
    assert "const { v2 } = useUiVersion();" in tabs
    assert "v2 && !items" in tabs
    assert "items ??\n    v2Tabs ??" in tabs
    assert "{ v2: false, setV2: () => {} }" in VERSION, (
        "outside a provider the classic row must stand"
    )


# ─── the Factory grant ───────────────────────────────────────────────


def test_the_factory_grant_is_read_in_one_place_from_the_status_document() -> None:
    """Factory is for people the superadmin or a workspace owner gave it to.
    The grant is the status document's `has_access`, asked only when a
    grant-only tab exists, the new navigation draws it and the server has the
    factory; anything short of an explicit true is no. Both readers of the model (the sidebar, the tab row) take it from
    the same function."""
    access = _code("lib", "use-nav-access.ts")
    hook = access[access.index("export function useFactoryAccess(needed = true): boolean {"):]
    hook = hook[:hook.index("\n}")]
    assert "useFactoryStatus({ enabled: ask }).data?.has_access === true" in hook, hook
    assert "const ask = GRANT_TABS && needed && available;" in hook, hook
    assert "return ask && has;" in hook, hook
    assert "const hasFactoryAccess = useFactoryAccess();" in access
    assert "const hasFactoryAccess = useFactoryAccess(v2 && !items);" in _code("components", "section-tabs.tsx")
    assert "(!entry.factoryOnly || access.hasFactoryAccess)" in MODEL


def test_the_sessions_tab_does_not_wait_for_the_grant() -> None:
    factory = MODEL[MODEL.index('id: "factory"'):]
    factory = factory[:factory.index("\n  },")]
    assert '{ href: "/claude", labelKey: "nav.sessions" },' in factory
    assert "factoryOnly" not in factory


# ─── the names ───────────────────────────────────────────────────────

APPROVED = {
    "nav2.review": "Review",
    "nav2.findings": "Findings",
    "nav2.ask": "Ask",
    "nav2.operations": "Operations",
    "nav2.editorAccess": "Editor access",
    "nav2.models": "Models and providers",
    "nav2.connections": "Connections",
}


def test_the_approved_names_are_the_english_labels() -> None:
    data = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    for key, name in APPROVED.items():
        assert data.get(key) == name, key
        assert f'"{key}"' in MODEL, f"{key} is defined and not used by the model"


def test_the_classic_labels_were_not_renamed() -> None:
    data = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    assert data["nav.codeReview"] == "Code review"
    assert data["issues.navLabel"] == "Issues"
    assert data["nav.qa"] == "Ask the code"
    assert data["nav.monitoring"] == "Monitoring"
    assert data["nav.mcp"] == "MCP"
    assert data["nav.llm"] == "LLM Setup"
    assert data["nav.connections"] == "Git connections"


def _model_keys() -> list[str]:
    return sorted(set(re.findall(r'labelKey: "([^"]+)"', MODEL)))


def test_the_model_has_labels_to_check() -> None:
    assert len(_model_keys()) > 40


@pytest.mark.parametrize("locale", LOCALES)
def test_every_label_of_the_model_exists_in_every_language(locale: str) -> None:
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    missing = [key for key in _model_keys() if not str(data.get(key, "")).strip()]
    assert not missing, f"{locale} has no {missing}"


@pytest.mark.parametrize("locale", [code for code in LOCALES if code != "en"])
def test_the_new_names_are_translated(locale: str) -> None:
    """Not every one can differ: "Code" is the word in German and Dutch too.
    These are the ones no language spells as English does."""
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    for key in ("nav2.findings", "nav2.editorAccess", "nav2.models", "nav2.connections",
                "nav2.reviewSettings", "nav2.backToProduct", "nav2.settingsNavigation"):
        assert data[key] != en[key], f"{locale}.json :: {key} was left in English"


# ─── switching keeps the page ────────────────────────────────────────


def test_the_page_and_its_companions_are_drawn_once_by_the_frame() -> None:
    """Two component types in one position remount everything under them: a
    chat draft, a streaming answer. So the page, the agent widget and the
    notifier live in one frame, and only the sidebar and the top bar differ."""
    assert FRAME.count("{children}") == 1
    assert FRAME.count("<AgentWidget />") == 1 and FRAME.count("<AccessDecisionNotifier />") == 1
    assert "{children}" not in V2 and "{children}" not in CLASSIC.replace("children: React", "")
    assert "<main" not in V2 and "<main" not in CLASSIC
    assert "v2 ? AppShellV2 : AppShell" not in PICKER
    assert "<ShellFrame v2={v2} chrome={chrome}>{children}</ShellFrame>" in PICKER


def test_focus_goes_to_the_new_sidebar_after_a_switch() -> None:
    assert "data-account-trigger" in CLASSIC
    assert "[data-account-trigger]" in PICKER and ".focus()" in PICKER


def test_only_a_menu_item_says_it_is_one() -> None:
    assert 'role={menuItem ? "menuitem" : undefined}' in VERSION
    assert 'role="menuitem"' not in VERSION
    menu = CLASSIC[CLASSIC.index("export function RailAccount("):]
    menu = menu[:menu.index("\nexport async function endSession")]
    assert "<UiVersionToggle menuItem" in menu
    outside = CLASSIC.replace(menu, "")
    assert "menuItem" not in outside.replace("<UiVersionToggle />", "")
