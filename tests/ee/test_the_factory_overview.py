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
