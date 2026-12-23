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


def test_a_stage_thin_where_the_task_runs_is_counted_from_every_placement(monkeypatch):
    # Two local implement runs are too few; with the server's three they are five.
    mixed = {**PAST, "stages": {**PAST["stages"], "implement/local": [1.0, 1.0],
                                "plan/local": [0.5] * 3}}
    monkeypatch.setattr(eta, "history", lambda session, ws: mixed)
    out = eta.estimate(None, _task("implementing"), [_task("implementing")],
                       placement="local", gates_left=0, level="L2")
    assert out["basis"] == "history"
    assert (out["low_hours"], out["high_hours"]) == (1.25, 2.45)
    # A stage too thin everywhere still gives no number.
    bare = {**PAST, "stages": {"implement/local": [1.0], "implement/server": [1.0],
                               "verify/server": [0.25] * 3}}
    monkeypatch.setattr(eta, "history", lambda session, ws: bare)
    out = eta.estimate(None, _task("implementing"), [_task("implementing")],
                       placement="local", gates_left=0, level="L2")
    assert out["basis"] == "no_history"


@pytest.mark.parametrize("level", ["L0", "L2"])
def test_the_eta_grows_with_each_step_not_started(past, level):
    from src.ee.factory.complex import _gates_left

    parent = _task("implementing")

    def eta_for(n: int) -> dict:
        steps = [_task("new") for _ in range(n)]
        return eta.estimate(None, parent, steps, placement="server",
                            gates_left=_gates_left(parent, steps, level), level=level)

    one = eta_for(1)
    # A step: plan 0.5 + implement 2.0 + verify 0.25 at p50; 3 gates at L0.
    assert one["low_hours"] == 2.75
    for n in (2, 4):
        out = eta_for(n)
        assert out["low_hours"] == pytest.approx(one["low_hours"] * n)
        assert out["high_hours"] == pytest.approx(one["high_hours"] * n)
        assert out["people_hours"] == pytest.approx(one["people_hours"] * n)
        assert out["gates_left"] == one["gates_left"] * n


def test_steps_of_complex_tasks_set_the_pace_once_there_are_enough(monkeypatch):
    # The workspace's usual tasks implement in an hour; its steps take five.
    steps_too = {**PAST, "step_stages": {"implement/server": [5.0, 5.0, 5.0]}}
    monkeypatch.setattr(eta, "history", lambda session, ws: steps_too)
    out = eta.estimate(None, _task("implementing"), [_task("implementing")],
                       placement="server", gates_left=0, level="L2")
    assert out["low_hours"] == 5.25
    # Two steps behind it are too few: the usual tasks' times count.
    few = {**PAST, "step_stages": {"implement/server": [5.0, 5.0]}}
    monkeypatch.setattr(eta, "history", lambda session, ws: few)
    out = eta.estimate(None, _task("implementing"), [_task("implementing")],
                       placement="server", gates_left=0, level="L2")
    assert out["low_hours"] == 2.25


def test_each_gate_ahead_is_counted_on_its_own():
    from src.ee.factory.complex import _gates_left

    parent = _task("implementing")
    # One step waits for its merge; four have not been planned yet.
    steps = [_task("pr_open"), *[_task("new") for _ in range(4)]]
    assert _gates_left(parent, steps, "L0") == 1 + 4 * 3
    # A policy that pushes before the diff review has no diff gate.
    assert _gates_left(parent, steps, "L0", diff_gate=False) == 1 + 4 * 2
    # L1: the merges only; L2: nothing.
    assert _gates_left(parent, steps, "L1") == 5
    assert _gates_left(parent, steps, "L2") == 0
    # Merged and cancelled steps wait for nobody; a step under review still
    # waits for its diff and its merge.
    done = [_task("merged"), _task("cancelled"), _task("awaiting_diff_review")]
    assert _gates_left(parent, done, "L0") == 2
    # A task still at its spec: the spec and the steps' approval come first.
    assert _gates_left(_task("awaiting_spec_approval"), [], "L0") == 2
    assert _gates_left(_task("awaiting_spec_approval"), [], "L1") == 1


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
        assert past["step_stages"] == {}    # a task, not a complex task's step
        assert len(past["waits"]) == 1 and past["waits"][0] >= 0
