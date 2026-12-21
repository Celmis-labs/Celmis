"""Split the suite into CI shards by test file.

CI runs the suite as several parallel jobs instead of one 35-minute job. Each
shard collects the WHOLE suite and keeps only its own files, so the union of
the shards is exactly what a plain ``pytest`` collects: a file cannot be lost
between shards, and nothing has to keep a list of test files up to date.

Files are packed greedily by their number of tests, biggest first, onto the
lightest shard. Every shard computes the same packing from the same
collection, so the shards agree without talking to each other.
"""

from __future__ import annotations

from collections import Counter


def parse(spec: str | None) -> tuple[int, int] | None:
    """``"2/4"`` -> ``(2, 4)``; empty -> None (no sharding). Shards count from 1."""
    if not spec:
        return None
    index, _, total = spec.partition("/")
    i, n = int(index), int(total)
    if not 1 <= i <= n:
        raise ValueError(f"CELMIS_TEST_SHARD={spec!r}: the index must be between 1 and {n}")
    return i, n


def assign(files: list[str], shards: int) -> dict[str, int]:
    """Map each file (one entry per test in it) to a shard number from 1."""
    counts = Counter(files)
    load = [0] * shards
    out: dict[str, int] = {}
    for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        target = min(range(shards), key=lambda s: (load[s], s))
        out[name] = target + 1
        load[target] += count
    return out
