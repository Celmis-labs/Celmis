# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A tracker without a webhook is polled (src/ee/factory/tracker_poll.py).

Linear in polling mode, against a fake GraphQL API: an issue delegated to the
app becomes one task that waits for a member (a poll cannot say who handed it
over); reading it again changes nothing; a finished task is not started again
by a poll; an issue no longer handed over is left alone; a webhook and a poll
that saw the same hand-over make one task.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.ee import runtime
from src.ee.factory import tracker_connections, tracker_poll, triggers, winddown
from tests.api.rbac_world import A_REPO
from tests.factory.tracker_support import FakeAPI, graphql_router

ORG = "0a6a0000-0000-4000-8000-000000000000"
BOT = "b0700000-0000-4000-8000-000000000001"
ALICE = "a11ce000-0000-4000-8000-000000000002"
ISSUE = "1550e000-0000-4000-8000-000000000042"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(winddown, "_ENDING", None)
    tracker_poll.forget()
    yield
    tracker_poll.forget()


@pytest.fixture
async def w(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch) as world:
        tracker_connections.save("wsid-a", "linear", {
            "site": ORG, "bot_account_id": BOT, "token": "lin-token", "poll_minutes": 5,
            "repo_slugs": [A_REPO]}, by=world.uid("owner_a"))
        yield world


def linear(*, delegate=BOT, handed=(ISSUE,)) -> FakeAPI:
    issue = {"id": ISSUE, "identifier": "ENG-42", "title": "Login fails on Safari",
             "description": "Steps: open the login page in Safari.",
             "url": "https://linear.app/acme/issue/ENG-42/login",
             "updatedAt": "2026-12-21T10:00:00.000Z", "state": {"name": "Todo"},
             "team": {"key": "ENG"}, "labels": {"nodes": []},
             "assignee": {"id": ALICE}, "delegate": {"id": delegate} if delegate else None,
             "creator": {"id": ALICE}, "externalUserCreator": None, "botActor": None}
    empty = {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}
    return FakeAPI({("POST", "/graphql"): graphql_router({
        "FactoryPoll": {"data": {"issues": {"nodes": [{"id": i} for i in handed],
                                            "pageInfo": {"hasNextPage": False,
                                                         "endCursor": None}}}},
        "FactoryIssue": {"data": {"issue": issue}},
        "FactoryIssueComments": {"data": {"issue": {"comments": empty}}},
        "FactoryIssueHistory": {"data": {"issue": {"history": empty}}},
    })})


def poll(w, fake, now=NOW) -> list:
    conn = tracker_connections.load("wsid-a", "linear")
    return tracker_poll.poll_one(conn, lic=runtime(w.app).license, now=now, http=fake.client())


def tasks(w) -> list:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryTask).where(FactoryTask.source == "linear")))
        for r in rows:
            s.expunge(r)
        return rows


async def test_a_delegated_issue_becomes_one_task_that_waits_for_a_member(w):
    [first] = poll(w, linear())
    assert first.started
    [task] = tasks(w)
    assert (task.status, task.accountable_user_id, task.external_id, task.external_key) == (
        "needs_triage", None, ISSUE, "ENG-42")
    assert task.status_reason == triggers.NEEDS_PERSON
    [again] = poll(w, linear(), NOW + timedelta(minutes=5))
    assert (again.started, again.reason) == (False, triggers.UNFINISHED)
    assert len(tasks(w)) == 1


async def test_a_poll_never_starts_a_finished_task_again(w):
    from src.db.models import FactoryTask

    [first] = poll(w, linear())
    with Session(w.engine) as s:
        s.execute(update(FactoryTask).where(FactoryTask.id == first.task_id)
                  .values(status="merged"))
        s.commit()
    [again] = poll(w, linear(), NOW + timedelta(minutes=5))
    assert (again.started, again.reason) == (False, triggers.ENDED)
    assert [t.status for t in tasks(w)] == ["merged"]


async def test_an_issue_no_longer_handed_over_is_left_alone(w):
    [out] = poll(w, linear(delegate=None))
    assert (out.started, out.reason) == (False, triggers.NO_LONGER)
    assert tasks(w) == []


async def test_a_connection_is_read_when_it_is_due(w):
    conn = tracker_connections.load("wsid-a", "linear")
    assert tracker_poll.due(conn, NOW)
    poll(w, linear(handed=()))
    assert not tracker_poll.due(conn, NOW + timedelta(minutes=4))
    assert tracker_poll.due(conn, NOW + timedelta(minutes=5))
    assert [c.source for c in tracker_connections.every_polled()] == ["linear"]


async def test_nothing_is_read_while_the_factory_is_not_licensed(w, monkeypatch):
    called = []
    monkeypatch.setattr(tracker_poll, "poll_one", lambda *a, **k: called.append(1))
    assert tracker_poll.tick(None, NOW) == 0
    assert called == []
    assert tracker_poll.tick(runtime(w.app).license, NOW) == 1
