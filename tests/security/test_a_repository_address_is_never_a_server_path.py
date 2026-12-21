"""A repository is registered by its address on a git host, never by a path on
the server.

A value with no scheme fell through to the Bitbucket slug form, whose parser
keeps the first two segments of whatever it is given, so
`/workspace/data/repos/<another tenant's slug>` registered fine and was stored
as typed. A session on it then ran `git clone <that path>`, and git reads a
local path as a repository: the agent held the other tenant's source and
history, and the session's push wrote back into their clone.

Now registration refuses anything that is not a URL or `[provider:]owner/name`,
the session clones the provider's https URL built from the parsed owner/name
(never the stored string), and every clone and push refuses a local remote.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.agent import workspace
from src.api.deps import current_workspace_id, get_current_user
from src.api.routers import repos as repos_router
from src.config import get_settings
from src.sync.git_providers import NotARemoteRepository, check_remote_identifier

WS = "ws-attacker"
USER = SimpleNamespace(id="u-attacker", email="a@attacker.test", is_admin=False)

SERVER_PATHS = [
    "/workspace/data/repos/github_victim-billing",
    "/proc/self/root/workspace/data/repos/github_victim-billing",
    "github:/workspace/data/repos/github_victim-billing",
    "bitbucket:workspace/data/repos/github_victim-billing",
    "../repos/github_victim-billing",
    "./victim/billing",
    "~/victim/billing",
    "file:///workspace/data/repos/github_victim-billing",
    "generic:acme/billing",
]

ADDRESSES = [
    "acme/billing",
    "github:acme/billing",
    "bitbucket:acme/billing.git",
    "gitlab:group/sub/project",
    "acme/.github",
    "https://github.com/acme/billing",
    "git@github.com:acme/billing.git",
]


@pytest.mark.parametrize("value", SERVER_PATHS)
def test_a_server_path_is_no_repository_address(value):
    with pytest.raises(NotARemoteRepository):
        check_remote_identifier(value)


@pytest.mark.parametrize("value", ADDRESSES)
def test_an_address_on_a_git_host_still_is(value):
    check_remote_identifier(value)


class _Store:
    def __init__(self) -> None:
        self.rows: list = []

    def upsert(self, cfg):
        self.rows.append(cfg)
        return cfg

    def existing_workspace_binding(self, provider, full_name):
        return None

    def existing_slug_binding(self, repo_slug):
        return None


def test_registration_refuses_a_server_path(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    get_settings.cache_clear()
    store = _Store()
    monkeypatch.setattr(repos_router, "get_auto_review_store", lambda: store)
    # No provider connected: the value passes through unqualified, as for a fresh tenant.
    monkeypatch.setattr(repos_router, "_qualify_with_connected_provider", lambda v, *_a: v)
    monkeypatch.setattr(repos_router, "_workspace_gitlab_base", lambda *_a: None)
    monkeypatch.setattr("src.sync.queue.enqueue", lambda **_kw: None)
    app = FastAPI()
    app.include_router(repos_router.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    app.dependency_overrides[current_workspace_id] = lambda: WS
    resp = TestClient(app).post(
        "/api/repos",
        json={"url": "/workspace/data/repos/github_victim-billing", "index": False})
    get_settings.cache_clear()
    assert resp.status_code == 422, resp.text
    assert store.rows == []


def _victim_repo(root: Path) -> Path:
    victim = root / "repos" / "github_victim-billing"
    subprocess.run(["git", "init", "-q", "-b", "main", str(victim)], check=True)
    (victim / "SECRET_SOURCE.py").write_text("TOKEN = 'victim'\n")
    subprocess.run(["git", "-C", str(victim), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(victim), "-c", "user.name=v", "-c", "user.email=v@v",
                    "commit", "-q", "-m", "victim"], check=True)
    return victim


@pytest.fixture
def no_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    monkeypatch.setattr("src.credentials.resolve_git_credential", lambda *_a, **_k: None)
    yield
    get_settings.cache_clear()


def test_a_session_on_a_stored_server_path_clones_nothing(tmp_path, no_credentials):
    """A row registered before the check still holds the path: the session refuses it."""
    victim = _victim_repo(tmp_path)
    with pytest.raises(RuntimeError, match="no usable address"):
        workspace.prepare_workspace("sess-path-0001", str(victim), WS)
    assert not (workspace.agent_workspaces_root() / "sess-path-0001" / "repo").exists()


def test_a_session_clones_the_providers_url_not_the_stored_string(tmp_path, no_credentials,
                                                                  monkeypatch):
    calls: list[list[str]] = []

    def record(cmd, cwd, timeout=300, env_extra=None):
        calls.append(cmd)
        if "clone" in cmd:
            raise RuntimeError("stop after the clone command")
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    monkeypatch.setattr(workspace, "_run", record)
    with pytest.raises(RuntimeError, match="stop after"):
        workspace.prepare_workspace("sess-url-0001", "workspace/data", WS)
    clone = next(c for c in calls if "clone" in c)
    assert clone[-3:-1] == ["--", "https://bitbucket.org/workspace/data.git"], clone
    assert "protocol.file.allow=never" in clone


def test_no_clone_reads_a_local_path_even_if_one_reaches_git(tmp_path):
    victim = _victim_repo(tmp_path)
    dest = tmp_path / "session" / "repo"
    with pytest.raises(RuntimeError):
        workspace._run(workspace._GIT_BASE + workspace._NO_LOCAL_REMOTE
                       + ["clone", "--depth", "50", "--", str(victim), str(dest)],
                       cwd=tmp_path)
    assert not (dest / "SECRET_SOURCE.py").exists()
