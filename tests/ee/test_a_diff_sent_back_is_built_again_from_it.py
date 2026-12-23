# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A person sends a diff back (POST …/diff/send-back), or tries a cancelled
task again (POST …/retry).

Sent back: the task goes to an implementation at once, on the approved plan,
its attempts counted afresh; that run is told what the person said and given
the sent-back series to start from; nothing became a branch. Once a new diff
answers it, the next attempt is told nothing of it. A diff that is not the one
shown is a 409. A task cancelled at the diff gate can be tried again from its
implementation, and its page says so.
"""

from __future__ import annotations

from tests.ee.factory_pipeline_support import (
    API,
    PLAN,
    artifact,
    decide,
    new_task,
    pipeline_world,
    remote_refs,
    report,
    runs,
    take,
    task,
    tick,
    to_diff_gate,
    work_on,
)


async def _detail(w, task_id: str) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/tasks/{{task_id}}" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_diff_sent_back_starts_its_implementation_from_it_with_the_reason(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        first = await to_diff_gate(w, task_id, tmp_path)
        assert task(w, task_id).status == "awaiting_diff_review"
        diff = artifact(w, task_id, "diff")
        r = await decide(w, task_id, "diff", "send-back", sha256="0" * 64, reason="x")
        assert r.status_code == 409

        r = await decide(w, task_id, "diff", "send-back", sha256=diff.sha256,
                         reason="run npm install for the lock file, then the tests")

        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text
        assert [a for a in w.audit if a["action"] == "factory.diff_sent_back"]
        assert not any(ref.startswith("refs/heads/celmis/") for ref in remote_refs(w))
        again = await take(w)
        assert again["stage"] == "implement" and again["run_id"] != first["run_id"]
        assert again["changes_requested"] == ("run npm install for the lock file, "
                                              "then the tests")
        assert again["previous_work"].startswith(f"# {again['repos'][0]['slug']}\n")
        assert "return 2" in again["previous_work"]
        assert again["rework"] is False

        # A new diff answers it: the attempt after that is told nothing of it.
        await work_on(w, again, tmp_path, {"app.py": "def fetch():\n    return 3\n"})
        tick(w)
        assert task(w, task_id).status == "awaiting_diff_review"
        newer = artifact(w, task_id, "diff")
        assert newer.id != diff.id
        r = await decide(w, task_id, "diff", "reject", sha256=newer.sha256, reason="no")
        assert r.status_code == 200
        assert task(w, task_id).status == "cancelled"
        assert (await _detail(w, task_id))["retry_from"] == "implement"
        r = await w.client.post(f"{API}/tasks/{task_id}/retry", json={"from": "implement"},
                                headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text
        third = await take(w)
        assert third.get("changes_requested") is None and third.get("previous_work") is None


async def test_a_task_started_again_after_its_implementation_gets_a_new_one(tmp_path,
                                                                            monkeypatch):
    # As a step rebuilt after its PR conflicted: back to NEW with a finished,
    # applied implementation behind it. That run is of the earlier start; the
    # new start's approved plan gets an implementation of its own.
    from sqlalchemy.orm import Session

    from src.db.models import FactoryTask
    from src.factory.transitions import transition

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        first = await to_diff_gate(w, task_id, tmp_path)
        with Session(w.engine) as s:
            assert transition(s, FactoryTask, task_id, expected="awaiting_diff_review",
                              target="cancelled")
            assert transition(s, FactoryTask, task_id, expected="cancelled", target="new")
            s.commit()
        tick(w)
        await report(w, await take(w), summary=PLAN)
        assert task(w, task_id).status == "awaiting_plan_approval"

        plan = artifact(w, task_id, "plan")
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)

        assert r.status_code == 200 and task(w, task_id).status == "implementing", r.text
        again = await take(w)
        assert again["stage"] == "implement" and again["run_id"] != first["run_id"]


async def test_an_applied_task_left_implementing_fails_with_why(tmp_path, monkeypatch):
    # Applying moves a task out of implementing first. One found implementing
    # with its implementation applied has lost its way: it says so and can be
    # tried again, instead of waiting for a run nobody makes.
    from sqlalchemy.orm import Session

    from src.db.models import FactoryTask
    from src.factory.transitions import transition

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path)
        with Session(w.engine) as s:
            assert transition(s, FactoryTask, task_id, expected="awaiting_diff_review",
                              target="implementing")
            s.commit()
        tick(w)

        t = task(w, task_id)
        assert t.status == "failed"
        assert "was applied, yet the task is still implementing" in t.status_reason
        assert [r.status for r in runs(w, task_id) if r.stage == "implement"] == ["complete"]
