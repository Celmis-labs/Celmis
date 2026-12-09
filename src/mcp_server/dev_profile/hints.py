"""The `next:` line: what to call after an answer that found something.

A search answer that stops at `path:lines  signature` invites an agent to stop
there too: the body of the symbol is one `read_symbol` away, and nothing in the
answer said so. Every answer with hits therefore ends with ONE short line naming
the next call with real arguments, taken from the top hit::

    next: read_symbol repo=<slug> name=<symbol> path=<path> (body) · refs repo=<slug> symbol=<symbol> (callers)

It is plain text like the rest of the answer, redacted with it, counted in its
budget, and absent when there are no hits. A tool that answers with a dict
(`search_code`, `search_symbols`) puts the same calls, without the `next: `
prefix, in a `next` field.

This module only formats; the tools decide when a hint is true.
"""

from __future__ import annotations

PREFIX = "next: "
SEPARATOR = " · "

#: Said in the instructions of both servers, in the descriptions' words: the tools
#: that locate a symbol do not return its code.
BODY_RULE = (
    "find only locates a symbol; its body comes from read_symbol (an answer with hits "
    "ends with a `next:` line that names the call)."
)
#: The full endpoint also has the two dict-returning searches.
BODY_RULE_FULL = BODY_RULE + " search_code and search_symbols likewise: their `next` field."
#: Said in the instructions of both servers and in the celmis-search skill: the
#: index may differ from the checkout, and no client but the Claude Code plugin has a
#: hook that says so.
LOCAL_CHECKOUT_RULE = (
    "If the repository is the one checked out here and its local HEAD differs from the "
    "idx sha, or the hit file has local changes, read that file from disk: the line "
    "numbers are the indexed sha's."
)


def _arg(key: str, value: object) -> str:
    """``key=value``; a value with a space or a quote is quoted so it stays one argument."""
    text = str(value)
    if any(c.isspace() for c in text) or '"' in text:
        text = '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"{key}={text}"


def read_symbol_call(slug: str, name: str, path: str = "") -> str:
    """The call that returns the body of ``name`` (``path`` tells same-named symbols apart)."""
    parts = ["read_symbol", _arg("repo", slug), _arg("name", name)]
    if path:
        parts.append(_arg("path", path))
    return " ".join(parts) + " (body)"


def refs_call(slug: str, name: str) -> str:
    """The call that returns who uses ``name``."""
    return " ".join(["refs", _arg("repo", slug), _arg("symbol", name)]) + " (callers)"


def outline_call(slug: str, path: str) -> str:
    return " ".join(["outline", _arg("repo", slug), _arg("path", path)]) + " (symbols)"


def calls(slug: str, name: str, path: str = "", *, readable: bool = True) -> str:
    """The next calls for the symbol ``name`` of ``slug``, without the ``next: `` prefix:
    its body and its callers. A caller who may not read the code (metadata only) is
    sent to ``refs`` alone: ``read_symbol`` would be refused."""
    if not slug or not name:
        return ""
    found = [read_symbol_call(slug, name, path)] if readable else []
    found.append(refs_call(slug, name))
    return SEPARATOR.join(found)


def line(text: str) -> str:
    """``text`` as the line an answer ends with ('' stays '': no hit, no hint)."""
    return PREFIX + text if text else ""


def join(*texts: str) -> str:
    return SEPARATOR.join(t for t in texts if t)
