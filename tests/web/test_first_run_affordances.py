"""What a workspace with nothing in it yet is told to do.

The dashboard's first screen was three cards reading 0, 0, 0, each with a
ghost "Manage →". A zero is not a measurement, it is a question, and three of
them at once is a wall with no door: nothing on that screen says which of the
three to open first, or that they are even ordered.

Under them sat a banner whose second paragraph recited the sidebar —
"Dashboard · Repositories · Code review · Ask the code · Claude agent · …" —
naming what was already on screen, in one run-on sentence, to a person who had
not yet done anything at all.

These are pinned here because they cost nothing to undo: a later edit adding a
fourth metric card copies the pattern of whichever card it sits next to, and
help text is the first thing a hurried change reaches for.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DASHBOARD = (WEB / "app" / "(app)" / "dashboard" / "page.tsx").read_text()
# The Overview was redesigned: its setup summary and its "waiting" block are
# components of their own, and what is done in Setup is read by a hook that
# the Setup page shares.
STRIP = (WEB / "app" / "(app)" / "dashboard" / "_components" / "setup-strip.tsx").read_text()
WAITING = (WEB / "app" / "(app)" / "dashboard" / "_components" / "waiting-list.tsx").read_text()
PROGRESS = (WEB / "app" / "(app)" / "onboarding" / "_components" / "use-setup-progress.ts").read_text()
SETUP_LOGIC = (WEB / "app" / "(app)" / "onboarding" / "_components" / "setup-logic.ts").read_text()
DEPENDENCIES = (
    "\n".join(
        p.read_text()
        for p in [WEB / "app" / "(app)" / "dependencies" / "page.tsx",
                  *sorted((WEB / "app" / "(app)" / "dependencies" / "_components").glob("*.ts*"))]
    )
)  # the page is split into page-local components; read them as one
MESSAGES = WEB / "lib" / "i18n" / "messages"
EN = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))

LOCALES = sorted(p.stem for p in MESSAGES.glob("*.json"))


def _strip_comments(source: str) -> str:
    """Comments here NAME what they removed in order to explain the absence.

    Grepping them is how a guard passes while the thing it guards is gone —
    which has happened on this repo more than once.
    """
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


# ─── the empty workspace ─────────────────────────────────────────────
#
# The three zero cards, each with its own button, are gone: an empty
# workspace now shows the setup strip and ONE empty state with ONE verb.


def test_an_empty_workspace_offers_one_verb_not_three():
    """A zero is not a measurement, it is a question. Three cards asking it at
    once was a wall with no door; the page now asks it once."""
    body = _strip_comments(DASHBOARD)
    assert "emptyWorkspace" in body, "no empty-workspace state"
    assert 'variant="first-use"' in body
    assert 'href="/onboarding"' in body and "dashboard.empty.cta" in body
    assert body.count("<EmptyState") == 2  # the empty workspace, and an empty table
    # No tile carries its own accent button any more.
    assert "<Button" not in body, "a tile or block grew its own button again"


def test_nothing_waiting_is_one_quiet_line():
    """An empty block that looked like a missing one invited a bug report."""
    body = _strip_comments(WAITING)
    assert "dashboard.waiting.none" in body
    assert "border-dashed" in body


def test_every_tile_goes_through_the_same_link_component():
    """Hand-rolled tiles is how the old cards drifted apart."""
    body = _strip_comments(DASHBOARD)
    assert body.count("<TileLink") == 4
    assert len(re.findall(r"<StatTile(?!Grid)", body)) == 4, "a tile is not a StatTile"


def test_every_tile_leads_to_the_list_it_counts():
    """"Get started" pointing at a hub is a second decision, not a first step."""
    for href in ('href="/issues"', 'href="/reviews"', 'href="/dependencies"', 'href="/admin/usage"'):
        assert href in DASHBOARD


# ─── the setup strip ─────────────────────────────────────────────────


def test_the_banner_no_longer_recites_the_sidebar():
    """Every locale carried a paragraph listing the navigation. It described
    what was already visible and answered no question anybody had."""
    assert "dash.tips.legend" not in _strip_comments(DASHBOARD)
    for locale in LOCALES:
        data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
        assert "dash.tips.legend" not in data, f"{locale} still carries the legend"


def test_the_steps_are_ticked_from_live_data():
    """A checklist that does not know what you have done is a poster. These
    read the same queries the pages that own the data do."""
    body = _strip_comments(PROGRESS)
    for read in ("gitConnected", "repoIndexed", "vaultReady", "keySet", "hasOwnWorkspace"):
        assert read in body, f"{read} is not read from live data"
    assert "const steps = [" in body


def test_a_finished_step_stays_visible():
    """Removing it silently shortens the list and loses the one thing that
    makes a checklist feel like progress."""
    body = _strip_comments(STRIP)
    assert '"done"' in body and "SETUP_STEPS.map" in body


def test_the_strip_leads_to_setup_and_each_step_to_its_own_page():
    assert 'href="/onboarding"' in _strip_comments(STRIP)
    for href in ('"/connections"', '"/repositories"', '"/settings/llm"'):
        assert href in SETUP_LOGIC, f"step {href} has no page to change it on"


# ─── help where the question is asked ────────────────────────────────


def test_the_branch_answer_sits_on_the_scope_card():
    """"Why is a vulnerability I already fixed still listed" is asked while
    looking at the scope card, and was answered only inside a dialog behind a
    "?" in the page header."""
    body = _strip_comments(DEPENDENCIES)
    scope = body[body.find('t("deps.scopeTitle")'):]
    assert "<InlineHelp" in scope[:800], "no in-flow help on the scope card"
    assert "deps.helpBranchTitle" in scope[:800]


def test_the_engine_answer_sits_beside_the_engine_picker():
    body = _strip_comments(DEPENDENCIES)
    report = body[body.find('t("deps.reportTitle")'):]
    assert "deps.helpEngineTitle" in report[:1200], (
        "the engine caveat is not next to the picker it is about"
    )


def test_the_header_dialog_survives():
    """The in-flow notes are footnotes, read at a moment of doubt. The
    walkthrough is a different thing and both are wanted."""
    body = _strip_comments(DEPENDENCIES)
    assert "setHelpOpen(true)" in body
    assert 'DialogTitle>{t("deps.helpTitle")' in body


def test_inline_help_is_a_native_disclosure():
    """It prints, Ctrl+F finds the closed text, and it holds no state. A
    popover would lose all three."""
    source = (WEB / "components" / "ui" / "inline-help.tsx").read_text()
    assert "<details" in source
    assert "useState" not in source
    # Safari draws its own marker through a pseudo-element that list-none
    # alone does not remove.
    assert "webkit-details-marker" in source


# ─── the strings themselves ──────────────────────────────────────────


@pytest.mark.parametrize("locale", LOCALES)
def test_every_locale_carries_the_new_keys(locale: str):
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    missing = [
        key for key in EN
        if key.startswith(("dash.zero.", "dash.next.")) and key not in data
    ]
    assert not missing, f"{locale} is missing {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_no_locale_falls_back_to_english_for_them(locale: str):
    """A key present in every file but holding the English string is the same
    outage as a missing key, and it passes a completeness test."""
    if locale == "en":
        pytest.skip("it is the English")
    data = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    untranslated = [
        key for key in EN
        if key.startswith(("dash.zero.", "dash.next.")) and data.get(key) == EN[key]
    ]
    assert not untranslated, f"{locale} still shows English for {untranslated}"


def test_no_russian_reached_the_catalogue():
    """A hard product rule, and the locales nearest to it are the ones a
    machine translation slips into."""
    forbidden = ("ru.json",)
    assert not [p for p in MESSAGES.glob("*.json") if p.name in forbidden]
    uk = json.loads((MESSAGES / "uk.json").read_text(encoding="utf-8"))
    for key in EN:
        if key.startswith(("dash.zero.", "dash.next.")):
            # ы, э, ъ do not occur in Ukrainian.
            assert not set("ыэъё") & set(uk[key].lower()), f"{key}: {uk[key]}"


# ─── the workspace switcher, and a trap that is invisible in markup ───


def test_the_switcher_does_not_use_a_fixed_click_away_layer():
    """It did, and on a phone the menu would not open.

    The top bar has `backdrop-blur`, and `backdrop-filter` makes an element the
    CONTAINING BLOCK for fixed-position descendants — so `fixed inset-0`
    covered the 44px bar rather than the viewport, landing exactly on the
    button that had just been tapped. One tap opened the menu and the same
    gesture's follow-up event hit the layer and closed it, which from outside
    is indistinguishable from "it does not open".

    Nothing about `<div className="fixed inset-0" />` looks wrong, which is why
    this is pinned rather than left to review.
    """
    shell = (WEB / "components" / "app-shell.tsx").read_text()
    i = shell.index("function WorkspaceSwitcher(")
    body = shell[i:shell.index("\nfunction ", i + 10)]
    assert 'className="fixed inset-0' not in body, (
        "the fixed click-away layer is back; it is trapped by backdrop-filter"
    )
    assert 'document.addEventListener("pointerdown"' in body
    # pointerdown, not click: it fires before the synthetic click that caused
    # the original problem.
    assert '"click"' not in body.split("addEventListener")[1][:120]


def test_the_menu_can_paint_above_the_drawer():
    """The sidebar drawer is z-40 — a lower value here slides the menu
    underneath it on a phone."""
    shell = (WEB / "components" / "app-shell.tsx").read_text()
    i = shell.index("function WorkspaceSwitcher(")
    body = shell[i:shell.index("\nfunction ", i + 10)]
    assert "z-50" in body


def test_the_menu_escapes_the_bar_entirely():
    """It broke twice from inside that box, each time invisibly from its own
    markup.

    First `backdrop-filter` on the bar, which makes the bar the containing
    block for fixed-position descendants — so a `fixed inset-0` click-away
    layer covered the 44px bar rather than the viewport and landed on the
    button that had just been tapped.

    Then the bar's `overflow-x-clip`. An absolutely-positioned panel hanging
    below a clipped ancestor is fine in Chrome, which implements
    `overflow-x: clip` with `overflow-y: visible` as the spec says. Where that
    pair is handled differently the y axis clips too, and the panel — which
    sits entirely below a 44px bar — is erased. Reported from a phone as "does
    not open"; not reproducible in Chrome, at any viewport.

    A portal has no ancestor to clip it, no stacking context to trap it, and no
    containing block to mismeasure it. Rendering it back beside the button
    reopens both bugs at once, so it is pinned.
    """
    shell = (WEB / "components" / "app-shell.tsx").read_text()
    i = shell.index("function WorkspaceSwitcher(")
    body = shell[i:shell.index("\nfunction ", i + 10)]
    assert "createPortal(" in body, "the panel is back inside the top bar"
    assert "document.body" in body

    stripped = _strip_comments(body)
    assert "absolute right-0 top-full" not in stripped, (
        "the panel is positioned against the bar again"
    )


def test_a_click_inside_the_portal_does_not_close_it_first():
    """With the panel in <body> it is no longer a descendant of the button's
    wrapper, so an outside-click test that only knows about the wrapper treats
    every workspace in the list as 'outside' and closes the menu on the same
    gesture that picks one."""
    shell = (WEB / "components" / "app-shell.tsx").read_text()
    i = shell.index("function WorkspaceSwitcher(")
    body = shell[i:shell.index("\nfunction ", i + 10)]
    assert "menuRef" in body, "the portal node is not tracked"
    onda = body[body.index("const onDown"):]
    assert "menuRef.current?.contains" in onda[:400], (
        "the outside-click test does not know about the portal, so choosing a "
        "workspace closes the menu instead"
    )
