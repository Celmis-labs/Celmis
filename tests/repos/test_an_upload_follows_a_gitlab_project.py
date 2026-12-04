"""An uploaded repository that follows a GitLab project.

The head of the branch is looked at; only a moved head queues work; the job
downloads what the project holds at that commit (the one archive of the
folder, or the folder itself) and applies it as the next version through the
same path a manual upload takes. A commit is tried once unless GitLab could
not be reached. Every request goes to the connected instance with the token
in a header.
"""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import httpx
import pytest

from src.config import get_settings
from src.repos import upload, upload_follow, upload_versions
from src.repos.upload_follow import FollowError, choose_download, normalise_project
from src.sync import gitlab_instance as gi
from src.sync.gitlab_instance import METADATA_KEY
from tests.repos.test_a_new_version_replaces_the_content_and_keeps_the_identity import (
    NEW_ONLY,
    SLUG,
    V1,
    V2,
    _archive,
    _index_live,
)

BASE = "https://git.example.com/gitlab"
API = f"{BASE}/api/v4"
HOST = "git.example.com"
TOKEN = "glpat-FOLLOW-secret"
PROJECT = "grp/erp"
ENC = "grp%2Ferp"
HEAD1 = "a" * 40
HEAD2 = "b" * 40
CRED = SimpleNamespace(secret=TOKEN, metadata={METADATA_KEY: BASE}, user_id="ws:ws-a")


def _zip(files: dict[str, str], top: str = "export") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, text in files.items():
            zf.writestr(f"{top}/{rel}", text)
    return buf.getvalue()


class GitLab:
    """A mocked self-hosted GitLab holding one project."""

    def __init__(self):
        self.head = HEAD1
        self.tree = [{"type": "blob", "name": "README.md", "path": "README.md"},
                     {"type": "blob", "name": "export.zip", "path": "export.zip"}]
        self.files: dict[str, bytes] = {"export.zip": _zip(V2)}
        self.download_status = 200
        self.requests: list[httpx.Request] = []
        self.client_kwargs: list[dict] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.raw_path.decode().split("?", 1)[0]
        project = f"/api/v4/projects/{ENC}"
        if path.endswith(project):
            return httpx.Response(200, json={"default_branch": "main", "path_with_namespace": PROJECT,
                                             "web_url": f"{BASE}/{PROJECT}"})
        if path.endswith(f"{project}/repository/branches/main"):
            return httpx.Response(200, json={"name": "main", "commit": {"id": self.head}})
        if path.endswith(f"{project}/repository/tree"):
            return httpx.Response(200, json=self.tree)
        if "/repository/files/" in path and path.endswith("/raw"):
            if self.download_status != 200:
                return httpx.Response(self.download_status)
            name = path.split("/repository/files/", 1)[1][: -len("/raw")].replace("%2F", "/")
            assert request.url.params.get("ref") == self.head
            return httpx.Response(200, content=self.files[name])
        if path.endswith(f"{project}/repository/archive.zip"):
            return httpx.Response(200, content=_zip(V2, top=f"erp-main-{self.head}"))
        return httpx.Response(404, json={"message": "404 Not Found"})

    def build_client(self, **kw):
        self.client_kwargs.append(kw)
        return httpx.Client(transport=httpx.MockTransport(self.handle), headers=kw.get("headers"),
                            follow_redirects=kw.get("follow_redirects", False))


