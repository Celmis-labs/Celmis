# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A tracker task's progress is written back to its issue (src/ee/factory/tracker_writeback.py).

The bot links the issue to its task, comments when the plan is ready and when a
pull request is opened, each once. When the tracker refuses the bot's token
(401), the task carries a notice its page shows, the workspace is told once and
the refusal is audited; the task's work is not touched; nothing is written to
it again until the connection is saved with a new token.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.ee import runtime
from src.ee.factory import tracker_connections, tracker_poll, tracker_writeback, winddown
from tests.api.rbac_world import A_REPO
from tests.ee.test_a_polled_tracker_hands_over_issues import BOT, ISSUE, ORG, linear
from tests.factory.tracker_support import graphql_router

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TASK_URL = "https://celmis.example.test/factory/"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(winddown, "_ENDING", None)
    monkeypatch.setattr(tracker_writeback, "task_link", lambda task_id: TASK_URL + task_id)
    tracker_poll.forget()
    yield
    tracker_poll.forget()


@pytest.fixture
def told(monkeypatch):
    from src.notifications import dispatch

    sent: list[dict] = []
    monkeypatch.setattr(dispatch, "notify", lambda **kw: sent.append(kw) or 1)
    return sent


def save(w):
    tracker_connections.save("wsid-a", "linear", {
        "site": ORG, "bot_account_id": BOT, "token": "lin-token", "poll_minutes": 5,
        "repo_slugs": [A_REPO]}, by=w.uid("owner_a"))


@pytest.fixture
async def w(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch) as world:
        save(world)
        yield world


class Linear:
    """The fake Linear: reads as in the polling tests, writes recorded, and a
    status code to refuse writes with."""

    def __init__(self, refuse: int | None = None) -> None:
        self.refuse = refuse
        self.writes: list[tuple[str, dict]] = []
        self.api = linear()
        reads = self.api.routes[("POST", "/graphql")]

        def write(op: str, answer: dict):
            def call(variables: dict):
                if self.refuse:
                    return httpx.Response(self.refuse, json={"errors": [{"message": "no"}]})
                self.writes.append((op, variables["input"]))
                return answer
            return call

        writes = graphql_router({
            "FactoryComment": write("comment", {"data": {"commentCreate": {
                "success": True, "comment": {"id": str(uuid.uuid4())}}}}),
            "FactoryLink": write("link", {"data": {"attachmentCreate": {"success": True}}}),
        })

        def route(request: httpx.Request) -> httpx.Response:
            query = json.loads(request.content)["query"]
            if "FactoryComment" in query or "FactoryLink" in query:
                return writes(request)
            return reads(request)

        self.api.routes[("POST", "/graphql")] = route

    def adapters(self, connection, session):
        return tracker_connections.adapter_for(connection, session, http=self.api.client())


def a_task(w, status: str = "awaiting_plan_approval") -> str:
    """A Linear task, taken by a member and moved on to ``status``."""
    from src.db.models import FactoryTask

    [out] = tracker_poll.poll_one(tracker_connections.load("wsid-a", "linear"),
                                  lic=runtime(w.app).license, now=NOW,
                                  http=Linear().api.client())
    with Session(w.engine) as s:
        s.execute(update(FactoryTask).where(FactoryTask.id == out.task_id).values(
            status=status, accountable_user_id=w.uid("owner_a")))
        s.commit()
    return out.task_id


def tick(w, fake: Linear) -> int:
    return tracker_writeback.tick(runtime(w.app).license, NOW, adapters=fake.adapters)


def writebacks(w, task_id: str) -> list:
    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        return [(a.structured or {}) for a in s.scalars(
            select(FactoryArtifact).where(FactoryArtifact.task_id == task_id,
                                          FactoryArtifact.kind == "tracker_writeback")
            .order_by(FactoryArtifact.version))]


def add_pr(w, task_id: str, url: str) -> None:
    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        s.add(FactoryArtifact(id=str(uuid.uuid4()), workspace_id="wsid-a", task_id=task_id,
                              kind="pr", version=1, content="{}", sha256="0" * 64,
                              author="celmis",
                              structured={"repos": {A_REPO: {"url": url, "number": 7}}}))
        s.commit()


async def test_the_issue_is_linked_and_told_once_about_the_plan_and_the_pr(w, told):
    task_id = a_task(w)
    fake = Linear()
    assert tick(w, fake) == 2
    assert [op for op, _ in fake.writes] == ["link", "comment"]
    assert fake.writes[0][1] == {"issueId": ISSUE, "url": TASK_URL + task_id,
                                 "title": "Celmis factory task"}
    assert "plan for this issue is ready" in fake.writes[1][1]["body"]
    assert tick(w, fake) == 0
    add_pr(w, task_id, "https://github.com/aco/app/pull/7")
    assert tick(w, fake) == 1
    assert [op for op, _ in fake.writes[2:]] == ["comment", "link"]
    assert fake.writes[3][1]["url"] == "https://github.com/aco/app/pull/7"
    assert tick(w, fake) == 0
    assert told == []


async def test_a_task_nobody_took_is_not_written_to(w):
    from src.db.models import FactoryTask

    [out] = tracker_poll.poll_one(tracker_connections.load("wsid-a", "linear"),
                                  lic=runtime(w.app).license, now=NOW,
                                  http=Linear().api.client())
    with Session(w.engine) as s:
        assert s.get(FactoryTask, out.task_id).status == "needs_triage"
    fake = Linear()
    assert tick(w, fake) == 0
    assert fake.writes == []


async def test_a_refused_token_marks_the_task_tells_the_admin_once_and_the_work_goes_on(w, told):
    from src.db.models import FactoryTask

    task_id = a_task(w, "implementing")
    refusing = Linear(refuse=401)
    assert tick(w, refusing) == 0
    [mark] = writebacks(w, task_id)
    assert (mark["refused"], mark["ok"], mark["what"]) == (True, False, "link")
    [note] = told
    assert (note["workspace_id"], note["event"], note["severity"]) == (
        "wsid-a", tracker_writeback.EVENT, "warn")
    assert note["link_url"] == TASK_URL + task_id
    assert "lin-token" not in json.dumps(note)
    [row] = [a for a in w.audit if a["action"] == tracker_writeback.REFUSED]
    assert row["target"] == f"task:{task_id}"
    with Session(w.engine) as s:
        assert s.get(FactoryTask, task_id).status == "implementing"

    # The task page shows it.
    r = await w.client.get(f"/api/factory/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    [shown] = [a for a in r.json()["artifacts"] if a["kind"] == "tracker_writeback"]
    assert shown["refused"] is True

    # Not tried again, nor told again, until the connection is saved again.
    assert tick(w, refusing) == 0
    assert len(writebacks(w, task_id)) == 1 and len(told) == 1
    save(w)
    fine = Linear()
    assert tick(w, fine) == 1
    assert [op for op, _ in fine.writes] == ["link"]
    assert writebacks(w, task_id)[-1]["ok"] is True


async def test_nothing_is_written_while_the_factory_is_not_licensed(w):
    a_task(w)
    fake = Linear()
    assert tracker_writeback.tick(None, NOW, adapters=fake.adapters) == 0
    assert fake.writes == []
