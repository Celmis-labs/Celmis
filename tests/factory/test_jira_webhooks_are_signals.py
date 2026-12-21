"""A Jira webhook is authenticated, reduced to a signal, and never calls Jira.

The bodies in tests/fixtures/trackers/jira/ are synthetic recordings: the
bytes on disk are exactly what was signed (``X-Hub-Signature: sha256=…`` with
the fixture secret), so editing one by a single byte makes it a forgery,
which is the point of a recording.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
from pathlib import Path

import httpx
import pytest

from src.factory.trackers import TrackerSource, TriggerKind, WebhookRejected
from src.factory.trackers_jira import (
    URL_TOKEN_HEADER,
    JiraCloudAdapter,
    JiraDCAdapter,
    WebhookAuth,
)
from src.sync.jira_instance import JiraInstance
from tests.factory.jira_fake import (
    BOT,
    CLOUD,
    CUSTOMER,
    DC,
    DC_BOT_KEY,
    DC_BOT_NAME,
    DC_MEMBER,
    DC_OUTSIDER,
    MEMBER,
    PAT,
    SECRET,
    TOKEN,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "trackers" / "jira"


def recorded(flavour: str, name: str) -> tuple[dict[str, str], bytes]:
    headers = json.loads((FIXTURES / flavour / f"{name}.headers.json").read_text())
    return headers, (FIXTURES / flavour / f"{name}.json").read_bytes()


def _no_jira(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"verify_webhook called Jira: {request.method} {request.url}")


def cloud(**kw) -> JiraCloudAdapter:
    kw.setdefault("client", httpx.Client(transport=httpx.MockTransport(_no_jira)))
    return JiraCloudAdapter(CLOUD, email="bot@example.test", api_token=TOKEN,
                            bot_account_id=BOT, webhook_secret=SECRET,
                            members={MEMBER}, **kw)


def dc(**kw) -> JiraDCAdapter:
    kw.setdefault("client", httpx.Client(transport=httpx.MockTransport(_no_jira)))
    return JiraDCAdapter(DC, pat=PAT, bot_account_id=DC_BOT_KEY, bot_username=DC_BOT_NAME,
                         webhook_secret=SECRET, members={DC_MEMBER}, **kw)


@pytest.mark.parametrize(("name", "trigger", "actor", "own"), [
    ("issue_labelled", TriggerKind.LABELLED, MEMBER, False),
    ("assigned_to_bot", TriggerKind.ASSIGNED_TO_BOT, MEMBER, False),
    ("unassigned_arrives_first", TriggerKind.UPDATED, MEMBER, False),
    ("comment_by_bot", TriggerKind.UPDATED, BOT, True),
    ("comment_by_external", TriggerKind.MENTIONED, CUSTOMER, False),
    ("issue_moved", TriggerKind.UPDATED, MEMBER, False),
    ("issue_deleted", TriggerKind.REMOVED, MEMBER, False),
])
def test_each_cloud_event_is_the_signal_it_should_be(name, trigger, actor, own) -> None:
    d = cloud().verify_webhook(*recorded("cloud", name))
    assert d is not None
    assert (d.trigger, d.actor_id, d.is_bot_itself) == (trigger, actor, own)
    assert (d.source, d.site, d.external_id) == (TrackerSource.JIRA_CLOUD,
                                                  "example-factory.atlassian.net", "10042")


@pytest.mark.parametrize("name", ["issue_created", "worklog_created"])
def test_an_event_that_hands_nothing_to_the_bot_is_not_a_delivery(name) -> None:
    assert cloud().verify_webhook(*recorded("cloud", name)) is None


def test_a_moved_issue_keeps_its_external_id_while_its_key_changes() -> None:
    _, before = recorded("cloud", "issue_labelled")
    _, after = recorded("cloud", "issue_moved")
    assert json.loads(before)["issue"]["key"] != json.loads(after)["issue"]["key"]
    adapter = cloud()
    first = adapter.verify_webhook(*recorded("cloud", "issue_labelled"))
    moved = adapter.verify_webhook(*recorded("cloud", "issue_moved"))
    assert first.external_id == moved.external_id == "10042"


def test_a_redelivery_carries_the_same_dedup_key() -> None:
    adapter = cloud()
    first = adapter.verify_webhook(*recorded("cloud", "issue_labelled"))
    again = adapter.verify_webhook(*recorded("cloud", "issue_labelled_redelivery"))
    assert recorded("cloud", "issue_labelled_redelivery")[0]["X-Atlassian-Webhook-Retry"] == "1"
    assert first == again
    assert first.delivery_id == "1000000000002"
    other = adapter.verify_webhook(*recorded("cloud", "assigned_to_bot"))
    assert other.delivery_id != first.delivery_id


def test_out_of_order_events_are_judged_alone_and_say_nothing_about_state() -> None:
    """The unassignment happened a minute AFTER the assignment but arrives
    first. Verification is stateless (the same answers in either order) and a
    Delivery holds no assignee: the pipeline reads the issue as it is now."""
    names = ["unassigned_arrives_first", "assigned_to_bot"]
    arrival = [cloud().verify_webhook(*recorded("cloud", n)) for n in names]
    adapter = cloud()
    happened = [adapter.verify_webhook(*recorded("cloud", n)) for n in reversed(names)]
    assert arrival == list(reversed(happened))
    assert {d.external_id for d in arrival} == {"10042"}
    late = json.loads(recorded("cloud", "unassigned_arrives_first")[1])["timestamp"]
    early = json.loads(recorded("cloud", "assigned_to_bot")[1])["timestamp"]
    assert late > early


# ── authentication ─────────────────────────────────────────────────────────


def test_a_body_changed_by_one_byte_is_rejected() -> None:
    headers, body = recorded("cloud", "issue_labelled")
    with pytest.raises(WebhookRejected):
        cloud().verify_webhook(headers, body.replace(b"celmis", b"celmiz", 1))


@pytest.mark.parametrize("signature", [
    None, "", "sha256=", "sha256=00", "sha1=0a76f4d7415d1ba8de34069a5ab541a3661b238c",
])
def test_a_missing_wrong_or_downgraded_signature_is_rejected(signature) -> None:
    headers, body = recorded("cloud", "assigned_to_bot")
    headers = {k: v for k, v in headers.items() if k != "X-Hub-Signature"}
    if signature is not None:
        headers["X-Hub-Signature"] = signature
    with pytest.raises(WebhookRejected):
        cloud().verify_webhook(headers, body)


def test_the_right_signature_under_another_secret_is_rejected() -> None:
    adapter = JiraCloudAdapter(CLOUD, email="b@example.test", api_token=TOKEN,
                               bot_account_id=BOT, webhook_secret="another-secret",
                               members={MEMBER})
    with pytest.raises(WebhookRejected):
        adapter.verify_webhook(*recorded("cloud", "assigned_to_bot"))


def test_a_header_name_in_any_case_is_read() -> None:
    headers, body = recorded("cloud", "assigned_to_bot")
    lowered = {k.lower(): v for k, v in headers.items()}
    assert cloud().verify_webhook(lowered, body).delivery_id == "1000000000003"


def test_a_rejection_never_echoes_the_body() -> None:
    headers, body = recorded("cloud", "comment_by_external")
    for forged in (body + b" ", b"{not json"):
        with pytest.raises(WebhookRejected) as caught:
            cloud().verify_webhook(headers, forged)
        assert "API token" not in str(caught.value) and SECRET not in str(caught.value)
    signed = {"X-Hub-Signature": "sha256=" + hmac.new(
        SECRET.encode(), b"{not json", hashlib.sha256).hexdigest()}
    with pytest.raises(WebhookRejected) as caught:
        cloud().verify_webhook(signed, b"{not json")
    assert "not json" not in str(caught.value)


def test_an_oversized_body_is_refused_before_it_is_parsed() -> None:
    body = b"[" + b"0," * (1024 * 1024 + 1) + b"0]"
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    with pytest.raises(WebhookRejected):
        cloud().verify_webhook({"X-Hub-Signature": sig}, body)


def test_a_url_token_webhook_needs_the_token_and_a_signature_does_not_replace_it() -> None:
    headers, body = recorded("dc", "issue_created_assigned")
    adapter = dc(webhook_auth=WebhookAuth.URL_TOKEN)
    with pytest.raises(WebhookRejected):
        adapter.verify_webhook(headers, body)          # signed, but no token
    with pytest.raises(WebhookRejected):
        adapter.verify_webhook({URL_TOKEN_HEADER: SECRET[:-1] + "X"}, body)
    assert adapter.verify_webhook({URL_TOKEN_HEADER: SECRET}, body) is not None


def test_a_webhook_without_a_secret_cannot_be_configured() -> None:
    with pytest.raises(ValueError):
        JiraCloudAdapter(CLOUD, email="b@example.test", api_token=TOKEN,
                         bot_account_id=BOT, webhook_secret="", members=set())


def test_verification_makes_no_network_call(monkeypatch) -> None:
    """No injected client and every road to the network closed: building a
    real client would resolve the host, and a request would open a socket."""

    def refuse(*a, **k):
        raise AssertionError("verify_webhook touched the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(JiraInstance, "http_kwargs", refuse)
    adapters = {
        "cloud": JiraCloudAdapter(CLOUD, email="b@example.test", api_token=TOKEN,
                                  bot_account_id=BOT, webhook_secret=SECRET,
                                  members={MEMBER}),
        "dc": JiraDCAdapter(DC, pat=PAT, bot_account_id=DC_BOT_KEY, bot_username=DC_BOT_NAME,
                            webhook_secret=SECRET, members={DC_MEMBER}),
    }
    seen = 0
    for flavour, adapter in adapters.items():
        for path in sorted((FIXTURES / flavour).glob("*.headers.json")):
            adapter.verify_webhook(*recorded(flavour, path.name.removesuffix(".headers.json")))
            seen += 1
        assert adapter._client is None
    assert seen == 13


# ── Data Center ────────────────────────────────────────────────────────────


def test_dc_assignment_at_creation_is_a_trigger_by_the_creator() -> None:
    d = dc().verify_webhook(*recorded("dc", "issue_created_assigned"))
    assert (d.source, d.trigger, d.actor_id, d.external_id) == (
        TrackerSource.JIRA_DC, TriggerKind.ASSIGNED_TO_BOT, DC_MEMBER, "20077")
    assert d.site == "jira.example.test"


def test_dc_mention_in_wiki_markup_names_the_outsider_who_wrote_it() -> None:
    d = dc().verify_webhook(*recorded("dc", "comment_mention_by_outsider"))
    assert (d.trigger, d.actor_id, d.is_bot_itself) == (
        TriggerKind.MENTIONED, DC_OUTSIDER, False)


def test_dc_without_a_delivery_header_dedups_on_the_body() -> None:
    headers, body = recorded("dc", "issue_deleted")
    assert "X-Atlassian-Webhook-Identifier" not in headers
    d = dc().verify_webhook(headers, body)
    assert d.trigger is TriggerKind.REMOVED
    assert d.delivery_id == "sha256:" + hashlib.sha256(body).hexdigest()
    assert dc().verify_webhook(headers, body).delivery_id == d.delivery_id
