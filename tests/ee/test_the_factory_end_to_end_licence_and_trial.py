# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory's licence and trial end to end (release test plan,
section 4, items L1–L6).

The world is the e2e one (``e2e_world``) started with no licence, so the
superadmin enters keys the way the licence page does: ``PUT /api/license``.
A trial key entered there is verified, admitted to the installation's trial
ledger and applied; the factory routes appear, and a small plan run goes
through the runner API under the trial. What a person sees is read back
through the AGPL status and task pages; what a runner sees, through the
runner routes.

The integration branch also stops held work before a trial ends, with the
work pushed (L4, its wind-down), and pauses a running trial at once for a
clock set back (L5); on main those two are strict xfails.

Not here (no browser, no real clock): the Factory section's empty state and
the "buy the module" page are UI; the tests pin the API they read.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

from tests.ee.factory_e2e_support import (
    API,
    HAS_TRIAL_PAUSE,
    HAS_WIND_DOWN,
    REPO,
    RUNNER,
    FakeRunner,
    create_task,
    e2e_world,
    gap_unless,
    lapse,
    make_engine,
    no_tasks,
    run_row,
    seed_run,
    task_key,
    task_row,
    to_implementing,
)
from tests.ee.factory_runner_support import server_runner
from tests.ee.licensing import mint_test_license, mint_test_trial, trust_test_trial_key

LICENSE = "/api/license"
TRIAL_EXPIRED = "The Celmis Enterprise licence for this feature has expired"
PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."


def here() -> str:
    from src.ee import installation

    return installation.installation_id()


async def enter_key(w, token: str):
    """The licence page: the superadmin pastes a key."""
    return await w.client.put(LICENSE, headers=w.h("su", "ws-a"), json={"token": token})


