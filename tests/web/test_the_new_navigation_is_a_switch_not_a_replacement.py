"""The new navigation is a second shell a person turns on, and can turn off.

Seven destinations and one settings context replace eleven flat sections, and
a change of that size is not made under people's hands: the classic shell
stays whole, the new one is off until somebody asks for it, and the way back
is in the same menu as the way in.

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
VERSION = _code("components", "ui-version.tsx")
FLAG = _code("lib", "ui-v2.ts")
MODEL = _code("lib", "navigation.ts")


# ─── the switch ──────────────────────────────────────────────────────


def test_the_server_picks_the_shell_from_the_cookie_and_the_build_default() -> None:
    """Before the first byte, like the sidebar's width: nobody watches one
    navigation paint and turn into the other."""
    assert "resolveUiV2(jar.get(UI_V2_COOKIE)?.value, uiV2BuildDefault())" in LAYOUT
    assert "initialV2={v2}" in LAYOUT


def test_the_new_navigation_is_off_until_somebody_turns_it_on() -> None:
    resolve = FLAG[FLAG.index("export function resolveUiV2"):]
    resolve = resolve[:resolve.index("\n}")]
    assert 'if (cookie === "on") return true;' in resolve
    assert 'if (cookie === "off") return false;' in resolve
    assert "return buildDefault;" in resolve
    default = FLAG[FLAG.index("export function uiV2BuildDefault"):]
    default = default[:default.index("\n}")]
    assert "process.env.NEXT_PUBLIC_CELMIS_UI_V2" in default
    assert '?? ""' in default, "an unset variable is no longer read as off"
    assert "initialV2 = false" in PICKER


def test_the_choice_is_a_cookie_like_the_sidebars() -> None:
    assert 'export const UI_V2_COOKIE = "celmis-ui-v2";' in FLAG
    write = FLAG[FLAG.index("export function writeUiV2Cookie"):]
    assert "path=/; max-age=31536000; SameSite=Lax" in write
    assert "writeUiV2Cookie(on);" in PICKER


def test_an_operator_can_build_the_image_with_it_on() -> None:
    dockerfile = (WEB / "Dockerfile").read_text(encoding="utf-8")
    lines = [line for line in dockerfile.splitlines() if not line.lstrip().startswith("#")]
    assert "ARG NEXT_PUBLIC_CELMIS_UI_V2=" in lines, "the build default is not empty (off)"
    assert "ENV NEXT_PUBLIC_CELMIS_UI_V2=$NEXT_PUBLIC_CELMIS_UI_V2" in lines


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
    # Three are allowed: the brand mark and the fallback of "Back" go to the
    # dashboard, and the search slot opens the search page.
    hrefs = set(re.findall(r'href="(/[^"]*)"', V2))
    assert hrefs == {"/dashboard", "/search"}, hrefs


def test_the_new_shell_reuses_the_switcher_the_account_menu_and_the_sign_out() -> None:
    names = re.search(r'import \{([^}]*)\} from "@/components/app-shell";', V2, flags=re.S).group(1)
    for name in ("WorkspaceSwitcher", "RailAccount", "useShellChrome", "useShortcutLabel"):
        assert name in names, f"the new shell rewrote {name}"
    assert "signOut(" not in V2, "a second sign-out that the agent-session guard does not read"
    assert "<AgentWidget />" in V2 and "<AccessDecisionNotifier />" in V2


def test_the_sidebar_state_and_the_shortcut_are_one_implementation() -> None:
    """Both shells collapse to the same cookie on the same key. Two copies
    would drift, and the one that drifted would be the one nobody has on."""
    hook = CLASSIC[CLASSIC.index("export function useShellChrome("):]
    hook = hook[:hook.index("\nexport function AppShell(")]
    assert "writeSidebarCookie(value);" in hook
    assert 'e.key.toLowerCase() !== "b"' in hook
    assert "localStorage.getItem(LEGACY_SIDEBAR_KEY)" in hook
    assert CLASSIC.count("= useShellChrome({") == 1 and V2.count("= useShellChrome({") == 1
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


def test_the_command_palette_is_not_half_built_here() -> None:
    """Another change adds it. This shell only keeps its place."""
    for source in (V2, PICKER, VERSION):
        assert "metaKey" not in source and "ctrlKey" not in source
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


def test_the_factory_grant_is_read_in_one_place_and_is_no_until_it_exists() -> None:
    """Factory will be for people the superadmin or a workspace owner gave it
    to. That grant is another change; until it lands the answer is a plain
    no, with no request made up to ask for it, and both readers of the model
    (the sidebar, the tab row) take it from the same function."""
    access = _code("lib", "use-nav-access.ts")
    hook = access[access.index("export function useFactoryAccess(): boolean {"):]
    hook = hook[:hook.index("\n}")]
    assert hook.strip().splitlines()[1:] == ["  return false;"], hook
    assert "const hasFactoryAccess = useFactoryAccess();" in access
    assert "const hasFactoryAccess = useFactoryAccess();" in _code("components", "section-tabs.tsx")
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
