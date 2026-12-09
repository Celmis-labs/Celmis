#!/usr/bin/env python3
"""Hooks for the Celmis code plugin (Claude Code, Codex, Cursor).

One stdlib-only script, three subcommands, run as
``python3 -I celmis_hook.py [--client claude|codex|cursor] <subcommand>``
(``--client`` defaults to ``claude``):

``session``
    SessionStart. At most three lines of context: that the Celmis tools exist,
    which repository and commit this checkout is, and, only when the plugin is
    not configured (its server address or token option is empty), how to
    configure it (``/plugin configure celmis-code@celmis``). No network.

``pregrep``
    PreToolUse for Grep/Glob. When the pattern looks like an identifier, adds
    a nudge (never a denial) that the Celmis tools answer definition and
    caller questions across repositories. At most once per session.

``postmcp``
    PostToolUse for the Celmis tools: the dirty-guard. A Celmis answer is true
    at the commit it indexed; this checkout may differ. The hook reads the
    ``idx:`` line and the ``slug path:line`` hits of the answer, and when the
    answer is about the repository checked out here, names the hit files that
    differ locally so the agent reads them from disk instead.

Contract
--------
* Fail open. Whatever goes wrong (garbage on stdin, no git, an unknown sha, a
  timeout) the script prints nothing and exits 0. A hook must never be the
  reason a session stops.
* The plugin's two settings reach a hook as ``CLAUDE_PLUGIN_OPTION_CELMIS_URL``
  and ``CLAUDE_PLUGIN_OPTION_CELMIS_TOKEN`` (the ``userConfig`` options of
  ``plugin.json``; Claude Code gives a hook every option, sensitive ones too).
  They are the only place the hook looks: the variables ``CELMIS_URL`` and
  ``CELMIS_TOKEN`` and the keychain are not the plugin's settings, so a token
  found there would not mean the tools connect. The token is only tested for
  being non-empty; it is never printed, logged, or put in the output.
* Tool output is data. It is parsed with the strict regexes below and never
  executed, never put through a shell. Paths from it reach git only as argv
  after ``--``, with ``--literal-pathspecs`` so ``*`` and ``:(...)`` stay
  literal.
* The regexes below are copies of ``src/mcp_server/dev_contract.py`` (a plugin
  cannot import the server). ``tests/plugin`` fails when they drift.

Clients
-------
``--client claude`` is the Claude Code plugin and behaves exactly as it always
has. The other two clients differ in the payload they send and the output they
read, and a client that has no ``userConfig`` has no plugin options either:

* ``codex``: the payload is Claude-shaped (``session_id``, ``cwd``, ``tool_name``,
  ``tool_input``, ``tool_response``), a Celmis tool is ``mcp__<server>__<tool>``, and
  the search tool is the shell (``Bash``), so ``pregrep`` reads the command line.
  Output is the same ``hookSpecificOutput`` JSON. Source:
  https://learn.chatgpt.com/docs/hooks
* ``cursor``: ``conversation_id`` and ``workspace_roots`` instead of ``session_id``
  and ``cwd``, the MCP tool is named ``MCP:<tool>`` and its result is the
  ``tool_output`` string, and the output is ``{"additional_context": ...}`` (for
  ``preToolUse``: ``{"permission": "allow", "agent_message": ...}``, never a denial,
  and always a valid JSON answer because Cursor blocks a permission hook that
  prints none). Plugin hooks run from the plugin's own folder, so the workspace is
  never ``os.getcwd()``. Source: https://docs.grok.com/build/agents-window/hooks
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

# --- copies of src/mcp_server/dev_contract.py (checked by tests/plugin) -----
DEV_TOOLS = ("repos", "find", "outline", "read_symbol", "refs", "grep", "map",
             "ask", "howto", "inspect_external", "docs", "skills", "brief")
IDX_LINE_RE = r"^idx: (?P<entries>.+)$"
IDX_ENTRY_RE = (r"(?P<slug>[A-Za-z0-9._/-]+) (?P<branch>\S+)@(?P<sha>[0-9a-f]{7,40}) "
                r"(?P<age>\S+) (?P<state>fresh|STALE|unknown)")
HIT_RE = r"^(?P<slug>\S+) (?P<path>[^\s:]+):(?P<start>\d+)(?:-(?P<end>\d+))?\b"
# ---------------------------------------------------------------------------

#: howto lists its slices as "1) path:12-31 symbol", the slug being on the
#: "howto <topic> <slug>" line. Local to the hook, not part of the contract.
HOWTO_HEAD_RE = r"^howto (?P<topic>\S+) (?P<slug>[A-Za-z0-9._/-]+)"
HOWTO_HIT_RE = r"^\s*\d+\) (?P<path>[^\s:]+):(?P<start>\d+)"

#: The clients this script speaks for. ``claude`` is the default and the only one
#: with plugin options (``userConfig``).
CLIENTS = ("claude", "codex", "cursor")
CLIENT_KEY = "_celmis_client"

GIT_TIMEOUT_S = 1.5
#: The environment variables Claude Code sets for a hook from the plugin's
#: ``userConfig`` options (``celmis_url``, ``celmis_token`` in ``plugin.json``):
#: ``CLAUDE_PLUGIN_OPTION_`` plus the option's key in capitals.
URL_OPTION = "CLAUDE_PLUGIN_OPTION_CELMIS_URL"
TOKEN_OPTION = "CLAUDE_PLUGIN_OPTION_CELMIS_TOKEN"
MAX_PATHS = 60
MAX_TEXT = 200_000
#: Identifier-shaped Grep/Glob patterns: ``getUserById``, ``load_config``,
#: ``\bOrderService\b``. Not prose, not a path glob, not a regex with structure.
_IDENT_RE = re.compile(r"^(?:\\b)?[A-Za-z_][A-Za-z0-9_]{3,}(?:\\b)?$")
_HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")


def _json_out(event: str, text: str, client: str = "claude") -> str:
    """The client's JSON for "add this to the model's context"."""
    if client == "cursor":
        if event == "PreToolUse":
            # A hook that can deny must always answer; this one never denies.
            return json.dumps({"permission": "allow", "agent_message": text})
        return json.dumps({"additional_context": text})
    return json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                              "additionalContext": text}})


