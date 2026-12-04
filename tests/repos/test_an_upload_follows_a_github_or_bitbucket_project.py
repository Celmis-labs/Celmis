"""An uploaded repository can follow a project on GitHub or Bitbucket, not only GitLab.

The same rules as on GitLab: the head of the branch is looked at, a moved head
is downloaded and applied as the next version. What differs is how each
provider serves a commit: GitHub's raw file endpoint answers a Git LFS file with
its pointer, so the file is read from GitHub's media host; neither GitHub nor
Bitbucket archives one folder, so the folder is cut out of the whole
repository's archive. Bitbucket's API serves no LFS content: an LFS pointer is
refused for its commit, with a reason. A push hook from either provider checks
the uploads that follow the project, under the workspace the hook was verified
against.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import tarfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from src.config import get_settings
from src.repos import upload, upload_follow, upload_versions
from src.repos.upload_follow import FollowError, normalise_project
from src.review.webhook import build_webhook_app
from tests.repos.test_a_new_version_replaces_the_content_and_keeps_the_identity import (
    NEW_ONLY,
    SLUG,
    V1,
    V2,
    _archive,
    _index_live,
)
from tests.repos.test_an_upload_follows_a_gitlab_project import _zip
from tests.review.test_webhook import settings_with_secrets  # noqa: F401

HEAD = "c" * 40
GH, BB = "acme/erp", "team/erp"
POINTER = b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 123\n"


def _tar(files: dict[str, str], top: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        folder = tarfile.TarInfo(top)
        folder.type = tarfile.DIRTYPE
        tf.addfile(folder)
        for rel, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


#: The whole repository at HEAD: the export in a folder, and things beside it.
REPO = {**{f"export/{k}": v for k, v in V2.items()},
        "README.md": "# erp\n", "other/outside.txt": "not part of the export\n"}


class Providers:
    """github.com (with codeload and the LFS media host) and bitbucket.org."""

    def __init__(self) -> None:
        self.lfs = False
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        file = _zip(V2) if not self.lfs else POINTER
        if host == "api.github.com":
            repo = f"/repos/{GH}"
            if path == repo:
                return httpx.Response(200, json={"full_name": GH, "default_branch": "main",
                                                 "html_url": f"https://github.com/{GH}"})
            if path == f"{repo}/branches/main":
                return httpx.Response(200, json={"commit": {"sha": HEAD}})
            if path == f"{repo}/contents/":
                return httpx.Response(200, json=[
                    {"type": "file", "name": "README.md", "path": "README.md"},
                    {"type": "file", "name": "export.zip", "path": "export.zip"}])
            if path == f"{repo}/contents/export":
                return httpx.Response(200, json=[{"type": "dir", "name": "app", "path": "export/app"}])
            if path == f"{repo}/contents/export.zip":
                assert request.headers["accept"] == "application/vnd.github.raw"
                return httpx.Response(200, content=file)
            if path == f"{repo}/tarball/{HEAD}":
                return httpx.Response(302, headers={
                    "Location": f"https://codeload.github.com/{GH}/legacy.tar.gz/{HEAD}"})
        if host == "codeload.github.com":
            return httpx.Response(200, content=_tar(REPO, f"acme-erp-{HEAD[:7]}"))
        if host == "media.githubusercontent.com" and path == f"/media/{GH}/{HEAD}/export.zip":
            return httpx.Response(200, content=_zip(V2))
        if host == "api.bitbucket.org":
            repo = f"/2.0/repositories/{BB}"
            if path == repo:
                return httpx.Response(200, json={"full_name": BB, "mainbranch": {"name": "main"},
                                                 "links": {"html": {"href": f"https://bitbucket.org/{BB}"}}})
            if path == f"{repo}/refs/branches/main":
                return httpx.Response(200, json={"target": {"hash": HEAD}})
            if path == f"{repo}/src/{HEAD}/":
                return httpx.Response(200, json={"values": [
                    {"type": "commit_file", "path": "export.zip"},
                    {"type": "commit_file", "path": "README.md"}]})
            if path == f"{repo}/src/{HEAD}/export/":
                return httpx.Response(200, json={"values": [
                    {"type": "commit_directory", "path": "export/app"}]})
            if path == f"{repo}/src/{HEAD}/export.zip":
                return httpx.Response(200, content=file)
        if host == "bitbucket.org" and path == f"/{BB}/get/{HEAD}.tar.gz":
            return httpx.Response(200, content=_tar(REPO, f"team-erp-{HEAD[:12]}"))
        return httpx.Response(404, json={"message": "Not Found"})

    def build_client(self, **kw):
        return httpx.Client(transport=httpx.MockTransport(self.handle), headers=kw.get("headers"),
                            auth=kw.get("auth"), follow_redirects=kw.get("follow_redirects", False))

    def to(self, host: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host]


CREDS = {
    "github": SimpleNamespace(secret="ghp-FOLLOW-secret", metadata={}),
    "bitbucket": SimpleNamespace(secret="bb-FOLLOW-secret",
                                 metadata={"atlassian_email": "bot@acme.example"}),
}


@pytest.fixture
def providers(tmp_path, monkeypatch):
    monkeypatch.delenv("CELMIS_MAX_UPLOAD_BYTES", raising=False)
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    get_settings.cache_clear()
    server = Providers()
    monkeypatch.setattr("src.http.build_client", server.build_client)
    monkeypatch.setattr("src.credentials.resolve_git_credential",
                        lambda provider, **kw: CREDS.get(provider))
    monkeypatch.setattr("src.security.audit.record_action", lambda **kw: None)
    first = _archive(tmp_path, "v1.zip", V1)
    upload.install_archive(first, "v1.zip", SLUG, uploaded_by="owner@acme.example")
    _index_live(SLUG)
    yield server
    get_settings.cache_clear()


def _follow(provider: str, project: str, path: str = "") -> dict:
    upload_follow.set_follow(SLUG, provider=provider, project=project, branch=None, path=path,
                             user_id="u1", set_by="owner@acme.example")
    upload_follow._update(SLUG, head=HEAD)
    return upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD)


def _applied() -> str:
    return (get_settings().repo_path(SLUG) / "app" / "main.py").read_text()


# ─── what a person types ──────────────────────────────────────────────


@pytest.mark.parametrize(("provider", "host", "typed"), [
    ("github", "github.com", "acme/erp"),
    ("github", "github.com", "github:acme/erp"),
    ("github", "github.com", "https://github.com/acme/erp.git"),
    ("github", "github.com", "https://www.github.com/acme/erp/tree/main/export"),
    ("bitbucket", "bitbucket.org", "https://bitbucket.org/acme/erp/src/main/"),
    ("bitbucket", "bitbucket.org", "bitbucket:acme/erp"),
])
def test_a_repository_is_named_by_owner_and_name_or_its_address(provider, host, typed):
    assert normalise_project(typed, host, provider) == "acme/erp"


@pytest.mark.parametrize(("provider", "host", "typed"), [
    ("github", "github.com", "https://gitlab.com/acme/erp"),
    ("github", "github.com", "erp"),
    ("bitbucket", "bitbucket.org", "https://github.com/acme/erp"),
])
def test_a_repository_elsewhere_or_without_an_owner_is_refused(provider, host, typed):
    with pytest.raises(FollowError):
        normalise_project(typed, host, provider)


# ─── GitHub ───────────────────────────────────────────────────────────


def test_the_one_archive_on_github_becomes_the_next_version(providers):
    state = _follow("github", GH)
    assert state["state"] == "done", state["message"]
    assert NEW_ONLY in _applied()
    assert upload_versions.read_versions(SLUG)[-1]["uploaded_by"] == f"github:{GH}@{HEAD[:12]}"
    assert all(r.headers["authorization"] == "Bearer ghp-FOLLOW-secret"
               for r in providers.to("api.github.com"))


def test_an_lfs_file_on_github_is_read_from_the_media_host(providers):
    providers.lfs = True
    state = _follow("github", GH)
    assert state["state"] == "done", state["message"]
    assert NEW_ONLY in _applied()
    assert providers.to("media.githubusercontent.com")


def test_a_folder_on_github_is_cut_out_of_the_repository_archive(providers):
    state = _follow("github", GH, path="export")
    assert state["state"] == "done", state["message"]
    assert NEW_ONLY in _applied()
    assert not (get_settings().repo_path(SLUG) / "other").exists()
    # the token stays with GitHub's API: httpx drops it on the redirect to codeload
    assert providers.to("codeload.github.com")
    assert all("authorization" not in r.headers for r in providers.to("codeload.github.com"))
    assert not list((get_settings().workspace_dir / "tmp").glob("*"))


def test_a_folder_the_commit_does_not_hold_is_refused_for_that_commit(providers):
    upload_follow.set_follow(SLUG, provider="github", project=GH, branch=None, path="nowhere",
                             user_id="u1", set_by="x")
    upload_follow._update(SLUG, head=HEAD)
    with patch.object(upload_follow.GitHub, "tree", lambda *a: []):
        state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD)
    assert state["state"] == "failed" and "no folder nowhere" in state["message"]
    assert state["applied_commit"] == HEAD


# ─── Bitbucket ────────────────────────────────────────────────────────


def test_a_folder_on_bitbucket_is_cut_out_of_the_repository_archive(providers):
    state = _follow("bitbucket", BB, path="export")
    assert state["state"] == "done", state["message"]
    assert NEW_ONLY in _applied()
    assert upload_versions.read_versions(SLUG)[-1]["uploaded_by"] == f"bitbucket:{BB}@{HEAD[:12]}"
    # an API token goes with its Atlassian e-mail, as basic auth
    assert all(r.headers["authorization"].startswith("Basic ")
               for r in providers.to("api.bitbucket.org") + providers.to("bitbucket.org"))


def test_an_access_token_without_an_email_goes_as_a_bearer(providers, monkeypatch):
    monkeypatch.setitem(CREDS, "bitbucket", SimpleNamespace(secret="bb-access", metadata={}))
    assert _follow("bitbucket", BB)["state"] == "done"
    assert all(r.headers["authorization"] == "Bearer bb-access"
               for r in providers.to("api.bitbucket.org"))


def test_an_lfs_pointer_from_bitbucket_is_refused_with_the_reason(providers):
    providers.lfs = True
    state = _follow("bitbucket", BB)
    assert state["state"] == "failed" and "Git LFS" in state["message"]
    assert state["applied_commit"] == HEAD  # not downloaded again until the branch moves
    assert len(upload_versions.read_versions(SLUG)) == 1


# ─── connections, checks, pushes ──────────────────────────────────────


def test_the_dialog_learns_which_providers_are_connected(providers):
    got = {c["provider"]: c for c in upload_follow.connections("ws-a", "u1")}
    assert got["gitlab"]["connected"] is False
    assert got["github"] == {"provider": "github", "connected": True, "host": "github.com"}
    assert got["bitbucket"]["host"] == "bitbucket.org"


def test_a_check_reads_the_head_from_the_followed_provider(providers):
    upload_follow.set_follow(SLUG, provider="bitbucket", project=BB, branch=None, path="",
                             user_id="u1", set_by="x")
    jobs: list[dict] = []
    state = upload_follow.check(SLUG, workspace_id="ws-a",
                                enqueue_job=lambda **kw: jobs.append(kw) or {"id": 1})
    assert state["state"] == "queued" and state["head"] == HEAD
    assert jobs[0]["payload"]["commit"] == HEAD


def test_a_state_written_before_the_choice_follows_gitlab(providers):
    upload_follow.set_follow(SLUG, project="grp/erp", branch=None, path="", user_id="u1",
                             set_by="x")
    data = json.loads(upload_follow._file(SLUG).read_text())
    data.pop("provider")
    upload_follow._file(SLUG).write_text(json.dumps(data))
    assert upload_follow.provider_of(upload_follow.read_follow(SLUG)) == "gitlab"
    state = upload_follow.check(SLUG, workspace_id="ws-a")
    assert state["state"] == "failed" and "no GitLab connection" in state["message"]


def test_a_push_checks_only_the_uploads_that_follow_that_provider(providers, monkeypatch):
    monkeypatch.setattr("src.api.auto_review.get_auto_review_store", lambda: SimpleNamespace(
        list_all=lambda: [SimpleNamespace(repo_slug=SLUG, provider="upload", workspace_id="ws-a")]))
    upload_follow.set_follow(SLUG, provider="github", project=GH, branch=None, path="",
                             user_id="u1", set_by="x")
    seen: list[str] = []
    monkeypatch.setattr(upload_follow, "check", lambda slug, **kw: seen.append(slug))
    assert upload_follow.on_push("ws-a", project=GH, branch="main", default_branch="main",
                                 provider="gitlab") == []
    # Bitbucket's hook names no default branch: the check decides
    assert upload_follow.on_push("ws-a", project=GH, branch="main", default_branch=None,
                                 provider="github") == [SLUG]
    assert seen == [SLUG]


# ─── the hooks ────────────────────────────────────────────────────────


@pytest.fixture
def route(settings_with_secrets):  # noqa: F811
    with patch("src.review.webhook._dispatch_review", new_callable=AsyncMock), \
         patch("src.review.webhook._dispatch_refresh", new_callable=AsyncMock), \
         patch("src.review.webhook._dispatch_issue_recheck", new_callable=AsyncMock), \
         patch("src.review.webhook._dispatch_upload_follow", new_callable=AsyncMock) as follow:
        yield TestClient(build_webhook_app(settings_with_secrets)), follow


def _signed(secret: bytes, body: bytes) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def test_a_github_push_checks_the_uploads_that_follow_it(route):
    client, follow = route
    body = json.dumps({"ref": "refs/heads/main", "after": HEAD,
                       "repository": {"full_name": GH, "default_branch": "main"}}).encode()
    r = client.post("/webhook/github", content=body, headers={
        "X-Hub-Signature-256": _signed(b"github-secret", body), "X-GitHub-Event": "push",
        "X-GitHub-Delivery": "d-1", "Content-Type": "application/json"})
    assert r.status_code == 202
    info = follow.await_args.args[0]
    assert info["provider"] == "github" and info["repo"] == GH and info["default_branch"] == "main"
    assert "expected_workspace_id" in follow.await_args.kwargs


def test_a_bitbucket_push_checks_the_uploads_that_follow_it(route):
    client, follow = route
    body = json.dumps({"repository": {"full_name": BB}, "push": {"changes": [
        {"new": {"type": "branch", "name": "main", "target": {"hash": HEAD}}}]}}).encode()
    r = client.post("/webhook/bitbucket", content=body, headers={
        "X-Hub-Signature": _signed(b"bb-secret", body), "X-Event-Key": "repo:push",
        "X-Request-UUID": "uuid-push", "Content-Type": "application/json"})
    assert r.status_code == 202
    info = follow.await_args.args[0]
    assert info["provider"] == "bitbucket" and info["ref"] == "refs/heads/main"
