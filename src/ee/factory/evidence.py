# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What an applied implementation is shown with (design §4.3, §9.4 item 2).

Read from the files git lists between the base and the bot commits (``(status,
path)``, A/D/M/T, as src/factory/clones.py ``diff_view`` gives them), never
from what the agent says about its change:

    ci_files      files that run in CI (workflows, pipeline files) the change touched
    test_changes  tests the change deleted, or took or changed lines of (a new
                  test is not flagged; one that only gained lines, its imports
                  rewritten at most, is named apart)

and the agent's own summary as a row of its own, labelled as its claim. The
same facts go into the PR body (:func:`pr_lines`). The checks run on the
applied commit are rows of the VERIFY run (src/ee/factory/pipeline.py), and
the Celmis review on the PR is read back where the run's evidence is read
(src/api/routers/factory.py).
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from typing import Any

from src.factory.clones import diff_sections

#: Files a CI system runs from the repository.
CI_GLOBS = (".github/workflows/*", ".github/actions/*", ".gitlab-ci.yml", ".gitlab-ci/*",
            ".gitlab/ci/*", ".circleci/*", "Jenkinsfile", "azure-pipelines.yml",
            ".azure-pipelines/*", "bitbucket-pipelines.yml", ".buildkite/*", ".travis.yml",
            ".drone.yml", ".woodpecker.yml", ".woodpecker/*")
_TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[^/]+$|"
                   r"\.(test|spec)\.[^/]+$|(^|/)conftest\.py$")


def is_ci_file(path: str) -> bool:
    return any(fnmatchcase(path, glob) for glob in CI_GLOBS)


#: Words that make a command a compile, a lint, a format or a print: none of
#: them runs the code's tests, so none is enough for a change to go through
#: on its own at L2.
_NOT_A_TEST = frozenset({"py_compile", "compileall", "ruff", "flake8", "pylint", "pyflakes",
                         "pycodestyle", "black", "isort", "autopep8", "yapf", "mypy", "pyright",
                         "tsc", "eslint", "prettier", "stylelint", "biome", "lint", "format",
                         "fmt", "vet", "clippy", "--check", "--syntax-check", "-fsyntax-only"})
#: Commands that only look around, as a segment's first word.
_LOOKS = frozenset({"cd", "echo", "printf", "true", ":", "ls", "cat", "head", "tail", "wc",
                    "test", "[", "git", "export", "set", "stat", "pwd", "which", "command"})
_SEGMENTS = re.compile(r"&&|\|\||;|\|")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
#: Files that only document: a change of them alone needs no test.
_DOC = re.compile(r"(^|/)docs?/|\.(md|mdx|rst|txt|adoc)$|(^|/)(LICENSE|NOTICE|AUTHORS)[^/]*$",
                  re.IGNORECASE)


def runs_tests(command: str) -> bool:
    """``command`` runs something of the code that is not a compile, a lint,
    a format or a look around (``uv run pytest``, ``npm test``, ``make check``)."""
    for segment in _SEGMENTS.split(command or ""):
        words = [w.strip("'\"()").rsplit("/", 1)[-1] for w in segment.split()]
        while words and _ASSIGN.match(words[0]):
            words.pop(0)
        if not words or words[0] in _LOOKS:
            continue
        if any(w in _NOT_A_TEST or w.startswith(("lint:", "format:")) for w in words):
            continue
        return True
    return False


def docs_only(paths: list[str]) -> bool:
    """Every one of ``paths`` documents (and there is one)."""
    return bool(paths) and all(_DOC.search(str(p)) for p in paths)


def is_test_file(path: str) -> bool:
    return bool(_TEST.search(path))


def _files(repos: dict[str, dict[str, Any]]) -> list[tuple[str, str, str]]:
    """``(slug, status, path)`` of every changed file, in the repositories' order."""
    return [(slug, str(status), str(path)) for slug, info in sorted(repos.items())
            for status, path in info.get("files") or []]


def ci_files(repos: dict[str, dict[str, Any]]) -> list[str]:
    return [f"{slug}: {path}" for slug, _status, path in _files(repos) if is_ci_file(path)]


