"""A repository the provider did not call private reads no Jira task.

The automatic review refused to read a task for a public repository only when
the pull request said so (`repo_private is False`). Only the GitHub provider
filled that in: a GitLab or Bitbucket merge request came with `None`, so an
outsider's merge request on a public project whose title named `SEC-42` made
the review read that issue from any project of the Jira site (an empty
`task_project_keys` limits nothing) and post its summary in the public
comment.

Now `None` counts as public, and both providers say what they know: GitLab
from the project's `visibility` (only `private` is private: an `internal`
project is open to every account of the instance), Bitbucket from the
repository's `is_private`. A lookup that fails leaves `None`, which refuses.
"""

from __future__ import annotations

import httpx
import pytest

from src.review.models import Hunk, PullRequest
from src.review.providers.bitbucket import BitbucketPRProvider
from src.review.providers.gitlab import GitLabPRProvider
from src.review.task_context import service
from tests.review import jira_fakes
from tests.review.jira_fakes import FakeJira, issue
from tests.review.test_providers import SAMPLE_DIFF, _patch_client


def _pr(private: bool | None) -> PullRequest:
    return PullRequest(
        provider="gitlab",
        repo="acme/shop",
        number=31,
        title="SEC-42 tidy",
        description="",
        author="stranger",
        base_ref="main",
        base_sha="x",
        head_ref="feat",
        head_sha="abcdef1234567890",
        state="opened",
        repo_private=private,
        hunks=[
            Hunk(
                file_path="a.py",
                old_file_path="a.py",
                old_start=1,
                old_count=1,
                new_start=1,
                new_count=1,
                content="@@ -1 +1 @@\n+x = 1\n",
            )
        ],
        raw_diff="diff --git a/a.py b/a.py\n@@ -1 +1 @@\n+x = 1\n",
    )


@pytest.fixture
def site(monkeypatch, tmp_path):
    fake = FakeJira()
    fake.issues["SEC-42"] = issue("SEC-42", summary="Unpatched RCE in billing")
    fake.projects.append({"key": "SEC", "name": "Security"})
    jira_fakes.install(monkeypatch, tmp_path, fake)
    return fake


def test_a_pull_request_that_does_not_say_whether_its_repository_is_private_reads_no_task(site):
    task = service.resolve_task_context(
        _pr(None), workspace_id="ws-a", user_id="u", policy={"enabled": True}
    )
    assert task.status == "disabled"
    assert "task_project_keys" in task.note
    assert site.count("/issue/") == 0


def test_a_private_repository_still_reads_its_task(site):
    task = service.resolve_task_context(
        _pr(True), workspace_id="ws-a", user_id="u", policy={"enabled": True}
    )
    assert task.status != "disabled"
    assert site.count("/issue/SEC-42") >= 1


def test_an_admins_project_list_lets_an_unknown_repository_read_its_tasks(site):
    task = service.resolve_task_context(
        _pr(None),
        workspace_id="ws-a",
        user_id="u",
        policy={"enabled": True, "task_project_keys": ["SEC"]},
    )
    assert task.status != "disabled"


# ─── GitLab ───────────────────────────────────────────────────────────

_GITLAB_MR = {
    "title": "SEC-42 tidy",
    "description": "",
    "author": {"username": "stranger"},
    "source_branch": "feat",
    "target_branch": "main",
    "state": "opened",
    "diff_refs": {"base_sha": "b", "head_sha": "h"},
}


def _gitlab(project: httpx.Response) -> tuple[PullRequest, list[str]]:
    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.raw_path.decode()
        asked.append(path)
        if path.endswith("/raw_diffs"):
            return httpx.Response(200, text=SAMPLE_DIFF)
        if "/merge_requests/" in path:
            return httpx.Response(200, json=_GITLAB_MR)
        return project

    provider = GitLabPRProvider(token="fake")
    _patch_client(provider, httpx.MockTransport(handler))
    try:
        return provider.fetch_pull_request("group/shop", 5), asked
    finally:
        provider.close()


@pytest.mark.parametrize(
    "visibility, private",
    [("private", True), ("internal", False), ("public", False), ("secret", None)],
)
def test_a_gitlab_merge_request_says_whether_its_project_is_private(visibility, private):
    pr, asked = _gitlab(httpx.Response(200, json={"visibility": visibility}))
    assert pr.repo_private is private
    assert "/api/v4/projects/group%2Fshop" in asked


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404, json={"message": "404 Project Not Found"}),
        httpx.Response(200, json={}),
        httpx.Response(200, text="not json"),
    ],
)
def test_a_gitlab_project_whose_visibility_cannot_be_read_is_not_called_private(answer):
    pr, _ = _gitlab(answer)
    assert pr.repo_private is None
    assert pr.title == "SEC-42 tidy", "the review itself goes on"


# ─── Bitbucket ────────────────────────────────────────────────────────


def _bitbucket(
    destination_repo: dict | None,
    repo: httpx.Response,
) -> tuple[PullRequest, list[str]]:
    meta = {
        "title": "SEC-42 tidy",
        "description": "",
        "author": {"nickname": "stranger"},
        "source": {"branch": {"name": "feat"}, "commit": {"hash": "h"}},
        "destination": {"branch": {"name": "main"}, "commit": {"hash": "b"}},
        "state": "OPEN",
        "links": {"html": {"href": "https://bitbucket.org/ws/r/pull-requests/3"}},
    }
    if destination_repo is not None:
        meta["destination"]["repository"] = destination_repo
    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        asked.append(path)
        if path.endswith("/pullrequests/3"):
            return httpx.Response(200, json=meta)
        if path.endswith("/diff"):
            return httpx.Response(200, text=SAMPLE_DIFF)
        if path.endswith("/repositories/ws/r"):
            return repo
        return httpx.Response(404)

    provider = BitbucketPRProvider(token="fake")
    _patch_client(provider, httpx.MockTransport(handler))
    try:
        return provider.fetch_pull_request("ws/r", 3), asked
    finally:
        provider.close()


@pytest.mark.parametrize("flag", [True, False])
def test_a_bitbucket_pull_request_says_whether_its_repository_is_private(flag):
    pr, asked = _bitbucket({"full_name": "ws/r"}, httpx.Response(200, json={"is_private": flag}))
    assert pr.repo_private is flag
    assert "/2.0/repositories/ws/r" in asked


def test_bitbucket_is_not_asked_again_when_the_pull_request_already_says():
    pr, asked = _bitbucket({"full_name": "ws/r", "is_private": False}, httpx.Response(500))
    assert pr.repo_private is False
    assert "/2.0/repositories/ws/r" not in asked


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(403, json={"error": {"message": "forbidden"}}),
        httpx.Response(200, json={"is_private": "yes"}),
        httpx.Response(200, text="not json"),
    ],
)
def test_a_bitbucket_repository_whose_privacy_cannot_be_read_is_not_called_private(answer):
    pr, _ = _bitbucket(None, answer)
    assert pr.repo_private is None
    assert pr.title == "SEC-42 tidy", "the review itself goes on"
