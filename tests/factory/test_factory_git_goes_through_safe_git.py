"""No module under src/factory/ runs git, or any program, except through
gitops.SafeGit (design §17.2).

THREAT MODEL. This guards against ACCIDENTAL git or process use by factory
code: a helper that shells out "just this once", a convenient function
imported from a module that happens to run git, a library that grows a
subprocess call. It is not a sandbox against a hostile author of src/factory/,
who could defeat any static scan; code review and the SafeGit contract are the
answer to that. So the scan is an ALLOWLIST, not a list of known ways around
it: whatever is not listed here, with its reason, is refused.

An AST scan, so a comment or a docstring that mentions `subprocess` is not a
finding and an import inside a function is. Every module under src/factory/
may import only

  (a) a standard-library module of SAFE_STDLIB (none of EXCLUDED_STDLIB),
  (b) another src.factory module (each of them scanned the same way),
  (c) a module of ALLOWED_SRC, only the names listed for it, or a package of
      ALLOWED_THIRD_PARTY; each entry says why it starts nothing,
  (d) for the few modules of OWN_STDLIB, the standard-library modules listed
      for that file alone, with the reason. The local engine launcher is there
      because starting the engine's agent program and the commands it was
      allowed is what it is for (design §5, §17.2: SafeGit is the factory's
      git, not its only process); every other rule, the git command line
      included, still holds for it.

Imports are resolved the way Python resolves them: relative ones from the
module's package, and ``from package import name`` to the submodule when
``name`` is one (``from src import agent`` imports src.agent). An attribute
chain from an imported name is followed through the real modules, so a module
reached through another (``tempfile._os``, ``src.repos.freshness.subprocess``)
must be allowed in its own right.

The scan also refuses ``__import__``, ``__builtins__``, ``globals()``,
``vars()``, ``exec``/``eval``/``compile``, ``getattr``/``setattr``/``hasattr``/
``delattr`` on a module, the dunder attributes that lead from an object to
code or modules (:data:`REFUSED_DUNDERS`), and a list or tuple whose first item
is a constant (str or bytes, or constants joined with ``+``) naming git.
"""

from __future__ import annotations

import ast
import importlib
import re
import sys
import types
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FACTORY = ROOT / "src" / "factory"
FACTORY_PACKAGE = "src.factory"

#: Standard-library modules a factory module may import. Each starts no
#: program and imports none by name.
SAFE_STDLIB: frozenset[str] = frozenset({
    "__future__", "abc", "base64", "binascii", "bisect", "collections", "collections.abc",
    "contextlib", "copy", "dataclasses", "datetime", "decimal", "email", "email.parser",
    "email.policy", "email.utils", "enum", "fnmatch", "functools", "hashlib", "heapq", "hmac",
    "html", "ipaddress", "itertools", "json", "logging", "math", "numbers", "operator",
    "pathlib", "re", "secrets", "string", "struct", "tempfile", "textwrap", "time", "types",
    "typing", "unicodedata", "urllib.parse", "zoneinfo",
})
#: Never on that list: each starts a program, loads code by name or
#: unpickles it into running.
EXCLUDED_STDLIB: frozenset[str] = frozenset({
    "subprocess", "pydoc", "pickle", "marshal", "shelve", "logging.config", "unittest", "venv",
    "ensurepip", "ctypes", "multiprocessing", "pty", "asyncio.subprocess", "webbrowser", "runpy",
    "importlib", "pkgutil",
    # Not on the list either, and named so the reason is written down.
    "os", "sys", "builtins", "shutil", "asyncio", "concurrent", "platform", "uuid", "socket",
})


@dataclass(frozen=True)
class Allowed:
    #: The names a factory module may take; None for the whole module.
    names: frozenset[str] | None
    reason: str


