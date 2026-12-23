"""A requirements file is resolved as a list of packages, not run as a program.

uv reads a requirements file the way pip does. Every clone is a sibling of
every other tenant's clone, so `-r ../victim-repo/requirements.txt` turned the
victim's pinned versions into the attacker's findings; `-r /etc/os-release`
came back as uv's parse error, quoting the file's first line in the check
reason that the dependencies page shows; and `--index-url` made the API
container fetch any address.

Now uv reads only a copy this module writes: names and version specifiers,
with `-r`/`-c` flattened when, and only when, they resolve inside the clone.
A file that reaches outside is refused. Options, paths and URLs are dropped.
A tool's stderr never becomes a reason a user reads.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.deps import native
from src.deps.native import REQUIREMENTS_REFUSED, CmdResult, audit_repo

OUTSIDE_LINE = 'PRETTY_NAME="Victim Linux 13 (secret)"'


def _recording_runner(calls: list[dict], *, uv_stderr: str = ""):
    """Records each command with the text of every file it was handed, read
    while the file still exists."""

    def runner(cmd, cwd, timeout):
        fed = {}
        for arg in cmd:
            p = Path(arg)
            if p.is_absolute() and p.is_file():
                fed[arg] = p.read_text()
                for sibling in p.parent.iterdir():
                    fed[str(sibling)] = sibling.read_text()
        calls.append({"cmd": list(cmd), "cwd": cwd, "fed": fed})
        if cmd[0] == "uv":
            if uv_stderr:
                return CmdResult(True, 2, "", uv_stderr)
            text = next(iter(fed.values()), "")
            pins = [ln for ln in text.splitlines() if "==" in ln]
            return CmdResult(True, 0, "\n".join(pins) + "\n", "")
        if cmd[0] == "pip-audit":
            text = Path(cmd[-1]).read_text()
            deps = [
                {"name": ln.split("==")[0], "version": ln.split("==")[1], "vulns": []}
                for ln in text.split()
            ]
            return CmdResult(True, 0, json.dumps({"dependencies": deps}), "")
        return CmdResult(False, -1, "", "", f"{cmd[0]} is not installed", native.TOOL_MISSING)

    return runner


def _everything_fed(calls: list[dict]) -> str:
    return "\n".join(text for c in calls for text in c["fed"].values())


def _python_checks(result) -> list:
    return [c for c in result.checks if c.ecosystem == "PyPI"]


@pytest.fixture
def clones(tmp_path) -> dict[str, Path]:
    victim = tmp_path / "repos" / "victim-repo"
    victim.mkdir(parents=True)
    (victim / "requirements.txt").write_text("secretpkg==9.9.9\n")
    attacker = tmp_path / "repos" / "attacker-repo"
    attacker.mkdir()
    outside = tmp_path / "etc"
    outside.mkdir()
    (outside / "os-release").write_text(OUTSIDE_LINE + "\n")
    return {"victim": victim, "attacker": attacker, "outside": outside / "os-release"}


def test_an_include_of_another_tenants_clone_is_refused(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text(
        "requests==2.0.0\n-r ../victim-repo/requirements.txt\n"
    )
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    assert not any(c["cmd"][0] == "uv" for c in calls), "uv never sees the file"
    assert "secretpkg" not in _everything_fed(calls)
    assert all(f.package != "secretpkg" for f in result.findings)
    (check,) = _python_checks(result)
    assert check.status != "checked" and check.reason_code == REQUIREMENTS_REFUSED
    assert "outside the repository" in check.reason


@pytest.mark.parametrize(
    "include",
    [
        "--requirement=../victim-repo/requirements.txt",
        "-r../victim-repo/requirements.txt",
        "-c ../victim-repo/requirements.txt",
        "--constraint ../victim-repo/requirements.txt",
    ],
)
def test_every_spelling_of_an_include_is_confined_to_the_clone(clones, include) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text(f"requests==2.0.0\n{include}\n")
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    assert "secretpkg" not in _everything_fed(calls)
    assert _python_checks(result)[0].reason_code == REQUIREMENTS_REFUSED


def test_an_include_that_escapes_through_a_link_inside_the_clone_is_refused(clones) -> None:
    attacker = clones["attacker"]
    shared = attacker / "shared"
    shared.mkdir()
    (shared / "base.txt").symlink_to(clones["victim"] / "requirements.txt")
    (attacker / "requirements.txt").write_text("requests==2.0.0\n-r shared/base.txt\n")
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    assert "secretpkg" not in _everything_fed(calls)
    assert _python_checks(result)[0].reason_code == REQUIREMENTS_REFUSED


@pytest.mark.parametrize("include", ["-r /etc/os-release", "-r ../../etc/os-release"])
def test_a_file_outside_the_clone_is_never_echoed_in_a_reason(clones, include) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text(f"{include}\nrequests==2.0.0\n")
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    reasons = " ".join(c.reason for c in result.checks)
    assert "PRETTY_NAME" not in reasons and "PRETTY_NAME" not in _everything_fed(calls)
    assert _python_checks(result)[0].reason_code == REQUIREMENTS_REFUSED


def test_uvs_stderr_never_becomes_the_reason_a_user_reads(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text("requests>=2\n")
    stderr = f"error: Couldn't parse requirement in `x` at position 0\n  {OUTSIDE_LINE}\n"
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls, uv_stderr=stderr))
    (check,) = _python_checks(result)
    assert check.status == "failed"
    assert "PRETTY_NAME" not in check.reason and "Couldn't parse" not in check.reason
    assert "server log" in check.reason


def test_index_urls_editables_paths_and_urls_never_reach_uv(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text(
        "--index-url http://169.254.169.254/simple\n"
        "-i http://10.0.0.1/simple\n"
        "--extra-index-url=http://internal.example/simple\n"
        "-f http://internal.example/wheels\n"
        "--find-links ../victim-repo\n"
        "--trusted-host internal.example\n"
        "-e ../victim-repo\n"
        "evilpkg @ http://127.0.0.1:9/evilpkg-1.0-py3-none-any.whl\n"
        "file:../victim-repo\n"
        "./local-pkg\n"
        "git+https://internal.example/x.git\n"
        "requests==2.0.0 --hash=sha256:abc\n"
        "token==1.0 ; python_version >= '${CELMIS_JWT_SECRET}'\n"
    )
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    uv = next(c for c in calls if c["cmd"][0] == "uv")
    fed = "\n".join(uv["fed"].values())
    assert fed.split() == ["requests==2.0.0"]
    for needle in (
        "169.254",
        "10.0.0.1",
        "internal.example",
        "127.0.0.1",
        "victim",
        "local-pkg",
        "$",
    ):
        assert needle not in fed
    (check,) = _python_checks(result)
    assert check.status == "checked" and "12 line(s) not resolved" in check.reason


def test_uv_is_given_a_copy_and_never_a_path_into_the_clone(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "requirements.txt").write_text("requests==2.0.0\n")
    calls: list[dict] = []
    audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    uv = next(c for c in calls if c["cmd"][0] == "uv")
    source = Path(uv["cmd"][3])
    assert source.is_absolute() and str(attacker) not in str(source)
    assert "--no-config" in uv["cmd"] and "--no-build" in uv["cmd"]


def test_uv_runs_in_an_empty_folder_of_its_own(tmp_path, monkeypatch) -> None:
    seen: dict = {}

    def fake_run(argv, cwd, **kwargs):
        seen["cwd"], seen["entries"] = cwd, list(Path(cwd).iterdir())
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(native.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(native.subprocess, "run", fake_run)
    (tmp_path / "uv.toml").write_text('index-url = "http://169.254.169.254/"\n')
    native.run_tool(["uv", "pip", "compile", "/x/requirements.txt"], tmp_path)
    assert Path(seen["cwd"]) != tmp_path and seen["entries"] == []


def test_an_include_inside_the_clone_is_still_resolved(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "reqs").mkdir()
    (attacker / "reqs" / "base.txt").write_text("fastapi==0.141.1\n-c ../constraints.txt\n")
    (attacker / "constraints.txt").write_text("starlette==1.6.0\n")
    (attacker / "requirements.txt").write_text(
        "-r reqs/base.txt\nrequests==2.0.0  # pinned\nhttpx>=0.27,<1 \\\n  ; python_version >= '3.9'\n"
    )
    calls: list[dict] = []
    result = audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    uv = next(c for c in calls if c["cmd"][0] == "uv")
    req_text = uv["fed"][uv["cmd"][3]]
    assert [" ".join(ln.split()) for ln in req_text.splitlines()[:3]] == [
        "fastapi==0.141.1",
        "requests==2.0.0",
        "httpx>=0.27,<1 ; python_version >= '3.9'",
    ]
    assert "-c constraints.txt" in req_text
    constraints = next(t for p, t in uv["fed"].items() if p.endswith("constraints.txt"))
    assert constraints.split() == ["starlette==1.6.0"]
    (check,) = _python_checks(result)
    assert check.status == "checked" and check.reason_code == "resolved_no_lock"
    assert {f"{k[1]}=={v}" for k, v in result.resolved.items()} == {
        "fastapi==0.141.1",
        "requests==2.0.0",
    }


def test_a_pyproject_is_read_as_data_and_its_path_dependencies_dropped(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "pyproject.toml").write_text(
        '[project]\nname = "a"\nversion = "1"\n'
        'dependencies = ["victimsvc @ file:///../victim-repo", "requests==2.0.0"]\n'
        '[tool.uv]\nindex-url = "http://169.254.169.254/simple"\n'
    )
    calls: list[dict] = []
    audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    uv = next(c for c in calls if c["cmd"][0] == "uv")
    assert not any("pyproject" in arg for arg in uv["cmd"])
    assert uv["fed"][uv["cmd"][3]].split() == ["requests==2.0.0"]


def _go_runner(calls: list[list[str]]):
    def runner(cmd, cwd, timeout):
        calls.append(list(cmd))
        if cmd[0] == "govulncheck":
            return CmdResult(True, 0, "", "")
        return CmdResult(False, -1, "", "", f"{cmd[0]} is not installed", native.TOOL_MISSING)

    return runner


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("go.mod", "module a\n\ngo 1.22\n\nreplace example.com/v => ../victim-repo\n"),
        ("go.mod", "module a\n\nreplace (\n\texample.com/v v1.0.0 => /srv/repos/victim\n)\n"),
        ("go.work", "go 1.22\n\nuse (\n\t.\n\t../victim-repo\n)\n"),
        # go's lexer splits at a tab and at `(`, and unquotes "…" with escapes;
        # `//` inside a quoted path is not a comment.
        ("go.mod", "module a\n\nreplace\texample.com/v => ../victim-repo\n"),
        ("go.mod", "module a\n\nreplace(\n\texample.com/v => ../victim-repo\n)\n"),
        ("go.mod", 'module a\n\nreplace example.com/v => "\\x2e\\x2e/victim-repo"\n'),
        ("go.work", 'go 1.22\n\nuse "..//victim-repo"\n'),
    ],
)
def test_a_go_module_that_points_outside_the_clone_is_not_run(clones, name, text) -> None:
    attacker = clones["attacker"]
    (attacker / "go.mod").write_text("module a\n\ngo 1.22\n")
    (attacker / name).write_text(text)
    calls: list[list[str]] = []
    result = audit_repo(attacker, declared=[], runner=_go_runner(calls))
    assert not any(c[0] == "govulncheck" for c in calls), "go never reads the other folder"
    (check,) = [c for c in result.checks if c.ecosystem == "Go"]
    assert check.reason_code == REQUIREMENTS_REFUSED and "outside the repository" in check.reason


def test_a_go_replace_inside_the_clone_still_runs(clones) -> None:
    attacker = clones["attacker"]
    (attacker / "lib").mkdir()
    (attacker / "go.mod").write_text(
        "module a\n\ngo 1.22\n\nreplace example.com/lib => ./lib // vendored\n"
    )
    calls: list[list[str]] = []
    result = audit_repo(attacker, declared=[], runner=_go_runner(calls))
    assert any(c[0] == "govulncheck" for c in calls)
    (check,) = [c for c in result.checks if c.ecosystem == "Go"]
    assert check.status == "checked"


def test_a_quoted_go_path_with_a_comment_marker_is_read_whole(clones) -> None:
    """`"..//..//victim"` from `sub/` is `../../victim`, outside; cut at the
    first `//` it read as `..`, the clone root, and was let through."""
    attacker = clones["attacker"]
    (attacker / "sub").mkdir()
    (attacker / "sub" / "go.mod").write_text(
        'module a\n\ngo 1.22\n\nreplace example.com/v => "..//..//victim-repo"\n'
    )
    calls: list[list[str]] = []
    result = audit_repo(attacker, declared=[], runner=_go_runner(calls))
    assert not any(c[0] == "govulncheck" for c in calls)
    (check,) = [c for c in result.checks if c.ecosystem == "Go"]
    assert check.reason_code == REQUIREMENTS_REFUSED


def test_a_pyproject_dependency_cannot_smuggle_a_second_line_into_the_copy(clones) -> None:
    """A TOML string holds a newline: `"x>=1\\n-e .."` matched a pattern that
    allowed `\\s`, and wrote `-e ..` into the file uv reads."""
    attacker = clones["attacker"]
    (attacker / "pyproject.toml").write_text(
        '[project]\nname = "a"\nversion = "1"\n'
        'dependencies = ["requests>=2\\n-e ..", "httpx>=0.27\\n--find-links ..",'
        ' "idna ; python_version > \'3\' --index-url ..", "anyio==4.0.0"]\n'
    )
    calls: list[dict] = []
    audit_repo(attacker, declared=[], runner=_recording_runner(calls))
    uv = next(c for c in calls if c["cmd"][0] == "uv")
    fed = uv["fed"][uv["cmd"][3]]
    assert all(not ln.lstrip().startswith("-") for ln in fed.splitlines()), fed
    assert ".." not in fed and "index-url" not in fed and "find-links" not in fed
