"""engine-host starts no program of its own and runs no git (design §17.2, §17.3).

It is outside src/factory, so the factory's SafeGit guard does not scan it;
this does, more strictly: no module of src/engine_host imports a way to start
a local process (subprocess, asyncio's subprocess functions, os.system /
exec* / spawn* / popen / fork, pty, multiprocessing) or the factory's git, and
no string in it names git. What it runs, it runs in a run's container through
the Docker API. An AST scan, so a docstring that mentions these is not a
finding; it fails on a module that grows ``import subprocess``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "engine_host"

REFUSED_MODULES = {"subprocess", "pty", "multiprocessing", "concurrent.futures.process",
                   "src.factory.gitops", "src.factory.patches", "shutil"}
REFUSED_ATTRS = {"create_subprocess_exec", "create_subprocess_shell", "system", "popen",
                 "fork", "forkpty", "execv", "execve", "execvp", "execvpe", "execl", "execle",
                 "execlp", "execlpe", "spawnv", "spawnve", "spawnl", "posix_spawn",
                 "posix_spawnp", "startfile"}


def _modules() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def findings(source: str) -> list[str]:
    tree = ast.parse(source)
    docs = _docstrings(tree)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names if a.name in REFUSED_MODULES
                    or a.name.split(".")[0] in REFUSED_MODULES]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in REFUSED_MODULES or mod.split(".")[0] in REFUSED_MODULES:
                out.append(mod)
            out += [f"{mod}.{a.name}" for a in node.names if a.name in REFUSED_ATTRS]
        elif isinstance(node, ast.Attribute) and node.attr in REFUSED_ATTRS:
            out.append(node.attr)
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docs and node.value.strip().split(" ")[0] in ("git",
                                                                                 "/usr/bin/git")):
            out.append(repr(node.value))
    return out


def test_the_scan_sees_the_package():
    assert {p.name for p in _modules()} >= {"app.py", "docker.py", "spec.py", "config.py"}


@pytest.mark.parametrize("path", _modules(), ids=lambda p: p.name)
def test_no_engine_host_module_starts_a_program(path: Path):
    assert findings(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("source", [
    "import subprocess",
    "from asyncio import create_subprocess_exec",
    "import asyncio\nasyncio.create_subprocess_exec('x')",
    "import os\nos.system('x')",
    "from src.factory.gitops import get_safe_git",
    "argv = ['git', 'status']",
    "import shutil",
])
def test_the_scan_refuses_each_way(source: str):
    assert findings(source)
