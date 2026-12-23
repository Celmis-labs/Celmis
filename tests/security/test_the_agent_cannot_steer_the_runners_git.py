"""The agent writes its workspace, `.git` included; the runner's git must not care.

THE DEFECT. After a session the runner commits and pushes the agent's edits
with git in the agent's own tree, and the only protection was
`core.hooksPath=/dev/null`. The agent has no Bash, but its Write tool reaches
`.git/config` and `.git` itself, so (steered by text in the repository it is
reading) it could:

  * name a program git runs as the API process: `core.fsmonitor` runs on
    every `status`, a gpg program on a signed commit, an external diff;
  * redirect the push, credential and all: `url.<elsewhere>.insteadOf`;
  * hand the runner ANOTHER repository: a `.git` file or `commondir` naming
    another tenant's clone, whose branch the runner would then push with this
    session's credential.

THE CONTRACT. The program keys are off on the command line (as in
src/repos/safe_git.py); before each runner command after the agent ran, the
git directory must be the session's own and its config is put back as the
session made it; git is given that directory and the tree explicitly.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from src.agent import workspace
from src.agent.workspace import AgentWorkspace, commit_and_push

BRANCH = "refs/heads/celmis-agent/abcdef12"


def _git(*args: str, cwd: Path) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _bare(path: Path) -> Path:
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(path)],
                   check=True, capture_output=True)
    return path


@pytest.fixture
def setup(tmp_path: Path, monkeypatch):
    """A bare remote with one commit, a clone of it (the session's tree), and
    a second bare repository the agent would like the push to reach."""
    monkeypatch.setattr(workspace, "_NO_LOCAL_REMOTE", [])
    remote = _bare(tmp_path / "remote.git")
    elsewhere = _bare(tmp_path / "elsewhere.git")
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True,
                   capture_output=True)
    (seed / "README.md").write_text("seed\n")
    _git("add", "-A", cwd=seed)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init", cwd=seed)
    _git("push", "-q", str(remote), "main", cwd=seed)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True,
                   capture_output=True)
    ws = AgentWorkspace(
        session_id="abcdef12-rest", repo_dir=clone, home_dir=tmp_path / "home",
        push_url=str(remote), clean_url="https://github.com/acme/widget.git",
        default_branch="main", git_config=(clone / ".git" / "config").read_bytes())
    return ws, clone, remote, elsewhere, tmp_path


def _marker_program(tmp_path: Path) -> tuple[Path, Path]:
    marker = tmp_path / "ran"
    program = tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    program.chmod(0o755)
    return program, marker


def _plant_config(clone: Path, text: str) -> None:
    with (clone / ".git" / "config").open("a") as fh:
        fh.write(text)


def _heads(repo: Path) -> str:
    return _git("for-each-ref", "--format=%(refname)", "refs/heads", cwd=repo)


def test_a_program_named_in_the_repositorys_config_never_runs(setup):
    """The command-line layer on its own: `_GIT_BASE` in a tree whose config
    names an fsmonitor program."""
    _ws, clone, _remote, _elsewhere, tmp_path = setup
    program, marker = _marker_program(tmp_path)
    _plant_config(clone, f"[core]\n\tfsmonitor = {program}\n")
    (clone / "new.py").write_text("x = 1\n")
    workspace._run(workspace._GIT_BASE + ["status", "--porcelain"], cwd=clone)
    workspace._run(workspace._GIT_BASE + ["add", "-A"], cwd=clone)
    assert not marker.exists(), "git ran a program the agent named"


def test_the_push_goes_where_the_session_said_whatever_the_config_says(setup):
    """The config is put back: a rewrite of the push address is gone with it."""
    ws, clone, remote, elsewhere, tmp_path = setup
    program, marker = _marker_program(tmp_path)
    _plant_config(clone, f'[url "{elsewhere}"]\n\tinsteadOf = {remote}\n'
                         f"[core]\n\tfsmonitor = {program}\n")
    (clone / "new.py").write_text("x = 1\n")

    pushed = commit_and_push(ws)

    assert pushed is not None
    assert BRANCH in _heads(remote)
    assert BRANCH not in _heads(elsewhere), "the push went where the agent pointed it"
    assert not marker.exists()
    assert (clone / ".git" / "config").read_bytes() == ws.git_config


def test_a_git_file_naming_another_repository_stops_the_push(setup):
    ws, clone, remote, elsewhere, tmp_path = setup
    victim = tmp_path / "victim"
    subprocess.run(["git", "clone", "-q", str(remote), str(victim)], check=True,
                   capture_output=True)
    (clone / ".git").rename(tmp_path / "set-aside.git")
    (clone / ".git").write_text(f"gitdir: {victim / '.git'}\n")
    (clone / "new.py").write_text("x = 1\n")

    with pytest.raises(RuntimeError, match="git directory was replaced"):
        commit_and_push(ws)
    assert BRANCH not in _heads(remote)


@pytest.mark.parametrize("pointer", ["commondir", "objects/info/alternates"])
def test_a_git_directory_that_borrows_another_repositorys_stops_the_push(setup, pointer):
    ws, clone, remote, _elsewhere, tmp_path = setup
    victim = tmp_path / "victim"
    subprocess.run(["git", "clone", "-q", str(remote), str(victim)], check=True,
                   capture_output=True)
    target = clone / ".git" / pointer
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(victim / ".git") + ("/objects" if "alternates" in pointer else "")
                      + os.linesep)
    (clone / "new.py").write_text("x = 1\n")

    with pytest.raises(RuntimeError, match="points elsewhere"):
        commit_and_push(ws)
    assert BRANCH not in _heads(remote)
