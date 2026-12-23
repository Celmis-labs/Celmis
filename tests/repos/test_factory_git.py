"""The product SafeGit (src/repos/safe_git.py::FactoryGit) applies the
factory's rules from src/factory/gitops.py and the API installs it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.factory import gitops
from src.repos.safe_git import FactoryGit, install_factory_git


def _repo(tmp_path: Path) -> Path:
    work = tmp_path / "w"
    work.mkdir()
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    return work / ".git"


def test_runs_git_with_the_factory_rules(tmp_path, monkeypatch):
    git_dir = _repo(tmp_path)
    seen = {}
    real = subprocess.run

    def spy(argv, **kw):
        seen["argv"], seen["env"], seen["cwd"] = argv, kw["env"], kw["cwd"]
        return real(argv, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setenv("CELMIS_SECRET_KEY", "must-not-leak")
    proc = FactoryGit().run(["write-tree"], git_dir=git_dir, timeout=30,
                            env_extra={"GIT_INDEX_FILE": str(tmp_path / "idx")})
    assert proc.returncode == 0, proc.stderr
    argv = seen["argv"]
    for item in gitops.REQUIRED_CONFIG:
        assert item in argv
    assert "gpg.program=false" in argv and "diff.external=" in argv
    assert "core.sshCommand=false" not in argv
    assert f"--git-dir={git_dir}" in argv
    assert seen["cwd"] == git_dir
    for k, v in gitops.REQUIRED_ENV.items():
        assert seen["env"][k] == v
    assert "CELMIS_SECRET_KEY" not in seen["env"]


@pytest.mark.parametrize("args", [
    ["-c", "core.hooksPath=/tmp/x", "write-tree"],
    ["config", "--list"],
    ["push", "--receive-pack=/bin/sh", "origin"],
])
def test_refuses_what_the_factory_does_not_pass(tmp_path, args):
    with pytest.raises(ValueError):
        FactoryGit().run(args, git_dir=_repo(tmp_path), timeout=30)


def test_refuses_an_environment_override(tmp_path):
    with pytest.raises(ValueError):
        FactoryGit().run(["write-tree"], git_dir=_repo(tmp_path), timeout=30,
                         env_extra={"GIT_CONFIG_GLOBAL": "/tmp/evil"})


def test_install_wires_it_once():
    previous = gitops.set_safe_git(None)
    try:
        install_factory_git()
        assert isinstance(gitops.get_safe_git(), FactoryGit)
        mine = object()
        gitops.set_safe_git(mine)  # a test's own SafeGit stays
        install_factory_git()
        assert gitops.get_safe_git() is mine
    finally:
        gitops.set_safe_git(previous)


def test_a_git_directory_that_does_not_exist_yet_runs_from_its_parent(tmp_path, monkeypatch):
    seen = {}

    def spy(argv, **kw):
        seen["cwd"] = kw["cwd"]
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setattr(gitops, "check_args", lambda args: None)
    FactoryGit().run(["init", "--quiet"], git_dir=tmp_path / "new.git",
                     work_tree=tmp_path / "work", timeout=30)
    assert seen["cwd"] == tmp_path


def test_a_git_directory_with_no_parent_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(gitops, "check_args", lambda args: None)
    with pytest.raises(ValueError):
        FactoryGit().run(["init", "--quiet"], git_dir=tmp_path / "missing" / "new.git",
                         timeout=30)


def test_installing_twice_keeps_the_first():
    previous = gitops.set_safe_git(None)
    try:
        install_factory_git()
        first = gitops.get_safe_git()
        install_factory_git()
        assert gitops.get_safe_git() is first
        assert isinstance(first, FactoryGit)
    finally:
        gitops.set_safe_git(previous)


def test_the_role_reaches_the_factory_check(tmp_path, monkeypatch):
    seen = []

    def check_args(args, *, role="runner"):
        seen.append(role)

    monkeypatch.setattr(gitops, "check_args", check_args)
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, b"", b""))
    FactoryGit("api").run(["write-tree"], git_dir=tmp_path, timeout=30)
    FactoryGit().run(["write-tree"], git_dir=tmp_path, timeout=30)
    assert seen == ["api", "runner"]


def test_a_check_with_one_table_is_called_without_a_role(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(gitops, "check_args", lambda args: seen.append(args))
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, b"", b""))
    FactoryGit("api").run(["write-tree"], git_dir=tmp_path, timeout=30)
    assert seen == [["write-tree"]]


def test_an_unknown_role_is_refused():
    with pytest.raises(ValueError):
        FactoryGit("admin")


def test_the_api_installs_the_api_role():
    previous = gitops.set_safe_git(None)
    try:
        install_factory_git(role="api")
        assert gitops.get_safe_git().role == "api"
    finally:
        gitops.set_safe_git(previous)


def test_the_role_is_handed_to_a_gitops_that_records_it(monkeypatch):
    seen = {}
    state = {"git": gitops._NotWired()}  # noqa: SLF001

    def set_safe_git(git, *, role=None):
        seen["role"] = role
        state["git"] = git
        return git

    monkeypatch.setattr(gitops, "get_safe_git", lambda: state["git"])
    monkeypatch.setattr(gitops, "set_safe_git", set_safe_git)
    install_factory_git(role="runner")
    assert seen["role"] == "runner"
    assert state["git"].role == "runner"
