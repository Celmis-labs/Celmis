# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A task's runs go through the runner API end to end: a fake engine (the real
ACP engine running a fake agent) and a fake git host around the real routes.

A manual task, a plan run, an implement run whose patch becomes bot commits on
the host (its code fetched as a bundle and its series uploaded through the
runner API where the branch serves them: integration), a run that waits for a person, a run that goes silent, and a runner
that is revoked mid-run. Each step is read back through the pages a person
reads (``GET /api/factory/tasks/{id}``, ``/runs/{id}``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from tests.ee.factory_e2e_support import (
    API,
    HAS_DATA_PLANE,
    RUNNER,
    FakeRunner,
    create_task,
    e2e_world,
    land_patches,
    make_engine,
    run_row,
    seed_run,
    stored_events,
    task_key,
)
from tests.ee.factory_runner_support import server_runner

PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."


async def test_a_manual_task_is_planned_then_implemented_onto_a_celmis_ref(tmp_path, monkeypatch):
    async with e2e_world(tmp_path, monkeypatch) as w:
        created = await create_task(w)
        assert created.status_code == 201, created.text
        task_id = created.json()["id"]
        _, token = server_runner(w)
        runner = FakeRunner(w, token)

        plan_run = seed_run(w, task_id, stage="plan")
        planned = await runner.work(make_engine("plan"))
        assert planned.run_id == plan_run
        assert planned.result_status == 200, planned.result
        assert planned.outcome == "complete"
        assert PLAN in planned.messages
        assert planned.patch is None, "a plan run changes nothing"
        row = run_row(w, plan_run)
        assert row.status == "complete"
        assert row.spent_usd and row.spent_usd > 0
        assert row.finished_at is not None
        stored = stored_events(w, plan_run)
        assert [e["seq"] for e in stored] == list(range(len(stored))), "in order, none lost"
        assert {e["run_id"] for e in stored} == {plan_run}
        said = "".join(e["text"] for e in stored if e["event"] == "message")
        assert PLAN in said, "the run page shows the plan the agent wrote"

        impl_run = seed_run(w, task_id, stage="implement", plan=PLAN)
        done = await runner.work(make_engine("implement"))
        assert done.run_id == impl_run
        assert done.result_status == 200, done.result
        assert done.patch is not None
        patch, _ = done.patch
        assert patch.commits == 1
        assert done.result["patches"][0]["sha256"] == patch.sha256
        # Where the runner API serves a server run's code (integration), the
        # runner fetched the bundle and uploaded the series it names there.
        assert runner.fetched == ([plan_run, impl_run] if HAS_DATA_PLANE else [])
        assert runner.uploaded == ([impl_run] if HAS_DATA_PLANE else [])

        shas = land_patches(w, done)
        refs = w.host.celmis_refs()
        assert refs == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
        assert w.host.show(shas[-1], "README.md") == "hello world\n"
        assert "return 42" in w.host.show(shas[-1], "src/feature.py")
        assert "refs/heads/main" in w.host.refs(), "main is never touched"

        page = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
        assert page.status_code == 200, page.text
        statuses = {r["id"]: r["status"] for r in page.json()["runs"]}
        assert statuses == {plan_run: "complete", impl_run: "complete"}
        run_page = await w.client.get(f"{API}/runs/{impl_run}", headers=w.h("owner_a", "ws-a"))
        assert run_page.status_code == 200
        text = run_page.text
        assert done.claim.lease not in text, "a lease never reaches a page"


async def test_a_run_waits_for_a_person_and_carries_on_after_the_answer(tmp_path, monkeypatch):
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = server_runner(w)
        run_id = seed_run(w, task_id, stage="implement", plan=PLAN)
        while_waiting = []

        async def person(rid, event):  # noqa: ANN001
            while_waiting.append((run_row(w, rid).status, str(event.type)))
            return "allow"

        done = await FakeRunner(w, token).work(make_engine("ask"), answer=person)
        assert while_waiting == [("awaiting_input", "permission")]
        assert "ANSWER allow-once" in done.messages
        assert done.result_status == 200
        assert run_row(w, run_id).status == "complete"


async def test_a_run_whose_runner_goes_silent_is_marked_stale(tmp_path, monkeypatch):
    from src.factory.sweeper import sweep_stale_runs

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = server_runner(w)
        run_id = seed_run(w, task_id)
        runner = FakeRunner(w, token)
        got = await runner.claim()
        assert got.status_code == 200
        lease = got.json()["lease"]
        assert (await runner.heartbeat(run_id, lease)).status_code == 200
        with Session(w.engine) as s:
            swept = sweep_stale_runs(s, now=datetime.now(UTC) + timedelta(minutes=30),
                                     stale_after=120)
        assert swept, "the silent run is swept"
        row = run_row(w, run_id)
        assert row.status not in {"active", "pending"}
        assert "heartbeat" in (row.status_reason or "")
        late = await runner.post(run_id, "result", {
            "placement": "server", "lease": lease, "outcome": "complete", "summary": "late"})
        assert late.status_code == 409, "a swept run takes no result"


async def test_a_revoked_server_runner_loses_its_run(tmp_path, monkeypatch):
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        runner_id, token = server_runner(w)
        run_id = seed_run(w, task_id)
        runner = FakeRunner(w, token)
        lease = (await runner.claim()).json()["lease"]
        gone = await w.client.post(f"{RUNNER}/runners/{runner_id}/revoke",
                                   headers=w.h("owner_a", "ws-a"))
        assert gone.status_code == 204, gone.text
        assert run_row(w, run_id).status == "cancelled"
        after = await runner.heartbeat(run_id, lease)
        assert after.status_code == 401, "a revoked runner's token opens nothing"