#: Modules of src/ outside the factory a factory module may import from.
ALLOWED_SRC: dict[str, Allowed] = {
    "src.agent.workspace": Allowed(
        frozenset({"AGENT_GIT_NAME", "AGENT_GIT_EMAIL"}),
        "two strings, the bot identity; the module itself runs git, so nothing else"),
    "src.repos.freshness": Allowed(
        frozenset({"_CREDENTIAL_ARGS"}),
        "a list of strings, the credential helper; the module runs ls-remote, so nothing else"),
    "src.sync.jira_instance": Allowed(
        frozenset({"JiraInstance", "UnsafeJiraURL", "is_cloud_host"}),
        "a frozen dataclass of a Jira base URL, an exception class and a host-name test; the "
        "module reaches a program only through src.llm.litellm_proxy, from which it takes "
        "address_is_blocked, an IP classifier"),
    "src.db.models": Allowed(None, "SQLAlchemy table classes; no function in it runs anything"),
    "src.http": Allowed(frozenset({"build_client", "build_async_client"}),
                        "the egress-checked httpx clients every outbound request uses (the "
                        "async one for the server runner's client of its instance)"),
    "src.security.audit": Allowed(frozenset({"record_action"}), "writes an audit row"),
    "src.security.egress": Allowed(frozenset({"EgressBlockedError", "host_is_allowed"}),
                                   "an exception class and a host test against the operator's "
                                   "allowlist (a local-model server's address)"),
    "src.users.roles": Allowed(frozenset({"is_superadmin", "FACTORY_GRANTOR_ROLES"}),
                               "a role test and a set of role names"),
    "src.review.task_context.adf": Allowed(frozenset({"adf_to_text", "clean_text"}),
                                           "Atlassian document format to plain text"),
    "src.agent.cli_env": Allowed(frozenset({"BASE_KEEP"}),
                                 "a set of environment variable names an engine keeps"),
    "src.review.providers.github": Allowed(frozenset({"GITHUB_API_BASE"}),
                                           "a string, the API base URL"),
    "src.mcp_server.token_store": Allowed(
        None, "signs, stores and forgets MCP token rows and their cache; starts no program"),
    "src.config": Allowed(frozenset({"get_settings", "_ENV_FILE"}),
                          "the settings object, read for the data directory, and the path "
                          "of the project's .env, which the server runner refuses to start "
                          "beside"),
    "src.access.resolver": Allowed(frozenset({"_sync_engine"}),
                                   "the SQLAlchemy engine the access reads use"),
    "src.db.session": Allowed(frozenset({"get_database_url"}),
                              "reads DATABASE_URL from the environment and normalises its "
                              "driver; the sweeper's one-off wind-down makes an engine from it"),
    "src.llm.gateway": Allowed(
        frozenset({"admin_scope", "is_enabled", "qualify_model"}),
        "an environment test, a string join and a time limit on admin calls; the module "
        "talks to LiteLLM's admin API through src.http.build_client and starts no program"),
    "src.llm.profiles": Allowed(
        frozenset({"resolve_profile"}),
        "reads a workspace's model profile and its stored key; starts no program"),
    "src.llm.keys": Allowed(
        frozenset({"LLMCredentialError", "resolve_api_key", "LOCAL_NO_KEY"}),
        "an exception class, the credential store read of a provider key, and the "
        "placeholder key a keyless local-model server is given"),
    "src.llm.litellm_proxy": Allowed(
        frozenset({"resolve_endpoint", "require_api_base", "LiteLLMProxyError", "_resolve",
                   "address_is_blocked"}),
        "reads a workspace's own LiteLLM proxy (address and key) from the credential store "
        "and re-checks that address, and a local-model server's (a DNS lookup and an IP "
        "classifier); an exception class; starts no program"),
    "src.llm.run_keys": Allowed(
        frozenset({"RunKeyError", "mint", "delete", "job_deployments", "spend"}),
        "makes, lists and deletes runs' LiteLLM deployments and virtual keys and reads "
        "their spend over HTTP (src.llm.gateway's client); starts no program"),
    "src.review.webhook": Allowed(
        frozenset({"_verify_github_signature", "_verify_gitlab_token"}),
        "two constant-time comparisons of a webhook's signature or token"),
}
#: Standard-library modules one factory file may import beyond SAFE_STDLIB,
#: by its path under src/factory/, with the reason.
OWN_STDLIB: dict[str, tuple[frozenset[str], str]] = {
    "acp.py": (frozenset({"asyncio"}),
               "reads and writes the ACP agent's stdio streams; the program itself is started "
               "and stopped by the launcher (engine_launch.py)"),
    "acp_engine.py": (frozenset({"asyncio", "signal"}),
                      "awaits the agent's turn and its terminals and names a signal an exit "
                      "status carries; every program and file goes through the launcher"),
    "engine_launch.py": (frozenset({"asyncio", "asyncio.subprocess", "os", "posixpath",
                                    "signal", "stat"}),
                         "the local launcher: STARTS the engine's ACP agent program and the "
                         "terminal commands its command policy allowed, each in its own "
                         "process group with exactly the environment given, stops those "
                         "groups, and opens files in the working tree without following a "
                         "symlink"),
    "engine_container.py": (frozenset({"asyncio"}),
                            "the container launcher: carries the engine's stdio, files and "
                            "commands over HTTP to engine-host and its tar to and from a "
                            "thread; starts no program (the run's container does, through "
                            "engine-host)"),
    "worktree_tar.py": (frozenset({"os", "posixpath", "stat", "tarfile"}),
                        "packs the runner's worktree into a tar and unpacks the engine "
                        "container's into a new directory, member by member, opening every "
                        "directory without following a symlink; starts no program"),
    "issue_events.py": (frozenset({"asyncio"}),
                        "hands a verified issue delivery from the review webhook to the "
                        "registered factory handler on a thread and keeps the pending "
                        "future; starts no program"),
    "engine_registry.py": (frozenset({"os", "posixpath"}),
                           "reads the environment an engine keeps and writes its 0600 file"),
    "model_key.py": (frozenset({"os", "threading"}),
                     "reads the forwarder's URL from the environment, and deletes the model "
                     "keys of ended runs on a thread for a caller on the event loop; starts "
                     "no program"),
    "run_token.py": (frozenset({"uuid"}),
                     "uuid4 for a token row's id; never uuid1 or getnode, which can start a "
                     "program to find the machine's address"),
    "sweeper.py": (frozenset({"asyncio", "os"}),
                   "a background task that sleeps and sweeps through a thread; reads one "
                   "environment variable"),
    "runner_client.py": (frozenset({"asyncio"}),
                         "the server runner's HTTP client: one task per run sends its events, "
                         "sleeps between retries; it starts no program"),
    "runner_work.py": (frozenset({"asyncio", "shutil"}),
                       "works a claim: git through SafeGit in a thread, the engine through the "
                       "ACP modules, a deadline; rmtree removes the run's directory without "
                       "following a symlink the agent left in it"),
    "sandbox.py": (frozenset({"asyncio"}),
                   "an IMPLEMENT run's commands: each goes to the run's sandbox container "
                   "through engine-host, one at a time; starts no program"),
    "checks.py": (frozenset({"asyncio"}),
                  "a VERIFY run's commands: each goes to the run's checks container through "
                  "the launcher (engine-host), whose output it reads under a timeout; starts "
                  "no program"),
    "runner.py": (frozenset({"asyncio", "fcntl", "os", "signal"}),
                  "the factory-runner process: reads its environment (and refuses one that "
                  "carries a secret), stops on SIGTERM, makes its 0700 directories, and "
                  "holds an flock on its state directory so no second runner shares it"),
}
#: Third-party packages a factory module may import, with their submodules.
ALLOWED_THIRD_PARTY: dict[str, str] = {
    "pydantic": "validates the runner protocol's models; starts no program",
    "httpx": "the HTTP client the Jira adapters speak through; starts no program",
    "sqlalchemy": "builds the access queries; starts no program",
}

