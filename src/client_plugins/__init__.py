"""Client plugin packages for Codex, Cursor and Agent Plugins clients.

``builder`` writes the packages (no web framework needed); ``router`` serves them as
zip files built for this server's own address. See ``docs/CLIENT_PLUGINS.md``.
"""

from src.client_plugins.builder import (
    CLIENTS,
    PackageError,
    build,
    build_zip,
    check_claude_copies,
    mcp_endpoint,
    sync_claude_copies,
)

__all__ = [
    "CLIENTS",
    "PackageError",
    "build",
    "build_zip",
    "check_claude_copies",
    "mcp_endpoint",
    "sync_claude_copies",
]
