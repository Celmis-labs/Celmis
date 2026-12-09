"""``build(client, url, out_dir)``: the structure, manifests and hooks of each package.

The rules checked are the ones each client's published documentation states
(Agent Plugins v1.0.0 at agent-plugins.org; Codex at developers.openai.com/plugins
and learn.chatgpt.com/docs/hooks; Cursor at docs.grok.com/build/agents-window).
Skills come from a fixture folder here: the server's own ``builtin_skills`` is owned
by another change, and a test of the builder must not depend on it.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from src.client_plugins import builder
from tests.plugin.contract import ROOT, forbidden_hits

URL = "https://celmis.example.com/backend"
ENDPOINT = "https://celmis.example.com/backend/mcp/"

SKILL_BODY = "---\nname: {name}\ndescription: Use for {name} things.\n---\n\n# {name}\n"

#: The manifest schema as published at
#: https://agent-plugins.org/schemas/1.0.0/plugin.schema.json (2026-12-09).
PLUGIN_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
    "type": "object",
    "properties": {
        "$schema": {"const": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"},
        "name": {"type": "string", "minLength": 1, "maxLength": 64,
                 "pattern": r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$"},
        "version": {"type": "string"},
        "description": {"type": "string"},
        "author": {"type": "object",
                   "properties": {"name": {"type": "string"}, "email": {"type": "string"},
                                  "url": {"type": "string"}},
                   "additionalProperties": False},
        "homepage": {"type": "string"},
        "repository": {"type": "string"},
        "license": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "extensions": {"type": "object", "additionalProperties": {"type": "object"}},
    },
    "required": ["$schema", "name"],
    "additionalProperties": False,
}


@pytest.fixture
def skills(tmp_path) -> Path:
    base = tmp_path / "skills-src"
    for name in ("celmis-search", "celmis-docs"):
        (base / name).mkdir(parents=True)
        (base / name / "SKILL.md").write_text(SKILL_BODY.format(name=name))
    (base / "celmis-docs" / "references").mkdir()
    (base / "celmis-docs" / "references" / "card.md").write_text("a card\n")
    (base / "notes-not-a-skill").mkdir()
    (base / "notes-not-a-skill" / "x.md").write_text("no SKILL.md here\n")
    return base


def _build(client: str, tmp_path: Path, skills: Path, **kw) -> Path:
    out = tmp_path / f"out-{client}"
    builder.build(client, URL, out, skills_dir=skills, version="9.9.9", **kw)
    return out


def _tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ─── the address ──────────────────────────────────────────────────────


@pytest.mark.parametrize("given, endpoint", [
    ("https://celmis.example.com/backend", "https://celmis.example.com/backend/mcp/"),
    ("https://celmis.example.com/backend/", "https://celmis.example.com/backend/mcp/"),
    ("https://celmis.example.com/backend/mcp/", "https://celmis.example.com/backend/mcp/"),
    ("https://celmis.example.com/backend/mcp/dev/", "https://celmis.example.com/backend/mcp/"),
    ("https://celmis.example.com", "https://celmis.example.com/mcp/"),
    ("https://celmis.example.com:8443/x", "https://celmis.example.com:8443/x/mcp/"),
    ("http://localhost:8000", "http://localhost:8000/mcp/"),
    ("http://127.0.0.1:8000/backend", "http://127.0.0.1:8000/backend/mcp/"),
    ("http://[::1]:8000", "http://[::1]:8000/mcp/"),
    ("  https://celmis.example.com/backend  ", "https://celmis.example.com/backend/mcp/"),
])
def test_the_mcp_address_is_the_servers_base_plus_a_slashed_mcp(given, endpoint) -> None:
    assert builder.mcp_endpoint(given) == endpoint


@pytest.mark.parametrize("given", [
    "http://celmis.example.com/backend",  # plain http off this machine
    "ftp://celmis.example.com", "celmis.example.com", "", "https://",
    "https://user:pw@celmis.example.com", "https://user@celmis.example.com",
    "https://celmis.example.com/x?a=1", "https://celmis.example.com/x#frag",
    "https://celmis.example.com:notaport",
])
def test_an_address_the_standard_forbids_is_refused(given, tmp_path, skills) -> None:
    with pytest.raises(builder.PackageError):
        builder.mcp_endpoint(given)
    with pytest.raises(builder.PackageError):
        builder.build("codex", given, tmp_path / "x", skills_dir=skills)
    assert not (tmp_path / "x").exists()


def test_an_unknown_client_is_refused(tmp_path, skills) -> None:
    with pytest.raises(builder.PackageError, match="unknown client"):
        builder.build("emacs", URL, tmp_path, skills_dir=skills)


def test_a_missing_or_empty_skills_folder_is_a_clear_error(tmp_path) -> None:
    with pytest.raises(builder.PackageError, match="does not exist"):
        builder.build("codex", URL, tmp_path / "o", skills_dir=tmp_path / "nope")
    (tmp_path / "empty").mkdir()
    with pytest.raises(builder.PackageError, match="no skill"):
        builder.build("codex", URL, tmp_path / "o", skills_dir=tmp_path / "empty")


# ─── what is in each package ──────────────────────────────────────────

SKILL_FILES = {"skills/celmis-search/SKILL.md", "skills/celmis-docs/SKILL.md",
               "skills/celmis-docs/references/card.md"}


def test_the_agent_plugins_package_is_manifest_skills_and_mcp_json_only(tmp_path, skills) -> None:
    out = _build("agent-plugins", tmp_path, skills)
    assert _tree(out) == {"plugin.json", "mcp.json", "README.md"} | SKILL_FILES


def test_the_codex_package_adds_hooks_and_no_subagent(tmp_path, skills) -> None:
    out = _build("codex", tmp_path, skills)
    assert _tree(out) == ({"plugin.json", "mcp.json", "README.md", "hooks/hooks.json",
                           "hooks/celmis_hook.py"} | SKILL_FILES)


def test_the_cursor_package_adds_hooks_and_the_read_only_subagent(tmp_path, skills) -> None:
    out = _build("cursor", tmp_path, skills)
    assert _tree(out) == ({".cursor-plugin/plugin.json", "mcp.json", "README.md",
                           "hooks/hooks.json", "hooks/celmis_hook.py",
                           "agents/celmis-explore.md"} | SKILL_FILES)


def test_a_folder_without_skill_md_is_not_a_skill(tmp_path, skills) -> None:
    assert not any("notes-not-a-skill" in f for f in _tree(_build("codex", tmp_path, skills)))


# ─── Agent Plugins: the closed schemas ────────────────────────────────


@pytest.mark.parametrize("client", ["agent-plugins", "codex"])
def test_the_root_manifest_passes_the_published_schema(client, tmp_path, skills) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    manifest = _load(_build(client, tmp_path, skills) / "plugin.json")
    jsonschema.Draft202012Validator(PLUGIN_SCHEMA).validate(manifest)
    assert manifest["name"] == "celmis-code" and manifest["version"] == "9.9.9"


def test_the_root_manifest_rules_hold_without_a_schema_library(tmp_path, skills) -> None:
    """The same rules by hand: a closed key set, the exact ``$schema``, the name pattern."""
    for client in ("agent-plugins", "codex"):
        manifest = _load(_build(client, tmp_path, skills) / "plugin.json")
        assert set(manifest) <= set(PLUGIN_SCHEMA["properties"])
        assert manifest["$schema"] == builder.AGENT_PLUGINS_SCHEMA
        assert re.fullmatch(PLUGIN_SCHEMA["properties"]["name"]["pattern"], manifest["name"])
        assert set(manifest["author"]) <= {"name", "email", "url"}
        assert all(isinstance(v, str) for k, v in manifest.items()
                   if k in {"name", "version", "description", "homepage", "repository", "license"})


def test_the_agent_plugins_manifest_has_no_extensions_and_codex_has_only_openais(tmp_path, skills) -> None:
    assert "extensions" not in _load(_build("agent-plugins", tmp_path, skills) / "plugin.json")
    ext = _load(_build("codex", tmp_path, skills) / "plugin.json")["extensions"]
    assert set(ext) == {"com.openai"}
    assert set(ext["com.openai"]) == {"interface"}
    assert "hooks" not in ext["com.openai"]  # absent: Codex then finds hooks/hooks.json itself
    assert all(isinstance(v, (str, list)) for v in ext["com.openai"]["interface"].values())


@pytest.mark.parametrize("client", ["agent-plugins", "codex"])
def test_mcp_json_is_exactly_one_streamable_http_server_with_a_literal_https_url(client, tmp_path, skills) -> None:
    mcp = _load(_build(client, tmp_path, skills) / "mcp.json")
    assert set(mcp) == {"$schema", "mcpServers"}
    assert mcp["$schema"] == builder.AGENT_PLUGINS_MCP_SCHEMA
    assert list(mcp["mcpServers"]) == ["celmis"]
    server = mcp["mcpServers"]["celmis"]
    assert server == {"type": "streamable-http", "url": ENDPOINT}  # no headers, no auth, no extras
    assert "${" not in server["url"]  # the standard expands nothing in a url


def test_cursor_mcp_json_is_the_documented_remote_entry(tmp_path, skills) -> None:
    mcp = _load(_build("cursor", tmp_path, skills) / "mcp.json")
    assert mcp == {"mcpServers": {"celmis": {"url": ENDPOINT}}}


@pytest.mark.parametrize("client", builder.CLIENTS)
def test_no_package_carries_a_token_a_header_or_an_auth_setting(client, tmp_path, skills) -> None:
    out = _build(client, tmp_path, skills)
    configs = [rel for rel in _tree(out) if rel.endswith(".json")]
    assert "mcp.json" in configs
    for rel in configs:
        text = (out / rel).read_text(encoding="utf-8").lower()
        for needle in ("authorization", "bearer", '"headers"', "client_secret", "celmis_token",
                       "api_key", "x-api-key"):
            assert needle not in text, f"{needle!r} in {rel}"


@pytest.mark.parametrize("client", builder.CLIENTS)
def test_every_skill_is_a_folder_with_a_matching_name_and_a_description(client, tmp_path, skills) -> None:
    out = _build(client, tmp_path, skills)
    found = sorted((out / "skills").iterdir())
    assert [p.name for p in found] == ["celmis-docs", "celmis-search"]
    for folder in found:
        head = (folder / "SKILL.md").read_text().split("---")[1]
        assert re.search(rf"^name: {folder.name}$", head, re.M)
        assert re.search(r"^description: \S", head, re.M)


@pytest.mark.parametrize("client", builder.CLIENTS)
def test_every_path_stays_inside_the_package(client, tmp_path, skills) -> None:
    for rel in builder.plugin_files(client, URL, skills_dir=skills):
        assert not rel.startswith("/") and ".." not in rel.split("/")


# ─── Codex hooks ──────────────────────────────────────────────────────


def _hook_entries(hooks: dict) -> list[tuple[str, str | None, dict]]:
    return [(event, group.get("matcher"), h)
            for event, groups in hooks["hooks"].items() for group in groups
            for h in group["hooks"]]


def test_codex_hooks_call_the_hook_script_with_the_codex_client(tmp_path, skills) -> None:
    hooks = _load(_build("codex", tmp_path, skills) / "hooks" / "hooks.json")
    entries = _hook_entries(hooks)
    assert {(e, m) for e, m, _ in entries} == {("SessionStart", "startup|resume"),
                                               ("PreToolUse", "Bash"),
                                               ("PostToolUse", "mcp__.*celmis.*__.*")}
    subs = {e: h["command"] for e, _, h in entries}
    for event, sub in (("SessionStart", "session"), ("PreToolUse", "pregrep"),
                       ("PostToolUse", "postmcp")):
        assert f"--client codex {sub}" in subs[event]
        assert '"${PLUGIN_ROOT}/hooks/celmis_hook.py"' in subs[event]
        assert subs[event].startswith("python3 -I ") and "|| python -I " in subs[event]
    assert all(h["type"] == "command" and isinstance(h["timeout"], int) and h["timeout"] <= 10
               for _, _, h in entries)


def test_codex_matchers_hit_celmis_tools_and_the_shell_only(tmp_path, skills) -> None:
    hooks = _load(_build("codex", tmp_path, skills) / "hooks" / "hooks.json")
    post = hooks["hooks"]["PostToolUse"][0]["matcher"]
    pre = hooks["hooks"]["PreToolUse"][0]["matcher"]
    assert re.fullmatch(post, "mcp__celmis__find") and re.fullmatch(post, "mcp__celmis__read_symbol")
    assert not re.fullmatch(post, "mcp__github__find") and not re.fullmatch(post, "Bash")
    assert re.fullmatch(pre, "Bash") and not re.fullmatch(pre, "apply_patch")


def test_codex_has_no_subagent_and_no_competing_manifest(tmp_path, skills) -> None:
    out = _build("codex", tmp_path, skills)
    assert not (out / "agents").exists() and not (out / ".codex-plugin").exists()


# ─── Cursor ───────────────────────────────────────────────────────────


def test_the_cursor_manifest_sets_no_path_field_that_would_replace_discovery(tmp_path, skills) -> None:
    manifest = _load(_build("cursor", tmp_path, skills) / ".cursor-plugin" / "plugin.json")
    assert re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", manifest["name"])
    for key in ("rules", "agents", "skills", "commands", "hooks", "mcpServers", "variables"):
        assert key not in manifest


def test_cursor_hooks_run_from_the_plugin_folder_and_name_the_cursor_client(tmp_path, skills) -> None:
    hooks = _load(_build("cursor", tmp_path, skills) / "hooks" / "hooks.json")
    assert hooks["version"] == 1
    assert set(hooks["hooks"]) == {"sessionStart", "preToolUse", "postToolUse"}
    for event, sub in (("sessionStart", "session"), ("preToolUse", "pregrep"),
                       ("postToolUse", "postmcp")):
        (hook,) = hooks["hooks"][event]
        assert hook["command"] == f"python3 -I ./hooks/celmis_hook.py --client cursor {sub}"
        assert hook["timeout"] <= 10 and "failClosed" not in hook
    post = hooks["hooks"]["postToolUse"][0]["matcher"]
    pre = hooks["hooks"]["preToolUse"][0]["matcher"]
    assert re.fullmatch(post, "MCP:find") and not re.fullmatch(post, "Shell")
    assert re.fullmatch(pre, "Grep") and re.fullmatch(pre, "Shell") and not re.fullmatch(pre, "Read")
    assert "afterMCPExecution" not in hooks["hooks"]  # it cannot add context


def test_the_cursor_subagent_is_read_only_has_no_tool_list_and_keeps_claudes_body(tmp_path, skills) -> None:
    text = (_build("cursor", tmp_path, skills) / "agents" / "celmis-explore.md").read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    head = dict(line.split(": ", 1) for line in m.group(1).splitlines())
    assert set(head) == {"name", "description", "model", "readonly"}
    assert head["name"] == "celmis-explore" and head["readonly"] == "true"
    assert head["model"] == "inherit" and "tools" not in head
    assert json.loads(head["description"]).startswith("Answers")
    _, claude_body = builder.split_agent(builder.read_agent_source())
    assert m.group(2) == claude_body


# ─── the hook script and the agent are the ones the Claude plugin ships ──


def test_the_hook_script_in_every_package_is_the_one_in_the_claude_plugin(tmp_path, skills) -> None:
    claude = (ROOT / "packaging" / "claude-plugin" / "celmis-code" / "hooks" / "celmis_hook.py").read_bytes()
    for client in ("codex", "cursor"):
        assert (_build(client, tmp_path, skills) / "hooks" / "celmis_hook.py").read_bytes() == claude


# ─── marketplace layout ───────────────────────────────────────────────


def test_the_codex_marketplace_points_at_the_plugin_folder(tmp_path, skills) -> None:
    out = _build("codex", tmp_path, skills, marketplace=True)
    market = _load(out / ".agents" / "plugins" / "marketplace.json")
    (entry,) = market["plugins"]
    assert entry["policy"]["installation"] == "AVAILABLE" and entry["policy"]["authentication"]
    assert entry["category"] and market["name"] == "celmis"
    path = entry["source"]["path"]
    assert entry["source"]["source"] == "local" and path.startswith("./")
    assert (out / path / "plugin.json").is_file() and (out / path / "mcp.json").is_file()
    assert _load(out / path / "plugin.json")["name"] == entry["name"]


def test_the_cursor_marketplace_points_at_the_plugin_folder(tmp_path, skills) -> None:
    out = _build("cursor", tmp_path, skills, marketplace=True)
    market = _load(out / ".cursor-plugin" / "marketplace.json")
    assert set(market) == {"name", "owner", "plugins"}
    (entry,) = market["plugins"]
    assert (out / entry["source"] / ".cursor-plugin" / "plugin.json").is_file()
    assert _load(out / entry["source"] / ".cursor-plugin" / "plugin.json")["name"] == entry["name"]


def test_agent_plugins_has_no_marketplace_layout(tmp_path, skills) -> None:
    out = _build("agent-plugins", tmp_path, skills, marketplace=True)
    assert (out / "plugin.json").is_file() and not (out / "plugins").exists()


# ─── the zip ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("client, marketplace, top", [
    ("codex", True, "celmis-marketplace"), ("cursor", True, "celmis-marketplace"),
    ("codex", False, "celmis-code"), ("cursor", False, "celmis-code"),
    ("agent-plugins", False, "celmis-code"), ("agent-plugins", True, "celmis-code"),
])
def test_the_zip_has_one_top_folder_and_the_files_of_the_package(client, marketplace, top, skills) -> None:
    data = builder.build_zip(client, URL, marketplace=marketplace, skills_dir=skills, version="9.9.9")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert names == sorted(names)
        assert {n.split("/")[0] for n in names} == {top}
        assert all(not n.startswith("/") and ".." not in n.split("/") for n in names)
        assert all((i.external_attr >> 16) & 0o777 == 0o644 for i in z.infolist())
        expected = builder.package_files(client, URL, marketplace=marketplace, skills_dir=skills,
                                         version="9.9.9")
        assert {n[len(top) + 1:] for n in names} == set(expected)
        assert all(z.read(f"{top}/{rel}") == data for rel, data in expected.items())


def test_the_same_inputs_give_the_same_bytes_and_so_the_same_etag(skills) -> None:
    a = builder.build_zip("codex", URL, marketplace=True, skills_dir=skills, version="1.0.0")
    b = builder.build_zip("codex", URL, marketplace=True, skills_dir=skills, version="1.0.0")
    c = builder.build_zip("codex", URL + "/other", marketplace=True, skills_dir=skills, version="1.0.0")
    assert a == b and builder.etag(a) == builder.etag(b) != builder.etag(c)


def test_the_default_version_is_the_servers(tmp_path, skills) -> None:
    from src import __version__

    builder.build("agent-plugins", URL, tmp_path / "o", skills_dir=skills)
    assert _load(tmp_path / "o" / "plugin.json")["version"] == __version__


# ─── a public repository ──────────────────────────────────────────────


def test_no_source_or_package_file_names_a_company_a_person_or_an_instance(tmp_path, skills) -> None:
    sources = [ROOT / "src" / "client_plugins", ROOT / "packaging" / "build_plugins.py"]
    docs = ROOT / "docs" / "CLIENT_PLUGINS.md"
    if docs.exists():
        sources.append(docs)
    assert forbidden_hits(sources) == []
    for client in builder.CLIENTS:
        assert forbidden_hits([_build(client, tmp_path, skills)]) == []
