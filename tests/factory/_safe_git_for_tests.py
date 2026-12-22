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
    def __init__(self, *, extra_protocols: tuple[str, ...] = ("file",),
                 role: str = "api") -> None:
        # `file` lets a test push to a bare remote in tmp_path; the product's
        # allowlist is https and ssh only.
        self.extra_protocols = extra_protocols
        # The process role whose option table it checks against
        # (src/factory/gitops.py): the API's by default, "runner" for the
        # server runner's git.
        self.role = role
        self.calls: list[Call] = []

    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
            timeout: float) -> subprocess.CompletedProcess[bytes]:
        check_args(args, role=self.role)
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


#: What the product's SafeGit (FactoryGit, src/repos/safe_git.py, arriving
#: with the product git change) puts on every call beyond the rules above: the
#: program-off keys the rest of the product's git uses, ``safe.bareRepository``
#: among them, and an environment with no HOME. Kept here so the runner's git
#: is shown to work under them on a branch that does not carry the module.
PRODUCT_PROGRAMS_OFF: tuple[str, ...] = (
    "core.pager=cat", "core.askPass=false", "diff.external=", "log.showSignature=false",
    "gpg.program=false", "safe.bareRepository=explicit", "core.quotepath=off",
)


class HardenedSafeGit(SubprocessSafeGit):
    """:class:`SubprocessSafeGit` under the product SafeGit's extra keys and
    environment, with only the product's transports."""

    def __init__(self, role: str = "runner") -> None:
        super().__init__(extra_protocols=(), role=role)

    def run(self, args: list[str], *, git_dir: Path, work_tree: Path | None = None,
            env_extra: Mapping[str, str] | None = None, input: bytes | None = None,
            timeout: float) -> subprocess.CompletedProcess[bytes]:
        check_args(args, role=self.role)
        check_env_extra(env_extra)
        argv = ["git"]
        for option in (*REQUIRED_CONFIG, *PRODUCT_PROGRAMS_OFF):
            argv += ["-c", option]
        argv.append(f"--git-dir={git_dir}")
        if work_tree is not None:
            argv.append(f"--work-tree={work_tree}")
        argv += list(args)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nonexistent",
               "LC_ALL": "C.UTF-8", "GIT_OPTIONAL_LOCKS": "0",
               **dict(env_extra or {}), **REQUIRED_ENV}
        self.calls.append(Call(argv=argv, env_extra=dict(env_extra or {})))
        return subprocess.run(argv, input=input, capture_output=True, timeout=timeout,
                              env=env, cwd=git_dir, check=False)
