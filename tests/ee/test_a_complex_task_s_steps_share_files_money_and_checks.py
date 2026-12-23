# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What a complex task's steps share (src/ee/factory/complex.py,
src/ee/factory/pipeline.py, docs/factory-complex-tasks.md):

* their FILES: a step whose plan changes files a sibling not merged yet
  planned first goes back to ``new`` and depends on that sibling, so it
  starts again from the base the sibling's merge made, and the two PRs never
  conflict;
* their MONEY: the complex task's limit holds it and its steps together; a
  step's run that would pass it is refused, the step fails, and the complex
  task shows the stop;
* their CHECKS: a step's checks are its plan's and those of the steps already
  merged, each command once.

And a diff held by a hard stop says which one, on the task and on the
overview: for a secrets check that could not read the secrets, with what to
grant."""

from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.ee.factory import complex as cx
from src.ee.factory import pipeline
from src.ee.factory.hosting import SecretsCheck
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    new_task,
    pipeline_world,
    report,
    set_policy,
    take,
    task,
    tick,
    to_diff_gate,
)

SPEC = """## Context

Two things to change.

## Decisions

### ADR-1: Do both
Decision: both.
"""

STEPS = """Two steps that may run side by side.

## Steps

### 1. Change the fetch
Depends on: none
Make `fetch` retry.

### 2. Log the fetch
Depends on: none
Log each fetch.
"""


async def _building(w, **pol) -> tuple[str, list]:
    """A complex task whose steps exist (the spec and the steps pass at L2),
    in a workspace at L1 from then on."""
    set_policy(w, autonomy="L2", **pol)
    r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
        "title": "Fetch", "description": "Retry and log the fetch.",
        "repo_slugs": [A_REPO], "size_class": "complex"})
    assert r.status_code == 201, r.text
    task_id = r.json()["id"]
    tick(w)
    await report(w, await take(w), summary=SPEC)
    await report(w, await take(w), summary=STEPS)
    assert task(w, task_id).status == "implementing"
    set_policy(w, autonomy="L1", **pol)
    return task_id, _steps(w, task_id)


def _steps(w, task_id: str) -> list:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryTask).where(FactoryTask.parent_id == task_id)
                              .order_by(FactoryTask.external_id)))
        for row in rows:
            s.expunge(row)
        return rows


def _set_status(w, task_id: str, status: str) -> None:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        s.get(FactoryTask, task_id).status = status
        s.commit()


def _after_the_rest(w, task_id: str) -> None:
    """``task_id``'s pending runs come after every other: the test's runs are
    made within one second, and a claim takes the oldest."""
    from datetime import timedelta

    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        for run in s.scalars(select(FactoryRun).where(FactoryRun.task_id == task_id,
                                                      FactoryRun.status == "pending")):
            run.created_at = run.created_at + timedelta(minutes=1)
        s.commit()


def _plan_made_earlier(w, task_id: str) -> None:
    """``task_id``'s plan is a minute older: plans made within one second tie,
    and the tie goes to the step's number, not to the order of the test."""
    from datetime import timedelta

    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        for row in s.scalars(select(FactoryArtifact).where(FactoryArtifact.task_id == task_id,
                                                           FactoryArtifact.kind == "plan")):
            row.created_at = row.created_at - timedelta(minutes=1)
        s.commit()


async def _get(w, path: str) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/overview" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}{path}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


# ─── files ───────────────────────────────────────────────────────────


