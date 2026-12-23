# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The factory's overview (web/lib/factory-complex.ts ``FactoryOverview``): what waits
for a person, what runs, what failed this week and the week's spend, a
subscription's CLI estimate apart."""

from __future__ import annotations

from tests.ee.factory_pipeline_support import (
    API,
    PLAN,
    new_task,
    pipeline_world,
    report,
    take,
    tick,
)


async def _overview(w) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/overview" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}/overview", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_overview_shows_what_runs_then_what_waits_for_me_and_the_week_s_spend(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        body = await _overview(w)
        assert [r["task_id"] for r in body["running"]] == [task_id]
        assert body["running"][0]["what"] == "plan" and body["needs_you"] == []

        await report(w, claimed, summary=PLAN)
        tick(w)
        body = await _overview(w)
        assert body["running"] == []
        assert [(n["task_id"], n["what"]) for n in body["needs_you"]] == [
            (task_id, "awaiting_plan_approval")]
        assert body["needs_you"][0]["can_review"] is True
        assert body["week"]["spent_usd"] > 0 and body["week"]["subscription_usd"] == 0
        assert body["complex"] == [] and body["autonomy"] == "L0"
        assert body["standalone_tasks"] == 1 and body["blocked"] == []


def test_a_cancelled_step_of_an_open_complex_task_is_blocked_and_a_finished_one_is_not():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from src.api.routers.factory import overview_out

    now = datetime.now(UTC)

    def t(tid, status, parent=None):  # noqa: ANN001,ANN202
        return SimpleNamespace(id=tid, title=tid, status=status, status_reason="",
                               parent_id=parent, size_class="complex" if parent is None else "",
                               updated_at=now)

    tasks = [t("open", "implementing"), t("s1", "cancelled", "open"),
             t("done", "cancelled"), t("s2", "cancelled", "done"), t("s3", "merged", "open")]
    body = overview_out(tasks, [], now)
    assert [(b["task_id"], b["what"], b["parent_title"]) for b in body["blocked"]] == [
        ("s1", "cancelled_step", "open")]


def test_a_failed_step_of_an_open_complex_task_needs_me_and_a_failed_task_is_blocked():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from src.api.routers.factory import overview_out

    now = datetime.now(UTC)

    def t(tid, status, parent=None, ago=0):  # noqa: ANN001,ANN202
        return SimpleNamespace(id=tid, title=tid, status=status, status_reason="",
                               parent_id=parent, size_class="complex" if parent is None else "",
                               updated_at=now - timedelta(days=ago))

    # A step that failed long ago still holds its open complex task.
    tasks = [t("open", "implementing"), t("s1", "failed", "open", ago=30),
             t("done", "failed"), t("s2", "failed", "done")]
    body = overview_out(tasks, [], now)
    assert [(n["task_id"], n["what"], n["parent_title"]) for n in body["needs_you"]] == [
        ("s1", "step_failed", "open")]
    assert sorted(b["task_id"] for b in body["blocked"]) == ["done", "s2"]


def test_a_server_run_waiting_while_no_server_runner_is_up_is_blocked():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from src.api.routers.factory import overview_out

    now = datetime.now(UTC)
    ago = lambda s: now - timedelta(seconds=s)  # noqa: E731

    def t(tid):  # noqa: ANN001,ANN202
        return SimpleNamespace(id=tid, title=tid, status="implementing", status_reason="",
                               parent_id=None, size_class="", updated_at=now)

    def r(tid, created, placement="server", status="pending"):  # noqa: ANN001,ANN202
        return SimpleNamespace(id=f"r-{tid}", task_id=tid, status=status, stage="implement",
                               placement=placement, created_at=created, started_at=None,
                               spent_usd=0, model_source="api_key", attempt=1)

    tasks = [t("long"), t("fresh"), t("local"), t("taken")]
    runs = [r("long", ago(600)), r("fresh", ago(30)), r("local", ago(600), "local"),
            r("taken", ago(600), status="active")]

    def blocked(heard):  # noqa: ANN001,ANN202
        return [(b["task_id"], b["what"]) for b in overview_out(tasks, runs, now,
                                                                heard)["blocked"]]

    # None up: the server run waiting past two minutes says so, and waits on.
    assert blocked([]) == [("long", "no_server_runner")]
    assert blocked([ago(3600)]) == [("long", "no_server_runner")]
    # A runner heard from lately (busy, or about to claim it): nothing to say.
    assert blocked([ago(3600), ago(20)]) == []
    # Runners not looked at (the default): nothing to say either.
    assert overview_out(tasks, runs, now)["blocked"] == []