#: Calls and names that load or run code by name, or hand out a namespace.
REFUSED_NAMES = frozenset({"__import__", "__builtins__", "globals", "vars", "exec", "eval",
                           "compile"})
#: Called on a module, these reach any name in it by a string.
_REFLECTION = frozenset({"getattr", "setattr", "hasattr", "delattr"})
#: Attributes that lead from an object to code, its module's namespace or
#: every class there is.
REFUSED_DUNDERS = frozenset({
    "__globals__", "__subclasses__", "__getattribute__", "__dict__", "__class__",
    "__builtins__", "__code__", "__closure__", "__self__", "__bases__", "__base__", "__mro__",
    "__loader__", "__spec__", "__import__", "__reduce__", "__reduce_ex__",
})
#: git, under any path, as git.exe or as one of its git-* programs.
_NAMES_GIT = re.compile(r"(?:^|[\s/\\])git(?:$|[\s.-])", re.I)


def _under(name: str, packages: frozenset[str] | set[str] | dict) -> bool:
    return any(name == p or name.startswith(p + ".") for p in packages)


def module_allowed(name: str, own: frozenset[str] = frozenset()) -> bool:
    """Whether a factory module may import ``name`` whole; ``own`` is its
    OWN_STDLIB entry."""
    if name in own:
        return True
    if _under(name, {FACTORY_PACKAGE}):
        return True
    if name in SAFE_STDLIB:
        return True
    if _under(name, ALLOWED_THIRD_PARTY):
        return True
    entry = ALLOWED_SRC.get(name)
    return entry is not None and entry.names is None