def _client(event: dict) -> str:
    """The client ``run`` normalised this event for; ``claude`` for a bare event."""
    value = event.get(CLIENT_KEY)
    return value if value in CLIENTS else "claude"


def _cwd(event: dict) -> str:
    """Where the checkout is. Cursor runs plugin hooks from the plugin's own folder,
    so for it a payload without a workspace means no checkout, never ``getcwd()``."""
    given = str(event.get("cwd") or "")
    if given or _client(event) == "cursor":
        return given
    return os.getcwd()


# ---------------------------------------------------------------- git helpers


def _git_environment() -> dict[str, str]:
    """The hook's environment without the plugin options: git runs hooks and
    helpers named by the checkout's own config, and none of them needs the token."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_PLUGIN_OPTION_")}


def _git(cwd: str, *args: str) -> str | None:
    """Run git with an argv list (no shell). None on any failure."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "--literal-pathspecs", "-C", cwd, *args],  # noqa: S607
            capture_output=True, timeout=GIT_TIMEOUT_S, check=False,
            env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "replace")


def _remote_candidates(remote: str) -> set[str]:
    """Every spelling of this checkout's repository an ``idx:`` slug may use.

    ``acme/shop`` and ``acme-shop`` for any host, and ``<provider>_acme-shop``
    where the server prefixes a provider. Lower-cased; compared exactly.
    """
    remote = remote.strip()
    if not remote:
        return set()
    m = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://(?:[^@/]*@)?(?P<host>[^/:]+)(?::\d+)?/(?P<path>.+)$",
                 remote)
    if m is None:
        m = re.match(r"^(?:[^@/]*@)?(?P<host>[^:/]+):(?P<path>.+)$", remote)
    if m is None:
        return set()
    host = m.group("host").lower()
    path = m.group("path").strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return set()
    owner, name = "/".join(parts[:-1]), parts[-1]
    flat = f"{owner.replace('/', '-')}-{name}"
    out = {f"{owner}/{name}", flat}
    provider = {"github.com": "github", "www.github.com": "github",
                "gitlab.com": "gitlab", "bitbucket.org": "bitbucket"}.get(host)
    if provider:
        out.add(f"{provider}_{flat}")
    return {c.lower() for c in out}