@pytest.fixture
def gitlab(tmp_path, monkeypatch):
    for name in ("GITLAB_ALLOWED_HOSTS", "GITLAB_HTTP_ALLOWED_HOSTS", "GITLAB_CA_BUNDLE",
                 "CELMIS_MAX_UPLOAD_BYTES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    get_settings.cache_clear()
    monkeypatch.setattr(gi, "_resolve", lambda host, port: ["93.184.216.34"])
    server = GitLab()
    monkeypatch.setattr("src.http.build_client", server.build_client)
    monkeypatch.setattr("src.credentials.resolve_git_credential", lambda *a, **kw: CRED)
    monkeypatch.setattr("src.security.audit.record_action", lambda **kw: None)
    yield server
    get_settings.cache_clear()


@pytest.fixture
def served(gitlab, tmp_path):
    """The upload at version 1, indexed, following the project."""
    first = _archive(tmp_path, "v1.zip", V1)
    upload.install_archive(first, "v1.zip", SLUG, uploaded_by="owner@acme.example")
    _index_live(SLUG)
    upload_follow.set_follow(SLUG, project=PROJECT, branch=None, path="", user_id="u1",
                             set_by="owner@acme.example")
    return gitlab


def _jobs():
    jobs: list[dict] = []

    def enqueue(**kw):
        if any(j["dedup_key"] == kw["dedup_key"] for j in jobs):
            return None
        jobs.append(kw)
        return {"id": len(jobs)}

    return jobs, enqueue


# ─── what a person types ──────────────────────────────────────────────


@pytest.mark.parametrize("typed", [
    "grp/erp", "gitlab:grp/erp", "/grp/erp/", "https://git.example.com/grp/erp",
    "https://git.example.com/grp/erp.git", "https://git.example.com/grp/erp/-/tree/main",
])
def test_a_project_can_be_named_by_path_or_address(typed):
    assert normalise_project(typed, HOST) == "grp/erp"


@pytest.mark.parametrize("typed", ["erp", "https://other.example.com/grp/erp", "grp/../erp", "grp/.x"])
def test_a_project_elsewhere_or_without_a_group_is_refused(typed):
    with pytest.raises(FollowError):
        normalise_project(typed, HOST)


# ─── what is downloaded ───────────────────────────────────────────────


def _gl():
    return upload_follow.GitLab(gi.instance_of(BASE), TOKEN)


def test_the_one_archive_of_the_folder_is_downloaded(gitlab):
    url, params, name = choose_download(_gl(), PROJECT, HEAD1, "")
    assert url == f"{API}/projects/{ENC}/repository/files/export.zip/raw"
    assert params == {"ref": HEAD1, "lfs": "true"} and name == "export.zip"


def test_a_folder_of_files_is_downloaded_as_the_repository_archive(gitlab):
    gitlab.tree = [{"type": "tree", "name": "Documents", "path": "Documents"},
                   {"type": "blob", "name": "Configuration.xml", "path": "Configuration.xml"}]
    url, params, name = choose_download(_gl(), PROJECT, HEAD1, "")
    assert url == f"{API}/projects/{ENC}/repository/archive.zip"
    assert params == {"sha": HEAD1} and name.endswith(".zip")
    _, params, _ = choose_download(_gl(), PROJECT, HEAD1, "src")
    assert params == {"sha": HEAD1, "path": "src"}


def test_a_named_archive_is_downloaded_and_two_unnamed_ones_are_refused(gitlab):
    url, _, name = choose_download(_gl(), PROJECT, HEAD1, "dumps/cfg.tar.gz")
    assert url.endswith("/repository/files/dumps%2Fcfg.tar.gz/raw") and name == "cfg.tar.gz"
    gitlab.tree = [{"type": "blob", "name": "a.zip", "path": "a.zip"},
                   {"type": "blob", "name": "b.zip", "path": "b.zip"}]
    with pytest.raises(FollowError, match="several archives"):
        choose_download(_gl(), PROJECT, HEAD1, "")


# ─── checking ─────────────────────────────────────────────────────────


def test_only_a_moved_head_queues_work(served):
    jobs, enqueue = _jobs()
    state = upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)
    assert state["state"] == "queued" and state["head"] == HEAD1
    assert [j["payload"]["commit"] for j in jobs] == [HEAD1]
    assert jobs[0]["kind"] == "upload_follow" and HEAD1 in jobs[0]["dedup_key"]

    upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)  # still queued
    assert len(jobs) == 1

    upload_follow._update(SLUG, applied_commit=HEAD1, state="done")
    state = upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)
    assert len(jobs) == 1 and state["state"] == "done" and state["last_checked_at"]

    served.head = HEAD2
    upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)
    assert [j["payload"]["commit"] for j in jobs] == [HEAD1, HEAD2]


def test_a_job_lost_to_a_restart_is_queued_again(served):
    # the state says running, but the queue has no job for that commit any more
    upload_follow._update(SLUG, head=HEAD1, state="running")
    jobs, enqueue = _jobs()
    state = upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)
    assert state["state"] == "queued" and [j["payload"]["commit"] for j in jobs] == [HEAD1]

    # while its job is still at work, the state stays running and nothing is added
    upload_follow._update(SLUG, state="running")
    state = upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=enqueue)
    assert state["state"] == "running" and len(jobs) == 1


def test_a_commit_met_by_another_update_is_tried_again(served):
    upload_follow._update(SLUG, head=HEAD1)
    with upload_versions._update_lock(SLUG):
        state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "failed" and state["applied_commit"] is None
    assert "tried again" in state["message"]
    assert len(upload_versions.read_versions(SLUG)) == 1

    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "done" and state["applied_commit"] == HEAD1


def test_a_check_without_a_connection_says_so(served, monkeypatch):
    monkeypatch.setattr("src.credentials.resolve_git_credential", lambda *a, **kw: None)
    state = upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=lambda **kw: None)
    assert state["state"] == "failed" and "no GitLab connection" in state["message"]


# ─── applying ─────────────────────────────────────────────────────────


