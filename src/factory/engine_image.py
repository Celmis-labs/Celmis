"""What Celmis fixes for Claude Code in the engine container (design §17.3 item 3).

The analogue of ``setting_sources=[]`` for the ACP adapter
(``@agentclientprotocol/claude-agent-acp``, built on the Agent SDK), in two
layers, both generated here:

:data:`CLAUDE_CODE_SESSION_META`
    the ``_meta`` of ``session/new`` (``AcpEngine(session_meta=…)``): no
    setting source at all, so the repository's ``.claude/settings*.json``,
    ``CLAUDE.md`` and ``.mcp.json`` are not loaded and its hooks never run;
    the web tools are not offered. The adapter spreads
    ``_meta.claudeCode.options`` over its own defaults (it sets
    ``settingSources: ["user", "project", "local"]`` first and lets the
    client's options win), checked in its 0.119.0 source.
:func:`managed_settings`
    ``/etc/claude-code/managed-settings.json`` in the image (Dockerfile.engine
    copies deploy/engine/managed-settings.json, which a test holds equal to
    this): the managed policy tier, which no setting source and no project
    file overrides. Web tools denied, hooks off, project MCP servers not
    enabled, bypass-permissions mode unavailable.

The engine's HOME and ``CLAUDE_CONFIG_DIR`` are a fresh tmpfs per run in the
image, so no sign-in, history or setting survives from anywhere; the model key
comes with the agent's environment (``ANTHROPIC_BASE_URL`` = the forwarder,
``ANTHROPIC_API_KEY`` = the run's key, src/factory/engine_registry.py) and
lives only in its exec.

The image ships OpenCode too (``opencode acp``), pinned the same way; it gets
its provider from ``OPENCODE_CONFIG_CONTENT`` in its environment.

Starts no program.
"""

from __future__ import annotations

import json
from typing import Any

#: Tools Claude Code must not offer in a server run: the network is the
#: forwarder's alone, and a fetch is a way to carry the tree out; and no
#: command runs in the agent's container. Claude Code runs a command it judges
#: read-only (grep, ls) without asking, so the runner's permission policy alone
#: never sees it: the shell tools are not offered at all. An IMPLEMENT run's
#: commands go to the runner's ``run_command`` tool instead, which runs them
#: in the run's sandbox (src/factory/sandbox.py).
DENIED_TOOLS: tuple[str, ...] = ("WebFetch", "WebSearch", "Bash", "BashOutput", "KillShell")

def claude_code_session_meta(*, allowed: tuple[str, ...] = ()) -> dict[str, Any]:
    """The ``_meta`` of ``session/new`` for claude-agent-acp; ``allowed``: the
    tools it runs without asking (the runner's own ``run_command``, whose
    every call the runner decides itself, src/factory/sandbox.py)."""
    options: dict[str, Any] = {"settingSources": [], "disallowedTools": list(DENIED_TOOLS)}
    if allowed:
        options["allowedTools"] = list(allowed)
    return {"claudeCode": {"options": options}}


#: The ``_meta`` of ``session/new`` for claude-agent-acp.
CLAUDE_CODE_SESSION_META: dict[str, Any] = claude_code_session_meta()

#: The ACP adapter's command in the engine image.
CLAUDE_CODE_ACP_COMMAND: tuple[str, ...] = ("claude-agent-acp",)
#: OpenCode's ACP command in the engine image.
OPENCODE_ACP_COMMAND: tuple[str, ...] = ("opencode", "acp")

#: The engines the engine image ships, pinned (Dockerfile.engine,
#: deploy/engine/package-lock.json): the ones a server runner may start.
#: Claude Code is the server's default; both reach their model through the
#: forwarder with the run's own key, set by their environment alone.
IMAGE_ENGINES: tuple[str, ...] = ("claude-code", "opencode")


def managed_settings() -> dict[str, Any]:
    return {
        "permissions": {
            "deny": list(DENIED_TOOLS),
            "disableBypassPermissionsMode": "disable",
            # Every action is asked of the runner's permission policy over
            # ACP. Auto mode would let Claude Code's own check decide instead,
            # and behind a gateway it prints a notice into the agent's message.
            "defaultMode": "default",
            "disableAutoMode": "disable",
        },
        "disableAllHooks": True,
        "enableAllProjectMcpServers": False,
    }


def render_managed_settings() -> str:
    return json.dumps(managed_settings(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "CLAUDE_CODE_ACP_COMMAND",
    "CLAUDE_CODE_SESSION_META",
    "DENIED_TOOLS",
    "claude_code_session_meta",
    "IMAGE_ENGINES",
    "OPENCODE_ACP_COMMAND",
    "managed_settings",
    "render_managed_settings",
]
