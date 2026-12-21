"""A caller's regular expression, run where it cannot stop the API.

Python's `re` backtracks, and a pattern such as `(.+)+!` takes exponential time
on a line it does not match. The search is a C loop that holds the GIL for its
whole run, so moving it to a thread changes nothing: every other thread waits,
the event loop that serves every tenant included, and so do the timers that
would have stopped it. One MCP call froze the process until a restart.

So the pattern runs in a child interpreter with a wall-clock limit. Waiting on
a child releases the GIL, the limit kills it, and the semantics are exactly
those of `re`, which is what the callers promised.
"""

from __future__ import annotations

import json
import subprocess
import sys

#: Seconds a search may take before it is abandoned.
DEFAULT_TIMEOUT = 2.0

_WORKER = (
    "import json, re, sys\n"
    "d = json.load(sys.stdin)\n"
    "rx = re.compile(d['p'], d['f'])\n"
    "sys.stdout.write(json.dumps([i for i, t in enumerate(d['t']) if rx.search(t)]))\n"
)


class RegexTimeout(RuntimeError):
    """The pattern did not finish in time; nothing it would have matched counts."""


def matching_indexes(pattern: str, flags: int, texts: list[str],
                     timeout: float = DEFAULT_TIMEOUT) -> set[int]:
    """The indexes of ``texts`` in which ``re.compile(pattern, flags)`` finds a match.

    Raises :class:`RegexTimeout` when it takes longer than ``timeout`` and
    ``re.error`` for a pattern that does not compile (checked here first, in
    this process: compiling is not the slow part).
    """
    import re

    re.compile(pattern, flags)
    if not texts:
        return set()
    payload = json.dumps({"p": pattern, "f": flags, "t": texts})
    try:
        done = subprocess.run(  # noqa: S603 — our own interpreter, our own code
            [sys.executable, "-I", "-S", "-c", _WORKER], input=payload,
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RegexTimeout("the pattern took too long") from exc
    if done.returncode != 0:
        raise RegexTimeout("the pattern could not be run")
    return set(json.loads(done.stdout or "[]"))


__all__ = ["DEFAULT_TIMEOUT", "RegexTimeout", "matching_indexes"]