def name_allowed(module: str, name: str, own: frozenset[str] = frozenset()) -> bool:
    """Whether a factory module may take ``name`` from ``module``."""
    if module_allowed(module, own):
        return True
    entry = ALLOWED_SRC.get(module)
    return entry is not None and entry.names is not None and name in entry.names


def _load(name: str) -> types.ModuleType | None:
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 — a module that does not load is not resolved
        return None


def _absolute(node: ast.ImportFrom, module: str, package: bool) -> str:
    if node.level == 0:
        return node.module or ""
    parts = module.split(".") if package else module.split(".")[:-1]
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, *([node.module] if node.module else [])])


def _submodule(base: str, name: str) -> types.ModuleType | None:
    """``base.name`` when it is a module, as ``from base import name`` finds it."""
    loaded = _load(base) if base else None
    found = getattr(loaded, name, None) if loaded is not None else None
    if isinstance(found, types.ModuleType):
        return found
    return _load(f"{base}.{name}") if base else None


@dataclass
class Binding:
    #: The object the name is bound to, when the test could load it.
    value: object
    #: Modules the import statement itself named (``import a.b`` binds `a`
    #: and names `a`, `a.b`): reaching them by attribute is that import.
    named: frozenset[str]


def module_of(path: Path) -> tuple[str, bool]:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    return ".".join(parts), package


