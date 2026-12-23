# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The rules that turn pipeline events into a task's artefacts
(src/ee/factory/artefact_rules.py): blockers with the owner of the next step,
closed when their cause is gone; nuances kept once, with their source; and a
draft when a plan changes an accepted ADR."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from src.ee.factory import artefact_rules, artefacts, pipeline
from tests.ee.factory_pipeline_support import new_task, pipeline_world


@pytest.fixture
async def w(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as world:
        yield world


async def _root_and_step(w, *, accountable: str | None = "u-owner") -> tuple[str, str]:
    from src.db.models import FactoryTask

    root_id = await new_task(w, "Resilient exports")
    with Session(w.engine) as s:
        root = s.get(FactoryTask, root_id)
        root.size_class, root.accountable_user_id = "complex", accountable
        step = FactoryTask(workspace_id=root.workspace_id, source="manual",
                           external_id=f"step-{root_id}", title="Retry helper",
                           parent_id=root_id, repo_slugs=root.repo_slugs,
                           accountable_user_id=accountable)
        s.add(step)
        s.commit()
        return root_id, step.id


def _run(s, task, *, stage="implement", status="complete", attempt=1, result=None,  # noqa: ANN001,ANN202
         at: datetime | None = None):
    from src.db.models import FactoryRun

    run = FactoryRun(workspace_id=task.workspace_id, task_id=task.id, stage=stage,
                     attempt=attempt, placement="local", engine="claude-code",
                     model_source="subscription", status=status, result=result or {},
                     created_at=at or datetime.now(UTC))
    s.add(run)
    s.flush()
    return run


def _open(s, root_id: str, kind: str = "blocker") -> dict:  # noqa: ANN001
    return {a.dedup_key: a for a in artefacts.of(s, root_id, kind=kind, open_only=True)}


def _get(s, task_id: str):  # noqa: ANN001,ANN202
    from src.db.models import FactoryTask

    return s.get(FactoryTask, task_id)


async def test_the_worker_registers_the_rules():
    pipeline.register_hooks()
    assert artefact_rules.run_ended in artefacts._rules["run_ended"]
    assert set(artefacts._checks) == set(artefacts.BLOCKER_KEYS)


async def test_a_runs_notes_are_nuances_kept_once_with_their_source(w):
    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        step = _get(s, step_id)
        first = _run(s, step, result={"notes": ["A fresh worktree has no .venv", 7]})
        artefacts.emit(s, "run_ended", step, run=first)
        again = _run(s, step, attempt=2, result={"notes": ["a fresh worktree has no venv!"]})
        artefacts.emit(s, "run_ended", step, run=again)
        [nuance] = artefacts.of(s, root_id, kind="nuance")
        assert nuance.title == "A fresh worktree has no .venv" and nuance.seen == 2
        assert nuance.step_id == step_id
        assert (nuance.source_label, nuance.source_href) == ("implement run, attempt 2",
                                                             f"/factory/{step_id}")


async def test_questions_are_a_blocker_for_the_accountable_person_until_answered(w):
    root_id, _ = await _root_and_step(w)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        root.status = "clarifying"
        run = _run(s, root, stage="clarify")
        clarification = pipeline._add_artifact(s, root, "clarification", "?", {
            "run_id": run.id, "questions": ["Which format?", "Keep the old one?"]},
            author=f"agent:{run.id}")
        artefacts.emit(s, "questions_asked", root, run=run,
                       questions=["Which format?", "Keep the old one?"])
        blocker = _open(s, root_id)[f"question:{clarification.id}"]
        assert blocker.title == "The agent asks 2 question(s) before it plans"
        assert (blocker.owner_kind, blocker.owner_user_id) == ("person", "u-owner")
        assert blocker.owner_action == "Answer the agent's questions"
        assert blocker.body == "- Which format?\n- Keep the old one?"

        artefacts.emit(s, "questions_answered", root, answers=["CSV", ""])
        assert _open(s, root_id) == {}
        assert artefacts.of(s, root_id, kind="blocker")[0].resolved_by == "person"


async def test_reconcile_closes_a_question_once_the_task_moved_on(w):
    root_id, _ = await _root_and_step(w)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        root.status = "clarifying"
        run = _run(s, root, stage="clarify")
        artefacts.emit(s, "questions_asked", root, run=run, questions=["Which format?"])
        assert artefacts.reconcile(s, root) == 0
        root.status = "planning"     # answered by a path that emitted nothing
        assert artefacts.reconcile(s, root) == 1 and _open(s, root_id) == {}


async def test_a_failed_task_waits_for_a_person_until_it_runs_again(w):
    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        step = _get(s, step_id)
        # a failed attempt the pipeline tries again is no blocker
        artefacts.emit(s, "run_ended", step, run=_run(s, step, status="error"))
        assert _open(s, root_id) == {}

        step.status, step.status_reason = "failed", "3 of 3 attempts failed"
        artefacts.emit(s, "finished", step, status="failed")
        blocker = _open(s, root_id)[f"run_failed:{step_id}"]
        assert blocker.title == "“Retry helper” failed"
        assert blocker.summary == "3 of 3 attempts failed"
        assert blocker.owner_action == "Retry the task, or cancel it"

        step.status = "implementing"      # retried
        artefacts.emit(s, "run_ended", step, run=_run(s, step, attempt=4))
        assert _open(s, root_id) == {}


async def test_a_step_waits_for_another_task_until_that_merges(w):
    """A task outside the step's own complex task is a blocker until it
    merges; a sibling step is the plan's order, shown on the steps."""
    from src.db.models import FactoryTask

    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        root, step = _get(s, root_id), _get(s, step_id)
        sibling = FactoryTask(workspace_id=root.workspace_id, source="manual",
                              external_id=f"sibling-{root_id}", title="A sibling",
                              parent_id=root_id, repo_slugs=root.repo_slugs, status="pr_open")
        s.add(sibling)
        s.flush()
        artefacts.emit(s, "waiting_on", step, waiting_on=[sibling])
        assert _open(s, root_id) == {}
        first = FactoryTask(workspace_id=root.workspace_id, source="manual",
                            external_id=f"first-{root_id}", title="Schema first",
                            repo_slugs=root.repo_slugs, status="pr_open")
        s.add(first)
        s.flush()
        artefacts.emit(s, "waiting_on", step, waiting_on=[first])
        blocker = _open(s, root_id)[f"dep_unmerged:{first.id}"]
        assert blocker.title == "Waits for “Schema first” to merge"
        assert blocker.owner_kind == "system" and blocker.owner_action == "“Schema first” is pr open"
        assert blocker.step_id == step_id

        first.status = "merged"
        artefacts.emit(s, "merged", first, pr={})
        artefacts.reconcile(s, step)        # what the PR poll does for every open blocker
        assert _open(s, root_id) == {}


async def test_a_plan_that_changes_an_adr_drafts_the_change_and_leaves_the_adr(w):
    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        root, step = _get(s, root_id), _get(s, step_id)
        accepted = artefacts.upsert(s, root, "adr", "adr:2", title="ADR-2: queue in Postgres",
                                    state="accepted")
        none = pipeline._add_artifact(s, step, "plan", "plan", {}, author="agent:r")
        artefacts.emit(s, "plan_ready", step, plan=none)
        assert [a.dedup_key for a in artefacts.of(s, root_id, kind="adr")] == ["adr:2"]

        plan = pipeline._add_artifact(s, step, "plan", "plan v2", {"decisions": [
            {"adr": "ADR-2", "why": "Retries need a delay Postgres cannot give"}, {"x": 1}]},
            author="agent:r")
        artefacts.emit(s, "plan_ready", step, plan=plan)
        draft = {a.dedup_key: a for a in artefacts.of(s, root_id, kind="adr")}[
            f"adr_change:ADR-2:{step_id}"]
        assert draft.state == "draft" and draft.title == "Draft: “Retry helper” changes ADR-2"
        assert draft.summary == "Retries need a delay Postgres cannot give"
        assert draft.owner_action == "Decide on the change to ADR-2 with the plan"
        s.refresh(accepted)
        assert accepted.state == "accepted" and accepted.title == "ADR-2: queue in Postgres"


async def test_review_findings_are_nuances_that_point_at_the_line(w):
    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        step = _get(s, step_id)
        artefacts.emit(s, "review_findings", step, findings=[
            {"title": "Build code runs outside the sandbox", "path": "prepare.py", "line": 40,
             "url": "https://github.com/acme/app/pull/10#r1"},
            {"message": "No test for a symlinked lock"}, "not a finding"])
        found = {a.title: a for a in artefacts.of(s, root_id, kind="nuance")}
        first = found["Build code runs outside the sandbox"]
        assert first.source_label == "Celmis review, prepare.py:40"
        assert first.source_href == "https://github.com/acme/app/pull/10#r1"
        assert found["No test for a symlinked lock"].source_href == f"/factory/{step_id}"


async def test_a_policy_refusal_holds_until_the_task_runs_again(w):
    root_id, _ = await _root_and_step(w)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        then = datetime.now(UTC) - timedelta(minutes=5)
        run = _run(s, root, status="error", at=then)
        artefacts.emit(s, "policy_denied", root, run=run, rule="egress",
                       detail="pypi.org is not allowed")
        blocker = _open(s, root_id)[f"policy:{run.id}:egress"]
        assert blocker.title == "The policy refused: egress"
        assert blocker.summary == "pypi.org is not allowed"
        assert artefacts.reconcile(s, root) == 0
        _run(s, root, attempt=2, status="active")
        assert artefacts.reconcile(s, root) == 1


async def test_the_budget_and_a_failed_deploy_are_blockers_with_their_numbers(w):
    root_id, _ = await _root_and_step(w)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        root.status = "failed"
        artefacts.emit(s, "budget_exhausted", root, scope="task", spent=4.5, limit=5.0)
        budget = _open(s, root_id)[f"budget:task:{root_id}"]
        assert budget.summary == "$4.50 spent of $5.00"
        assert artefacts.reconcile(s, root) == 0

        artefacts.emit(s, "deploy_seen", root, deploy={
            "environment": "production", "state": "failure", "sha": "a" * 40,
            "url": "https://github.com/acme/app/deployments"})
        deploy = _open(s, root_id)["deploy:production"]
        assert deploy.title == "The deploy to production failed"
        assert deploy.summary == "failure at aaaaaaaaaaaa"
        artefacts.emit(s, "deploy_seen", root, deploy={"environment": "production",
                                                       "state": "success"})
        assert "deploy:production" not in _open(s, root_id)

        root.status = "planning"          # the limit was raised and the task retried
        assert artefacts.reconcile(s, root) == 1 and _open(s, root_id) == {}


async def test_a_cancelled_task_leaves_no_blocker_open(w):
    root_id, step_id = await _root_and_step(w)
    with Session(w.engine) as s:
        root, step = _get(s, root_id), _get(s, step_id)
        step.status = "failed"
        artefacts.emit(s, "finished", step, status="failed")
        artefacts.emit(s, "budget_exhausted", root, scope="task", spent=5, limit=5)
        assert len(_open(s, root_id)) == 2
        artefacts.emit(s, "finished", root, status="cancelled")
        assert _open(s, root_id) == {}
        assert {a.resolved_by for a in artefacts.of(s, root_id, kind="blocker")} == {"cancelled"}


async def test_without_an_accountable_person_the_owner_is_whoever_started_the_run(w):
    root_id, _ = await _root_and_step(w, accountable=None)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        root.status = "clarifying"
        run = _run(s, root, stage="clarify")
        run.started_by_user_id = "u-starter"
        artefacts.emit(s, "questions_asked", root, run=run, questions=["Which format?"])
        [blocker] = _open(s, root_id).values()
        assert (blocker.owner_kind, blocker.owner_user_id) == ("person", "u-starter")



async def test_a_failed_deploy_holds_until_the_task_is_cancelled(w):
    root_id, _ = await _root_and_step(w)
    with Session(w.engine) as s:
        root = _get(s, root_id)
        artefacts.emit(s, "deploy_seen", root, deploy={"environment": "staging",
                                                       "state": "error", "sha": "b" * 40})
        assert artefacts.reconcile(s, root) == 0
        assert "deploy:staging" in _open(s, root_id)
        root.status = "cancelled"
        assert artefacts.reconcile(s, root) == 1 and _open(s, root_id) == {}
