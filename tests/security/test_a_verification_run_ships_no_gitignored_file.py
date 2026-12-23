"""The verification tarball carried files git ignores.

`_pack` sent the agent's whole workspace to the sandbox, minus .git and a few
heavy directories. A gitignored file (a `.env`, a key, local credentials the
agent's tools wrote or a setup step left) is by definition one that is not
meant to leave its machine, and it travelled with every test run.
"""

from __future__ import annotations

import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from src.agent import sandbox


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                        "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1",
                        "GIT_CONFIG_GLOBAL": "/dev/null"})


def _clone(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    (path / ".gitignore").write_text(".env\nsecrets/\n*.pem\n")
    (path / "app.py").write_text("x = 1\n")
    _git(path, "add", "-A")
    _git(path, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "init")
    (path / ".env").write_text("API_KEY=do-not-ship\n")
    (path / "secrets").mkdir()
    (path / "secrets" / "id.json").write_text("{}")
    (path / "deploy.pem").write_text("-----BEGIN-----")
    (path / "new_test.py").write_text("def test(): pass\n")   # the agent's new file
    (path / "_attachments").mkdir()
    (path / "_attachments" / "prod.log").write_text("log\n")
    return path


def _names(root: Path) -> set[str]:
    with tarfile.open(fileobj=io.BytesIO(sandbox._pack(root))) as tar:
        return {n.removeprefix("./") for n in tar.getnames()}


@pytest.fixture(autouse=True)
def _no_upload_record(monkeypatch):
    import src.repos.upload as upload

    monkeypatch.setattr(upload, "upload_revision", lambda _name: None)


def test_one_clone_ships_its_files_and_not_what_it_ignores(tmp_path) -> None:
    names = _names(_clone(tmp_path / "repo"))
    assert {"app.py", "new_test.py", ".gitignore", "_attachments/prod.log"} <= names
    assert not {".env", "deploy.pem", "secrets", "secrets/id.json"} & names


def test_several_clones_each_keep_their_own_rules(tmp_path) -> None:
    root = tmp_path / "repos"
    _clone(root / "a")
    _clone(root / "b")
    names = _names(root)
    assert {"a/app.py", "b/new_test.py"} <= names
    assert not {"a/.env", "b/.env", "a/secrets/id.json", "b/deploy.pem"} & names


def test_a_clone_git_cannot_read_is_not_shipped_blind(tmp_path, monkeypatch) -> None:
    import src.repos.safe_git as safe_git

    repo = _clone(tmp_path / "repo")

    def broken(*_a, **_k):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(safe_git, "run_git", broken)
    with pytest.raises(subprocess.CalledProcessError):
        sandbox._pack(repo)
    monkeypatch.setattr(sandbox, "SANDBOX_TOKEN", "t")
    result = sandbox.run(repo, "true")
    assert not result.ok, "nothing is sent when the ignored files cannot be told apart"


def test_a_clone_git_may_not_run_in_is_not_shipped_at_all(tmp_path, monkeypatch) -> None:
    """A symlinked `.git` or an uploaded tree: git is refused, so it cannot say.

    The loop used to skip such a clone, and skipping it meant shipping its
    `.env` with everything else. Its neighbours' files do not travel either:
    one tarball goes, or none.
    """
    root = tmp_path / "repos"
    _clone(root / "a")
    blind = _clone(tmp_path / "elsewhere" / "b")
    (root / "b").mkdir()
    (root / "b" / ".env").write_text("API_KEY=do-not-ship\n")
    (root / "b" / ".git").symlink_to(blind / ".git")

    with pytest.raises(PermissionError):
        sandbox._pack(root)

    sent: list[str] = []

    def client(*_a, **_k):
        sent.append("a request")
        raise RuntimeError("the sandbox was called")

    monkeypatch.setattr(sandbox, "SANDBOX_TOKEN", "t")
    monkeypatch.setattr("src.http.build_client", client)
    result = sandbox.run(root, "true")
    assert not result.ok and not sent, "nothing reaches the sandbox from a blind clone"


def test_an_uploaded_tree_with_a_git_folder_is_not_shipped(tmp_path, monkeypatch) -> None:
    import src.repos.upload as upload

    repo = _clone(tmp_path / "repo")
    monkeypatch.setattr(upload, "upload_revision", lambda _name: "0" * 64)
    with pytest.raises(PermissionError):
        sandbox._pack(repo)


def test_an_upload_s_copy_in_a_multi_repo_session_is_filtered_not_refused(
        tmp_path, monkeypatch) -> None:
    """A multi-repo session names each copy after its slug, an upload's too.

    The copy's `.git` is the session's own `git init`, so git may say what it
    ignores. Refusing it by the upload record of the same name made every
    verification run of a session that mixes a clone and an upload fail.
    The same name outside a session's workspace is still refused.
    """
    import src.repos.upload as upload
    from src.agent.workspace import agent_workspaces_root
    from src.config import get_settings

    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    get_settings.cache_clear()
    monkeypatch.setattr(upload, "upload_revision",
                        lambda name: "0" * 64 if name == "erp" else None)
    try:
        root = agent_workspaces_root() / "sess0001" / "repos"
        _clone(root / "erp")
        _clone(root / "svc")
        names = _names(root)
        assert {"erp/app.py", "svc/app.py"} <= names
        assert not {"erp/.env", "svc/.env", "erp/deploy.pem"} & names

        with pytest.raises(PermissionError):
            sandbox._pack(_clone(tmp_path / "served" / "erp"))
    finally:
        get_settings.cache_clear()
