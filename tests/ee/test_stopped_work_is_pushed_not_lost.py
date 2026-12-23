# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Work the factory has to stop is stopped with what it did pushed (design §15.9, §16.7 item 6).

Three things stop unfinished work: a person's access taken away, the
workspace's factory switched off, and the licence's end. In each, a run a
server runner holds is asked to stop (src/factory/stops.py), its runner
hands back the series of what the agent wrote so far, the instance pushes it
to the attempt's ``refs/celmis/…`` ref (src/ee/factory/winddown.py), and the
task ends ``cancelled`` with a reason that names the ref. No branch and no
pull request are made from it. History stays readable.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ee import runtime
from src.ee.factory import pipeline, winddown
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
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
    to_plan_gate,
    work_on,
)
from tests.ee.factory_runner_support import BASE, bearer, grant

FILES = {"app.py": "def fetch():\n    return 2\n"}


@pytest.fixture(autouse=True)
def _no_licence_ending(monkeypatch):
    """No memory of a licence ending between tests."""
    monkeypatch.setattr(winddown, "_ENDING", None)


async def _implementing(w) -> tuple[str, dict]:
    """A task with its implementation run claimed by the server runner, and
    the wind-down's result hook registered as its worker does at start-up
    (the world starts with the pipeline's alone)."""
    winddown.register_hooks()
    task_id = await new_task(w)
    sha = await to_plan_gate(w, task_id)
    r = await decide(w, task_id, "plan", "approve", sha256=sha)
    assert r.status_code == 200, r.text
    claimed = await take(w)
    assert claimed["stage"] == "implement"
    return task_id, claimed


async def _heartbeat(w, claimed: dict) -> dict:
    r = await w.client.post(f"{BASE}/runs/{claimed['run_id']}/heartbeat",
                            json={"lease": claimed["lease"]}, headers=bearer(w.runner_token))
    assert r.status_code == 200, r.text
    return r.json()


def _evidence(w, run_id: str) -> list:
    from src.db.models import FactoryEvidence

    with Session(w.engine) as s:
        return list(s.scalars(select(FactoryEvidence).where(FactoryEvidence.run_id == run_id)))


async def _hand_back_and_check(w, task_id: str, claimed: dict, reason: str) -> None:
    """The runner was told to stop; it hands back what the agent wrote, and the
    instance pushes it and ends the task with a reason that names the ref."""
    assert await _heartbeat(w, claimed) == {"action": "stop", "message": reason}
    await work_on(w, claimed, w.tmp, FILES)
    key = pipeline.task_key(task(w, task_id))
    ref = f"refs/celmis/{key}-a1"
    assert ref in remote_refs(w)
    assert f"refs/heads/celmis/{key}-a1" not in remote_refs(w)
    assert w.hosting.pulls == []
    [run] = [r for r in runs(w, task_id) if r.stage == "implement"]
    assert run.status == "cancelled"
    assert run.status_reason.startswith(reason) and ref in run.status_reason
    [ev] = [e for e in _evidence(w, run.id) if e.kind == "stopped_work"]
    assert ev.outcome == "passed" and ev.detail[A_REPO]["ref"] == ref
    done = task(w, task_id)
    assert done.status == "cancelled"
    assert reason in done.status_reason and ref in done.status_reason
    # History stays: the plan, its approval and both runs are all still there.
    assert artifact(w, task_id, "plan") is not None
    assert [r.stage for r in runs(w, task_id)] == ["implement", "plan"]


# ─── a person's access is taken away ─────────────────────────────────


