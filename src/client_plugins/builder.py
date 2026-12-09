"""Builds the Celmis code plugin for the clients other than Claude Code.

The Claude Code plugin lives in ``packaging/claude-plugin/celmis-code`` and is
installed from the repository's marketplace. The three packages built here are
for Codex, Cursor and any client that reads the Agent Plugins standard. They share
what Claude's has (the skills, the hook script, the exploring subagent) and differ
in the manifest and in how each client names things:

``agent-plugins``
    ``plugin.json`` + ``skills/`` + ``mcp.json``. Nothing else: the standard
    (https://agent-plugins.org/specification, v1.0.0) has no hooks and no agents.
``codex``
    The above, plus ``extensions.com.openai`` in the manifest and
    ``hooks/hooks.json`` that runs ``hooks/celmis_hook.py --client codex``. No
    subagent: Codex's documentation does not say a plugin may bundle one.
``cursor``
    ``.cursor-plugin/plugin.json``, ``skills/``, ``mcp.json``,
    ``hooks/hooks.json`` (``--client cursor``) and ``agents/celmis-explore.md``.

The MCP address in ``mcp.json`` must be a literal URL: the standard allows no
variables in it and no secret in a header. The public repository must not carry
the address of any instance, so a package is built per instance, with its URL, by
``packaging/build_plugins.py`` or by the download route of the server
(:mod:`src.client_plugins.router`). No package holds a token: every client signs
in to the server itself (OAuth in the browser).

Where the parts come from (everything the server serves at run time is under
``src/``, the only folder the Docker image copies):

* skills: ``src/mcp_server/builtin_skills/<name>/`` (canonical),
* the hook script and the subagent: ``src/client_plugins/assets/`` (canonical).

``packaging/claude-plugin/celmis-code`` holds copies of all three, because Claude
Code installs from the repository; ``check_claude_copies`` and
``sync_claude_copies`` keep them equal.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

SRC = Path(__file__).resolve().parents[1]
ROOT = SRC.parent
ASSETS = Path(__file__).resolve().parent / "assets"
#: Where the skills are written, by whoever owns them. Read, never written, here.
BUILTIN_SKILLS = SRC / "mcp_server" / "builtin_skills"
CLAUDE_PLUGIN = ROOT / "packaging" / "claude-plugin" / "celmis-code"

CLIENTS = ("agent-plugins", "codex", "cursor")
PLUGIN_NAME = "celmis-code"
MARKETPLACE_NAME = "celmis"

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"

DESCRIPTION = (
    "Search and read code across your organisation's repositories through a Celmis "
    "server: ranked symbol search, outlines, callers, and 'do it like service X' "
    "patterns, all with a token budget and no secret values."
)
AUTHOR = {"name": "Celmis Labs", "url": "https://github.com/Celmis-labs"}
HOMEPAGE = "https://github.com/Celmis-labs/Celmis/blob/main/docs/CLIENT_PLUGINS.md"
REPOSITORY = "https://github.com/Celmis-labs/Celmis"
LICENSE_ID = "AGPL-3.0-or-later"
KEYWORDS = ["mcp", "code-search", "cross-repo", "code-intelligence"]

#: The subcommands each client runs, and when. One hook script serves all three.
_HOOK = "hooks/celmis_hook.py"
_CELMIS_TOOLS_CODEX = "mcp__.*celmis.*__.*"
_CELMIS_TOOLS_CURSOR = "MCP:.*"

_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


class PackageError(ValueError):
    """A package cannot be built: a bad address, or a missing source."""


# ---------------------------------------------------------------- the address


def mcp_endpoint(url: str) -> str:
    """The MCP address for the server at ``url``: ``https://host[/prefix]/mcp/``.

    ``url`` is the server's public base, the address the web app's MCP settings
    show without ``/mcp/``. https is required, except for a server on this machine
    (the Agent Plugins standard and Claude's plugin say the same). No user info, no
    query, no fragment. The trailing slash is deliberate: without it the server
    answers 307, and a redirected POST is not something every client follows.
    """
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number
    except ValueError as exc:
        raise PackageError(f"not a valid server address: {exc}") from exc
    if parts.scheme not in ("http", "https") or not host:
        raise PackageError("the server address must be an absolute http(s) URL")
    if parts.username is not None or parts.password is not None:
        raise PackageError("the server address must not carry a user name or password")
    if parts.query or parts.fragment:
        raise PackageError("the server address must have no query and no fragment")
    if parts.scheme == "http" and host not in _LOOPBACK:
        raise PackageError("the server address must be https (only localhost may use http)")
    path = parts.path.rstrip("/")
    for tail in ("/mcp/dev", "/mcp"):
        if path.endswith(tail):
            path = path[: -len(tail)]
            break
    return f"{parts.scheme}://{parts.netloc}{path}/mcp/"


# ---------------------------------------------------------------- the sources


def _read_tree(base: Path) -> dict[str, bytes]:
    """Every regular file under ``base`` as ``relative/posix/path -> bytes``."""
    out: dict[str, bytes] = {}
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if "__pycache__" in rel.parts or path.suffix == ".pyc" or path.name == ".DS_Store":
            continue
        if path.is_symlink() or not path.is_file():
            continue
        out[rel.as_posix()] = path.read_bytes()
    return out


def read_skills(skills_dir: Path | None = None) -> dict[str, bytes]:
    """``skills/<name>/...`` files from ``skills_dir`` (default: the server's built-in
    skills). Only folders that hold a ``SKILL.md`` count, as in every client."""
    base = Path(skills_dir) if skills_dir is not None else BUILTIN_SKILLS
    if not base.is_dir():
        raise PackageError(f"the skills folder {base} does not exist")
    out: dict[str, bytes] = {}
    for skill in sorted(p for p in base.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()):
        for rel, data in _read_tree(skill).items():
            out[f"skills/{skill.name}/{rel}"] = data
    if not out:
        raise PackageError(f"the skills folder {base} holds no skill (no <name>/SKILL.md)")
    return out


def read_hook_script() -> bytes:
    return (ASSETS / "celmis_hook.py").read_bytes()


def read_agent_source() -> str:
    return (ASSETS / "celmis-explore.md").read_text(encoding="utf-8")


def split_agent(source: str) -> tuple[dict[str, str], str]:
    """``(frontmatter, body)`` of an agent file: flat ``key: value`` lines between
    ``---`` fences. Enough for this one file; not a YAML parser."""
    m = re.match(r"^---\n(?P<head>.*?)\n---\n(?P<body>.*)$", source, re.DOTALL)
    if m is None:
        raise PackageError("the subagent source has no frontmatter")
    head: dict[str, str] = {}
    for line in m.group("head").splitlines():
        key, sep, value = line.partition(":")
        if sep:
            head[key.strip()] = value.strip()
    return head, m.group("body")


def cursor_agent() -> str:
    """The exploring subagent in Cursor's format: no tool list (Cursor has none),
    ``readonly: true`` instead. The body is Claude's, word for word."""
    head, body = split_agent(read_agent_source())
    return (
        "---\n"
        "name: celmis-explore\n"
        f"description: {json.dumps(head['description'])}\n"
        "model: inherit\n"
        "readonly: true\n"
        "---\n" + body
    )


# ------------------------------------------------------------------ manifests


def _json(data: Mapping) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _manifest_common(version: str) -> dict:
    return {
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": dict(AUTHOR),
        "homepage": HOMEPAGE,
        "repository": REPOSITORY,
        "license": LICENSE_ID,
        "keywords": list(KEYWORDS),
    }


def agent_plugins_manifest(version: str) -> dict:
    """``plugin.json`` of the Agent Plugins standard: a closed schema."""
    return {"$schema": AGENT_PLUGINS_SCHEMA, **_manifest_common(version)}


def codex_manifest(version: str) -> dict:
    """The same, plus what Codex reads under ``extensions.com.openai``. Hooks need no
    entry: with none, Codex finds ``hooks/hooks.json`` itself."""
    manifest = agent_plugins_manifest(version)
    manifest["extensions"] = {"com.openai": {"interface": {
        "displayName": "Celmis Code",
        "shortDescription": "Search code across all your repositories",
        "longDescription": DESCRIPTION,
        "developerName": AUTHOR["name"],
        "category": "Productivity",
        "capabilities": ["Read"],
        "websiteURL": HOMEPAGE,
        "defaultPrompt": ["Where is this function defined, and who calls it?"],
    }}}
    return manifest


def cursor_manifest(version: str) -> dict:
    """``.cursor-plugin/plugin.json``. No path fields: each one would replace Cursor's
    folder discovery of skills, agents, hooks and ``mcp.json``."""
    return _manifest_common(version)


def mcp_json(client: str, endpoint: str) -> dict:
    """``mcp.json``. Agent Plugins and Codex need the transport ``type``; Cursor's
    own documented remote entry is the ``url`` alone."""
    if client == "cursor":
        return {"mcpServers": {"celmis": {"url": endpoint}}}
    return {
        "$schema": AGENT_PLUGINS_MCP_SCHEMA,
        "mcpServers": {"celmis": {"type": "streamable-http", "url": endpoint}},
    }


def _command(client: str, sub: str) -> str:
    """The shell line of one hook. Codex gives ``PLUGIN_ROOT`` to the command and runs
    it from the session's folder; Cursor runs a plugin hook from the plugin's folder."""
    if client == "cursor":
        return f"python3 -I ./{_HOOK} --client cursor {sub}"
    script = f'"${{PLUGIN_ROOT}}/{_HOOK}"'
    return (f"python3 -I {script} --client codex {sub} "
            f"|| python -I {script} --client codex {sub}")


def codex_hooks() -> dict:
    def entry(matcher: str, sub: str) -> list:
        return [{"matcher": matcher, "hooks": [
            {"type": "command", "command": _command("codex", sub), "timeout": 5}]}]

    return {"hooks": {
        "SessionStart": entry("startup|resume", "session"),
        # Codex has no Grep tool: its search is the shell, so this reads the command line.
        "PreToolUse": entry("Bash", "pregrep"),
        "PostToolUse": entry(_CELMIS_TOOLS_CODEX, "postmcp"),
    }}


def cursor_hooks() -> dict:
    def entry(sub: str, matcher: str | None = None) -> list:
        hook: dict = {"command": _command("cursor", sub), "timeout": 5}
        if matcher is not None:
            hook = {"matcher": matcher, **hook}
        return [hook]

    return {"version": 1, "hooks": {
        "sessionStart": entry("session"),
        "preToolUse": entry("pregrep", "Grep|Shell"),
        # afterMCPExecution cannot add context; postToolUse can.
        "postToolUse": entry("postmcp", _CELMIS_TOOLS_CURSOR),
    }}


def codex_marketplace() -> dict:
    return {
        "name": MARKETPLACE_NAME,
        "interface": {"displayName": "Celmis"},
        "plugins": [{
            "name": PLUGIN_NAME,
            "source": {"source": "local", "path": f"./plugins/{PLUGIN_NAME}"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Productivity",
        }],
    }


def cursor_marketplace() -> dict:
    return {
        "name": MARKETPLACE_NAME,
        "owner": {"name": AUTHOR["name"]},
        "plugins": [{"name": PLUGIN_NAME, "source": f"plugins/{PLUGIN_NAME}"}],
    }


_READMES = {
    "agent-plugins": """\
# Celmis code plugin (Agent Plugins)

Skills and one MCP server for any client that reads the Agent Plugins standard
(https://agent-plugins.org). The server address is in `mcp.json`. There is no token
in this folder: the client signs you in to the server in your browser.

There are no hooks and no subagent here: the standard has neither.
Steps for each client: https://github.com/Celmis-labs/Celmis/blob/main/docs/CLIENT_PLUGINS.md
""",
    "codex": """\
# Celmis code plugin (Codex)

Skills, one MCP server (`mcp.json`) and hooks (`hooks/hooks.json`, run by
`hooks/celmis_hook.py`; Codex asks you to review them before they run).
There is no token in this folder: sign in to the server with `codex mcp login`.
There is no subagent: Codex's documentation does not say a plugin may bundle one.
Steps: https://github.com/Celmis-labs/Celmis/blob/main/docs/CLIENT_PLUGINS.md
""",
    "cursor": """\
# Celmis code plugin (Cursor)

Skills, one MCP server (`mcp.json`), hooks (`hooks/hooks.json`, run by
`hooks/celmis_hook.py`) and the read-only `celmis-explore` subagent.
There is no token in this folder: Cursor signs you in to the server in your browser.
Steps: https://github.com/Celmis-labs/Celmis/blob/main/docs/CLIENT_PLUGINS.md
""",
}


# ---------------------------------------------------------------------- build


def default_version() -> str:
    from src import __version__

    return str(__version__)


def plugin_files(client: str, url: str, *, skills_dir: Path | None = None,
                 version: str | None = None) -> dict[str, bytes]:
    """The files of one plugin, ``relative/path -> bytes``, in a stable order."""
    if client not in CLIENTS:
        raise PackageError(f"unknown client {client!r}; one of {', '.join(CLIENTS)}")
    endpoint = mcp_endpoint(url)
    version = version or default_version()
    files: dict[str, bytes] = {}
    if client == "cursor":
        files[".cursor-plugin/plugin.json"] = _json(cursor_manifest(version))
    else:
        manifest = codex_manifest(version) if client == "codex" else agent_plugins_manifest(version)
        files["plugin.json"] = _json(manifest)
    files["mcp.json"] = _json(mcp_json(client, endpoint))
    files["README.md"] = _READMES[client].encode("utf-8")
    files.update(read_skills(skills_dir))
    if client in ("codex", "cursor"):
        files["hooks/hooks.json"] = _json(codex_hooks() if client == "codex" else cursor_hooks())
        files[_HOOK] = read_hook_script()
    if client == "cursor":
        files["agents/celmis-explore.md"] = cursor_agent().encode("utf-8")
    return dict(sorted(files.items()))


def package_files(client: str, url: str, *, marketplace: bool = False,
                  skills_dir: Path | None = None, version: str | None = None) -> dict[str, bytes]:
    """What ``build`` writes. With ``marketplace`` (Codex and Cursor only), the plugin
    sits in ``plugins/celmis-code/`` under a marketplace file, which is what both
    clients' documented install commands take."""
    files = plugin_files(client, url, skills_dir=skills_dir, version=version)
    if not marketplace or client == "agent-plugins":
        return files
    out = {f"plugins/{PLUGIN_NAME}/{rel}": data for rel, data in files.items()}
    if client == "codex":
        out[".agents/plugins/marketplace.json"] = _json(codex_marketplace())
    else:
        out[".cursor-plugin/marketplace.json"] = _json(cursor_marketplace())
    return dict(sorted(out.items()))


def build(client: str, url: str, out_dir: str | Path, *, marketplace: bool = False,
          skills_dir: Path | None = None, version: str | None = None) -> list[str]:
    """Write the package for ``client`` (one of ``CLIENTS``) for the server at ``url``
    into ``out_dir`` (created if missing; files of the package are overwritten, others
    are left). Returns the relative paths written."""
    files = package_files(client, url, marketplace=marketplace, skills_dir=skills_dir,
                          version=version)
    root = Path(out_dir)
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return list(files)


def build_zip(client: str, url: str, *, marketplace: bool = False,
              skills_dir: Path | None = None, version: str | None = None) -> bytes:
    """The package as one zip with a single top folder, byte for byte the same for the
    same inputs (fixed timestamps, sorted entries), so it can carry an ETag."""
    files = package_files(client, url, marketplace=marketplace, skills_dir=skills_dir,
                          version=version)
    top = "celmis-marketplace" if marketplace and client != "agent-plugins" else PLUGIN_NAME
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel, data in files.items():
            info = zipfile.ZipInfo(f"{top}/{rel}", _ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buf.getvalue()


def etag(data: bytes) -> str:
    return '"' + hashlib.sha256(data).hexdigest()[:32] + '"'


# ------------------------------------------- the copies in the Claude Code plugin


def claude_copy_sources(skills_dir: Path | None = None) -> dict[str, bytes]:
    """What ``packaging/claude-plugin/celmis-code`` must hold, ``relative path -> bytes``:
    the skills, the hook script and the subagent."""
    out = dict(read_skills(skills_dir))
    out[_HOOK] = read_hook_script()
    out["agents/celmis-explore.md"] = read_agent_source().encode("utf-8")
    return out


def check_claude_copies(plugin_dir: Path | None = None,
                        skills_dir: Path | None = None) -> list[str]:
    """Problems in the Claude Code plugin's copies (paths relative to the plugin folder),
    one per entry; ``[]`` when they equal the sources."""
    plugin = Path(plugin_dir) if plugin_dir is not None else CLAUDE_PLUGIN
    try:
        wanted = claude_copy_sources(skills_dir)
    except PackageError as exc:
        return [str(exc)]
    problems: list[str] = []
    for rel, data in wanted.items():
        target = plugin / rel
        if not target.is_file():
            problems.append(f"missing: {rel}")
        elif target.read_bytes() != data:
            problems.append(f"differs: {rel}")
    skills_root = plugin / "skills"
    have = ({p.relative_to(plugin).as_posix() for p in skills_root.rglob("*") if p.is_file()}
            if skills_root.is_dir() else set())
    problems.extend(f"extra (not in the source): {rel}" for rel in sorted(have - set(wanted)))
    return problems


def sync_claude_copies(plugin_dir: Path | None = None,
                       skills_dir: Path | None = None) -> list[str]:
    """Make the Claude Code plugin's copies equal to the sources. Returns the files
    written or removed."""
    plugin = Path(plugin_dir) if plugin_dir is not None else CLAUDE_PLUGIN
    wanted = claude_copy_sources(skills_dir)
    changed: list[str] = []
    for rel, data in wanted.items():
        target = plugin / rel
        if not target.is_file() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            changed.append(rel)
    skills_root = plugin / "skills"
    if skills_root.is_dir():
        for path in sorted(skills_root.rglob("*"), reverse=True):
            rel = path.relative_to(plugin).as_posix()
            if path.is_file() and rel not in wanted:
                path.unlink()
                changed.append(f"removed {rel}")
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    return changed
