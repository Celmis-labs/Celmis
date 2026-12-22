# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A task follows its issue's immutable id, or stops (src/ee/factory/tracker_changes.py).

An issue moved to another Jira project keeps its task, under its new key. An
issue deleted, transferred away or closed before its pull request stops the
task: a run nobody holds is cancelled, a held one is asked to hand its work
back, and the task says what happened in the tracker. Once a pull request is
open, closing the issue changes nothing. A tracker that cannot be asked leaves
the delivery to its retry. A polled tracker's open tasks are read again too.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from src.ee import runtime
from src.ee.factory import tracker_changes, tracker_connections, tracker_poll, triggers
from src.factory.issues_github import GitHubIssueAdapter
from src.factory.trackers import TrackerSource
from tests.api.rbac_world import A_REPO
from tests.ee.factory_runner_support import add_run
from tests.ee.test_a_polled_tracker_hands_over_issues import BOT as LINEAR_BOT
from tests.ee.test_a_polled_tracker_hands_over_issues import ORG, linear
from tests.ee.test_a_tracker_trigger_starts_one_task import (
    ALICE,
    GH_BOT,
    MEMBER,
    _gh_user,
    handle,
    jira_cloud,
    jira_issue,
    link,
    signal,
    tracker_tasks,
)
from tests.ee.test_a_tracker_trigger_starts_one_task import (
    _no_licence_ending as _no_licence_ending,  # noqa: F401
)
from tests.ee.test_a_tracker_trigger_starts_one_task import w as w  # noqa: F401 — the world
from tests.factory.jira_fake import BOT, CLOUD, FakeJira, cloud_user
from tests.factory.tracker_support import GITHUB_SECRET, FakeAPI

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def jira_task(w):
    fake = FakeJira()
    issue = jira_issue(fake, assignee=cloud_user(BOT, "Celmis Bot"))
    link(w, "editor_a", TrackerSource.JIRA_CLOUD, CLOUD.host, MEMBER)
    adapter = jira_cloud(fake)
    out = handle(w, adapter, signal(adapter, "jira_cloud", "assigned_to_bot"))
    assert out.started, out.reason
    return fake, issue, adapter, out.task_id


def task_row(w, task_id: str):
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        row = s.get(FactoryTask, task_id)
        s.expunge(row)
        return row


def run_status(w, run_id: str) -> tuple[str, dict]:
    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        run = s.get(FactoryRun, run_id)
        return run.status, dict(run.result or {})


def set_status(w, task_id: str, status: str) -> None:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        s.execute(update(FactoryTask).where(FactoryTask.id == task_id).values(status=status))
        s.commit()


async def test_an_issue_moved_to_another_project_keeps_its_task_under_the_new_key(w):
    fake, issue, adapter, task_id = jira_task(w)
    issue.key = "OPS-3"
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_moved"))
    assert (out.started, out.task_id, out.reason) == (False, task_id, tracker_changes.MOVED)
    [task] = tracker_tasks(w)
    assert (task.id, task.external_id, task.external_key, task.status) == (
        task_id, "10042", "OPS-3", "new")
    assert task.external_url.endswith("/browse/OPS-3")


async def test_a_deleted_issue_cancels_its_waiting_run_and_its_task(w):
    fake, _issue, adapter, task_id = jira_task(w)
    run_id = add_run(w, task_id=task_id, status="pending", stage="plan")
    del fake.issues["10042"]
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_deleted"))
    assert (out.started, out.reason) == (False, tracker_changes.GONE)
    task = task_row(w, task_id)
    assert (task.status, task.status_reason) == ("cancelled", tracker_changes.GONE)
    assert run_status(w, run_id)[0] == "cancelled"
    [row] = [a for a in w.audit if a["action"] == "factory.task_stopped_by_tracker"]
    assert row["target"] == f"task:{task_id}"


async def test_a_held_run_is_asked_to_hand_its_work_back_first(w):
    fake, _issue, adapter, task_id = jira_task(w)
    set_status(w, task_id, "implementing")
    run_id = add_run(w, task_id=task_id, status="active", stage="implement",
                     placement="server")
    del fake.issues["10042"]
    handle(w, adapter, signal(adapter, "jira_cloud", "issue_deleted"))
    status, result = run_status(w, run_id)
    assert status == "active" and result["stop"]["reason"] == tracker_changes.GONE
    task = task_row(w, task_id)
    assert task.status == "implementing"
    assert task.status_reason == f"stopping: {tracker_changes.GONE}"


