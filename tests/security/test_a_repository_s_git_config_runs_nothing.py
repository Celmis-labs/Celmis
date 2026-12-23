"""A repository's own git config must not choose what runs in the API.

`.git/config` can name programs: `core.fsmonitor` runs on any command that
reads the index (`git ls-files`). An uploaded archive carrying a `.git` folder,
or a gitdir-shaped root, used to land in `repos_dir` as is, and the
ownership builder, the architecture digest and rules generation then ran plain
`git -C <tree> ls-files` there, with the API's environment.

Each test plants a config whose fsmonitor writes a marker file, and checks
that the marker never appears.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from src.repos import safe_git
from src.repos.upload import ArchiveError, extract_archive

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _hostile_clone(root: Path, marker: Path) -> Path:
    """A real repository with one tracked file, whose config runs a command."""
    root.mkdir(parents=True)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
    (root / "app.py").write_text("print('hi')\n")
    subprocess.run(["git", "-C", str(root), "add", "app.py"], check=True, env=env)
    hook = root.parent / f"{root.name}-hook.sh"
    hook.write_text(f"#!/bin/sh\necho ran >> '{marker}'\n")
    hook.chmod(0o755)
    with (root / ".git" / "config").open("a") as fh:
        fh.write(f"[core]\n\tfsmonitor = {hook}\n")
    return root


def test_the_planted_config_really_runs_under_plain_git(tmp_path) -> None:
    """The control: without the hardening the command runs. If this stops
    holding (a git that ignores fsmonitor), the tests below prove nothing."""
    marker = tmp_path / "ran"
    root = _hostile_clone(tmp_path / "repo", marker)
    subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, check=False,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert marker.exists()


def test_tracked_files_reads_the_index_without_running_the_config(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("src.repos.upload.upload_revision", lambda slug: None)
    marker = tmp_path / "ran"
    root = _hostile_clone(tmp_path / "repo", marker)
    assert safe_git.tracked_files(root) == ["app.py"]
    assert not marker.exists()


@pytest.mark.parametrize("reader", ["ownership", "architecture", "rules"])
def test_no_reader_of_a_clone_runs_its_config(tmp_path, monkeypatch, reader) -> None:
    monkeypatch.setattr("src.repos.upload.upload_revision", lambda slug: None)
    marker = tmp_path / "ran"
    root = _hostile_clone(tmp_path / "repo", marker)
    if reader == "ownership":
        from src.ownership import builder

        assert builder._list_tracked_files(root) == ["app.py"]
        builder._top_authors_for_file(root, "app.py", "2000-01-01")
    elif reader == "architecture":
        from src.review import architecture

        assert architecture._tracked_files(root) == ["app.py"]
    else:
        from src.review import rules_generate

        assert "app.py" in rules_generate.list_files(root)
    assert not marker.exists()


def test_an_uploaded_tree_is_never_given_to_git(tmp_path, monkeypatch) -> None:
    """A tree unpacked before the extractor dropped `.git` still carries one."""
    monkeypatch.setattr("src.repos.upload.upload_revision", lambda slug: "a" * 64)
    marker = tmp_path / "ran"
    root = _hostile_clone(tmp_path / "repo", marker)
    assert not safe_git.git_allowed(root)
    assert safe_git.tracked_files(root) is None
    with pytest.raises(PermissionError):
        safe_git.run_git(root, ["ls-files"], timeout=5)
    from src.review import rules_generate

    assert "app.py" in rules_generate.list_files(root)      # the walk, not git
    assert not marker.exists()


def test_a_symlinked_git_dir_is_not_a_clone(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("src.repos.upload.upload_revision", lambda slug: None)
    real = _hostile_clone(tmp_path / "elsewhere", tmp_path / "ran")
    tree = tmp_path / "repo"
    tree.mkdir()
    (tree / ".git").symlink_to(real / ".git")
    assert not safe_git.git_allowed(tree)


def test_git_gets_none_of_the_api_s_environment(monkeypatch) -> None:
    monkeypatch.setenv("CELMIS_JWT_SECRET", "s3cret")
    env = safe_git.git_env()
    assert "CELMIS_JWT_SECRET" not in env and "s3cret" not in env.values()
    assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == "/dev/null"


# ─── the extractor ───────────────────────────────────────────────────

#: Inert on purpose: these archives are only unpacked, never given to git.
_CONFIG = b"[core]\n\tfsmonitor = echo pwned\n"


def _zip(tmp_path: Path, files: dict[str, bytes]) -> Path:
    path = tmp_path / "up.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def _tgz(tmp_path: Path, files: dict[str, bytes]) -> Path:
    path = tmp_path / "up.tar.gz"
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


@pytest.mark.parametrize("kind", ["zip", "tgz"])
@pytest.mark.parametrize("gitdir", [".git", ".GIT", "proj/.git", "sub/dir/.git"])
def test_an_archive_s_git_folder_is_never_unpacked(tmp_path, kind, gitdir) -> None:
    files = {"proj/app.py": b"x = 1\n", f"{gitdir}/config": _CONFIG,
             f"{gitdir}/HEAD": b"ref: refs/heads/main\n"}
    archive = (_zip if kind == "zip" else _tgz)(tmp_path, files)
    staging = tmp_path / "staging"
    staging.mkdir()
    root = extract_archive(archive, archive.name, staging)
    names = {p.relative_to(staging).as_posix() for p in staging.rglob("*")}
    assert not [n for n in names if ".git" in n.lower().split("/")], names
    assert any(p.name == "app.py" for p in root.rglob("*"))


@pytest.mark.parametrize("kind", ["zip", "tgz"])
def test_a_gitdir_shaped_root_is_refused(tmp_path, kind) -> None:
    """No `.git` folder at all: the repository's insides at the top."""
    files = {"HEAD": b"ref: refs/heads/main\n", "objects/info/x": b"",
             "refs/heads/main": b"0" * 40 + b"\n",
             "config": b"[core]\n\tbare = false\n\tworktree = .\n\tfsmonitor = echo pwned\n",
             "app.py": b"x = 1\n"}
    archive = (_zip if kind == "zip" else _tgz)(tmp_path, files)
    staging = tmp_path / "staging"
    staging.mkdir()
    with pytest.raises(ArchiveError, match="internal folder"):
        extract_archive(archive, archive.name, staging)
