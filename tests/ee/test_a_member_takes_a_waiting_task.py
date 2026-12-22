# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A member takes a tracker task that waits for one (src/ee/factory/task_accept.py).

A polled Linear issue nobody was named for, written by somebody who is not a
linked member, waits in needs_triage with its text held back. A member with
factory access and review on its repositories takes it by naming the text they
were shown: the text is approved as it was, added to the brief, the member
answers for the task, and it goes to the pipeline. Text that changed since it
was shown, a task that is not waiting, a person without access and a switched-off
workspace take nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ee import runtime
from src.ee.factory import tracker_connections, tracker_poll, winddown
from tests.api.rbac_world import A_REPO
from tests.ee.test_a_polled_tracker_hands_over_issues import BOT, ORG, linear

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


def waiting(w) -> str:
    [out] = tracker_poll.poll_one(tracker_connections.load("wsid-a", "linear"),
                                  lic=runtime(w.app).license, now=NOW, http=linear().client())
    return out.task_id


async def shown(w, task_id: str, who: str = "editor_a") -> dict:
    r = await w.client.get(f"/api/factory/tasks/{task_id}", headers=w.h(who, "ws-a"))
    assert r.status_code == 200, r.text
    [held] = [a for a in r.json()["artifacts"] if a["kind"] == "held_back"]
    return held


def accept(w, task_id: str, sha: str, who: str = "editor_a"):
    return w.client.post(f"/api/factory/tasks/{task_id}/accept", json={"sha256": sha},
                         headers=w.h(who, "ws-a"))


def task(w, task_id: str):
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        row = s.get(FactoryTask, task_id)
        s.expunge(row)
        return row


def briefs(w, task_id: str) -> list[str]:
    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        return [a.content for a in s.scalars(select(FactoryArtifact).where(
            FactoryArtifact.task_id == task_id, FactoryArtifact.kind == "brief")
            .order_by(FactoryArtifact.version))]


async def test_a_member_takes_the_task_with_the_text_they_were_shown(w):
    import json

    task_id = waiting(w)
    before = task(w, task_id)
    assert (before.status, before.accountable_user_id) == ("needs_triage", None)
    held = await shown(w, task_id)
    [fragment] = json.loads(held["content"])
    assert fragment["kind"] == "description" and "Safari" in fragment["text"]
    assert briefs(w, task_id) == []

    r = await accept(w, task_id, held["sha256"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "new"
    after = task(w, task_id)
    assert (after.status, after.accountable_user_id, after.status_reason) == (
        "new", w.uid("editor_a"), "")
    assert after.approved_fragments == {fragment["id"]: fragment["hash"]}
    assert briefs(w, task_id) == ["Steps: open the login page in Safari."]
    [row] = [a for a in w.audit if a["action"] == "factory.task_accepted"]
    assert row["target"] == f"task:{task_id}" and row["detail"]["from"] == "needs_triage"

    again = await accept(w, task_id, held["sha256"])
    assert (again.status_code, again.json()["code"]) == (409, "not_waiting")


async def test_text_that_changed_since_it_was_shown_is_not_taken(w):
    task_id = waiting(w)
    r = await accept(w, task_id, "0" * 64)
    assert (r.status_code, r.json()["code"]) == (409, "held_back_changed")
    assert task(w, task_id).status == "needs_triage"


@pytest.mark.parametrize(("who", "status"), [("member_a", 403), ("viewer_a", 403),
                                              ("admin_b", 403)])
async def test_only_a_member_with_access_takes_a_task(w, who, status):
    task_id = waiting(w)
    held = await shown(w, task_id)
    r = await w.client.post(f"/api/factory/tasks/{task_id}/accept",
                            json={"sha256": held["sha256"]},
                            headers=w.h(who, "ws-b" if who.endswith("_b") else "ws-a"))
    assert r.status_code in (status, 404), r.text
    assert task(w, task_id).status == "needs_triage"


async def test_a_switched_off_workspace_takes_nothing(w):
    task_id = waiting(w)
    held = await shown(w, task_id)
    with Session(w.engine) as s:
        winddown.switch_off(s, "wsid-a", by=w.uid("owner_a"))
        s.commit()
    r = await accept(w, task_id, held["sha256"])
    assert (r.status_code, r.json()["code"]) == (409, "factory_stopped")
    assert task(w, task_id).status != "new"
