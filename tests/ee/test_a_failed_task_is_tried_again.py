# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A person tries a failed task again (POST /api/factory/tasks/{id}/retry).

From its start: back to ``new``, and the worker starts it as a new task, its
attempts counted afresh. From its implementation, while its plan stays
approved and its text unchanged: an implementation run at once, on that plan,
its attempts counted afresh; ``retry_from`` on the task says which one the
page offers. A task that has not failed is a 409.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from tests.ee.factory_pipeline_support import (
    API,
    PLAN,
    artifact,
    decide,
    new_task,
    pipeline_world,
    report,
    runs,
    take,
    task,
    tick,
    to_plan_gate,
)


async def _retry(w, task_id: str, **body):  # noqa: ANN202
    return await w.client.post(f"{API}/tasks/{task_id}/retry", json=body or None,
                               headers=w.h("owner_a", "ws-a"))


async def _detail(w, task_id: str) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/tasks/{{task_id}}" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_failed_task_is_tried_again_from_its_start(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        assert (await _retry(w, task_id)).status_code == 409      # not failed
        tick(w)
        for _ in range(2):
            await report(w, await take(w), outcome="error", summary="the engine crashed")
        assert task(w, task_id).status == "failed"
        assert (await _detail(w, task_id))["retry_from"] == "start"

        r = await _retry(w, task_id)
        assert r.status_code == 200 and r.json()["status"] == "new", r.text
        assert [a for a in w.audit if a["action"] == "factory.task_retried"]
        tick(w)
        assert task(w, task_id).status == "planning"
        await report(w, await take(w), summary=PLAN)
        assert task(w, task_id).status == "awaiting_plan_approval"


async def test_a_failed_implementation_is_tried_again_on_its_approved_plan(tmp_path,
                                                                          monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        for _ in range(2):
            await report(w, await take(w), outcome="error", summary="the engine crashed")
        assert task(w, task_id).status == "failed"
        assert (await _detail(w, task_id))["retry_from"] == "implement"

        assert (await _retry(w, task_id, **{"from": "plan"})).status_code == 422
        r = await _retry(w, task_id, **{"from": "implement"})
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text
        claimed = await take(w)
        assert claimed["stage"] == "implement" and claimed["plan"] == PLAN
        assert [r.stage for r in runs(w, task_id)].count("plan") == 1   # no new plan
        # Its attempts are counted afresh: one more failure leaves it its last.
        await report(w, claimed, outcome="error", summary="crashed again")
        assert task(w, task_id).status == "implementing"
        await report(w, await take(w), outcome="error", summary="and again")
        assert task(w, task_id).status == "failed"
        assert (await _detail(w, task_id))["retry_from"] == "implement"
        assert artifact(w, task_id, "base").structured["plan_id"] == artifact(
            w, task_id, "plan").id


async def test_a_plan_approved_on_text_that_changed_is_not_implemented_again(tmp_path,
                                                                            monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        for _ in range(2):
            await report(w, await take(w), outcome="error", summary="the engine crashed")
        with Session(w.engine) as s:
            from src.db.models import FactoryTask

            s.get(FactoryTask, task_id).snapshot_hash = "f" * 64
            s.commit()
        r = await _retry(w, task_id, **{"from": "implement"})
        assert r.status_code == 409 and "text changed" in r.text
        assert task(w, task_id).status == "failed"