@pytest.mark.parametrize(("status", "stops"), [("planning", True), ("pr_open", False)])
async def test_an_issue_closed_stops_its_task_only_before_the_pull_request(w, status, stops):
    fake, issue, adapter, task_id = jira_task(w)
    set_status(w, task_id, status)
    issue.status, issue.status_category = "Done", "done"
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_moved"))
    task = task_row(w, task_id)
    if stops:
        assert (out.reason, task.status, task.status_reason) == (
            tracker_changes.CLOSED, "cancelled", tracker_changes.CLOSED)
    else:
        assert task.status == "pr_open"


async def test_a_tracker_that_cannot_be_asked_leaves_the_delivery_to_its_retry(w):
    fake, _issue, adapter, task_id = jira_task(w)
    fake.fail["/issue/10042"] = 500
    with pytest.raises(triggers.Undecided):
        handle(w, adapter, signal(adapter, "jira_cloud", "issue_deleted"))
    assert task_row(w, task_id).status == "new"


async def test_a_github_issue_transferred_away_stops_its_task(w):
    link(w, "editor_a", TrackerSource.GITHUB_ISSUE, "github.com", ALICE)
    issue = {"number": 17, "title": "Totals are rounded twice", "body": "Off by a cent.",
             "user": _gh_user(ALICE, "alice"), "author_association": "MEMBER",
             "state": "open", "labels": [{"name": "celmis"}], "assignees": [],
             "html_url": "https://github.com/acme/storefront/issues/17",
             "created_at": "2026-12-21T09:00:00Z", "updated_at": "2026-12-21T10:00:00Z"}
    answer: dict = {"issue": issue}
    fake = FakeAPI({
        ("GET", "/repositories/700001"): {"id": 700001, "full_name": "acme/storefront"},
        ("GET", "/repos/acme/storefront/issues/17"): lambda r: answer["issue"],
        ("GET", "/repos/acme/storefront/issues/17/comments"): [],
    })
    adapter = GitHubIssueAdapter(http=fake.client(), webhook_secret=GITHUB_SECRET,
                                 bot_account_id=GH_BOT, bot_login="celmis-bot",
                                 is_member=(ALICE,), repository_ids=("700001",))
    out = handle(w, adapter, signal(adapter, "github", "issue_labelled"))
    assert out.started, out.reason
    answer["issue"] = httpx.Response(301, json={"message": "Moved Permanently"})
    gone = handle(w, adapter, signal(adapter, "github", "issue_transferred"))
    assert gone.reason == tracker_changes.GONE
    assert task_row(w, out.task_id).status == "cancelled"


async def test_a_polled_tracker_notices_an_issue_trashed_without_a_webhook(w):
    tracker_poll.forget()
    tracker_connections.save("wsid-a", "linear", {
        "site": ORG, "bot_account_id": LINEAR_BOT, "token": "lin-token", "poll_minutes": 5,
        "repo_slugs": [A_REPO]}, by=w.uid("owner_a"))
    conn = tracker_connections.load("wsid-a", "linear")
    lic = runtime(w.app).license
    [first] = tracker_poll.poll_one(conn, lic=lic, now=NOW, http=linear().client())
    trashed = linear(handed=())
    route = trashed.routes[("POST", "/graphql")]

    def with_trash(request):
        answer = route(request)
        body = answer.json()
        issue = (body.get("data") or {}).get("issue") or {}
        if "identifier" in issue:
            issue["trashed"] = True
            return httpx.Response(200, json=body)
        return answer

    trashed.routes[("POST", "/graphql")] = with_trash
    tracker_poll.forget()
    tracker_poll.poll_one(conn, lic=lic, now=NOW, http=trashed.client())
    task = task_row(w, first.task_id)
    assert (task.status, task.status_reason) == ("cancelled", tracker_changes.CLOSED)
    tracker_poll.forget()


async def test_an_edit_to_an_issue_without_a_task_starts_nothing(w):
    fake = FakeJira()
    jira_issue(fake)
    adapter = jira_cloud(fake)
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_moved"))
    assert (out.started, out.reason) == (False, triggers.NOT_A_TRIGGER)
    assert tracker_tasks(w) == []


