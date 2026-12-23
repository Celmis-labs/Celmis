# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Tracker webhooks reach the factory's decision (src/ee/factory/tracker_webhooks.py).

GitHub and GitLab issue events arrive through the review receiver and are
decided against the workspace's connection, in the repository the issue
lives in; Jira and Linear deliver to the factory's own route, signed with the
connection's secret. A forged delivery is refused, one for a workspace with
no connection is not found, and one that could not be decided is answered
503 so the tracker retries.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
from pathlib import Path

import pytest

from src.ee.factory import tracker_connections, tracker_webhooks, triggers, winddown
from src.factory.trackers import TrackerSource
from tests.ee.test_a_tracker_trigger_starts_one_task import (
    ALICE,
    GH_BOT,
    github,
    jira_issue,
    link,
    tracker_tasks,
)
from tests.factory.jira_fake import BOT, CLOUD, MEMBER, SECRET, TOKEN, FakeJira, cloud_user
from tests.factory.tracker_support import GITHUB_SECRET, delivery

JIRA = Path(__file__).resolve().parents[1] / "fixtures" / "trackers" / "jira" / "cloud"


@pytest.fixture(autouse=True)
def _no_licence_ending(monkeypatch):
    monkeypatch.setattr(winddown, "_ENDING", None)


@pytest.fixture(autouse=True)
def _sites_resolve(monkeypatch):
    """A Jira site is resolved when it is saved; the test's sites are not real."""
    from src.sync import jira_instance

    monkeypatch.setattr(jira_instance, "check_addresses", lambda host, port: ("203.0.113.7",))


@pytest.fixture
async def w(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch) as world:
        yield world


def _through(monkeypatch, http) -> None:
    """Every adapter the module builds talks to ``http`` (a fake tracker)."""
    monkeypatch.setattr(tracker_connections, "adapter_for",
                        functools.partial(tracker_connections.adapter_for, http=http))


def _github_connection(w) -> None:
    tracker_connections.save("wsid-a", "github_issue", {
        "bot_account_id": GH_BOT, "bot_name": "celmis-bot"}, by=w.uid("owner_a"))


def _jira_connection(w, secret: str = SECRET) -> None:
    tracker_connections.save("wsid-a", "jira_cloud", {
        "base_url": CLOUD.base_url, "bot_account_id": BOT, "email": "bot@example.test",
        "token": TOKEN, "webhook_secret": secret, "repo_slugs": ["github_aco-app"]},
        by=w.uid("owner_a"))


def _jira(name: str) -> tuple[dict[str, str], bytes]:
    return (json.loads((JIRA / f"{name}.headers.json").read_text()),
            (JIRA / f"{name}.json").read_bytes())


async def test_a_github_issue_label_through_the_review_receiver_makes_a_task(w, monkeypatch):
    from tests.ee.factory_support import add_repo

    add_repo(w, "github_acme-storefront", "acme/storefront")
    _github_connection(w)
    link(w, "owner_a", TrackerSource.GITHUB_ISSUE, "github.com", ALICE)
    _through(monkeypatch, github()._http)
    headers, body = delivery("github", "issue_labelled")
    tracker_webhooks.on_git_issue(w.app, "github", "wsid-a", headers, body, GITHUB_SECRET)
    [task] = tracker_tasks(w)
    assert task.repo_slugs == ["github_acme-storefront"]
    assert task.accountable_user_id == w.uid("owner_a")


async def test_an_issue_in_a_repository_the_workspace_does_not_have_starts_nothing(
        w, monkeypatch):
    _github_connection(w)
    link(w, "owner_a", TrackerSource.GITHUB_ISSUE, "github.com", ALICE)
    _through(monkeypatch, github()._http)
    headers, body = delivery("github", "issue_labelled")
    tracker_webhooks.on_git_issue(w.app, "github", "wsid-a", headers, body, GITHUB_SECRET)
    assert tracker_tasks(w) == []


async def test_a_workspace_without_a_github_connection_takes_no_issue(w, monkeypatch):
    link(w, "owner_a", TrackerSource.GITHUB_ISSUE, "github.com", ALICE)
    headers, body = delivery("github", "issue_labelled")
    tracker_webhooks.on_git_issue(w.app, "github", "wsid-a", headers, body, GITHUB_SECRET)
    assert tracker_tasks(w) == []


async def test_a_jira_assignment_delivered_to_the_factory_route_makes_one_task(w, monkeypatch):
    _jira_connection(w)
    link(w, "editor_a", TrackerSource.JIRA_CLOUD, CLOUD.host, MEMBER)
    fake = FakeJira("3")
    jira_issue(fake, assignee=cloud_user(BOT, "Celmis Bot"))
    _through(monkeypatch, fake.client())
    headers, body = _jira("assigned_to_bot")
    r = await w.client.post("/webhook/factory/jira_cloud/wsid-a", content=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "started"
    again = await w.client.post("/webhook/factory/jira_cloud/wsid-a", content=body,
                                headers={**headers, "X-Atlassian-Webhook-Retry": "1"})
    assert again.json()["reason"] == triggers.DUPLICATE
    [task] = tracker_tasks(w)
    assert (task.source, task.external_id, task.repo_slugs) == (
        "jira_cloud", "10042", ["github_aco-app"])


async def test_a_jira_delivery_signed_with_another_secret_is_refused(w, monkeypatch):
    _jira_connection(w, secret="another-secret-entirely")
    _through(monkeypatch, FakeJira("3").client())
    headers, body = _jira("assigned_to_bot")
    r = await w.client.post("/webhook/factory/jira_cloud/wsid-a", content=body, headers=headers)
    assert r.status_code == 401
    assert tracker_tasks(w) == []


async def test_no_connection_and_unknown_trackers_are_not_found(w):
    headers, body = _jira("assigned_to_bot")
    for path in ("/webhook/factory/jira_cloud/wsid-a", "/webhook/factory/github_issue/wsid-a",
                 "/webhook/factory/nothing/wsid-a"):
        r = await w.client.post(path, content=body, headers=headers)
        assert r.status_code == 404, path


async def test_a_delivery_the_tracker_could_not_answer_for_is_retried(w, monkeypatch):
    _jira_connection(w)
    link(w, "editor_a", TrackerSource.JIRA_CLOUD, CLOUD.host, MEMBER)
    fake = FakeJira("3")
    jira_issue(fake, assignee=cloud_user(BOT, "Celmis Bot"))
    fake.fail["/issue/10042"] = 500
    _through(monkeypatch, fake.client())
    headers, body = _jira("assigned_to_bot")
    r = await w.client.post("/webhook/factory/jira_cloud/wsid-a", content=body, headers=headers)
    assert r.status_code == 503
    fake.fail.clear()
    r = await w.client.post("/webhook/factory/jira_cloud/wsid-a", content=body, headers=headers)
    assert r.json()["status"] == "started"


async def test_a_linear_delivery_is_verified_with_the_connection_s_secret(w, monkeypatch):
    from tests.factory.tracker_support import LINEAR_SECRET

    tracker_connections.save("wsid-a", "linear", {
        "site": "org-wrong", "bot_account_id": "app-user", "token": "lin-token",
        "webhook_secret": LINEAR_SECRET}, by=w.uid("owner_a"))
    _through(monkeypatch, FakeJira("3").client())
    headers, body = delivery("linear", "issue_labelled")
    forged = {**headers, "Linear-Signature": hmac.new(b"x", body, hashlib.sha256).hexdigest()}
    r = await w.client.post("/webhook/factory/linear/wsid-a", content=body, headers=forged)
    assert r.status_code == 401
