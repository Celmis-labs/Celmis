# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The artefacts kept on a complex task (src/ee/factory/artefacts.py): one
row per (task, kind, dedup key), a step's on its complex task, closed rather
than deleted, reconciled against their condition, and never in a task's way."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from src.ee.factory import artefacts
from tests.ee.factory_pipeline_support import new_task, pipeline_world


@pytest.fixture
async def w(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as world:
        yield world


async def _complex_with_a_step(w) -> tuple[str, str]:
    from src.db.models import FactoryTask

    root_id = await new_task(w, "Resilient exports")
    with Session(w.engine) as s:
        root = s.get(FactoryTask, root_id)
        root.size_class = "complex"
        step = FactoryTask(workspace_id=root.workspace_id, source="manual",
                           external_id=f"step-{root_id}", title="Retry helper",
                           parent_id=root_id, repo_slugs=root.repo_slugs)
        s.add(step)
        s.commit()
        return root_id, step.id


async def test_a_report_seen_again_is_the_same_artefact_kept_on_the_complex_task(w):
    from src.db.models import FactoryTask

    root_id, step_id = await _complex_with_a_step(w)
    with Session(w.engine) as s:
        step = s.get(FactoryTask, step_id)
        who = artefacts.Owner("person", "u-1", "Answer the question", "/factory/x")
        first = artefacts.upsert(s, step, "blocker", f"run_failed:{step_id}", title="It failed",
                                 owner=who)
        again = artefacts.upsert(s, step, "blocker", f"run_failed:{step_id}", title="Again")
        s.commit()
        assert first.id == again.id and again.seen == 2 and again.title == "Again"
        assert (again.task_id, again.step_id) == (root_id, step_id)
        out = artefacts.artefact_out(again)
        assert out["kind"] == "blocker" and out["state"] == "open"

        assert artefacts.resolve(s, step, "blocker", f"run_failed:{step_id}", by="user:u-1")
        assert not artefacts.resolve(s, step, "blocker", f"run_failed:{step_id}", by="system")
        reopened = artefacts.upsert(s, step, "blocker", f"run_failed:{step_id}", title="Back")
        assert reopened.resolved_at is None and reopened.seen == 3
        with pytest.raises(ValueError):
            artefacts.upsert(s, step, "memo", "x", title="no such kind")


async def test_reconcile_closes_a_blocker_whose_condition_is_gone(w, monkeypatch):
    from src.db.models import FactoryTask

    root_id, step_id = await _complex_with_a_step(w)
    monkeypatch.setattr(artefacts, "_checks", {})
    holds = {"budget:task": True}
    artefacts.checks("budget")(lambda _s, _root, row: holds[row.dedup_key])
    with Session(w.engine) as s:
        root = s.get(FactoryTask, root_id)
        artefacts.upsert(s, root, "blocker", "budget:task", title="Over budget")
        artefacts.upsert(s, root, "blocker", "question:q1", title="No answer")   # no checker
        assert artefacts.reconcile(s, root) == 0
        holds["budget:task"] = False
        assert artefacts.reconcile(s, root) == 1
        still = [a.dedup_key for a in artefacts.of(s, root_id, kind="blocker", open_only=True)]
        assert still == ["question:q1"]


async def test_a_rule_that_raises_never_stops_the_task(w, monkeypatch):
    from src.db.models import FactoryTask

    root_id, _ = await _complex_with_a_step(w)
    monkeypatch.setattr(artefacts, "_rules", {name: [] for name in artefacts.EVENTS})
    seen: list[str] = []

    @artefacts.on("run_ended")
    def _broken(session, task, **data):
        raise RuntimeError("a rule's bug")

    @artefacts.on("run_ended")
    def _fine(session, task, **data):
        seen.append(data["run"])

    with Session(w.engine) as s:
        artefacts.emit(s, "run_ended", s.get(FactoryTask, root_id), run="r-1")
    assert seen == ["r-1"]
    with pytest.raises(ValueError):
        artefacts.on("no_such_event")


def test_a_nuance_is_the_same_whatever_its_case_and_punctuation():
    assert artefacts.nuance_key("A fresh worktree has no .venv!") == \
        artefacts.nuance_key("a fresh   worktree has no venv")
    assert artefacts.nuance_key("one") != artefacts.nuance_key("two")