async def test_a_step_that_changes_a_file_a_sibling_planned_first_waits_for_its_merge(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, (one, two, _docs) = await _building(w)
        tick(w)
        first = await take(w)
        await report(w, first, summary="Change it.\n\n## Files\n\n- app.py\n- retry.py\n")
        assert task(w, first["task_id"]).status == "implementing"
        _plan_made_earlier(w, first["task_id"])
        _after_the_rest(w, first["task_id"])
        second = await take(w)
        assert {first["task_id"], second["task_id"]} == {one.id, two.id}
        await report(w, second, summary="Log it.\n\n## Files\n\n- app.py\n- log.py\n")
        waiting = task(w, second["task_id"])
        assert waiting.status == "new"
        assert waiting.status_reason.startswith(cx.OVERLAP_WAIT) and "app.py" in waiting.status_reason
        assert first["task_id"] in waiting.depends_on
        # It does not start while the first is not merged...
        tick(w)
        assert task(w, second["task_id"]).status == "new"
        # ...and starts again, from a new base, once it is.
        _set_status(w, first["task_id"], "merged")
        tick(w)
        assert task(w, second["task_id"]).status == "planning"
        page = await _get(w, f"/tasks/{task_id}/complex")
        [row] = [s for s in page["steps"] if s["task_id"] == second["task_id"]]
        assert first["task_id"] in row["depends_on"]


async def test_steps_whose_files_do_not_overlap_run_side_by_side(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _task_id, (one, two, _docs) = await _building(w)
        tick(w)
        first = await take(w)
        await report(w, first, summary="Change it.\n\n## Files\n\n- retry.py\n")
        _after_the_rest(w, first["task_id"])
        second = await take(w)
        await report(w, second, summary="Log it.\n\n## Files\n\n- log.py\n")
        assert task(w, one.id).status == task(w, two.id).status == "implementing"


def test_paths_overlap_as_paths_or_globs_either_way_round():
    assert cx._overlap(["app.py", "a/b.py"], ["app.py"]) == ["app.py"]
    assert cx._overlap(["src/x/y.py"], ["src/**"]) == ["src/x/y.py"]
    assert cx._overlap(["src/**"], ["src/x/y.py"]) == ["src/**"]
    assert cx._overlap(["log.py"], ["retry.py", "tests/**"]) == []


# ─── money ───────────────────────────────────────────────────────────


async def test_the_complex_task_s_limit_holds_it_and_its_steps_together(tmp_path, monkeypatch):
    from src.db.models import FactoryRun

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, (one, two, _docs) = await _building(w, run_budget_usd=1.0,
                                                     task_cost_multiple=3.0)
        # The spec and the decomposition spent 2.5 of the 3.0: a step's run
        # with its budget of 1.0 would pass it.
        with Session(w.engine) as s:
            s.execute(update(FactoryRun).where(FactoryRun.task_id == task_id)
                      .values(spent_usd=1.25))
            s.commit()
        tick(w)
        stopped = task(w, one.id)
        assert stopped.status == "failed"
        assert "complex task has spent $2.50 of its $3.00" in stopped.status_reason
        assert cx.hard_stop_of(_session(w), stopped) == "budget"
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert page["money"]["spent_usd"] == 2.5 and page["money"]["cap_usd"] == 3.0
        assert page["hard_stop"] == "budget"
        # One blocker for the complex task's limit, for both steps it stopped.
        [blocker] = [a for a in page["artefacts"] if a["kind"] == "blocker"
                     and "money limit" in a["title"]]
        assert blocker["title"] == "The complex task's money limit is reached"
        assert task(w, two.id).status == "failed"


def _session(w) -> Session:
    return Session(w.engine)


async def test_the_tree_counts_every_step_s_runs(tmp_path, monkeypatch):
    from src.db.models import FactoryRun

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, (one, _two, _docs) = await _building(w)
        tick(w)
        await take(w)
        with Session(w.engine) as s:
            s.execute(update(FactoryRun).where(FactoryRun.task_id == one.id)
                      .values(spent_usd=0.75))
            s.execute(update(FactoryRun).where(FactoryRun.task_id == task_id)
                      .values(spent_usd=0.5, placement="local", model_source="subscription"))
            s.commit()
            parent = s.get(type(one), task_id)
            # A run on a person's subscription spends none of the limit.
            assert pipeline.tree_spent(s, parent) == 0.75


# ─── checks ──────────────────────────────────────────────────────────


async def test_a_step_s_checks_take_in_those_of_the_steps_already_merged(tmp_path,
                                                                         monkeypatch):
    from src.db.models import FactoryArtifact

    async with pipeline_world(tmp_path, monkeypatch) as w:
        _task_id, (one, two, _docs) = await _building(w, verify_commands=["ruff check ."])
        tick(w)
        first = await take(w)
        await report(w, first, summary="Change it.\n\n## Files\n\n- retry.py\n\n## Verify\n\n"
                                       "- `pytest -q tests/test_retry.py`\n- `ruff check .`\n")
        _set_status(w, first["task_id"], "merged")
        second = {"task_id": two.id if first["task_id"] == one.id else one.id}
        run = SimpleNamespace(claim_spec={"plan": "Log it.\n\n## Verify\n\n- `python -m compileall .`\n"})
        with Session(w.engine) as s:
            plans = list(s.scalars(select(FactoryArtifact).where(
                FactoryArtifact.task_id == first["task_id"], FactoryArtifact.kind == "plan")))
            assert plans
            step = s.get(type(two), second["task_id"])
            pol = pipeline.policies.for_workspace(s, step.workspace_id)
            checks = pipeline._checks(s, step, run, pol)
        assert checks == [
            {"command": "python -m compileall .", "source": "plan"},
            {"command": "pytest -q tests/test_retry.py", "source": "steps"},
            {"command": "ruff check .", "source": "steps"},
        ]
        # A task that is not a step has its plan's checks and the policy's.
        with Session(w.engine) as s:
            plain = SimpleNamespace(parent_id=None)
            assert [c["source"] for c in pipeline._checks(s, plain, run, pol)] == \
                ["plan", "policy"]


# ─── hard stops ──────────────────────────────────────────────────────


async def test_a_diff_held_by_an_unreadable_secrets_check_names_the_stop_and_the_fix(
        tmp_path, monkeypatch):
    from src.db.models import FactoryArtefact

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1")
        w.hosting.secrets = SecretsCheck(False, "its repository secrets could not be read "
                                                "(HTTP 403)")
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path)
        held = task(w, task_id)
        assert held.status == "awaiting_diff_review"
        with Session(w.engine) as s:
            assert cx.hard_stop_of(s, held) == "secret"
            [blocker] = s.scalars(select(FactoryArtefact).where(
                FactoryArtefact.task_id == task_id, FactoryArtefact.kind == "blocker"))
            assert "Secrets: read" in blocker.owner_action
        body = await _get(w, "/overview")
        [item] = [i for i in body["needs_you"] if i["task_id"] == task_id]
        assert item["hard_stop"] == "secret"


def test_each_reason_names_its_stop():
    assert pipeline.stop_of("files that run in CI changed: Jenkinsfile") == "ci_file"
    assert pipeline.stop_of("the series changed protected paths") == "protected_path"
    assert pipeline.stop_of("files outside the approved plan: x.py") == "policy"
    assert pipeline.stop_of("the secrets check did not pass, so the diff gate stays: "
                            "a: it has 2 repository secrets") == "secret"
    assert pipeline.stop_of(f"the task has spent $5.00 of its $25.00 {pipeline.OVER_LIMIT}") \
        == "budget"
    assert pipeline.stop_of("2 of 2 attempts failed") is None


async def test_a_step_is_implemented_with_its_complex_task_s_spec(tmp_path, monkeypatch):
    """Its ADRs are the spec's: the implementation gets it whole, as the plan did."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _task_id, (one, _two, _docs) = await _building(w)
        tick(w)
        planned = await take(w)
        assert "ADR-1: Do both" in planned["spec"]
        await report(w, planned, summary="Change it.\n\n## Files\n\n- retry.py\n")
        built = await take(w)
        while built["stage"] != "implement":    # the other step's plan, first
            await report(w, built, summary="Log it.\n\n## Files\n\n- log.py\n")
            built = await take(w)
        assert built["task_id"] in (one.id, _two.id) and "ADR-1: Do both" in built["spec"]
