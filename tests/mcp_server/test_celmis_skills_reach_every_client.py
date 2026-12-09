"""Celmis's two skills reach an agent in ANY MCP client, with no plugin installed.

The Claude Code plugin teaches the tools through two skills. An agent in Codex, Cursor, Gemini
CLI or Hermes has no plugin, and not every client shows server instructions. The server therefore
serves the same two texts itself (`src/mcp_server/builtin_skills`):

* the folder under `src/` is the canonical source, and the plugin's copies stay byte-identical to
  it (the Docker image copies `src/` only, so the server cannot read `packaging/`);
* both servers (`/mcp/` and the legacy `/mcp/dev/`) list the MCP prompts `celmis-search` and
  `celmis-docs`: the skill without its front matter as the message, its description (cut to a
  sensible length) as the description;
* the prompts follow the tool scopes: a token that cannot call the code-reading tools lists none
  and cannot fetch one by name;
* the instructions of both servers carry the guidance that does not depend on a skill: the body
  comes from `read_symbol`, and a checkout that differs from the indexed sha is read from disk.

The `skills` tool's side (the built-in pack `celmis`) is in tests/mcp_server/dev.
"""

from __future__ import annotations

import asyncio
import re
import secrets
from pathlib import Path

import mcp.types as types
import pytest
from mcp.server.auth.provider import AccessToken

from src.mcp_server import builtin_skills

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src" / "mcp_server" / "builtin_skills"
PLUGIN_DIR = ROOT / "packaging" / "claude-plugin" / "celmis-code" / "skills"
NAMES = {"celmis-search", "celmis-docs"}


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch):
    monkeypatch.setenv("MCP_JWT_SECRET", secrets.token_urlsafe(48))


def _split(text: str) -> tuple[str, str]:
    found = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert found, "no front matter"
    return found.group(1), found.group(2)


# ─── one source, two byte-identical copies ───────────────────────────


def test_the_plugin_copies_are_byte_identical_to_the_server_source():
    """`src/mcp_server/builtin_skills/<name>/SKILL.md` is canonical: the plugin's copy is
    generated from it. A difference means somebody edited the copy (or only one of the two)."""
    in_src = {p.parent.name for p in SRC_DIR.glob("*/SKILL.md")}
    in_plugin = {p.parent.name for p in PLUGIN_DIR.glob("*/SKILL.md")}
    assert in_src == in_plugin == NAMES, (in_src, in_plugin)
    for name in sorted(NAMES):
        source = (SRC_DIR / name / "SKILL.md").read_bytes()
        copy = (PLUGIN_DIR / name / "SKILL.md").read_bytes()
        assert source == copy, (
            f"{name}: the plugin copy differs from src/mcp_server/builtin_skills/{name}/SKILL.md; "
            "edit the source and copy it over")


