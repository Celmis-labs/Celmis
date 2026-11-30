"""What a colleague asked the automation agent, and a page of review history.

`/api/automation/sessions` and `/api/automation/history` used to return every
member's turns: a sentence to the agent names the repositories and the work
somebody is doing. A member now sees their own; an owner/admin of the
workspace still sees all (the owner is the one who may press a colleague's
plan). `/api/reviews/history` had a `limit` with no ceiling and no offset, so
one request could pull the whole visible history.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.api.rbac_world import A_REPO_FULL, world


async def _turn(w, who: str, text: str, *, session: str, minutes: int = 0) -> str:
    from src.db.models import AutomationRun

    rid = f"run-{who}-{session}-{minutes}"
    async with w.factory() as s:
        s.add(AutomationRun(
            id=rid, workspace_id=w.ws["ws-a"], user_id=w.uid(who), user_email=f"{who}@x.io",
            message=text, steps=[], status="answered", session_id=session,
            created_at=datetime.now(UTC) - timedelta(minutes=minutes)))
        await s.commit()
    return rid


async def _two_chats(w):
    mine = await _turn(w, "member_a", "my own question", session="s-mine")
    theirs = await _turn(w, "editor_a", "colleague plan for aco/app", session="s-theirs")
    return mine, theirs


async def test_a_member_sees_only_their_own_conversations(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        mine, theirs = await _two_chats(w)
        h = w.h("member_a", "ws-a")
        listed = await w.client.get("/api/automation/sessions", headers=h)
        assert [x["session_id"] for x in listed.json()] == ["s-mine"]
        assert "colleague" not in listed.text
        hist = await w.client.get("/api/automation/history", headers=h)
        assert [x["id"] for x in hist.json()] == [mine]
        # Asking for the colleague's thread by name returns nothing of it.
        other = await w.client.get("/api/automation/history?session_id=s-theirs", headers=h)
        assert other.status_code == 200 and other.json() == []
        assert "colleague" not in other.text


@pytest.mark.parametrize("who", ["admin_a", "owner_a", "gadmin"])
async def test_an_admin_of_the_workspace_still_sees_every_conversation(tmp_path, monkeypatch, who):
    async with world(tmp_path, monkeypatch) as w:
        mine, theirs = await _two_chats(w)
        h = w.h(who, "ws-a")
        listed = await w.client.get("/api/automation/sessions", headers=h)
        assert {x["session_id"] for x in listed.json()} == {"s-mine", "s-theirs"}
        hist = await w.client.get("/api/automation/history", headers=h)
        assert {x["id"] for x in hist.json()} == {mine, theirs}


async def test_a_day_bucket_title_never_quotes_a_colleague(tmp_path, monkeypatch):
    """Rows with no session are grouped by day, across people: the title is the
    first sentence of the bucket and must be the caller's own."""
    from src.db.models import AutomationRun

    async with world(tmp_path, monkeypatch) as w:
        for who, text, minutes in (("editor_a", "colleague first", 5), ("member_a", "my later one", 1)):
            async with w.factory() as s:
                s.add(AutomationRun(
                    id=f"nosess-{who}", workspace_id=w.ws["ws-a"], user_id=w.uid(who),
                    message=text, steps=[], status="answered", session_id=None,
                    created_at=datetime.now(UTC) - timedelta(minutes=minutes)))
                await s.commit()
        r = await w.client.get("/api/automation/sessions", headers=w.h("member_a", "ws-a"))
        assert [x["title"] for x in r.json()] == ["my later one"]
        assert r.json()[0]["runs"] == 1


async def test_a_member_cannot_open_stop_or_delete_a_colleagues_turn(tmp_path, monkeypatch):
    from sqlalchemy import func, select

    from src.db.models import AutomationRun

    async with world(tmp_path, monkeypatch) as w:
        mine, theirs = await _two_chats(w)
        h = w.h("member_a", "ws-a")
        assert (await w.client.get(f"/api/automation/runs/{theirs}", headers=h)).status_code == 404
        assert (await w.client.post(f"/api/automation/runs/{theirs}/stop", headers=h)).status_code == 404
        assert (await w.client.get(f"/api/automation/runs/{mine}", headers=h)).status_code == 200
        gone = await w.client.delete("/api/automation/sessions/s-theirs", headers=h)
        assert gone.status_code == 404
        async with w.factory() as s:
            n = await s.scalar(select(func.count()).select_from(AutomationRun)
                               .where(AutomationRun.id == theirs))
        assert n == 1


# ─── review history page size ────────────────────────────────────────


async def _runs(w, n: int) -> list[str]:
    from src.api.review_runs import ReviewRun, get_review_run_store

    store = get_review_run_store()
    ids = []
    for i in range(n):
        rid = f"hist-{i:03d}"
        store.insert(ReviewRun(
            id=rid, user_id=w.uid("admin_a"), pr_ref=f"github:{A_REPO_FULL}#{i + 1}",
            status="complete", verdict="approve", workspace_id=w.ws["ws-a"],
            started_at=(datetime.now(UTC) - timedelta(minutes=i)).isoformat(),
            pr_provider="github", pr_repo=A_REPO_FULL, pr_number=i + 1))
        ids.append(rid)
    return ids  # newest first


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "limit=1000000", "limit=-1", "offset=-1"])
async def test_the_history_page_size_has_a_floor_and_a_ceiling(tmp_path, monkeypatch, query):
    async with world(tmp_path, monkeypatch) as w:
        await _runs(w, 2)
        r = await w.client.get(f"/api/reviews/history?{query}", headers=w.h("admin_a", "ws-a"))
        assert r.status_code == 422, r.text


async def test_the_history_pages_with_an_offset(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        ids = await _runs(w, 5)
        h = w.h("admin_a", "ws-a")
        first = await w.client.get("/api/reviews/history?limit=2", headers=h)
        second = await w.client.get("/api/reviews/history?limit=2&offset=2", headers=h)
        last = await w.client.get("/api/reviews/history?limit=200&offset=4", headers=h)
        assert [r["id"] for r in first.json()] == ids[0:2]
        assert [r["id"] for r in second.json()] == ids[2:4]
        assert [r["id"] for r in last.json()] == ids[4:5]
        assert len((await w.client.get("/api/reviews/history", headers=h)).json()) == 5
