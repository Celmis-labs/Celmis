# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A run that ended because the model provider could not be reached (a
connection that failed, a 5xx from its API) is the machine's failure, not
the agent's: it is not one of the task's attempts. The next run waits a
while, longer each time, and after MAX_UNREACHABLE of them in a row the task
fails, saying so. On fac four such runs in twenty minutes once failed a step
that then waited fourteen hours for a person."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from src.ee.factory import pipeline
from src.factory import model_key
from tests.ee.factory_pipeline_support import (
    new_task,
    pipeline_world,
    report,
    runs,
    set_policy,
    take,
    task,
    tick,
)

DOWN = ("the engine failed the turn: Internal error: API Error: 500 Cannot connect to host "
        "api.anthropic.com:443 ssl:default [Connect call failed]")


def _tick_at(w, now: datetime) -> None:
    with Session(w.engine) as s:
        pipeline.tick(s, now=now)


def test_which_errors_say_the_provider_was_down():
    for text in (DOWN, "API Error: 529 overloaded_error", "API Error: 429 rate_limit_error",
                 "Connection error.", "upstream: 503 Service Unavailable"):
        assert model_key.provider_unreachable(text), text
    for text in ("the run reached its budget of 2 USD", "API Error: 400 prompt is too long",
                 "the engine crashed", "", "Budget has been exceeded: API Error: 500"):
        assert not model_key.provider_unreachable(text), text


async def test_an_outage_waits_and_does_not_use_up_the_attempts(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=1)
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        assert claimed["stage"] == "plan"
        await report(w, claimed, outcome="error", summary=DOWN)
        tick(w)
        # Not failed (one attempt allowed), and no new run yet: it waits.
        assert task(w, task_id).status == "planning", task(w, task_id).status_reason
        assert len(runs(w, task_id)) == 1
        _tick_at(w, datetime.now(UTC) + timedelta(minutes=2))
        assert len(runs(w, task_id)) == 2
        again = await take(w)
        assert again["stage"] == "plan"
        await report(w, again, outcome="error", summary=DOWN)
        _tick_at(w, datetime.now(UTC) + timedelta(minutes=1, seconds=30))
        assert len(runs(w, task_id)) == 2       # the second waits two minutes
        _tick_at(w, datetime.now(UTC) + timedelta(minutes=3))
        assert len(runs(w, task_id)) == 3
        # A failure of the agent's own still counts.
        await report(w, await take(w), outcome="error", summary="the engine crashed")
        tick(w)
        row = task(w, task_id)
        assert row.status == "failed" and "1 of 1 attempts failed" in row.status_reason


async def test_an_outage_that_lasts_fails_the_task_with_why(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_UNREACHABLE", 3)
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        later = datetime.now(UTC)
        for _ in range(3):
            await report(w, await take(w), outcome="error", summary=DOWN)
            later += timedelta(hours=1)
            _tick_at(w, later)
        row = task(w, task_id)
        assert row.status == "failed"
        assert row.status_reason.startswith("the model provider could not be reached on 3 runs")
        assert "Cannot connect to host" in row.status_reason
        assert len(runs(w, task_id)) == 3