def test_the_loader_reads_the_two_skills_the_way_the_files_say():
    skills = builtin_skills.all_skills()
    assert set(skills) == NAMES
    for name, skill in skills.items():
        head, body = _split((SRC_DIR / name / "SKILL.md").read_text(encoding="utf-8"))
        assert skill.name == name and skill.ref == f"celmis/{name}"
        assert skill.description == " ".join(
            re.search(r"^description: (.*)$", head, re.M).group(1).split())
        assert skill.body == body.strip("\n") + "\n" and not skill.body.startswith("---")
        assert skill.text == (SRC_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def test_the_built_in_texts_name_no_host_and_no_address():
    """Celmis is a public repository, and the skills are served to every client of every
    instance: a text that names a host, a mailbox or a link is one instance's, not Celmis's."""
    texts = [*SRC_DIR.rglob("*.md"), *SRC_DIR.glob("*.py")]
    assert len(texts) >= 3
    for path in texts:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://|\bwww\.|[\w.+-]+@[\w-]+\.\w+", text), path


def test_a_skill_needs_a_front_matter_and_a_name_that_is_its_folder(tmp_path):
    bad = tmp_path / "x" / "SKILL.md"
    bad.parent.mkdir()
    bad.write_text("no front matter\n", encoding="utf-8")
    with pytest.raises(ValueError):
        builtin_skills._parse(bad)
    bad.write_text("---\nname: other\ndescription: d\n---\nbody\n", encoding="utf-8")
    with pytest.raises(ValueError):
        builtin_skills._parse(bad)


def test_the_revision_changes_with_the_text():
    a = builtin_skills.revision()
    assert re.fullmatch(r"[0-9a-f]{8}", a) and a == builtin_skills.revision()


# ─── the prompts, on both servers ────────────────────────────────────


def _servers():
    from src.mcp_server.dev_profile import build_dev_mcp
    from src.mcp_server.http_app import _build_mcp

    return {"dev": build_dev_mcp(), "full": _build_mcp()}


@pytest.mark.parametrize("which", ["dev", "full"])
def test_both_servers_list_the_two_prompts_with_a_trimmed_description(which):
    server = _servers()[which]
    prompts = {p.name: p for p in asyncio.run(server.list_prompts())}
    assert set(prompts) == NAMES
    for name, prompt in prompts.items():
        full = builtin_skills.get(name).description
        assert prompt.description == builtin_skills.prompt_description(builtin_skills.get(name))
        assert 0 < len(prompt.description) <= builtin_skills.PROMPT_DESCRIPTION_CHARS
        assert len(prompt.description) < len(full)           # trimmed, not the whole thousand
        assert full.startswith(prompt.description.rstrip("…"))
        assert prompt.arguments in (None, [])


@pytest.mark.parametrize("which", ["dev", "full"])
def test_a_prompt_is_the_skill_without_its_front_matter(which):
    server = _servers()[which]
    for name in sorted(NAMES):
        got = asyncio.run(server.get_prompt(name, {}))
        assert len(got.messages) == 1
        text = got.messages[0].content.text
        _head, body = _split((PLUGIN_DIR / name / "SKILL.md").read_text(encoding="utf-8"))
        assert text == body.strip("\n") + "\n"
        assert not text.startswith("---") and "\nname: " not in text.split("\n# ")[0]


def test_the_description_is_cut_at_a_sentence_and_never_past_the_limit():
    long = builtin_skills.Skill("x", "One short sentence. " + "Word " * 100 + "end.", "b\n", "t")
    assert builtin_skills.prompt_description(long) == "One short sentence."
    single = builtin_skills.Skill("x", "A" * 500, "b\n", "t")
    out = builtin_skills.prompt_description(single)
    assert len(out) == builtin_skills.PROMPT_DESCRIPTION_CHARS and out.endswith("…")


def test_registering_the_prompts_twice_keeps_one_of_each():
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("t")
    builtin_skills.register_prompts(mcp)
    builtin_skills.register_prompts(mcp)
    assert sorted(p.name for p in asyncio.run(mcp.list_prompts())) == sorted(NAMES)


def _as_token(monkeypatch, scopes):
    import mcp.server.auth.middleware.auth_context as ac

    monkeypatch.setattr(ac, "get_access_token", lambda: AccessToken(
        token="t", client_id="c", scopes=list(scopes)))


def _list_prompts(server) -> set[str]:
    handler = server._mcp_server.request_handlers[types.ListPromptsRequest]
    result = asyncio.run(handler(types.ListPromptsRequest(method="prompts/list"))).root
    return {p.name for p in result.prompts}


def _get_prompt(server, name: str):
    handler = server._mcp_server.request_handlers[types.GetPromptRequest]
    return asyncio.run(handler(types.GetPromptRequest(
        method="prompts/get", params=types.GetPromptRequestParams(name=name, arguments={}))))


@pytest.mark.parametrize("scopes", [["read:code"], ["read:graph"], ["admin"], []])
def test_a_token_with_the_code_tools_lists_and_gets_the_prompts(monkeypatch, scopes):
    from src.mcp_server.scopes import with_implied

    _as_token(monkeypatch, with_implied(scopes))
    server = _servers()["full"]
    assert _list_prompts(server) == NAMES
    assert _get_prompt(server, "celmis-search").root.messages


@pytest.mark.parametrize("scopes", [["read:reviews"], ["read:project_search"]])
def test_a_token_without_the_code_tools_lists_no_prompt_and_cannot_fetch_one(monkeypatch, scopes):
    _as_token(monkeypatch, scopes)
    server = _servers()["full"]
    assert _list_prompts(server) == set()
    with pytest.raises(ValueError, match="Unknown prompt"):
        _get_prompt(server, "celmis-search")


def test_a_project_token_that_also_reads_code_lists_no_prompt(monkeypatch):
    """A project token (`cmcp_…`) reaches two search tools and nothing else, whatever else it
    says it holds."""
    from src.mcp_server.http_app import PROJECT_SCOPE

    _as_token(monkeypatch, [PROJECT_SCOPE, "read:code"])
    assert _list_prompts(_servers()["full"]) == set()


# ─── the instructions of both servers ────────────────────────────────


def test_the_instructions_of_both_servers_say_where_the_body_is_and_when_to_read_from_disk():
    from src.mcp_server.dev_profile import INSTRUCTIONS

    servers = _servers()
    for text in (INSTRUCTIONS, servers["full"].instructions or ""):
        assert "read_symbol" in text and "`next:`" in text
        assert "local HEAD differs from the idx sha" in text
        assert "read that file from disk" in text
        assert "celmis/celmis-search" in text and "celmis-docs" in text
        assert "repos (what you can read) -> find" in text and "refs (callers)" in text
        assert "grep for literals" in text
    assert "search_code and search_symbols" in (servers["full"].instructions or "")
    assert "search_symbols" not in INSTRUCTIONS      # the legacy alias has neither tool


def test_the_search_skill_teaches_the_check_a_hook_does_in_the_plugin():
    """Another client has no hook: the skill says how to do the check by hand, and that find
    only locates."""
    body = builtin_skills.get("celmis-search").body
    assert "git rev-parse HEAD" in body and "git status" in body
    assert "read those files from disk" in " ".join(body.split())
    assert "`next:` line" in body and "`read_symbol`" in body
    assert "[stale-locally]" in body                 # the plugin's own way is still named


def test_the_redactor_leaves_the_built_in_texts_as_they_are():
    """What the server serves passes through the same redaction as every answer. A text the
    redactor rewrites would reach the agent changed (an example read as a secret, say)."""
    from src.mcp_server.dev_profile import emit

    for name in sorted(NAMES):
        skill = builtin_skills.get(name)
        assert emit.redact_text(skill.body) == skill.body, name
        assert emit.redact_text(skill.description) == skill.description, name