def test_a_new_commit_becomes_the_next_version_and_the_follow_survives_the_swap(served):
    upload_follow._update(SLUG, head=HEAD1)
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "done", state["message"]
    assert state["applied_commit"] == HEAD1 and state["version"] == 2
    history = upload_versions.read_versions(SLUG)
    assert history[-1]["uploaded_by"] == f"gitlab:{PROJECT}@{HEAD1[:12]}"
    assert NEW_ONLY in (get_settings().repo_path(SLUG) / "app" / "main.py").read_text()
    # the state file lives in the data directory, which the swap replaced
    assert upload_follow.read_follow(SLUG)["project"] == PROJECT
    assert not list((get_settings().workspace_dir / "tmp").glob("*"))

    # the same commit again: nothing to do; a new commit with the same files: unchanged
    assert upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)["version"] == 2
    served.head = HEAD2
    upload_follow._update(SLUG, head=HEAD2)
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD2)
    assert state["state"] == "unchanged" and state["applied_commit"] == HEAD2
    assert len(upload_versions.read_versions(SLUG)) == 2


def test_an_older_commit_is_skipped_once_the_branch_moved_on(served):
    upload_follow._update(SLUG, head=HEAD2)
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["applied_commit"] is None and len(upload_versions.read_versions(SLUG)) == 1


def test_an_unreachable_download_is_tried_again_a_missing_one_is_not(served):
    upload_follow._update(SLUG, head=HEAD1)
    served.download_status = 503
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "failed" and state["applied_commit"] is None
    served.download_status = 404
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "failed" and state["applied_commit"] == HEAD1


def test_an_archive_over_the_limit_is_refused_for_that_commit(served, monkeypatch):
    monkeypatch.setenv("CELMIS_MAX_UPLOAD_BYTES", "10")
    upload_follow._update(SLUG, head=HEAD1)
    state = upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert state["state"] == "failed" and state["applied_commit"] == HEAD1
    assert len(upload_versions.read_versions(SLUG)) == 1
    assert not list((get_settings().workspace_dir / "tmp").glob("*"))


def test_every_request_goes_to_the_instance_with_the_token_in_a_header(served):
    upload_follow._update(SLUG, head=HEAD1)
    upload_follow.check(SLUG, workspace_id="ws-a", enqueue_job=lambda **kw: {"id": 1})
    upload_follow.apply_commit(SLUG, workspace_id="ws-a", commit=HEAD1)
    assert served.requests
    for r in served.requests:
        assert str(r.url).startswith(API + "/") and TOKEN not in str(r.url)
        assert r.headers.get("PRIVATE-TOKEN") == TOKEN
    for kw in served.client_kwargs:
        assert kw.get("extra_allowed_hosts") == (HOST,)


def test_removing_the_follow_keeps_the_versions(served):
    assert upload_follow.remove_follow(SLUG) is True
    assert upload_follow.read_follow(SLUG) is None
    assert upload_follow.check(SLUG, workspace_id="ws-a") is None
    assert upload_follow.remove_follow(SLUG) is False
    assert len(upload_versions.read_versions(SLUG)) == 1


# ─── the schedule ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_tick_checks_only_uploads_that_follow(gitlab, monkeypatch):
    configs = [SimpleNamespace(repo_slug="followed", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="plain", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="git", provider="bitbucket", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="broken", provider="upload", workspace_id="ws-b")]
    monkeypatch.setattr("src.api.auto_review.get_auto_review_store",
                        lambda: SimpleNamespace(list_all=lambda: configs))
    for slug in ("followed", "broken", "git"):
        upload_follow.set_follow(slug, project=PROJECT, branch=None, path="", user_id="u", set_by="x")
    seen = []

    def fake_check(slug, *, workspace_id):
        seen.append((slug, workspace_id))
        if slug == "broken":
            raise RuntimeError("boom")
        return {"state": "queued"}

    monkeypatch.setattr(upload_follow, "check", fake_check)
    counts = await upload_follow.tick_once()
    assert seen == [("followed", "ws-a"), ("broken", "ws-b")]
    assert counts == {"checked": 2, "queued": 1, "failed": 1}


def test_a_zero_interval_starts_nothing(monkeypatch):
    monkeypatch.setenv("CELMIS_UPLOAD_FOLLOW_MINUTES", "0")
    upload_follow.stop_upload_follow()
    upload_follow.start_upload_follow()
    assert upload_follow._TASK is None
    monkeypatch.setenv("CELMIS_UPLOAD_FOLLOW_MINUTES", "soon")
    assert upload_follow._minutes() == 60.0


def test_the_state_file_is_plain_json(served):
    raw = json.loads((get_settings().repo_data_path(SLUG) / "follow.json").read_text())
    assert raw["project"] == PROJECT and raw["state"] == "idle" and "token" not in json.dumps(raw).lower()
