"""Start the Claude Code CLI with only the environment it needs.

THE HOLE THIS CLOSES
--------------------
The Agent SDK starts the CLI with the API process's WHOLE environment and lays
``options.env`` over it (``subprocess_cli.py``: ``{**os.environ, ...,
**options.env}``), and runs ``claude -v`` for its version check with no ``env``
at all, which inherits the same. So the database URL, the credential master
key, the JWT secrets, the licence and every git token in the API's environment
reached the CLI, and through it every process the CLI starts: hooks, stdio MCP
servers. Overwriting names in ``options.env`` cannot fix this (the variables
stay, set to "", and the next secret somebody adds is not on anybody's list),
and changing ``os.environ`` of the API would race between sessions.

HOW
---
``options.cli_path`` names a small wrapper, written once per process, that
``execve``s the real CLI with an environment built from an ALLOWLIST:

* the base names below (PATH, locale, time zone, temp dir, CA bundles, proxy);
* the names the caller put in ``options.env`` (HOME, CLAUDE_CONFIG_DIR, the
  model credential for this run, the DISABLE_* switches), which the caller
  lists in ``CELMIS_CLI_ENV_KEEP``;
* the names the SDK itself sets for the CLI (:data:`SDK_SET`), pinned by
  ``tests/agent/test_the_cli_gets_only_its_own_environment.py`` against the
  pinned SDK, so an SDK upgrade that adds one fails a test rather than a feature.

Everything else is ABSENT in the child, not empty. The real CLI path is
resolved the way the SDK resolves it (bundled binary first, then PATH) and
baked into the wrapper; if it cannot be resolved the session fails rather than
falling back to an unwrapped CLI.
"""

from __future__ import annotations

import shlex
import stat
import sys
import tempfile
import threading
from pathlib import Path

#: Names any CLI run may keep. Values come from the API's environment.
BASE_KEEP: frozenset[str] = frozenset({
    "PATH", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TERM",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
})

#: Names the pinned Agent SDK sets for the CLI on its own (subprocess_cli.py).
SDK_SET: frozenset[str] = frozenset({
    "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK_VERSION",
    "CLAUDE_CODE_SDK_READS_SESSION_STATE", "CLAUDE_CODE_ENABLE_SDK_FILE_CHECKPOINTING",
    "PWD", "TRACEPARENT", "TRACESTATE", "BAGGAGE",
})

#: The variable through which a caller names what it put in ``options.env``.
#: Not itself passed on: it is not in any allowlist.
KEEP_VAR = "CELMIS_CLI_ENV_KEEP"

#: The wrapper is two files: a POSIX shell script (what the SDK executes) and
#: the Python that filters the environment. A `#!<python> -I` shebang would
#: break on a path with a space or past the kernel's shebang length limit.
_SHELL = """#!/bin/sh
exec {python} -I {script} "$@"
"""

_FILTER = '''# Written by src/agent/cli_env.py. Starts the Claude Code CLI with an
# allowlisted environment; see that module for why.
import os, sys
REAL = {real!r}
KEEP = frozenset({keep!r}) | frozenset(
    n for n in os.environ.get({keep_var!r}, "").split(",") if n)
env = {{k: v for k, v in os.environ.items() if k in KEEP or k.startswith("LC_")}}
os.execve(REAL, [REAL, *sys.argv[1:]], env)
'''

_lock = threading.Lock()
_wrappers: dict[str, str] = {}


class CLINotResolved(RuntimeError):
    """The real CLI could not be found. Never fall back to an unwrapped one."""


def real_cli() -> str:
    """The CLI the SDK would start: its bundled binary first, then PATH.

    Asks the SDK itself, so the wrapper starts exactly what the SDK would have."""
    from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

    transport = SubprocessCLITransport.__new__(SubprocessCLITransport)
    try:
        return transport._find_cli()
    except Exception as exc:  # noqa: BLE001 — CLINotFoundError and friends
        raise CLINotResolved(f"Claude Code CLI not found ({type(exc).__name__})") from exc


def wrapper_path(real: str | None = None) -> str:
    """Path of the wrapper for ``real`` (default: :func:`real_cli`), written once."""
    real = real or real_cli()
    with _lock:
        cached = _wrappers.get(real)
        if cached and Path(cached).is_file():
            return cached
        directory = Path(tempfile.mkdtemp(prefix="celmis-cli-"))  # 0700
        script = directory / "filter.py"
        script.write_text(_FILTER.format(
            real=real, keep=sorted(BASE_KEEP | SDK_SET), keep_var=KEEP_VAR,
        ), encoding="utf-8")
        path = directory / "claude"
        path.write_text(_SHELL.format(python=shlex.quote(sys.executable),
                                      script=shlex.quote(str(script))),
                        encoding="utf-8")
        path.chmod(stat.S_IRWXU)
        _wrappers[real] = str(path)
        return str(path)


def contained(env: dict[str, str]) -> dict:
    """``ClaudeAgentOptions`` keyword arguments that start the CLI with ``env``
    plus the base allowlist and nothing else from the API's environment::

        ClaudeAgentOptions(cwd=..., **contained({"HOME": home, **auth_env}), ...)
    """
    names = sorted(env)
    if any("," in n for n in names):  # pragma: no cover — not a variable name
        raise ValueError("an environment variable name holds a comma")
    return {
        "cli_path": wrapper_path(),
        "env": {**env, KEEP_VAR: ",".join(names)},
    }


__all__ = ["BASE_KEEP", "KEEP_VAR", "SDK_SET", "CLINotResolved", "contained",
           "real_cli", "wrapper_path"]
