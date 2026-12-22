# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A workspace's tracker connections and account links (src/ee/factory/tracker_routes.py).

Only the owner or the superadmin changes them; the token and the webhook secret
go in and never come out (stored encrypted in the credential store, not in a
response, a log or an audit row); a stored token is never re-pointed at another
site; a link names a member of the workspace; every change is audited.
"""

from __future__ import annotations

import json

import pytest

from src.ee.factory import tracker_connections
from src.factory import tracker_links

API = "/api/factory"
JIRA = {"base_url": "https://example-factory.atlassian.net", "bot_account_id": "712020:bot",
        "email": "bot@example.test", "token": "JIRA-TOKEN-SECRET",
        "webhook_secret": "JIRA-WEBHOOK-SECRET", "repo_slugs": ["github_aco-app"],
        "poll_minutes": 5}


@pytest.fixture(autouse=True)
def _sites_resolve(monkeypatch):
    from src.sync import jira_instance

    monkeypatch.setattr(jira_instance, "check_addresses", lambda host, port: ("203.0.113.7",))


@pytest.fixture
async def w(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch) as world:
        yield world


async def test_the_owner_connects_jira_and_no_secret_ever_comes_back(w):
    h = w.h("owner_a", "ws-a")
    r = await w.client.put(f"{API}/trackers/jira_cloud", json=JIRA, headers=h)
    assert r.status_code == 200, r.text
    listed = await w.client.get(f"{API}/trackers", headers=h)
    for answer in (r, listed):
        assert "JIRA-TOKEN-SECRET" not in answer.text and "JIRA-WEBHOOK-SECRET" not in answer.text
    [c] = listed.json()["connections"]
    assert (c["source"], c["site"], c["has_token"], c["has_webhook_secret"], c["poll_minutes"]) == (
        "jira_cloud", "example-factory.atlassian.net", True, True, 5)
    assert c["webhook_path"] == "/webhook/factory/jira_cloud/wsid-a"
    [row] = [a for a in w.audit if a["action"] == "factory.tracker_saved"]
    assert "SECRET" not in json.dumps(row)
    # The secrets are where the adapter reads them, and nowhere else.
    stored = tracker_connections.load("wsid-a", "jira_cloud")
    assert tracker_connections.secrets_of(stored) == {
        "token": "JIRA-TOKEN-SECRET", "webhook_secret": "JIRA-WEBHOOK-SECRET"}


async def test_a_change_without_the_token_keeps_it_but_another_site_needs_it(w):
    h = w.h("owner_a", "ws-a")
    assert (await w.client.put(f"{API}/trackers/jira_cloud", json=JIRA,
                               headers=h)).status_code == 200
    kept = {**JIRA, "token": "", "webhook_secret": "", "trigger_label": "ai"}
    r = await w.client.put(f"{API}/trackers/jira_cloud", json=kept, headers=h)
    assert r.status_code == 200, r.text
    stored = tracker_connections.load("wsid-a", "jira_cloud")
    assert stored.trigger_label == "ai"
    assert tracker_connections.secrets_of(stored)["token"] == "JIRA-TOKEN-SECRET"
    moved = {**kept, "base_url": "https://elsewhere.atlassian.net"}
    r = await w.client.put(f"{API}/trackers/jira_cloud", json=moved, headers=h)
    assert r.status_code == 422 and "token again" in r.json()["detail"]


@pytest.mark.parametrize("who", ["admin_a", "editor_a", "member_a"])
async def test_only_the_owner_or_the_superadmin_touches_trackers(w, who):
    h = w.h(who, "ws-a")
    for method, path, body in (
            ("GET", f"{API}/trackers", None), ("PUT", f"{API}/trackers/jira_cloud", JIRA),
            ("DELETE", f"{API}/trackers/jira_cloud", None), ("GET", f"{API}/tracker-links", None),
            ("PUT", f"{API}/tracker-links", {"source": "jira_cloud", "site": "x",
                                             "account_id": "a", "user_id": w.uid(who)})):
        r = await w.client.request(method, path, json=body, headers=h)
        assert r.status_code == 403, (method, path, r.status_code)
    assert tracker_connections.load("wsid-a", "jira_cloud") is None


async def test_the_superadmin_connects_any_workspace(w):
    r = await w.client.put(f"{API}/trackers/github_issue", headers=w.h("su", "ws-a"),
                           json={"bot_account_id": "9000001", "bot_name": "celmis-bot"})
    assert r.status_code == 200, r.text
    assert r.json()["webhook_path"] == "/webhook/github/wsid-a"


async def test_a_task_repository_must_be_one_the_owner_reads(w):
    r = await w.client.put(f"{API}/trackers/jira_cloud", headers=w.h("owner_a", "ws-a"),
                           json={**JIRA, "repo_slugs": ["github_bco-b_secret"]})
    assert r.status_code == 422


async def test_removing_a_connection_forgets_its_secrets(w):
    h = w.h("owner_a", "ws-a")
    await w.client.put(f"{API}/trackers/jira_cloud", json=JIRA, headers=h)
    assert (await w.client.delete(f"{API}/trackers/jira_cloud", headers=h)).status_code == 200
    assert tracker_connections.load("wsid-a", "jira_cloud") is None
    assert (await w.client.delete(f"{API}/trackers/jira_cloud", headers=h)).status_code == 404
    assert [a["action"] for a in w.audit if a["action"].startswith("factory.tracker")] == [
        "factory.tracker_saved", "factory.tracker_removed"]


async def test_the_owner_links_a_member_to_a_tracker_account_and_unlinks_it(w):
    from sqlalchemy.orm import Session

    h = w.h("owner_a", "ws-a")
    link = {"source": "jira_cloud", "site": "example-factory.atlassian.net",
            "account_id": "712020:alice", "user_id": w.uid("editor_a")}
    r = await w.client.put(f"{API}/tracker-links", json=link, headers=h)
    assert r.status_code == 200, r.text
    [row] = (await w.client.get(f"{API}/tracker-links", headers=h)).json()["links"]
    assert (row["account_id"], row["user"]["id"], row["linked_by"]["id"]) == (
        "712020:alice", w.uid("editor_a"), w.uid("owner_a"))
    with Session(w.engine) as s:
        assert tracker_links.linked_user(s, "wsid-a", "jira_cloud",
                                         "example-factory.atlassian.net",
                                         "712020:alice") == w.uid("editor_a")
    r = await w.client.request("DELETE", f"{API}/tracker-links", json=link, headers=h)
    assert r.status_code == 200
    assert (await w.client.get(f"{API}/tracker-links", headers=h)).json()["links"] == []
    assert [a["action"] for a in w.audit if a["action"].startswith("factory.tracker")] == [
        "factory.tracker_linked", "factory.tracker_unlinked"]


async def test_a_link_names_a_member_of_this_workspace(w):
    r = await w.client.put(f"{API}/tracker-links", headers=w.h("owner_a", "ws-a"), json={
        "source": "jira_cloud", "site": "x", "account_id": "a", "user_id": w.uid("member_b")})
    assert r.status_code == 422
    r = await w.client.put(f"{API}/tracker-links", headers=w.h("owner_a", "ws-a"), json={
        "source": "nothing", "site": "x", "account_id": "a", "user_id": w.uid("editor_a")})
    assert r.status_code == 422
