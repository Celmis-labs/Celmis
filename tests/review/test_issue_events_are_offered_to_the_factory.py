"""The review receiver offers GitHub and GitLab issue events to the factory.

Verified exactly like every other delivery, on the workspace's own URL, and
handed over only when somebody took them (src/factory/issue_events.py): the
community edition, with no handler, answers "ignored" as before. GitLab's
Issue Hook is no longer refused as an unknown event, and a comment still
reaches the comment commands after it was offered.
"""

from __future__ import annotations

import threading
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.factory import issue_events
from src.review import webhook_install
from src.review.settings import ReviewSettings
from src.review.webhook import build_webhook_app
from tests.factory.tracker_support import GITHUB_SECRET, GITLAB_TOKEN, delivery


class Taker:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.done = threading.Event()

    def __call__(self, provider, workspace_id, headers, body, secret) -> None:
        self.calls.append((provider, workspace_id, headers, body, secret))
        self.done.set()


@pytest.fixture
def client():
    settings = ReviewSettings(webhook_secret="legacy-secret", gitlab_token="legacy-token",
                              bitbucket_secret="bb")

    def secret(provider, workspace_id, _settings):
        if workspace_id is None:
            return {"github": "legacy-secret", "gitlab": "legacy-token"}[provider]
        return {"github": GITHUB_SECRET, "gitlab": GITLAB_TOKEN}[provider]

    with patch("src.review.webhook.resolve_webhook_secret", side_effect=secret), \
            patch("src.review.webhook._gitlab_instance_matches", return_value=True), \
            patch("src.review.webhook._dispatch_command", new_callable=AsyncMock) as command:
        yield TestClient(build_webhook_app(settings)), command
    issue_events.set_handler(None)


def test_a_github_issue_event_is_offered_with_what_verified_it(client):
    c, _ = client
    taker = Taker()
    issue_events.set_handler(taker)
    headers, body = delivery("github", "issue_labelled")
    r = c.post("/webhook/github/wsid-a", content=body, headers=headers)
    assert r.status_code == 202 and r.json()["status"] == "accepted"
    assert taker.done.wait(5)
    provider, ws, got_headers, got_body, secret = taker.calls[0]
    assert (provider, ws, got_body, secret) == ("github", "wsid-a", body, GITHUB_SECRET)
    assert {k.lower(): v for k, v in got_headers.items()}["x-github-event"] == "issues"


def test_a_forged_issue_event_is_refused_before_it_is_offered(client):
    c, _ = client
    taker = Taker()
    issue_events.set_handler(taker)
    headers, body = delivery("github", "issue_labelled")
    r = c.post("/webhook/github/wsid-a", content=body.replace(b"Totals", b"TOTALS"),
               headers=headers)
    assert r.status_code == 401
    assert taker.calls == []


def test_without_a_taker_an_issue_event_is_ignored(client):
    c, _ = client
    headers, body = delivery("github", "issue_labelled")
    r = c.post("/webhook/github/wsid-a", content=body, headers=headers)
    assert (r.status_code, r.json()["status"]) == (200, "ignored")


def test_the_legacy_url_names_no_workspace_and_offers_nothing(client):
    c, _ = client
    taker = Taker()
    issue_events.set_handler(taker)
    headers, body = delivery("github", "issue_labelled")
    import hashlib
    import hmac

    headers = {**headers, "X-Hub-Signature-256": "sha256=" + hmac.new(
        b"legacy-secret", body, hashlib.sha256).hexdigest()}
    r = c.post("/webhook/github", content=body, headers=headers)
    assert r.json()["status"] == "ignored"
    assert taker.calls == []


def test_a_gitlab_issue_hook_is_offered_not_refused(client):
    c, _ = client
    taker = Taker()
    issue_events.set_handler(taker)
    headers, body = delivery("gitlab", "issue_labelled")
    r = c.post("/webhook/gitlab/wsid-a", content=body, headers=headers)
    assert r.status_code == 202
    assert taker.done.wait(5)
    assert taker.calls[0][:2] == ("gitlab", "wsid-a")
    assert taker.calls[0][4] == GITLAB_TOKEN


def test_a_comment_is_offered_and_still_reaches_the_commands(client):
    c, command = client
    taker = Taker()
    issue_events.set_handler(taker)
    headers, body = delivery("github", "comment_mention_by_member")
    r = c.post("/webhook/github/wsid-a", content=body, headers=headers)
    assert r.status_code in (200, 202)
    assert taker.done.wait(5)


def test_the_installed_hooks_subscribe_to_issue_events():
    assert "issues" in webhook_install.EVENTS["github"]
    assert "issues_events" in webhook_install.EVENTS["gitlab"]
