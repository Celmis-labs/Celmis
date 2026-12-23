#!/usr/bin/env python3
"""Check a data archive before restore.sh extracts it; print where it goes.

restore.sh used to run `cd / && tar xzf -` inside the API container on
whatever archive it was given. The container user owns /app, so an archive
with `app/src/...` in it replaced the application's code on the next start;
and the archive backup.sh actually writes (`data/...`) landed in /data, not
/workspace/data, so a real restore left the credential store behind.

An archive is accepted only if every member sits under `data/` (or
`workspace/data/`, the fallback layout) as a plain file or directory: no
absolute path, no `..`, no link, no device. Prints the directory to extract
into (`/workspace` or `/`). Exit 1, with the first offending member, if not.

    python3 scripts/backup_archive_root.py backups/data_<stamp>.tar.gz
"""

from __future__ import annotations

import sys
import tarfile
from pathlib import PurePosixPath

_LAYOUTS = {("data",): "/workspace", ("workspace", "data"): "/"}


def archive_root(path: str) -> str:
    target: str | None = None
    with tarfile.open(path, "r:*") as tar:
        for member in tar:
            name = member.name
            parts = PurePosixPath(name).parts
            parts = tuple(p for p in parts if p != ".")
            if not parts or name.startswith("/") or ".." in parts:
                raise ValueError(f"member outside the data directory: {name!r}")
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"member is not a plain file or directory: {name!r}")
            root = next((r for prefix, r in _LAYOUTS.items()
                         if parts[:len(prefix)] == prefix), None)
            if root is None:
                raise ValueError(f"member outside the data directory: {name!r}")
            if target not in (None, root):
                raise ValueError("the archive mixes two layouts")
            target = root
    if target is None:
        raise ValueError("the archive is empty")
    return target


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: backup_archive_root.py <data_tar>", file=sys.stderr)
        return 2
    try:
        print(archive_root(argv[1]))
    except (ValueError, tarfile.TarError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
