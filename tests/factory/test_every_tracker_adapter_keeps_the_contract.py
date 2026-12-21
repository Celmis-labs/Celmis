"""The promises of src/factory/trackers.py, checked on every adapter at once:
it is a TrackerAdapter, verify_webhook never calls the tracker, a refused
delivery never quotes the body, and the bot's own events are flagged."""

from __future__ import annotations

import pytest

from src.factory.issues_github import GitHubIssueAdapter
from src.factory.issues_gitlab import GitLabIssueAdapter
from src.factory.linear import LinearAdapter
from src.factory.trackers import TrackerAdapter, WebhookRejected
from tests.factory.tracker_support import (
    FIXTURES,
    GITHUB_SECRET,
    GITLAB_TOKEN,
    LINEAR_NOW,
    LINEAR_SECRET,
    delivery,
    refusing_client,
)


def _linear():
    return LinearAdapter(http=refusing_client(), webhook_secret=LINEAR_SECRET,
                         bot_account_id="b0700000-0000-4000-8000-000000000001",
                         organization_id="0a6a0000-0000-4000-8000-000000000000",
                         mention_handle="celmis", clock=lambda: LINEAR_NOW)


def _github():
    return GitHubIssueAdapter(http=refusing_client(), webhook_secret=GITHUB_SECRET,
                              bot_account_id="9000001", bot_login="celmis-bot")


def _gitlab():
    return GitLabIssueAdapter(http=refusing_client(), webhook_secret=GITLAB_TOKEN,
                              bot_account_id="4001", bot_username="celmis-bot",
                              api_base="https://gitlab.example.com/api/v4")


ADAPTERS = {"linear": _linear, "github": _github, "gitlab": _gitlab}
CASES = sorted((vendor, path.stem) for vendor in ADAPTERS
               for path in (FIXTURES / vendor).glob("*.http"))
BOT_CASES = {("linear", "comment_by_bot"), ("github", "comment_by_bot"),
             ("gitlab", "note_by_bot")}


@pytest.mark.parametrize("vendor", sorted(ADAPTERS))
def test_each_adapter_is_a_tracker_adapter(vendor: str) -> None:
    assert isinstance(ADAPTERS[vendor](), TrackerAdapter)


def test_every_vendor_has_recorded_deliveries() -> None:
    assert {v for v, _ in CASES} == set(ADAPTERS)
    assert len(CASES) >= 40


@pytest.mark.parametrize(("vendor", "name"), CASES)
def test_every_recorded_delivery_verifies_without_a_network_call(vendor: str, name: str) -> None:
    headers, body = delivery(vendor, name)
    d = ADAPTERS[vendor]().verify_webhook(headers, body)  # the client raises on any request
    if d is not None:
        assert d.delivery_id and d.external_id
        assert d.is_bot_itself is ((vendor, name) in BOT_CASES)


@pytest.mark.parametrize(("vendor", "name"), CASES)
def test_a_tampered_delivery_is_refused_and_not_quoted(vendor: str, name: str) -> None:
    headers, body = delivery(vendor, name)
    if vendor == "gitlab":
        headers = {**headers, "X-Gitlab-Token": "not-the-token"}
    else:
        body = body.replace(b"{", b"{ ", 1)
    with pytest.raises(WebhookRejected) as info:
        ADAPTERS[vendor]().verify_webhook(headers, body)
    message = str(info.value)
    assert len(message) < 80
    assert "{" not in message and "celmis-bot" not in message