async def status(w, who: str = "owner_a"):
    r = await w.client.get(f"{API}/status", headers=w.h(who, "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def on_a_trial(w) -> None:
    """A trial for this installation, entered on the licence page."""
    no_tasks(w)
    r = await enter_key(w, mint_test_trial(here(), jti="trial-e2e-1"))
    assert r.status_code == 200, r.text


class Clock:
    """``src.ee.installation._now``, set back by hand."""

    def __init__(self) -> None:
        self.real = datetime.now(UTC)
        self.now = self.real

    def __call__(self) -> datetime:
        return self.now


# ─── L1: no licence ──────────────────────────────────────────────────


@pytest.mark.parametrize("features", [(), ("sso",)])
async def test_without_a_factory_licence_no_factory_route_answers_and_the_status_says_so(
        tmp_path, monkeypatch, features):
    """L1: without a licence (or one for another module) the runner and access
    routes are not there, a task cannot be created, and the AGPL status says
    unlicensed and gives the installation id a trial is issued for."""
    async with e2e_world(tmp_path, monkeypatch, features=features) as w:
        h = w.h("owner_a", "ws-a")
        uid = w.uid("member_a")
        # POST /tasks has an AGPL GET sibling: the path is there, the method is not.
        assert (await create_task(w)).status_code == 405
        assert (await w.client.get(f"{API}/access", headers=h)).status_code == 404
        assert (await w.client.put(f"{API}/access/{uid}", headers=h)).status_code == 404
        assert (await w.client.delete(f"{API}/access/{uid}", headers=h)).status_code == 404
        assert (await w.client.post(f"{RUNNER}/register", headers=h, json={})
                ).status_code == 404
        _, token = server_runner(w)
        assert (await FakeRunner(w, token).claim()).status_code == 404
        body = await status(w)
        assert body["licensed"] is False and body["trial"] is False
        assert body["ended"] is False and body["limits"] is None
        assert body["expires_at"] is None
        assert body["installation_id"] == here()
        # What exists stays readable: the list answers (empty) for a person with access.
        r = await w.client.get(f"{API}/tasks", headers=h)
        assert r.status_code == 200 and r.json()["tasks"] == []


# ─── L2: a trial turns the factory on ────────────────────────────────


async def test_a_trial_for_this_installation_turns_the_factory_on_and_a_plan_run_goes_through(
        tmp_path, monkeypatch):
    """L2: a trial key signed by the trial key id and bound to this
    installation, entered on the licence page, mounts the factory: status says
    trial with its limits, seats stay at the free limit, SSO and analytics stay
    off; a task is created under it and its plan run is claimed, reported and
    finished through the runner API."""
    from src.ee import runtime
    from src.ee.sso import allowance
    from src.users import seats

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        no_tasks(w)
        assert (await create_task(w)).status_code == 405
        r = await enter_key(w, mint_test_trial(here(), jti="trial-e2e-1"))
        assert r.status_code == 200, r.text
        (key,) = r.json()["keys"]
        assert key["type"] == "trial" and key["features"] == ["factory"]
        assert key["seats"] == seats.FREE_SEATS and key["problem"] is None
        assert r.json()["license"]["seats"] == seats.FREE_SEATS

        body = await status(w)
        assert body["licensed"] is True and body["trial"] is True and body["ended"] is False
        assert body["limits"] == {"tasks": 2, "repos": 1} and body["tasks_used"] == 0
        assert body["installation_id"] == here()

        lic = runtime(w.app).license
        assert lic.grants("factory") and not lic.grants("sso") and not lic.grants("analytics")
        assert "analytics" not in runtime(w.app).mounted
        assert seats.current_limits() == seats.COMMUNITY_LIMITS
        assert allowance.effective() == (allowance.FREE_SSO_SEATS, False)

        created = await create_task(w)
        assert created.status_code == 201, created.text
        task_id = created.json()["id"]
        made = [a for a in w.audit if a.get("action") == "factory.task_created"]
        assert made and made[-1]["detail"]["trial"] is True

        _, token = server_runner(w)
        run_id = seed_run(w, task_id, stage="plan")
        planned = await FakeRunner(w, token).work(make_engine("plan"))
        assert planned.run_id == run_id
        assert planned.result_status == 200, planned.result
        assert planned.outcome == "complete" and "README.md" in planned.messages
        assert run_row(w, run_id).status == "complete"

        page = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
        assert page.status_code == 200
        assert [(r["id"], r["status"]) for r in page.json()["runs"]] == [(run_id, "complete")]
        body = await status(w)
        assert body["tasks_used"] == 1 and body["repos_used"] == 1
        assert body["trial_repos"] == [REPO]


# ─── L3: trials that are refused ─────────────────────────────────────

OTHER_INSTALLATION = "00000000-0000-4000-8000-000000000000"


@pytest.mark.parametrize("bend, reason", [
    ({"installation_id": OTHER_INSTALLATION},
     "This trial key was issued for another installation. Ask for one for the "
     "installation id shown on this page."),
    ({"features": ["factory", "sso"]},
     "Not a valid Celmis licence: a trial key may grant only factory."),
    ({"days": 15}, "Not a valid Celmis licence: a trial key may last at most 14 days."),
    ({"trial": None}, "Not a valid Celmis licence: a trial key without the trial claim."),
], ids=["another-installation", "extra-features", "too-long", "no-trial-claim"])
async def test_a_trial_key_that_bends_its_terms_is_refused_with_its_reason(
        tmp_path, monkeypatch, bend, reason):
    """L3: a trial for another installation, with extra features, lasting too
    long, or signed by the trial key without ``trial: true`` is refused on the
    licence page with the reason; nothing is stored, the installation's one
    trial is not used up, and the factory stays off."""
    from src.ee import installation

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        no_tasks(w)
        kwargs = dict(bend)
        inst = kwargs.pop("installation_id", here())
        r = await enter_key(w, mint_test_trial(inst, jti="trial-bent-1", **kwargs))
        assert r.status_code == 422, r.text
        assert r.json() == {"detail": reason}
        assert installation.trials_used() == []
        state = (await w.client.get(LICENSE, headers=w.h("su", "ws-a"))).json()
        assert state["keys"] == [] and state["license"] is None
        assert (await status(w))["licensed"] is False
        assert (await create_task(w)).status_code == 405
        # The trial is still there to take.
        ok = await enter_key(w, mint_test_trial(here(), jti="trial-good-1"))
        assert ok.status_code == 200, ok.text
        assert (await status(w))["trial"] is True


# ─── L4: the task limit and the end of a trial ───────────────────────


async def test_a_trial_refuses_its_third_task_and_after_it_ends_only_reading_is_left(
        tmp_path, monkeypatch):
    """L4: the third task on a 2-task trial is refused with 402 trial_limit;
    once the trial has run out, creating stops (403), the task and run pages
    stay readable, and a runner's claim and reports are refused."""
    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        await on_a_trial(w)
        first = await create_task(w)
        assert first.status_code == 201, first.text
        assert (await create_task(w, title="Say goodbye")).status_code == 201
        third = await create_task(w, title="One too many")
        assert third.status_code == 402
        assert third.json() == {"detail": "The trial covers 2 tasks, and they are used.",
                                "code": "trial_limit"}
        assert (await status(w))["tasks_used"] == 2

        task_id = first.json()["id"]
        _, token = server_runner(w)
        run_id = seed_run(w, task_id, stage="plan")
        runner = FakeRunner(w, token)
        got = await runner.claim()
        assert got.status_code == 200, got.text
        lease = got.json()["lease"]

        lapse(w)
        r = await create_task(w, title="After the end")
        assert r.status_code == 403 and r.json()["detail"] == TRIAL_EXPIRED
        h = w.h("owner_a", "ws-a")
        assert (await w.client.get(f"{API}/tasks", headers=h)).status_code == 200
        assert (await w.client.get(f"{API}/tasks/{task_id}", headers=h)).status_code == 200
        assert (await w.client.get(f"{API}/runs/{run_id}", headers=h)).status_code == 200
        assert (await w.client.put(f"{API}/access/{w.uid('member_a')}", headers=h)
                ).status_code == 403
        for refused in (await runner.claim(), await runner.heartbeat(run_id, lease)):
            assert refused.status_code == 403
            assert refused.json()["detail"] == TRIAL_EXPIRED
        body = await status(w)
        assert body["licensed"] is False and body["ended"] is True
        assert body["expires_at"] is not None


@gap_unless(HAS_WIND_DOWN, "a trial that runs out stops nothing: the runner routes refuse "
            "the run's heartbeat and result, so its work cannot be pushed",
            raises=AssertionError)
async def test_work_running_when_a_trial_ends_is_stopped_with_its_work_pushed(
        tmp_path, monkeypatch):
    """L4 (integration): in the window before the trial's end the wind-down
    asks every held run to stop. The runner holding the task's implementation
    (the agent has written its change and waits on a question) is told so at
    its next heartbeat, hands back the series of what the agent wrote, and the
    instance pushes it to the attempt's refs/celmis ref (no pull request);
    the run and its task end cancelled with a reason that names the ref. Once
    the trial has ended, the runner's claim is refused."""
    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        await on_a_trial(w)
        task_id = (await create_task(w)).json()["id"]
        runner = FakeRunner(w, server_runner(w)[1])
        await to_implementing(w, runner, task_id)

        async def the_end_nears(run_id, event):  # noqa: ANN001
            from sqlalchemy.orm import Session

            from src.ee import runtime
            from src.ee.factory import winddown

            rt = runtime(w.app)
            state, end = winddown.licence_state(rt)
            assert state == "live" and end is not None
            with Session(w.engine) as s:
                done = winddown.tick(s, rt, now=end - timedelta(minutes=5))
            assert run_id in done["asked"]
            return "allow"

        stopped = await runner.work(make_engine("halfway"), answer=the_end_nears)
        assert stopped.told["action"] == "stop", stopped.told
        reason = stopped.told["message"]
        assert reason.startswith("the Software Factory licence ends at"), reason
        assert stopped.result_status == 200, stopped.result
        ref = f"refs/celmis/{task_key(task_id)}-a1"
        assert w.host.show(w.host.refs()[ref], "README.md") == "hello world\n"
        assert w.hosting.pulls == []
        row = run_row(w, stopped.run_id)
        assert row.status == "cancelled" and ref in row.status_reason
        assert reason in row.status_reason
        task = task_row(w, task_id)
        assert task.status == "cancelled" and ref in task.status_reason

        lapse(w)
        refused = await runner.claim()
        assert (refused.status_code, refused.json()["detail"]) == (403, TRIAL_EXPIRED)


# ─── L5: a clock set back ────────────────────────────────────────────


async def test_a_clock_set_back_more_than_a_day_stops_the_trial_and_less_does_not(
        tmp_path, monkeypatch):
    """L5: on a trial, a clock 20 hours behind the latest time seen still
    creates a task; three days behind, creating is refused with the reason and
    the trial's slot is not used; at the next start the trial is not applied
    and the factory routes go, and they come back once the clock is right."""
    from src.ee import installation, reload_license

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        await on_a_trial(w)
        clock = Clock()
        monkeypatch.setattr(installation, "_now", clock)

        clock.now = clock.real - timedelta(hours=20)
        assert (await create_task(w)).status_code == 201

        clock.now = clock.real - timedelta(days=3)
        r = await create_task(w, title="Back in time")
        assert r.status_code == 403
        assert r.json()["detail"] == "the clock is more than a day behind the latest time seen"
        assert installation.tasks_used() == 1

        reload_license(w.app)  # what a restart does
        assert (await create_task(w, title="After a restart")).status_code == 405
        assert (await status(w))["licensed"] is False

        clock.now = clock.real
        reload_license(w.app)
        body = await status(w)
        assert body["licensed"] is True and body["trial"] is True
        assert (await create_task(w, title="Clock put right")).status_code == 201


@gap_unless(HAS_TRIAL_PAUSE, "the clock is checked only when a task is created and when the "
            "licence is loaded: the status and the runner routes keep a trial on with the clock "
            "behind", raises=AssertionError)
async def test_a_clock_set_back_more_than_a_day_turns_the_running_trial_off(
        tmp_path, monkeypatch):
    """L5 (integration): with the clock more than a day behind, the trial in
    force is paused at once, not only for new tasks: the status says so (not
    ended), and a runner's claim is refused. A process trusts a clock it found
    in order for a minute; the test lets that minute pass."""
    from src.ee import installation

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        await on_a_trial(w)
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id, stage="plan")
        _, token = server_runner(w)
        clock = Clock()
        monkeypatch.setattr(installation, "_now", clock)
        clock.now = clock.real - timedelta(days=3)
        if HAS_TRIAL_PAUSE:
            from src.ee.factory import entitlement

            entitlement.forget_clock()
        body = await status(w)
        assert body["licensed"] is False and body["ended"] is False, body
        refused = await FakeRunner(w, token).claim()
        assert refused.status_code == 403, refused.text
        assert "clock" in refused.json()["detail"], refused.json()
        assert run_row(w, run_id).status == "pending", "paused, not ended: nothing is cancelled"


# ─── L6: a paid key for another module beside an ended trial ─────────


async def test_a_paid_key_without_factory_and_an_ended_trial_offer_to_buy_and_keep_the_seats(
        tmp_path, monkeypatch):
    """L6: a paid key for SSO with 12 seats beside a trial that ran out: the
    factory is off and its status says the trial ended (what the page turns
    into the offer to buy the module); the paid key's seats are in force."""
    from src.ee import license as lic
    from src.ee import mount_enterprise, runtime
    from src.users import seats

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        no_tasks(w)
        ended = mint_test_trial(here(), jti="trial-ended-1",
                                now=int(time.time()) - 15 * 86_400, days=14)
        paid = mint_test_license(["sso"], seats=12)
        mount_enterprise(w.app, env={lic.ENV_KEY: f"{paid} {ended}"})
        body = await status(w)
        assert body["licensed"] is False and body["trial"] is False
        assert body["ended"] is True and body["expires_at"] is not None
        assert body["limits"] is None
        assert (await create_task(w)).status_code == 405
        assert runtime(w.app).license.grants("sso")
        assert seats.current_limits().seats == 12
        state = (await w.client.get(LICENSE, headers=w.h("su", "ws-a"))).json()
        assert state["license"]["seats"] == 12
        problems = {k["type"]: k["problem"] for k in state["keys"]}
        assert problems == {"paid": None, "trial": "expired"}


async def test_a_trial_that_runs_out_beside_a_paid_key_leaves_the_paid_seats(
        tmp_path, monkeypatch):
    """L6: the same while the process runs: the trial beside a paid SSO key
    runs out; the factory stops and says it ended, the paid seats stay."""
    from src.ee import license as lic
    from src.ee import mount_enterprise
    from src.users import seats

    trust_test_trial_key(monkeypatch)
    async with e2e_world(tmp_path, monkeypatch, features=()) as w:
        no_tasks(w)
        paid = mint_test_license(["sso"], seats=12)
        mount_enterprise(w.app, env={lic.ENV_KEY: f"{paid} {mint_test_trial(here())}"})
        assert (await status(w))["trial"] is True
        assert (await create_task(w)).status_code == 201
        lapse(w, paid=False, trial=True)
        body = await status(w)
        assert body["licensed"] is False and body["ended"] is True
        r = await create_task(w, title="After the end")
        assert r.status_code == 403 and r.json()["detail"] == TRIAL_EXPIRED
        assert seats.current_limits().seats == 12
