# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A clock moved back more than a day turns the factory trial off (design §17.6 item 8).

The check is the per-request licence check of every factory route and the
pipeline's own question (``entitlement.in_force``), not only the creation of a
task: the trial is paused, with the reason shown on the page, and nothing of
it is used up, so a corrected clock turns it back on. A paid key is never
asked about the clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.ee import installation, runtime
from src.ee import license as lic
from src.ee.factory import entitlement
from tests.api.rbac_world import A_REPO
from tests.ee.factory_support import API, licensed_factory

NEW = {"title": "Add a retry", "description": "", "repo_slugs": [A_REPO]}


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def clock(monkeypatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(installation, "_now", c)
    return c


def _set_back(clock: _Clock, by: timedelta) -> None:
    """The mark moves to now, then the clock goes back by ``by``."""
    installation.observe_clock()
    clock.now -= by
    entitlement.forget_clock()


def _no_tasks(w) -> None:
    """The seeded tasks name three repositories, more than a trial counts."""
    from sqlalchemy import delete
    from sqlalchemy.orm import Session

    from src.db import models as m

    with Session(w.engine) as s:
        for model in (m.FactoryEvidence, m.FactoryRun, m.FactoryApproval, m.FactoryArtifact,
                      m.FactoryTask):
            s.execute(delete(model))
        s.commit()


async def _status(w) -> dict:
    r = await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_clock_set_back_more_than_a_day_pauses_the_trial(tmp_path, monkeypatch, clock):
    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        assert entitlement.in_force(runtime(w.app).license)
        _set_back(clock, timedelta(days=3))
        assert not entitlement.in_force(runtime(w.app).license)
        body = await _status(w)
        assert body["licensed"] is False and body["ended"] is False
        assert body["suspended"] == lic.TRIAL_CLOCK_BEHIND
        r = await w.client.post(f"{API}/tasks", json=NEW, headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 403
        assert "paused" in r.json()["detail"] and "clock" in r.json()["detail"]
        r = await w.client.get(f"{API}/access", headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 403
        assert installation.tasks_used() == 0


async def test_a_corrected_clock_turns_the_trial_back_on(tmp_path, monkeypatch, clock):
    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        _no_tasks(w)
        _set_back(clock, timedelta(days=3))
        assert (await _status(w))["suspended"] == lic.TRIAL_CLOCK_BEHIND
        clock.now += timedelta(days=3)
        body = await _status(w)
        assert body["licensed"] is True and body["suspended"] is None
        r = await w.client.post(f"{API}/tasks", json=NEW, headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 201, r.text


async def test_a_few_hours_behind_is_tolerated(tmp_path, monkeypatch, clock):
    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        _set_back(clock, timedelta(hours=20))
        body = await _status(w)
        assert body["licensed"] is True and body["suspended"] is None
        assert entitlement.in_force(runtime(w.app).license)


async def test_a_trial_ledger_that_cannot_be_read_pauses_the_trial(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        def broken():
            raise OSError("database is down")

        monkeypatch.setattr(installation, "_engine", broken)
        entitlement.forget_clock()
        assert not entitlement.in_force(runtime(w.app).license)
        assert entitlement.trial_problem(runtime(w.app).license) == installation.LEDGER_UNREADABLE


async def test_a_paid_factory_key_is_never_asked_about_the_clock(tmp_path, monkeypatch, clock):
    async with licensed_factory(tmp_path, monkeypatch, ("factory",)) as w:
        _set_back(clock, timedelta(days=30))
        assert entitlement.in_force(runtime(w.app).license)
        body = await _status(w)
        assert body["licensed"] is True and body["suspended"] is None
        r = await w.client.get(f"{API}/access", headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200


async def test_a_paid_key_beside_the_trial_keeps_the_factory_on(tmp_path, monkeypatch, clock):
    async with licensed_factory(tmp_path, monkeypatch, ("factory",), trial=True) as w:
        _set_back(clock, timedelta(days=30))
        assert entitlement.in_force(runtime(w.app).license)
        assert (await _status(w))["suspended"] is None
