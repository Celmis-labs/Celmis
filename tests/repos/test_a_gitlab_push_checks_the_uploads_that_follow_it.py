"""A push to a followed GitLab project is looked at at once, not at the next hourly check.

GitLab's push hook was answered "ignored": the receiver read merge requests and comments
only. Now a branch push is an index trigger, as it is on GitHub and Bitbucket: the
registered project is checked for freshness, and every upload of the hook's workspace that
follows the project and branch is checked now. The check asks GitLab for the head itself;
the payload only says when to look.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.repos import upload_follow
from src.review.webhook import _extract_gitlab_push, build_webhook_app
from tests.repos.test_an_upload_follows_a_gitlab_project import PROJECT, gitlab  # noqa: F401
from tests.review.test_webhook import settings_with_secrets  # noqa: F401


def _push(ref="refs/heads/main", after="a" * 40, project=PROJECT, kind="push", default="main"):
    body: dict = {"object_kind": kind, "ref": ref, "after": after}
    if project:
        body["project"] = {"path_with_namespace": project, "default_branch": default,
                           "web_url": f"https://git.example.com/{project}"}
    return body


# ─── the payload ──────────────────────────────────────────────────────


def test_a_branch_push_is_ours():
    assert _extract_gitlab_push(_push()) == {
        "repo": PROJECT, "ref": "refs/heads/main", "after": "a" * 40, "default_branch": "main"}


@pytest.mark.parametrize("payload", [
    _push(ref="refs/tags/v1"),            # a tag moves no branch
    _push(after="0" * 40),                # a deleted branch has nothing to read
    _push(after=""),
    _push(project=None),
    _push(kind="merge_request"),
])
def test_what_is_not_a_branch_push_is_not(payload):
    assert _extract_gitlab_push(payload) is None


# ─── which uploads are checked ────────────────────────────────────────


@pytest.fixture
def follows(gitlab, monkeypatch):  # noqa: F811
    configs = [SimpleNamespace(repo_slug="main-follow", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="dev-follow", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="other-project", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="not-following", provider="upload", workspace_id="ws-a"),
               SimpleNamespace(repo_slug="other-ws", provider="upload", workspace_id="ws-b"),
               SimpleNamespace(repo_slug="a-clone", provider="gitlab", workspace_id="ws-a")]
    monkeypatch.setattr("src.api.auto_review.get_auto_review_store",
                        lambda: SimpleNamespace(list_all=lambda: configs))
    for slug, project, branch in (("main-follow", PROJECT, None), ("dev-follow", PROJECT, "dev"),
                                  ("other-project", "grp/other", None),
                                  ("other-ws", PROJECT, None), ("a-clone", PROJECT, None)):
        upload_follow.set_follow(slug, project=project, branch=branch, path="", user_id="u",
                                 set_by="x")
    seen: list[str] = []

    def fake_check(slug, *, workspace_id):
        seen.append(slug)
        if slug == "dev-follow":
            raise RuntimeError("boom")
        return {"state": "queued"}

    monkeypatch.setattr(upload_follow, "check", fake_check)
    return seen


def test_a_push_to_the_default_branch_checks_the_uploads_following_it(follows):
    got = upload_follow.on_push("ws-a", project=PROJECT.upper(), branch="main",
                                default_branch="main")
    assert got == ["main-follow"] and follows == ["main-follow"]


def test_a_push_to_a_named_branch_checks_the_uploads_following_that_branch(follows):
    # the check of dev-follow fails; the push still answers, and names none
    assert upload_follow.on_push("ws-a", project=PROJECT, branch="dev",
                                 default_branch="main") == []
    assert follows == ["dev-follow"]


def test_a_push_of_another_workspace_checks_none_of_these(follows):
    assert upload_follow.on_push("ws-c", project=PROJECT, branch="main",
                                 default_branch="main") == []
    assert follows == []


# ─── the route ────────────────────────────────────────────────────────


@pytest.fixture
def route(settings_with_secrets):  # noqa: F811
    with patch("src.review.webhook._dispatch_review", new_callable=AsyncMock) as review, \
         patch("src.review.webhook._dispatch_refresh", new_callable=AsyncMock) as refresh, \
         patch("src.review.webhook._dispatch_upload_follow", new_callable=AsyncMock) as follow, \
         patch("src.review.webhook._gitlab_instance_matches", return_value=True):
        yield TestClient(build_webhook_app(settings_with_secrets)), review, refresh, follow


def _post(client, payload, *, token="gitlab-token"):
    return client.post("/webhook/gitlab", content=json.dumps(payload).encode(), headers={
        "X-Gitlab-Token": token, "X-Gitlab-Event": "Push Hook",
        "Content-Type": "application/json"})


def test_a_push_refreshes_the_index_and_checks_the_followers_and_books_no_review(route):
    client, review, refresh, follow = route
    r = _post(client, _push())
    assert r.status_code == 202 and r.json()["repo"] == PROJECT
    refresh.assert_awaited_once()
    assert refresh.await_args.args == ("gitlab", PROJECT)
    follow.assert_awaited_once()
    assert follow.await_args.args[0]["ref"] == "refs/heads/main"
    assert "expected_workspace_id" in follow.await_args.kwargs
    review.assert_not_awaited()


def test_a_tag_push_is_answered_and_starts_nothing(route):
    client, review, refresh, follow = route
    r = _post(client, _push(ref="refs/tags/v1"))
    assert r.status_code == 200 and r.json()["status"] == "ignored"
    refresh.assert_not_awaited()
    follow.assert_not_awaited()


def test_a_push_with_a_wrong_token_is_refused(route):
    client, _review, refresh, follow = route
    assert _post(client, _push(), token="wrong").status_code == 401
    refresh.assert_not_awaited()
    follow.assert_not_awaited()


async def test_the_legacy_address_names_no_workspace_and_follows_nothing(monkeypatch):
    from src.review import webhook

    monkeypatch.setattr(upload_follow, "on_push", lambda *a, **kw: pytest.fail("checked"))
    await webhook._dispatch_upload_follow({"repo": PROJECT, "ref": "refs/heads/main"},
                                          expected_workspace_id=None)
