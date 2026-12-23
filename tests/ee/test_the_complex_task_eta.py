# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A complex task's ETA (src/ee/factory/eta.py): a range from the workspace's
own stage times, and nothing at all without enough of them."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.ee.factory import eta

PAST = {"stages": {"spec/server": [1.0, 1.0, 1.0], "plan/server": [0.5, 0.5, 0.5],
                   "implement/server": [1.0, 2.0, 3.0], "verify/server": [0.25] * 3},
        "waits": [1.0, 2.0, 3.0], "steps": [2, 2, 4]}


def _task(status: str) -> SimpleNamespace:
    return SimpleNamespace(workspace_id="ws", status=status)


@pytest.fixture
def past(monkeypatch):
    monkeypatch.setattr(eta, "history", lambda session, ws: PAST)


def test_a_task_not_split_yet_is_taken_to_have_the_workspace_s_usual_steps(past):
    out = eta.estimate(None, _task("specifying"), [], placement="server", gates_left=4,
                       level="L0")
    # spec + plan, then 2 steps (the median) of plan, implement and verify.
    assert out == {"basis": "history", "gates_left": 4, "low_hours": 7.0,
                   "high_hours": 8.2, "people_hours": 8.0}


def test_only_what_the_steps_still_run_counts(past):
    steps = [_task("merged"), _task("verifying"), _task("implementing")]
    out = eta.estimate(None, _task("implementing"), steps, placement="server", gates_left=0,
                       level="L2")
    assert (out["low_hours"], out["high_hours"], out["people_hours"]) == (2.5, 3.1, 0.0)


def test_too_little_history_gives_no_number(monkeypatch):
    thin = {**PAST, "stages": {**PAST["stages"], "implement/server": [1.0, 2.0]}}
    monkeypatch.setattr(eta, "history", lambda session, ws: thin)
    out = eta.estimate(None, _task("specifying"), [], placement="server", gates_left=2,
                       level="L0")
    assert out == {"basis": "no_history", "gates_left": 2}


async def test_the_history_is_read_from_the_workspace_s_runs_and_decisions(tmp_path,
                                                                          monkeypatch):
    """history() on a real database: completed runs by stage and placement,
    and a person's wait at a gate (Celmis's own decisions are not waits)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy.orm import Session

    from tests.ee.factory_pipeline_support import (
        artifact,
        decide,
        new_task,
        pipeline_world,
        to_plan_gate,
    )

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        r = await decide(w, task_id, "plan", "approve", sha256=sha)
        assert r.status_code == 200, r.text
        eta._cache.clear()
        with Session(w.engine) as s:
            past = eta.history(s, artifact(w, task_id, "plan").workspace_id,
                               now=datetime.now(UTC) + timedelta(seconds=1))
        assert len(past["stages"].get("plan/server") or []) == 1
        assert len(past["waits"]) == 1 and past["waits"][0] >= 0