def _constant_text(node: ast.expr) -> str | None:
    """The text of a str or bytes constant, or of constants joined with ``+``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str | bytes):
        value = node.value
        return value.decode("latin-1") if isinstance(value, bytes) else value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _constant_text(node.left), _constant_text(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        texts = [_constant_text(v) if not isinstance(v, ast.Constant) else str(v.value)
                 for v in node.values]
        if all(t is not None for t in texts):
            return "".join(t for t in texts if t is not None)
    return None


def _chain(node: ast.Attribute) -> tuple[ast.expr, list[str]]:
    attrs: list[str] = []
    current: ast.expr = node
    while isinstance(current, ast.Attribute):
        attrs.append(current.attr)
        current = current.value
    return current, list(reversed(attrs))


def _walk_attrs(start: Binding, attrs: list[str],
                own: frozenset[str] = frozenset()) -> Iterator[str]:
    """Each module an attribute chain reaches that a factory module may not import."""
    value = start.value
    for attr in attrs:
        if not isinstance(value, types.ModuleType | type) or attr.startswith("__"):
            return
        value = getattr(value, attr, None)
        if isinstance(value, types.ModuleType):
            name = value.__name__
            if not module_allowed(name, own) and name not in start.named:
                yield name


def findings(source: str, where: str, module: str = "src.factory.example",
             package: bool = False, own: frozenset[str] = frozenset()) -> list[str]:
    tree = ast.parse(source)
    out: list[str] = []
    bound: dict[str, Binding] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not module_allowed(alias.name, own):
                    out.append(f"{where}:{node.lineno} imports {alias.name}, which is not on "
                               "the factory's allowlist")
                parts = alias.name.split(".")
                named = frozenset(".".join(parts[:i]) for i in range(1, len(parts) + 1))
                loaded = _load(alias.name)  # loads its packages too, as Python does
                if alias.asname:
                    bound[alias.asname] = Binding(loaded, named)
                else:
                    bound[parts[0]] = Binding(_load(parts[0]), named)
        elif isinstance(node, ast.ImportFrom):
            base = _absolute(node, module, package)
            for alias in node.names:
                if alias.name == "*":
                    out.append(f"{where}:{node.lineno} imports * from {base}")
                    continue
                sub = _submodule(base, alias.name)
                if sub is not None:
                    taken = sub.__name__
                    if not module_allowed(taken, own):
                        out.append(f"{where}:{node.lineno} imports {taken}, which is not on "
                                   "the factory's allowlist")
                    bound[alias.asname or alias.name] = Binding(sub, frozenset({taken}))
                    continue
                if not name_allowed(base, alias.name, own):
                    out.append(f"{where}:{node.lineno} takes {alias.name} from {base}, which "
                               "is not on the factory's allowlist")
                loaded = _load(base)
                bound[alias.asname or alias.name] = Binding(
                    getattr(loaded, alias.name, None) if loaded is not None else None,
                    frozenset())

    # An inner `a.b` of `a.b.c` is walked as part of the whole chain.
    inner = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in REFUSED_NAMES:
            out.append(f"{where}:{node.lineno} names {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in REFUSED_DUNDERS:
                out.append(f"{where}:{node.lineno} reaches {node.attr}")
            root, attrs = _chain(node)
            if isinstance(root, ast.Name) and root.id in bound and id(node) not in inner:
                for name in _walk_attrs(bound[root.id], attrs, own):
                    out.append(f"{where}:{node.lineno} reaches {name} through "
                               f"{root.id}.{'.'.join(attrs)}")
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id in _REFLECTION and node.args):
            target = node.args[0]
            if isinstance(target, ast.Attribute):
                root, attrs = _chain(target)
            else:
                root, attrs = target, []
            if isinstance(root, ast.Name) and root.id in bound:
                binding = bound[root.id]
                value = binding.value
                for attr in attrs:
                    value = getattr(value, attr, None)
                # A module, or a name an `import` bound that the test could not load.
                if isinstance(value, types.ModuleType) or (value is None and binding.named):
                    out.append(f"{where}:{node.lineno} calls {node.func.id} on a module")
        elif isinstance(node, ast.List | ast.Tuple) and node.elts:
            text = _constant_text(node.elts[0])
            if text is not None and _NAMES_GIT.search(text):
                out.append(f"{where}:{node.lineno} builds a git command line")
    return sorted(set(out))


def _factory_modules() -> list[Path]:
    return sorted(FACTORY.rglob("*.py"))


def test_the_scan_sees_the_factory_package():
    names = {p.name for p in _factory_modules()}
    assert {"gitops.py", "patches.py", "protocol.py"} <= names


def test_no_excluded_module_is_on_the_safe_list():
    assert not {m for m in SAFE_STDLIB if _under(m, EXCLUDED_STDLIB)}
    for name in SAFE_STDLIB:
        assert name in sys.stdlib_module_names or name.split(".")[0] in sys.stdlib_module_names


def test_every_listed_name_exists_and_every_entry_says_why():
    for module, entry in ALLOWED_SRC.items():
        loaded = importlib.import_module(module)
        assert entry.reason
        for name in entry.names or ():
            assert hasattr(loaded, name), (module, name)
    assert all(ALLOWED_THIRD_PARTY.values())


@pytest.mark.parametrize("path", _factory_modules(), ids=lambda p: p.name)
def test_no_factory_module_runs_git_or_a_program_around_safe_git(path):
    rel = path.relative_to(ROOT).as_posix()
    module, package = module_of(path)
    own = OWN_STDLIB.get(path.relative_to(FACTORY).as_posix(), (frozenset(), ""))[0]
    assert findings(path.read_text(encoding="utf-8"), rel, module, package, own) == []


def test_a_file_s_own_modules_are_its_alone_and_each_says_why():
    for name, (modules, reason) in OWN_STDLIB.items():
        assert (FACTORY / name).is_file() and reason, name
        assert not modules & SAFE_STDLIB, name
        assert all(m.split(".")[0] in sys.stdlib_module_names for m in modules), name
        # Never the ways to run code by name or unpickle it.
        assert not modules & {"subprocess", "pickle", "marshal", "runpy", "importlib",
                              "ctypes", "pty", "multiprocessing"}, name
    # Another file importing what acp.py may import is still refused, and so
    # is a git command line in acp.py itself.
    assert findings("import asyncio", "other.py")
    own = OWN_STDLIB["acp.py"][0]
    assert findings("import asyncio", "acp.py", own=own) == []
    assert findings("cmd = ['git', 'push']", "acp.py", own=own)


@pytest.mark.parametrize("source", [
    # (a) a standard-library module off the safe list, whole or in part.
    "import subprocess",
    "def f():\n    import subprocess as sp\n",
    "from os import system",
    "import pydoc\npydoc.pipepager('x', 'git log')",
    "from pydoc import pipepager",
    "import asyncio.subprocess",
    "import logging.config",
    "from logging import config",
    "from importlib import import_module",
    # (c) a src module off the list, a name off its list, or the module whole.
    "from src import agent",
    "from src.agent import workspace",
    "from ..agent import workspace",
    "from src.agent.workspace import commit_and_push",
    "import src.repos.freshness",
    "from src.repos.freshness import subprocess",
    # A third-party package off the list.
    "import git",
    # An attribute walk to a module off the list, through one on it.
    "import src.factory.gitops\nsrc.repos.freshness.subprocess.run(['x'])",
    "import tempfile\ntempfile._os.system('x')",
    "import src.db.models as m\nm.uuid.getnode()",
    # Reflection and dynamic code.
    "__import__('subprocess')",
    "x = __builtins__",
    "globals()['x']",
    "vars(x)",
    "exec('x')",
    "eval('1')",
    "compile('x', 'f', 'exec')",
    "import tempfile\ngetattr(tempfile, '_os')",
    "import tempfile\nsetattr(tempfile, 'x', 1)",
    "f.__globals__",
    "object.__subclasses__()",
    "x.__getattribute__('y')",
    "x.__dict__",
    "x.__class__",
    # A git command line, under any spelling of its first item.
    "cmd = ['git', 'push']",
    "cmd = ('/usr/bin/git', 'push')",
    "cmd = ['git-upload-pack', '.']",
    "cmd = [b'git', b'push']",
    "cmd = ['g' + 'it', 'push']",
])
def test_the_scan_refuses_each_rule(source):
    assert findings(source, "example.py")


@pytest.mark.parametrize("source", [
    '"""Mentions subprocess and git push in prose."""',
    "args = ['push', '--', url]",
    "msg = 'git push failed'",
    "kinds = ('github', 'gitlab')",
    "from src.agent.workspace import AGENT_GIT_NAME",
    "from ..agent.workspace import AGENT_GIT_NAME, AGENT_GIT_EMAIL",
    "from src.repos.freshness import _CREDENTIAL_ARGS",
    "from src.factory.gitops import run_checked",
    "from . import gitops",
    "from .gitops import CREDENTIAL_ARGS",
    "from src.db import models as m\nm.FactoryAccess",
    "import email.policy\nemail.policy.default",
    "from urllib.parse import urlsplit",
    "import re\nre.compile('x')",
    "import sqlalchemy as sa\nsa.select(x)",
    "super().__init__(x)",
    "type(self).__name__",
    "text.split()",
])
def test_the_scan_leaves_what_is_not_a_way_around(source):
    assert findings(source, "example.py") == []