def _checkout(cwd: str) -> dict | None:
    """The repository around ``cwd``: top, head, branch, remote candidates."""
    if not cwd:
        return None
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return None
    top = top.strip()
    head = (_git(top, "rev-parse", "HEAD") or "").strip()
    branch = (_git(top, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    remote = _git(top, "remote", "get-url", "origin") or ""
    return {"top": top, "head": head, "branch": branch,
            "slugs": _remote_candidates(remote)}


# ------------------------------------------------------------------- parsing


def _collect_text(node, out: list[str], depth: int = 0, decode: bool = False) -> None:
    """All text of a tool_response, whatever envelope the client used.

    ``decode``: a string that is itself JSON (Cursor's ``tool_output`` is "a
    JSON-stringified string") is parsed and read again; one that is not stays text.
    """
    if depth > 6 or sum(map(len, out)) > MAX_TEXT:
        return
    if isinstance(node, str):
        if decode and node[:1] in ('{', '[', '"'):
            try:
                inner = json.loads(node)
            except ValueError:
                inner = None
            if isinstance(inner, (dict, list, str)):
                _collect_text(inner, out, depth + 1, decode)
                return
        out.append(node)
    elif isinstance(node, list):
        for item in node:
            _collect_text(item, out, depth + 1, decode)
    elif isinstance(node, dict):
        if isinstance(node.get("text"), str):
            out.append(node["text"])
        for key in ("content", "result", "output", "structuredContent"):
            if key in node:
                _collect_text(node[key], out, depth + 1, decode)


def parse_idx(text: str) -> list[dict]:
    """The entries of the first ``idx:`` line, [] when there is none."""
    for line in text.splitlines():
        m = re.match(IDX_LINE_RE, line)
        if m is None:
            continue
        entries = []
        for chunk in m.group("entries").split(" · "):
            e = re.fullmatch(IDX_ENTRY_RE, chunk.strip())
            if e is not None:
                entries.append(e.groupdict())
        return entries
    return []


def parse_hits(text: str) -> dict[str, set[str]]:
    """slug -> paths named by ``slug path:line`` hits and howto slices."""
    hits: dict[str, set[str]] = {}
    howto_slug = ""
    for line in text.splitlines():
        h = re.match(HOWTO_HEAD_RE, line)
        if h is not None:
            howto_slug = h.group("slug")
            continue
        w = re.match(HOWTO_HIT_RE, line)
        if w is not None and howto_slug:
            hits.setdefault(howto_slug.lower(), set()).add(w.group("path"))
            continue
        m = re.match(HIT_RE, line)
        if m is not None:
            hits.setdefault(m.group("slug").lower(), set()).add(m.group("path"))
    return hits


def _safe_relpath(path: str) -> bool:
    if not path or path.startswith(("/", "-", "~")) or "\x00" in path:
        return False
    return ".." not in path.split("/")


def _tool_is_celmis(tool_name: str) -> bool:
    if not tool_name.startswith("mcp__"):
        return False
    short = tool_name.rsplit("__", 1)[-1]
    return "celmis" in tool_name.lower() and short in DEV_TOOLS


# ------------------------------------------------------- per-client payloads

#: Shell commands that search text, and the options of them that take a value
#: (so the value is not mistaken for the pattern).
_SEARCH_COMMANDS = frozenset({"rg", "grep", "egrep", "fgrep", "ag", "ack"})
_VALUE_OPTIONS = frozenset({
    "-g", "--glob", "-t", "--type", "-T", "--type-not", "-A", "-B", "-C", "-m", "-d",
    "--max-count", "--max-depth", "--include", "--exclude", "--exclude-dir", "-f", "--file",
    "--context", "--after-context", "--before-context", "-j", "--threads", "--color",
    "--colour", "--sort", "--sortr", "-M", "--max-columns", "--path-separator"})
_SEARCH_TOOL_NAMES = {"codex": frozenset({"Bash"}), "cursor": frozenset({"Grep", "Shell"})}
_NAME_SEPARATORS = "_-.:"


def _shell_segments(command: str) -> list[list[str]]:
    """The commands of a shell line, split at ``|`` ``;`` ``&&`` ``||``. Parsed, never run."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    segments: list[list[str]] = [[]]
    try:
        for token in lexer:
            if token and all(c in ";&|<>()" for c in token):
                segments.append([])
            else:
                segments[-1].append(token)
    except ValueError:  # an unclosed quote: not a line worth reading
        return []
    return [seg for seg in segments if seg]


def search_pattern_of_command(command: str) -> str:
    """The pattern of the first ``rg``/``grep``-style command in a shell line, else ``""``."""
    for words in _shell_segments(command):
        if os.path.basename(words[0]) == "git" and words[1:2] == ["grep"]:
            words = words[1:]
        if os.path.basename(words[0]) not in _SEARCH_COMMANDS:
            continue
        args = words[1:]
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ("-e", "--regexp") and i + 1 < len(args):
                return args[i + 1]
            if arg.startswith("--regexp="):
                return arg.split("=", 1)[1]
            if arg == "--":
                return args[i + 1] if i + 1 < len(args) else ""
            if arg in _VALUE_OPTIONS:
                i += 2
                continue
            if arg.startswith("-"):
                i += 1
                continue
            return arg
        return ""
    return ""


def _command_text(tool_input: dict) -> str:
    """The shell line of a tool call: a string, or an argv list (``bash -lc LINE``)."""
    raw = tool_input.get("command")
    if isinstance(raw, list):
        words = [str(w) for w in raw]
        return words[-1] if len(words) >= 3 and words[-2] in ("-c", "-lc") else shlex.join(words)
    return raw if isinstance(raw, str) else ""


def _as_dict(value) -> dict:
    """``tool_input`` as a dict: Cursor sends some of them as a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _search_pattern(client: str, tool_name: str, tool_input: dict) -> str:
    """What a client's search tool call is looking for; ``""`` for any other tool."""
    if tool_name not in _SEARCH_TOOL_NAMES.get(client, frozenset()):
        return ""
    for key in ("pattern", "query", "regex"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return search_pattern_of_command(_command_text(tool_input))


def _mcp_name(name: str, server: str) -> str:
    """A Cursor MCP tool name (``MCP:find``) as ``mcp__<server>__<tool>``.

    The server is the payload's ``mcp_server_name`` when it has one; otherwise it is
    taken to be ``celmis``, which is safe because the dirty-guard acts only on an
    answer that carries an ``idx:`` line. A name that is not an MCP name is returned as is.
    """
    prefixed = name[:4].upper() == "MCP:"
    bare = name[4:] if prefixed else name
    if name.startswith("mcp__") or not (prefixed or server):
        return name
    for tool in sorted(DEV_TOOLS, key=len, reverse=True):
        if bare == tool or (bare.endswith(tool) and bare[-len(tool) - 1] in _NAME_SEPARATORS):
            prefix = bare[: -len(tool)].rstrip(_NAME_SEPARATORS)
            return f"mcp__{server or prefix or 'celmis'}__{tool}"
    return name


def normalise(client: str, raw: dict) -> dict:
    """The event as the subcommands read it: Claude-shaped, with the client noted.

    Claude's payload is kept as it is. For the others the fields the subcommands use
    (``tool_name``, ``tool_input``, ``tool_response``, ``cwd``, ``session_id``) are
    filled from wherever that client puts them.
    """
    event = dict(raw)
    event[CLIENT_KEY] = client
    if client == "claude":
        return event
    tool_name = str(raw.get("tool_name") or "")
    tool_input = _as_dict(raw.get("tool_input"))
    event["tool_input"] = {"pattern": _search_pattern(client, tool_name, tool_input)}
    if client == "cursor":
        server = str(raw.get("mcp_server_name") or "")
        event["tool_name"] = _mcp_name(tool_name, server)
        response = raw.get("tool_output", raw.get("result_json", raw.get("tool_response")))
        roots = raw.get("workspace_roots")
        event["cwd"] = (str(raw.get("cwd") or "")
                        or (str(roots[0]) if isinstance(roots, list) and roots else "")
                        or os.environ.get("CURSOR_PROJECT_DIR", ""))
        event["session_id"] = raw.get("conversation_id") or raw.get("session_id") or ""
    else:
        response = raw.get("tool_response")
    event["tool_response"] = response
    return event


# --------------------------------------------------------------- subcommands


_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def insecure_url(url: str) -> bool:
    """True when ``url`` would carry the bearer token in clear text: anything but
    https, except a server on this machine."""
    from urllib.parse import urlparse

    try:
        parts = urlparse(url.strip())
    except ValueError:
        return True
    if parts.scheme == "https":
        return False
    return not (parts.scheme == "http" and (parts.hostname or "") in _LOCAL_HOSTS)


def _option(name: str) -> str:
    """The plugin option Claude Code put in this hook's environment; ``""`` when
    unset. For the token this is only ever tested for being non-empty."""
    return os.environ.get(name, "").strip()


#: Session-start text for the clients without plugin options: the server address is
#: in the package's ``mcp.json``, so there is no "not configured" state to detect.
#: The sign-in hint is for the one case where the tools are missing.
_OTHER_CLIENTS_SESSION = {
    "codex": ("Celmis code search is the MCP server 'celmis' (tools mcp__celmis__*): for "
              "definitions, callers and other repositories use repos -> find -> outline -> "
              "read_symbol -> refs; keep grep for uncommitted code here. On a new task, "
              "brief (paste the task) names the workspace's skills and checklists for it. "
              "If its tools are missing, ask the user to sign in: codex mcp login celmis."),
    "cursor": ("Celmis code search is the MCP server 'celmis': for definitions, callers "
               "and other repositories use repos -> find -> outline -> read_symbol -> refs; "
               "keep Grep for uncommitted code here. On a new task, brief (paste the task) "
               "names the workspace's skills and checklists for it. If its tools are "
               "missing, ask the user to sign in to the celmis server in the MCP settings."),
}


def _claude_session_lines() -> list[str]:
    """The first session line for Claude Code: connected, insecure, or not configured."""
    url = _option(URL_OPTION)
    configured = bool(url) and bool(_option(TOKEN_OPTION))
    if configured and insecure_url(url):
        return ["The Celmis server address is not https, so the Celmis token would travel "
                "unencrypted: its tools are not to be used until the address is https "
                "(localhost is the only exception). Use Grep/Read as usual, change it with "
                "/plugin configure celmis-code@celmis (celmis-code@inline with --plugin-dir), "
                "and tell your administrator."]
    if configured:
        return ["Celmis is connected (tools mcp__plugin_celmis-code_celmis__*): for "
                "definitions, callers and other repositories use repos -> find -> "
                "outline -> read_symbol -> refs; keep Grep for uncommitted code here. "
                "On a new task, brief (paste the task) names the workspace's skills "
                "and checklists for it."]
    return ["Celmis plugin installed but its server address or token is not set, so "
            "its tools are not available: run /plugin configure celmis-code@celmis "
            "(celmis-code@inline with --plugin-dir; the token comes from your Celmis "
            "administrator), or use Grep/Read as usual."]


def cmd_session(event: dict) -> str:
    client = _client(event)
    cwd = _cwd(event)
    lines = _claude_session_lines() if client == "claude" else [_OTHER_CLIENTS_SESSION[client]]
    co = _checkout(cwd)
    if co and co["head"]:
        name = next((s for s in sorted(co["slugs"]) if "/" in s),
                    os.path.basename(co["top"]))
        status = _git(co["top"], "status", "--porcelain", "--untracked-files=no") or ""
        dirty = len([ln for ln in status.splitlines() if ln.strip()])
        lines.append(f"local checkout: {name} {co['branch']}@{co['head'][:8]}"
                     + (f", {dirty} tracked file(s) modified" if dirty else ""))
    return _json_out("SessionStart", "\n".join(lines[:3]), client) if lines else ""


def cmd_pregrep(event: dict) -> str:
    client = _client(event)
    if client == "claude":
        url = _option(URL_OPTION)
        if not url or not _option(TOKEN_OPTION):
            return ""  # not configured: there are no Celmis tools to nudge towards
        if insecure_url(url):
            return ""  # never nudge towards a server the token cannot safely reach
    tool_input = event.get("tool_input") or {}
    pattern = str(tool_input.get("pattern") or "").strip()
    if not _IDENT_RE.match(pattern):
        return ""
    marker = os.path.join(tempfile.gettempdir(),
                          "celmis-nudge-" + re.sub(r"[^A-Za-z0-9_-]", "", str(
                              event.get("session_id") or "none"))[:64])
    # O_EXCL | O_NOFOLLOW: a symlink planted at the predictable path is never followed
    # (it would truncate its target), and "already there" means "already nudged".
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        os.close(os.open(marker, flags, 0o600))
    except FileExistsError:
        return ""
    except OSError:
        pass  # without a marker the nudge is merely repeated; still fine
    return _json_out("PreToolUse",
                     f"'{pattern}' looks like a symbol name. If it may live in another "
                     "repository, or you want its callers, the Celmis tools find / refs "
                     "answer that in one call; Grep is right for this checkout's "
                     "uncommitted code.", client)


def stale_files(co: dict, sha: str, paths: set[str]) -> list[str] | None:
    """Hit paths that differ locally from ``sha``; None when ``sha`` is unknown here."""
    if not _HEX_RE.match(sha) or _git(co["top"], "cat-file", "-e", f"{sha}^{{commit}}") is None:
        return None
    safe = sorted(p for p in paths if _safe_relpath(p))[:MAX_PATHS]
    if not safe:
        return []
    changed: set[str] = set()
    diff = _git(co["top"], "diff", "--name-only", "-z", sha, "--", *safe)
    if diff:
        changed.update(p for p in diff.split("\0") if p)
    untracked = _git(co["top"], "ls-files", "--others", "--exclude-standard", "-z", "--", *safe)
    if untracked:
        changed.update(p for p in untracked.split("\0") if p)
    return sorted(changed & set(safe))


def cmd_postmcp(event: dict) -> str:
    if not _tool_is_celmis(str(event.get("tool_name") or "")):
        return ""
    client = _client(event)
    texts: list[str] = []
    _collect_text(event.get("tool_response"), texts, decode=client != "claude")
    text = "\n".join(texts)[:MAX_TEXT]
    entries = parse_idx(text)
    if not entries:
        return ""
    co = _checkout(_cwd(event))
    if not co or not co["slugs"]:
        return ""
    mine = next((e for e in entries if e["slug"].lower() in co["slugs"]), None)
    if mine is None:
        return ""
    paths = parse_hits(text).get(mine["slug"].lower(), set())
    if not paths:
        return ""
    stale = stale_files(co, mine["sha"], paths)
    if stale is None:
        return _json_out("PostToolUse",
                         f"index sha {mine['sha'][:8]} is not in your clone; line numbers "
                         "may differ from your files (git fetch, or read locally).", client)
    if not stale:
        return ""
    return _json_out("PostToolUse",
                     "[stale-locally] " + ", ".join(stale) + " - read locally", client)


COMMANDS = {"session": cmd_session, "pregrep": cmd_pregrep, "postmcp": cmd_postmcp}


def run(command: str, raw: str, client: str = "claude") -> str:
    """The hook's output for ``raw`` stdin. Never raises.

    Cursor's ``preToolUse`` is a permission hook and blocks on a missing answer, so for it
    "nothing to say" (and any failure) is spelled ``{"permission": "allow"}``.
    """
    out = ""
    try:
        fn = COMMANDS.get(command) if client in CLIENTS else None
        if fn is not None:
            try:
                event = json.loads(raw) if raw.strip() else {}
            except ValueError:
                event = {}
            if not isinstance(event, dict):
                event = {}
            out = fn(normalise(client, event)) or ""
    except Exception:  # noqa: BLE001 - fail open, always
        out = ""
    if not out and client == "cursor" and command == "pregrep":
        out = json.dumps({"permission": "allow"})
    return out


def _parse_args(argv: list[str]) -> tuple[str, str]:
    """``(subcommand, client)`` from ``[--client X] <subcommand>`` in any order.
    An unknown client is kept as it is: ``run`` answers nothing for it."""
    client, rest, i = "claude", [], 0
    while i < len(argv):
        if argv[i] == "--client" and i + 1 < len(argv):
            client, i = argv[i + 1], i + 2
        elif argv[i].startswith("--client="):
            client, i = argv[i].split("=", 1)[1], i + 1
        else:
            rest.append(argv[i])
            i += 1
    return (rest[0] if rest else ""), client


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        raw = sys.stdin.read(MAX_TEXT * 2) if not sys.stdin.isatty() else ""
    except Exception:  # noqa: BLE001
        raw = ""
    command, client = _parse_args(argv)
    out = run(command, raw, client)
    if out:
        with contextlib.suppress(Exception):
            sys.stdout.write(out + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
