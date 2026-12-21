#!/usr/bin/env python3
"""Martian's offline table with Celmis's row appended, on the same footing.

A score can be compared with another tool's only when three things match: the same
50 pull requests, the same golden comments and the same judge. Martian publishes its
own evaluations of every tool it ran, per judge, in its repository. Celmis was run on
the same set and judged by the same three models. So the table is built by merging,
not by re-scoring: Martian's rows are read as published and the Celmis row is added
next to them. No number here is computed twice.

    git clone https://github.com/withmartian/code-review-benchmark
    python3 bench/martian-offline/offline_table.py code-review-benchmark \
        anthropic_claude-sonnet-4-5-20250929

Judges with a Celmis run: anthropic_claude-opus-4-5-20251101,
anthropic_claude-sonnet-4-5-20250929, openai_gpt-5.2.

This is the offline benchmark. Martian's public leaderboard is the online one, a
different measurement; the two are not interchangeable.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


def f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def collect(evaluations: dict) -> dict[str, dict]:
    """Sum true positives, false positives and false negatives per tool over all PRs."""
    agg: dict[str, dict] = {}
    for tools in evaluations.values():
        for name, c in tools.items():
            a = agg.setdefault(name, {"tp": 0, "fp": 0, "fn": 0})
            a["tp"] += c.get("tp", 0)
            a["fp"] += c.get("fp", 0)
            a["fn"] += c.get("fn", 0)
    return agg


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    martian, judge = pathlib.Path(argv[1]), argv[2]
    ours_path = HERE / judge.split("_", 1)[-1] / "evaluations.json"
    theirs_path = martian / "offline" / "results" / judge / "evaluations.json"
    for p in (ours_path, theirs_path):
        if not p.exists():
            print(f"not found: {p}")
            return 1

    rows = collect(json.loads(theirs_path.read_text()))
    rows.pop("celmis", None)
    rows["celmis"] = collect(json.loads(ours_path.read_text()))["celmis"]

    table = sorted(((*f1(a["tp"], a["fp"], a["fn"]), name, a) for name, a in rows.items()),
                   key=lambda r: r[2], reverse=True)
    print(f"judge: {judge}   tools: {len(table)}   50 pull requests each\n")
    print(f"{'#':>3} {'tool':30s} {'F1':>7} {'prec.':>7} {'recall':>7} {'TP':>4} {'FP':>4} {'FN':>4}")
    for i, (p, r, f, name, a) in enumerate(table, 1):
        mark = "  <-" if name == "celmis" else ""
        print(f"{i:3d} {name:30s} {f*100:6.1f}% {p*100:6.1f}% {r*100:6.1f}% "
              f"{a['tp']:4d} {a['fp']:4d} {a['fn']:4d}{mark}")
    rank = next(i for i, row in enumerate(table, 1) if row[3] == "celmis")
    print(f"\ncelmis by F1: {rank} of {len(table)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
