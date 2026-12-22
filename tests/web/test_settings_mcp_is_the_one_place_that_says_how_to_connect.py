"""Settings, MCP is the one place in the web app that says how to connect an agent.

Until 3.2.5 the Codebase section had a third tab, a connection guide at /codebase/connect.
It gave the address of the read-only developer endpoint (`/mcp/dev/`), while Settings, MCP
gave the address of the full endpoint (`/mcp/`) and the browser sign-in. Two pages with two
addresses for one task made people stop and ask which one is right. The guide is gone:

* the old address sends the browser to Settings, MCP, so a bookmark or an old link still
  lands where the instructions are;
* no tab, button or link of the app points at the old address, and the feature map does
  not name it as a page;
* no language keeps a text of the guide, and the one sentence the project token card
  borrowed from it lives under the card's own key;
* the plugin's address prompt, its README, `celmis-pack` and the developer notes say where
  the address is without naming the page that is gone.

What the guide's tests pinned about Settings, MCP and about the plugin stays pinned here: the
command on the settings page names the variable and never holds the token, every language
says how to fill the variable, and the marketplace is the repository the manifest names.

Text assertions, like the other tests of the web app: there is no browser here, so the
source is read, with comments removed where a rule is about code.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    WEB,
    _strip_comments,
)

ROOT = WEB.parent
APP = WEB / "app" / "(app)"
OLD_PAGE = APP / "codebase" / "connect" / "page.tsx"
SETTINGS = APP / "settings" / "mcp" / "page.tsx"
MESSAGES = WEB / "lib" / "i18n" / "messages"
LOCALES = sorted(p.stem for p in MESSAGES.glob("*.json"))
PLUGIN = ROOT / "packaging" / "claude-plugin" / "celmis-code"
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"

#: The keys of the guide, and the two of the settings page that pointed at it.
GONE_PREFIX = "codebase.connect."
GONE_KEYS = ("codebase.tab.connect", "mcp.guideHint", "mcp.guideLink")


def _code(path) -> str:
    return _strip_comments(path.read_text(encoding="utf-8"))


def _messages(locale: str) -> dict[str, str]:
    return json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))


# ─── the old address ─────────────────────────────────────────────────


def test_the_old_address_sends_the_browser_to_settings_mcp() -> None:
    code = _code(OLD_PAGE)
    assert 'import { redirect } from "next/navigation";' in code
    assert 'redirect("/settings/mcp");' in code
    # a redirect and nothing else: no text, no client code, no address of an endpoint
    assert "use client" not in code
    assert not re.search(r"\bt\(", code) and "/mcp/dev/" not in code


def test_nothing_in_the_app_points_at_the_old_address() -> None:
    hits = []
    for path in sorted([*WEB.joinpath("app").rglob("*.tsx"), *WEB.joinpath("components").rglob("*.tsx"),
                        *WEB.joinpath("lib").rglob("*.ts")]):
        if path == OLD_PAGE:
            continue
        if "/codebase/connect" in _code(path):
            hits.append(str(path.relative_to(WEB)))
    assert not hits, f"a link to the retired connection guide is left in: {hits}"
    capabilities = (ROOT / "src" / "api" / "routers" / "capabilities.py").read_text(encoding="utf-8")
    assert "/codebase/connect" not in capabilities


# The pack search is the Packs scope of the one Search page now; the line that
# says how to get packs into an editor lives with that scope.
@pytest.mark.parametrize("page", [APP / "codebase" / "page.tsx",
                                  WEB / "components" / "codebase" / "pack-search.tsx"],
                         ids=["page.tsx", "pack-search.tsx"])
def test_the_codebase_links_about_connecting_open_settings_mcp(page) -> None:
    code = _code(page)
    assert 'href="/settings/mcp"' in code, page


# ─── the texts ───────────────────────────────────────────────────────


@pytest.mark.parametrize("locale", LOCALES)
def test_no_language_keeps_a_text_of_the_guide(locale: str) -> None:
    mine = _messages(locale)
    left = sorted(k for k in mine if k.startswith(GONE_PREFIX) or k in GONE_KEYS)
    assert not left, f"{locale} keeps texts of the retired guide: {left}"
    # the sentence the project token card borrowed from the guide is the card's own now
    assert mine["projects.mcp.prepare"].strip(), locale


@pytest.mark.parametrize("locale", LOCALES)
def test_every_language_says_how_to_fill_the_variable_on_the_settings_page(locale: str) -> None:
    mine = _messages(locale)
    en = _messages("en")
    assert "CELMIS_MCP_TOKEN" in mine["mcp.step2Body"], locale
    if locale != "en":
        assert mine["mcp.step2Body"] != en["mcp.step2Body"], locale
    assert "Do not combine" in en["mcp.step2Body"]


def test_the_settings_page_never_puts_the_token_in_the_command() -> None:
    code = _code(SETTINGS)
    command = re.search(r"const claudeCode = `(.*?)`;", code, re.S)
    assert command, "the claude mcp add command moved"
    assert "${secret}" not in command.group(1), "a token typed into a shell command stays in its history"
    assert "CELMIS_MCP_TOKEN" in command.group(1)
    assert not re.search(r"Authorization: `Bearer", code)


# ─── the plugin ──────────────────────────────────────────────────────


def test_the_marketplace_is_the_repository_the_manifest_names() -> None:
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    assert plugin["repository"].endswith("/Celmis-labs/Celmis")
    assert f"{plugin['name']}@{market['name']}" == "celmis-code@celmis"


def test_the_plugin_says_where_the_address_is_without_the_page_that_is_gone() -> None:
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    prompt = plugin["userConfig"]["celmis_url"]["description"]
    assert "Settings, MCP" in prompt and "/backend" in prompt
    for path in (PLUGIN / ".claude-plugin" / "plugin.json", PLUGIN / "README.md",
                 PLUGIN / "bin" / "celmis-pack", ROOT / "docs" / "MCP_DEV.md",
                 ROOT / "docs" / "mcp-access.md"):
        text = path.read_text(encoding="utf-8")
        assert "Connect page" not in text, f"{path.name} still sends people to the Connect page"
    assert "Settings, MCP" in (PLUGIN / "bin" / "celmis-pack").read_text(encoding="utf-8")
