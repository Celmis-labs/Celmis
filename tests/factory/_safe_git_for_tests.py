"""A SafeGit for tests: real git through subprocess, under exactly the rules
src/factory/gitops.py sets for any implementation. Test code only; the product
build injects its own.

Every call is recorded (argv and the extra environment), so a test can show
what reached a command line and what did not.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from src.factory.gitops import REQUIRED_CONFIG, REQUIRED_ENV, check_args, check_env_extra


@dataclass(frozen=True)
class Call:
    argv: list[str]
    env_extra: dict[str, str]


class SubprocessSafeGit:
    def __init__(self, *, extra_protocols: tuple[str, ...] = ("file",)) -> None:
        # `file` lets a test push to a bare remote in tmp_path; the product's
        # allowlist is https and ssh only.
        self.extra_protocols = extra_protocols
        self.calls: list[Call] = []

    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
            timeout: float) -> subprocess.CompletedProcess[bytes]:
        check_args(args)
        check_env_extra(env_extra)
        argv = ["git"]
        for option in REQUIRED_CONFIG:
            argv += ["-c", option]
        for proto in self.extra_protocols:
            argv += ["-c", f"protocol.{proto}.allow=always"]
        argv.append(f"--git-dir={git_dir}")
        if work_tree is not None:
            argv.append(f"--work-tree={work_tree}")
        argv += list(args)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
               **dict(env_extra or {}), **REQUIRED_ENV}
        self.calls.append(Call(argv=argv, env_extra=dict(env_extra or {})))
        # Run from the git directory, never from wherever the test happens to
        # stand, so no repository is discovered by walking up.
        return subprocess.run(argv, input=input, capture_output=True, timeout=timeout,
                              env=env, cwd=git_dir, check=False)
