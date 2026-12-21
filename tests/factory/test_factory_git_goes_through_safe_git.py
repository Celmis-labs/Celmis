"""No module under src/factory/ runs git, or any program, except through
gitops.SafeGit (design §17.2).

An AST scan, so a comment or a docstring that mentions `subprocess` is not a
finding and an import inside a function is. Every import is resolved to the
module names it binds: absolute, relative (``from ..agent import x``) and a
module taken from its package (``from src.agent import workspace``). Then:

  * A module STARTS A PROGRAM if it imports, or reaches through an attribute of
    something it imported, a module or function that starts one: subprocess,
    asyncio.subprocess, asyncio's create_subprocess_* and a loop's
    subprocess_exec/subprocess_shell, multiprocessing, concurrent.futures'
    ProcessPoolExecutor, ctypes, pty, os.system/popen/fork/exec*/spawn*/
    posix_spawn*, a git library (GitPython, dulwich, pygit2) … Aliases count
    (``import os as o; o.system``).
  * The set is TRANSITIVE over src/: a module that imports a module that
    starts a program starts one too. Two things do not carry it: gitops itself
    (it is the door), and the names in ALLOWED_FROM_PROGRAM_MODULES, each read
    and listed with the reason it starts nothing.
  * A factory module is refused if it starts a program, imports a module of
    that set (beyond those constants), imports dynamically (importlib,
    ``__import__``, runpy, pkgutil, exec/eval/compile), reaches into os, sys or
    builtins by name (``getattr(os, …)``, ``vars(os)``, ``sys.modules``,
    ``os.__dict__``), or writes a git command line of its own (a list or tuple
    whose first item is git under any path, a string that is the git
    executable, or ``'git push'.split()``).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FACTORY = SRC / "factory"
GATE = "src.factory.gitops"

#: Modules that start programs, or hand Python the C calls that do.
STARTER_MODULES = frozenset({
    "subprocess", "_posixsubprocess", "asyncio.subprocess", "multiprocessing",
    "concurrent.futures.process", "ctypes", "_ctypes", "cffi", "pty", "pexpect", "sh",
    "plumbum", "webbrowser", "_winapi", "posix", "nt", "git", "pygit2", "dulwich",
})
_OS_MODULES = frozenset({"os", "posix", "nt"})
_OS_CALLS = frozenset({"system", "popen", "fork", "forkpty", "startfile"})
_OS_PREFIXES = ("exec", "spawn", "posix_spawn")
#: Attributes that start a program whatever they hang off (an event loop, …).
_PROCESS_ATTRS = frozenset({"create_subprocess_exec", "create_subprocess_shell",
                            "subprocess_exec", "subprocess_shell", "ProcessPoolExecutor"})
#: Modules a factory module may not import at all: they import by name.
DYNAMIC_IMPORT_MODULES = frozenset({"importlib", "imp", "runpy", "pkgutil", "zipimport"})
_DYNAMIC_CALLS = frozenset({"__import__", "exec", "eval", "compile"})
#: Modules a factory module may not reach into by name.
_INTROSPECTED = frozenset({"os", "posix", "nt", "sys", "builtins", "asyncio", "subprocess",
                           "concurrent", "concurrent.futures"})
_GIT_EXE = re.compile(r"(?:.*[/\\])?git(?:-[a-z-]+)?(?:\.exe)?", re.I | re.S)
_GIT_LINE = re.compile(r"\s*(?:\S*[/\\])?git(?:\.exe)?\s+\S.*", re.I | re.S)

#: What the factory may take from a module in the transitive set, each with
#: the reason it starts nothing. The set follows imports, not calls, so it is
#: wide (an IP classifier imported lazily from a module that also imports a
#: router puts every user of it in the set); each entry here was read.
ALLOWED_FROM_PROGRAM_MODULES: dict[tuple[str, str], str] = {
    ("src.repos.freshness", "_CREDENTIAL_ARGS"): "a list of strings",
    ("src.agent.workspace", "AGENT_GIT_NAME"): "a string",
    ("src.agent.workspace", "AGENT_GIT_EMAIL"): "a string",
    ("src.sync.jira_instance", "JiraInstance"):
        "a frozen dataclass of a Jira base URL; the module reaches a program only "
        "through src.llm.litellm_proxy, from which it takes address_is_blocked, an "
        "IP classifier",
    ("src.sync.jira_instance", "UnsafeJiraURL"): "an exception class",
    ("src.sync.jira_instance", "is_cloud_host"): "a host-name test",
}


def starts_a_program(dotted: str) -> bool:
    parts = dotted.split(".")
    if any(".".join(parts[:i]) in STARTER_MODULES for i in range(1, len(parts) + 1)):
        return True
    if parts[0] in _OS_MODULES and len(parts) > 1 and (
            parts[1] in _OS_CALLS or parts[1].startswith(_OS_PREFIXES)):
        return True
    return parts[-1] in _PROCESS_ATTRS


def _src_file(module: str) -> Path | None:
    if module != "src" and not module.startswith("src."):
        return None
    base = ROOT.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def module_of(path: Path) -> tuple[str, bool]:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    return ".".join(parts), package


@dataclass
class Import:
    line: int
    #: The module the statement loads.
    module: str
    #: The name taken from it (`from m import name`), or None for the module.
    name: str | None


@dataclass
class Scan:
    imports: list[Import] = field(default_factory=list)
    #: Each dotted name the module refers to, through imports and attributes.
    references: list[tuple[int, str]] = field(default_factory=list)
    #: Local name → the dotted name an import bound it to.
    bound: dict[str, str] = field(default_factory=dict)


def _from_base(node: ast.ImportFrom, module: str, package: bool) -> str:
    if node.level == 0:
        return node.module or ""
    parts = module.split(".") if package else module.split(".")[:-1]
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, *([node.module] if node.module else [])])


def _dotted(node: ast.expr, bound: dict[str, str]) -> str | None:
    attrs: list[str] = []
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in bound:
        return ".".join([bound[node.id], *reversed(attrs)])
    return None


def scan(tree: ast.AST, module: str, package: bool) -> Scan:
    out = Scan()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.imports.append(Import(node.lineno, alias.name, None))
                out.references.append((node.lineno, alias.name))
                if alias.asname:
                    out.bound[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    out.bound[top] = top
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, module, package)
            out.references.append((node.lineno, base))
            for alias in node.names:
                if alias.name == "*":
                    out.imports.append(Import(node.lineno, base, "*"))
                    continue
                dotted = f"{base}.{alias.name}"
                out.references.append((node.lineno, dotted))
                out.bound[alias.asname or alias.name] = dotted
                if _src_file(dotted) is not None:
                    out.imports.append(Import(node.lineno, dotted, None))
                else:
                    out.imports.append(Import(node.lineno, base, alias.name))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in _PROCESS_ATTRS:
                out.references.append((node.lineno, node.attr))
            if (dotted := _dotted(node, out.bound)) is not None:
                out.references.append((node.lineno, dotted))
    return out


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def _allowed(imp: Import) -> bool:
    return imp.module == GATE or (imp.module, imp.name) in ALLOWED_FROM_PROGRAM_MODULES


@cache
def program_modules() -> frozenset[str]:
    """Every module under src/ that can start a program, directly or through
    what it imports."""
    direct: set[str] = set()
    edges: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        module, package = module_of(path)
        found = scan(_parse(path), module, package)
        if any(starts_a_program(ref) for _line, ref in found.references):
            direct.add(module)
        edges[module] = {imp.module for imp in found.imports
                         if _src_file(imp.module) is not None and not _allowed(imp)}
    starting = set(direct) - {GATE}
    changed = True
    while changed:
        changed = False
        for module, deps in edges.items():
            if module not in starting and module != GATE and deps & starting:
                starting.add(module)
                changed = True
    return frozenset(starting)


def findings(source: str, where: str, module: str = "src.factory.example",
             package: bool = False) -> list[str]:
    tree = ast.parse(source)
    found = scan(tree, module, package)
    out: list[str] = []
    for line, ref in found.references:
        if starts_a_program(ref):
            out.append(f"{where}:{line} reaches {ref}, which starts a program")
        if ref.split(".")[0] in DYNAMIC_IMPORT_MODULES:
            out.append(f"{where}:{line} imports dynamically through {ref}")
        parts = ref.split(".")
        if (len(parts) > 1 and (parts[0] in _INTROSPECTED or ".".join(parts[:2]) in _INTROSPECTED)
                and parts[-1] in ("modules", "__dict__", "__import__")):
            out.append(f"{where}:{line} reaches into {ref}")
    starting = program_modules()
    for imp in found.imports:
        if imp.module in starting and not _allowed(imp):
            what = f"takes {imp.name} from" if imp.name else "imports"
            out.append(f"{where}:{imp.line} {what} {imp.module}, which can start a program")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "__import__":
            out.append(f"{where}:{node.lineno} names __import__")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _DYNAMIC_CALLS:
                out.append(f"{where}:{node.lineno} calls {node.func.id}")
            if (node.func.id in ("getattr", "vars", "setattr", "hasattr", "delattr") and node.args
                    and (target := _dotted(node.args[0], found.bound)) is not None
                    and target in _INTROSPECTED):
                out.append(f"{where}:{node.lineno} calls {node.func.id} on {target}")
        elif isinstance(node, ast.List | ast.Tuple) and node.elts:
            first = node.elts[0]
            if (isinstance(first, ast.Constant) and isinstance(first.value, str)
                    and _GIT_EXE.fullmatch(first.value)):
                out.append(f"{where}:{node.lineno} builds a git command line")
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and _GIT_EXE.fullmatch(node.value)):
            out.append(f"{where}:{node.lineno} names the git executable")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "split"):
            texts = [node.func.value, *node.args]
            if any(isinstance(t, ast.Constant) and isinstance(t.value, str)
                   and _GIT_LINE.fullmatch(t.value) for t in texts):
                out.append(f"{where}:{node.lineno} splits a git command line")
    return out


def _factory_modules() -> list[Path]:
    return sorted(FACTORY.rglob("*.py"))


def test_the_scan_sees_the_factory_package():
    names = {p.name for p in _factory_modules()}
    assert {"gitops.py", "patches.py", "protocol.py"} <= names


def test_the_transitive_set_holds_the_modules_that_run_git_and_not_the_door():
    starting = program_modules()
    assert {"src.repos.freshness", "src.agent.workspace"} <= starting
    assert GATE not in starting


@pytest.mark.parametrize("path", _factory_modules(), ids=lambda p: p.name)
def test_no_factory_module_runs_git_or_a_program_around_safe_git(path):
    rel = path.relative_to(ROOT).as_posix()
    module, package = module_of(path)
    assert findings(path.read_text(encoding="utf-8"), rel, module, package) == []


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
    # A module that runs git, imported whole or from its package.
    "import src.agent.workspace",
    "import src.repos.freshness as f",
    "from src.agent import workspace",
    "from src.repos import freshness",
    # Relative imports, resolved from src/factory/example.py.
    "from ..agent.workspace import commit_and_push",
    "from ..agent import workspace",
    "from ..repos.freshness import _run_ls_remote",
    # os under another name, or by name.
    "import os as o\no.system('x')",
    "import os as o\no.posix_spawn('x', [], {})",
    "import os\ngetattr(os, 'system')('x')",
    "import os as o\nf = getattr(o, 'sys' + 'tem')",
    "import os\nvars(os)['system']('x')",
    "import os\nos.__dict__['system']('x')",
    "import sys\nsys.modules['subprocess'].run(['x'])",
    # asyncio's ways.
    "from asyncio import create_subprocess_exec",
    "from asyncio import create_subprocess_shell as c",
    "import asyncio.subprocess",
    "from asyncio import subprocess",
    "async def f(loop):\n    await loop.subprocess_exec(proto, 'x')",
    "async def f(loop):\n    await loop.subprocess_shell(proto, 'x')",
    # Dynamic imports.
    "import importlib\nimportlib.import_module('subprocess')",
    "from importlib import import_module",
    "__import__('subprocess')",
    "m = __import__",
    "import builtins\nbuiltins.__import__('subprocess')",
    "import runpy",
    "exec('import subprocess')",
    "eval('1')",
    # A command line under another spelling.
    "cmd = ['/usr/bin/git', 'push']",
    "cmd = ('C:\\\\Program Files\\\\Git\\\\bin\\\\git.exe', 'push')",
    "cmd = 'git push'.split()",
    "cmd = '/usr/bin/git push --force'.split(' ')",
    "GIT = 'git'",
    "import shutil\nshutil.which('git')",
    "cmd = ['git-upload-pack', '.']",
    # Other ways to start a program.
    "import ctypes\nctypes.CDLL(None).system(b'x')",
    "from ctypes import CDLL",
    "from concurrent.futures import ProcessPoolExecutor",
    "import concurrent.futures\nconcurrent.futures.ProcessPoolExecutor()",
    "import multiprocessing",
    "from multiprocessing import Process",
    "import pty",
    "import webbrowser",
])
def test_the_scan_catches_each_way_around(source):
    assert findings(source, "example.py")


@pytest.mark.parametrize("source", [
    '"""Mentions subprocess and git push in prose."""',
    "args = ['push', '--', url]",
    "msg = 'git push failed'",
    "from src.agent.workspace import AGENT_GIT_NAME",
    "from ..agent.workspace import AGENT_GIT_NAME, AGENT_GIT_EMAIL",
    "from src.repos.freshness import _CREDENTIAL_ARGS",
    "from src.factory.gitops import run_checked",
    "from . import gitops",
    "from .gitops import CREDENTIAL_ARGS",
    "import os\nos.environ.get('X')",
    "from os import environ",
    "import asyncio\nasyncio.sleep(1)",
    "from concurrent.futures import ThreadPoolExecutor",
    "import re\nre.compile('x')",
    "text.split()",
])
def test_the_scan_leaves_what_is_not_a_way_around(source):
    assert findings(source, "example.py") == []