async def test_revoking_access_stops_the_person_s_run_with_its_work_pushed(tmp_path, monkeypatch):
    from src.db.models import FactoryTask

    async with pipeline_world(tmp_path, monkeypatch) as w:
        w.tmp = tmp_path
        task_id, claimed = await _implementing(w)
        grant(w, "editor_a")
        with Session(w.engine) as s:
            s.get(FactoryTask, task_id).accountable_user_id = w.uid("editor_a")
            s.commit()
        r = await w.client.delete(f"{API}/access/{w.uid('editor_a')}",
                                  headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 204, r.text
        [revoked] = [a for a in w.audit if a["action"] == "factory.access_revoked"]
        assert revoked["detail"]["stopping_run_ids"] == [claimed["run_id"]]
        await _hand_back_and_check(w, task_id, claimed, "factory access ended")


async def test_a_stopped_run_that_says_it_is_complete_is_still_cancelled(tmp_path, monkeypatch):
    """The agent finished just as it was told to stop: no pull request is made
    from work whose person no longer has access."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        w.tmp = tmp_path
        task_id, claimed = await _implementing(w)
        with Session(w.engine) as s:
            winddown.switch_off(s, "wsid-a", by="test")
            s.commit()
        await work_on(w, claimed, tmp_path, FILES)
        tick(w)
        assert task(w, task_id).status == "cancelled"
        assert w.hosting.pulls == []


# ─── the workspace's factory is switched off ─────────────────────────


async def test_switching_the_workspace_off_stops_its_runs_and_refuses_new_ones(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        w.tmp = tmp_path
        task_id, claimed = await _implementing(w)
        waiting = await new_task(w, "Another one")
        r = await w.client.put(f"{API}/switch", json={"on": False},
                               headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200, r.text
        assert r.json()["on"] is False and r.json()["stopping_run_ids"] == [claimed["run_id"]]
        [off] = [a for a in w.audit if a["action"] == "factory.switched_off"]
        assert off["actor_id"] == w.uid("owner_a")
        # A task nothing worked on yet ends at once, with the reason.
        assert task(w, waiting).status == "cancelled"
        assert task(w, waiting).status_reason == winddown.SWITCHED_OFF
        # No new task starts, with a clear reason.
        r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
            "title": "Third", "description": "", "repo_slugs": [A_REPO]})
        assert r.status_code == 409 and r.json()["code"] == "factory_stopped"
        assert "switched off" in r.json()["detail"]
        await _hand_back_and_check(w, task_id, claimed, winddown.SWITCHED_OFF)

        # Switched on again, work starts again.
        r = await w.client.put(f"{API}/switch", json={"on": True},
                               headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200 and r.json()["on"] is True
        assert task(w, await new_task(w, "Fourth")).status == "new"


async def test_the_status_says_who_switched_the_workspace_off_and_when(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch) as w:
        h = w.h("owner_a", "ws-a")
        assert (await w.client.get(f"{API}/status", headers=h)).json()["switched_off"] is None
        assert (await w.client.put(f"{API}/switch", json={"on": False}, headers=h)).status_code == 200
        for who in ("owner_a", "member_a"):
            r = await w.client.get(f"{API}/status", headers=w.h(who, "ws-a"))
            assert r.status_code == 200, r.text
            off = r.json()["switched_off"]
            assert off["by"]["id"] == w.uid("owner_a") and off["at"]
        # Another workspace is not switched off.
        r = await w.client.get(f"{API}/status", headers=w.h("member_b", "ws-b"))
        assert r.json()["switched_off"] is None
        assert (await w.client.put(f"{API}/switch", json={"on": True}, headers=h)).status_code == 200
        assert (await w.client.get(f"{API}/status", headers=h)).json()["switched_off"] is None


async def test_a_task_waiting_at_its_plan_gate_does_not_start_a_run_while_off(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        r = await w.client.put(f"{API}/switch", json={"on": False},
                               headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200, r.text
        await decide(w, task_id, "plan", "approve", sha256=sha)
        assert [r.stage for r in runs(w, task_id)] == ["plan"]
        assert task(w, task_id).status == "cancelled"
        assert task(w, task_id).status_reason == winddown.SWITCHED_OFF


async def test_only_the_owner_or_the_superadmin_switches_the_factory(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        for who in ("admin_a", "editor_a", "member_a"):
            grant(w, who)
            r = await w.client.put(f"{API}/switch", json={"on": False},
                                   headers=w.h(who, "ws-a"))
            assert r.status_code == 403, (who, r.text)
        assert not [a for a in w.audit if a["action"].startswith("factory.switched")]
        r = await w.client.put(f"{API}/switch", json={"on": False}, headers=w.h("su", "ws-a"))
        assert r.status_code == 200, r.text
        # Switched off in workspace A only.
        with Session(w.engine) as s:
            assert winddown.switched_off(s, "wsid-a") is not None
            assert winddown.switched_off(s, "wsid-b") is None


async def test_a_run_not_handed_back_in_time_is_cancelled(tmp_path, monkeypatch):
    from src.factory import stops

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, claimed = await _implementing(w)
        await w.client.put(f"{API}/switch", json={"on": False}, headers=w.h("owner_a", "ws-a"))
        with Session(w.engine) as s:
            winddown.tick(s, runtime(w.app),
                          now=pipeline._now() + timedelta(seconds=stops.STOP_GRACE_SECONDS + 1))
        [run] = [r for r in runs(w, task_id) if r.stage == "implement"]
        assert (run.status, run.status_reason) == ("cancelled", winddown.NOT_HANDED_BACK)


# ─── the licence ends ────────────────────────────────────────────────


async def test_the_licence_s_end_stops_the_work_with_it_pushed_then_cancels_the_rest(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        w.tmp = tmp_path
        task_id, claimed = await _implementing(w)
        planning = await new_task(w, "Planned only")
        tick(w)
        rt = runtime(w.app)
        state, end = winddown.licence_state(rt)
        assert state == "live" and end is not None

        # Within the window before the end: every run is asked to stop, none starts.
        with Session(w.engine) as s:
            done = winddown.tick(s, rt, now=end - timedelta(minutes=5))
        assert claimed["run_id"] in done["asked"]
        reason = winddown._ENDING
        assert reason and reason.startswith("the Software Factory licence ends at")
        r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
            "title": "Too late", "description": "", "repo_slugs": [A_REPO]})
        assert r.status_code == 409 and r.json()["code"] == "factory_stopped"
        await _hand_back_and_check(w, task_id, claimed, reason)
        # The plan run nobody had claimed was cancelled at once; its task ends with it.
        [plan_run] = runs(w, planning)
        assert plan_run.status == "cancelled"

        # After the end: whatever is still at work ends, with the reason.
        with Session(w.engine) as s:
            winddown.tick(s, rt, now=end + timedelta(minutes=1))
        assert task(w, planning).status == "cancelled"
        assert winddown._ENDING == winddown.LICENCE_ENDED


async def test_a_trial_s_end_is_its_own_expiry(tmp_path, monkeypatch):
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        rt = runtime(w.app)
        state, end = winddown.licence_state(rt)
        assert state == "live"
        assert end == rt.license.expires_for("factory")
        assert winddown.licence_state(rt, end + timedelta(seconds=1)) == ("ended", None)


async def test_a_trial_paused_by_the_clock_is_not_ended(tmp_path, monkeypatch):
    """Pausing is not ending: nothing is cancelled for a clock set back."""
    from src.ee import installation
    from src.ee.factory import entitlement
    from tests.ee.factory_support import licensed_factory

    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        installation.observe_clock()
        later = installation._now() + timedelta(days=5)
        monkeypatch.setattr(installation, "_now", lambda: later)
        installation.observe_clock()
        monkeypatch.setattr(installation, "_now", lambda: later - timedelta(days=3))
        entitlement.forget_clock()
        rt = runtime(w.app)
        assert not entitlement.in_force(rt.license)
        assert winddown.licence_state(rt)[0] == "live"


async def test_a_stopped_plan_run_hands_back_nothing_and_its_task_ends(tmp_path, monkeypatch):
    """A plan run asked to stop hands back nothing and is cancelled with the reason."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        await w.client.put(f"{API}/switch", json={"on": False}, headers=w.h("owner_a", "ws-a"))
        assert (await _heartbeat(w, claimed))["action"] == "stop"
        await report(w, claimed, outcome="cancelled", summary=winddown.SWITCHED_OFF)
        assert task(w, task_id).status == "cancelled"
        assert winddown.SWITCHED_OFF in task(w, task_id).status_reason
