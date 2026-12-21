"""Move changelog.d/*.md fragments into CHANGELOG.md's [Unreleased] section.

Run at release (see changelog.d/README.md). Each fragment's "### Heading"
blocks are appended to the end of the first section with that heading under
[Unreleased]; a heading [Unreleased] lacks is added at its end. Fragments are
deleted once moved. With --check, nothing is written and the exit code says
whether every fragment is well formed.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADINGS = ("Added", "Changed", "Fixed", "Removed", "Security", "Tests")
HEADING = re.compile(r"^### (\w+)\s*$")


def parse(text: str) -> list[tuple[str, str]]:
    """Fragment text -> [(heading, body)]. Raises ValueError if malformed."""
    blocks: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            if m.group(1) not in HEADINGS:
                raise ValueError(f"unknown heading ### {m.group(1)}")
            blocks.append((m.group(1), []))
        elif blocks:
            blocks[-1][1].append(line)
        elif line.strip():
            raise ValueError("text before the first ### heading")
    out = [(h, "\n".join(body).strip("\n")) for h, body in blocks]
    if not out or any(not body.strip() for _, body in out):
        raise ValueError("a fragment needs a ### heading followed by entries")
    return out


def collect(changelog: str, fragments: list[str]) -> str:
    lines = changelog.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("## [Unreleased]"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    for frag in fragments:
        for heading, body in parse(frag):
            sec = next((i for i in range(start + 1, end) if lines[i].strip() == f"### {heading}"), None)
            add = body.split("\n")
            if sec is None:
                insert_at = end
                while insert_at > start + 1 and not lines[insert_at - 1].strip():
                    insert_at -= 1
                block = ["", f"### {heading}", ""] + add
            else:
                insert_at = next((i for i in range(sec + 1, end) if lines[i].startswith("### ")), end)
                while insert_at > sec + 1 and not lines[insert_at - 1].strip():
                    insert_at -= 1
                block = [""] + add
            lines[insert_at:insert_at] = block
            end += len(block)
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    frag_dir = ROOT / "changelog.d"
    files = sorted(p for p in frag_dir.glob("*.md") if p.name != "README.md")
    bad = []
    for p in files:
        try:
            parse(p.read_text(encoding="utf-8"))
        except ValueError as e:
            bad.append(f"{p.name}: {e}")
    if bad:
        print("\n".join(bad))
        return 1
    if "--check" in argv:
        print(f"{len(files)} fragment(s) well formed")
        return 0
    path = ROOT / "CHANGELOG.md"
    path.write_text(collect(path.read_text(encoding="utf-8"), [p.read_text(encoding="utf-8") for p in files]), encoding="utf-8")
    for p in files:
        p.unlink()
    print(f"moved {len(files)} fragment(s) into CHANGELOG.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
