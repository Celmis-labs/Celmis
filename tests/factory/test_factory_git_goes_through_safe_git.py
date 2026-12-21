"""No module under src/factory/ runs git, or any program, except through
gitops.SafeGit (design §17.2).

An AST scan, so a comment or a docstring that mentions `subprocess` is not a
finding and an import inside a function is. Four kinds of finding:

  * an import of a module that starts programs or talks git on its own
    (subprocess, pty, GitPython, dulwich, pygit2, …);
  * a call that starts a program (os.system, os.popen, os.exec*, os.spawn*,
    os.posix_spawn*, os.fork, asyncio.create_subprocess_*);
  * a command line of its own: a list or tuple literal whose first item is
    "git";
  * a name taken from a module elsewhere in src/ that itself imports
    subprocess, unless it is one of the constants listed below: importing a
    helper that runs git would be running git around SafeGit.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FACTORY = ROOT / "src" / "factory"

FORBIDDEN_MODULES = frozenset({"subprocess", "pty", "pexpect", "sh", "plumbum", "git",
                               "pygit2", "dulwich", "multiprocessing", "_posixsubprocess"})
_OS_CALLS = ("system", "popen", "fork", "forkpty")
_OS_PREFIXES = ("exec", "spawn", "posix_spawn")

#: Data the factory may take from modules that run git themselves.
ALLOWED_FROM_GIT_MODULES = frozenset({
    ("src.repos.freshness", "_CREDENTIAL_ARGS"),
    ("src.agent.workspace", "AGENT_GIT_NAME"),
    ("src.agent.workspace", "AGENT_GIT_EMAIL"),
})


def _module_file(module: str) -> Path | None:
    base = ROOT.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _imports_subprocess(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] in FORBIDDEN_MODULES
                                                for a in node.names):
            return True
        if (isinstance(node, ast.ImportFrom) and node.module
                and node.module.split(".")[0] in FORBIDDEN_MODULES):
            return True
    return False


def findings(source: str, where: str) -> list[str]:
    found: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in FORBIDDEN_MODULES:
                    found.append(f"{where}:{node.lineno} imports {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            if top in FORBIDDEN_MODULES:
                found.append(f"{where}:{node.lineno} imports from {node.module}")
            elif top == "os":
                for alias in node.names:
                    if alias.name in _OS_CALLS or alias.name.startswith(_OS_PREFIXES):
                        found.append(f"{where}:{node.lineno} imports os.{alias.name}")
            elif top == "src" and not node.module.startswith("src.factory"):
                target = _module_file(node.module)
                if target is not None and _imports_subprocess(target):
                    for alias in node.names:
                        if (node.module, alias.name) not in ALLOWED_FROM_GIT_MODULES:
                            found.append(f"{where}:{node.lineno} takes {alias.name} from "
                                         f"{node.module}, which runs programs itself")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            name = node.func.attr
            if isinstance(owner, ast.Name) and owner.id == "os" and (
                    name in _OS_CALLS or name.startswith(_OS_PREFIXES)):
                found.append(f"{where}:{node.lineno} calls os.{name}")
            if (isinstance(owner, ast.Name) and owner.id == "asyncio"
                    and name.startswith("create_subprocess")):
                found.append(f"{where}:{node.lineno} calls asyncio.{name}")
        elif isinstance(node, ast.List | ast.Tuple) and node.elts:
            first = node.elts[0]
            if isinstance(first, ast.Constant) and first.value == "git":
                found.append(f"{where}:{node.lineno} builds a git command line")
    return found


def _factory_modules() -> list[Path]:
    return sorted(FACTORY.rglob("*.py"))


def test_the_scan_sees_the_factory_package():
    names = {p.name for p in _factory_modules()}
    assert {"gitops.py", "patches.py", "protocol.py"} <= names


@pytest.mark.parametrize("path", _factory_modules(), ids=lambda p: p.name)
def test_no_factory_module_runs_git_or_a_program_around_safe_git(path):
    rel = path.relative_to(ROOT).as_posix()
    assert findings(path.read_text(encoding="utf-8"), rel) == []


@pytest.mark.parametrize("source", [
    "import subprocess",
    "def f():\n    import subprocess as sp\n",
    "from subprocess import run",
    "import git",
    "from dulwich import porcelain",
    "import os\nos.system('git status')",
    "import os\nos.execvp('git', ['git'])",
    "from os import popen",
    "import asyncio\nasyncio.create_subprocess_exec('git')",
    "cmd = ['git', 'push']",
    "run(('git', 'push'))",
    "from src.agent.workspace import commit_and_push",
    "from src.repos.freshness import _run_ls_remote",
])
def test_the_scan_catches_each_way_around(source):
    assert findings(source, "example.py")


@pytest.mark.parametrize("source", [
    '"""Mentions subprocess and git push in prose."""',
    "args = ['push', '--', url]",
    "from src.agent.workspace import AGENT_GIT_NAME",
    "from src.factory.gitops import run_checked",
])
def test_the_scan_leaves_what_is_not_a_way_around(source):
    assert findings(source, "example.py") == []