#: A line of a module's own imports, at its top level (Python, JavaScript).
_IMPORT = re.compile(r"^(import\s|from\s+\S+\s+import\s)")


def _takes_only_imports(lines: list[str]) -> bool:
    """The hunks' lines (after the file header) take away nothing but import
    lines at the top level: one ``from x import a, b`` rewritten as a longer
    block. Read on the old side (context and taken lines), so a taken line
    inside an import block that spans lines counts as an import too."""
    in_block = False
    for line in lines:
        if line.startswith("@@"):
            in_block = False
            continue
        if line.startswith("+") or not line:
            continue
        text = line[1:]
        imports = in_block or bool(_IMPORT.match(text))
        if _IMPORT.match(text) and text.rstrip().endswith("("):
            in_block = True
        elif in_block and ")" in text:
            in_block = False
        if line.startswith("-") and not imports:
            return False
    return True


def _only_added(info: dict[str, Any], path: str) -> bool:
    """The file's diff, shown in full, adds lines and takes none away but its
    imports. A diff that is not there, or not whole, is not read as only added."""
    if path in (info.get("not_shown") or []):
        return False
    for name, section in diff_sections(str(info.get("diff") or "")):
        if name != path:
            continue
        hunks = section.split("\n@@", 1)
        if len(hunks) < 2:
            return False
        return _takes_only_imports(("@@" + hunks[1]).splitlines())
    return False


def test_changes(repos: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Tests that existed at the base and the change deleted, took or changed
    lines of (``changed``), or only added lines to (``extended``)."""
    out: dict[str, list[str]] = {"deleted": [], "changed": [], "extended": []}
    for slug, status, path in _files(repos):
        if is_test_file(path) and status in ("D", "M", "T"):
            what = ("deleted" if status == "D"
                    else "extended" if status == "M" and _only_added(repos[slug], path)
                    else "changed")
            out[what].append(f"{slug}: {path}")
    return out


def rows(repos: dict[str, dict[str, Any]], summary: str) -> list[tuple]:
    """The evidence rows of an applied implementation:
    ``(kind, title, outcome, source, detail)``, for pipeline ``_evidence``."""
    ci = ci_files(repos)
    tests = test_changes(repos)
    touched = tests["deleted"] + tests["changed"]
    return [
        ("ci_files", ("Files that run in CI changed: " + ", ".join(ci)) if ci
         else "No file that runs in CI changed", "failed" if ci else "passed", "harness",
         {"files": ci}),
        ("test_changes", ("Existing tests deleted, or with lines taken or changed: "
                          + ", ".join(touched)) if touched
         else ("Existing tests only gained lines (their imports rewritten at most): "
               + ", ".join(tests["extended"]))
         if tests["extended"] else "No existing test was deleted or changed",
         "failed" if touched else "passed", "harness", tests),
        ("agent_summary", "The agent's summary of its change: " + (summary.strip() or "(none)"),
         "passed", "agent_claim", {"summary": summary}),
    ]


def pr_lines(repos: dict[str, dict[str, Any]], fenced) -> list[str]:  # noqa: ANN001
    """The PR body's evidence lines; ``fenced`` puts a list in a code block."""
    ci = ci_files(repos)
    tests = test_changes(repos)
    lines = ["- Files that run in CI: " + ("changed:" if ci else "none changed")]
    if ci:
        lines += ["", fenced("\n".join(ci))]
    said = {"deleted": "deleted", "changed": "with lines taken or changed",
            "extended": "that only gained lines"}
    for what in ("deleted", "changed", "extended"):
        if tests[what]:
            lines += [f"- Existing tests {said[what]}, read from the commits:", "",
                      fenced("\n".join(tests[what]))]
    if not tests["deleted"] and not tests["changed"]:
        lines.append("- Tests: no existing test was deleted or changed")
    return lines


__all__ = ["CI_GLOBS", "ci_files", "is_ci_file", "is_test_file", "pr_lines", "rows",
           "test_changes"]
