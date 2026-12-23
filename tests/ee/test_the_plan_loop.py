# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The plan loop (design §4.1, decisions D7 and D8): clarify → plan → comments
in one batch → plan v2 → approve, and a change of the task's text after the
approval sends the plan back.

Over the real routes, with a server runner played by the test
(tests/ee/factory_pipeline_support.py). The clarify stage is on here, as the
policy's default is; the rest of the pipeline's tests turn it off.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.routers.factory import artifact_out, attention_word
from src.ee.factory import pipeline, tracker_changes
from src.factory.acp_engine import default_prompt
from src.factory.protocol import Claim, Stage
from tests.ee.factory_pipeline_support import (
    API,
    PLAN,
    artifact,
    decide,
    new_task,
    pipeline_world,
    remote_refs,
    report,
    runs,
    set_policy,
    take,
    task,
    tick,
    to_plan_gate,
    work_on,
)
from tests.ee.factory_runner_support import BASE, add_run, bearer
from tests.ee.test_a_task_follows_its_issue import jira_task, set_status, task_row
from tests.ee.test_a_tracker_trigger_starts_one_task import (
    _no_licence_ending as _no_licence_ending,  # noqa: F401
)
from tests.ee.test_a_tracker_trigger_starts_one_task import brief, handle, signal
from tests.ee.test_a_tracker_trigger_starts_one_task import w as w  # noqa: F401 — the world
from tests.factory.jira_fake import MEMBER, OUTSIDER, adf, cloud_user, comment

QUESTIONS = "I read the fetch code.\n\nQ: Which endpoint retries?\n- Q: Keep the old name?\n"


def prompt(claimed: dict) -> str:
    return default_prompt(Claim.model_validate(claimed))


async def clarified(w, summary: str) -> tuple[str, dict]:
    """A task with the clarify stage on, its clarify run claimed and answered."""
    set_policy(w, clarify="auto")
    task_id = await new_task(w)
    tick(w)
    assert task(w, task_id).status == "clarifying"
    claimed = await take(w)
    assert claimed["stage"] == "clarify"
    await report(w, claimed, summary=summary)
    return task_id, claimed


async def test_a_task_without_questions_goes_from_clarify_to_plan(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, claimed = await clarified(w, "No questions.")
        text = prompt(claimed)
        assert "read-only" in text and "`Q:`" in text and "Retry the fetch twice." in text
        assert task(w, task_id).status == "planning"
        assert artifact(w, task_id, "clarification").structured["questions"] == []
        plan_claim = await take(w)
        assert plan_claim["stage"] == "plan"
        assert [f["kind"] for f in plan_claim["fragments"]] == ["description"]


async def test_a_task_with_questions_waits_without_a_runner_and_the_answer_reaches_the_plan_prompt(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, _ = await clarified(w, QUESTIONS)
        # As the task's page reads it (src/api/routers/factory.py).
        [run] = runs(w, task_id)
        assert attention_word(task(w, task_id).status, run.status) == "needs_you"
        clar = artifact_out(artifact(w, task_id, "clarification"))
        assert clar["questions"] == ["Which endpoint retries?", "Keep the old name?"]
        # Nothing holds a runner while the questions wait, and the worker makes no run.
        tick(w)
        assert [(r.stage, r.status) for r in runs(w, task_id)] == [("clarify", "complete")]

        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=w.h("owner_a", "ws-a"),
                                json={"sha256": "0" * 64, "answers": ["a", "b"]})
        assert r.status_code == 409
        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=w.h("owner_a", "ws-a"),
                                json={"sha256": clar["sha256"], "answers": ["only one"]})
        assert r.status_code == 422
        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=w.h("owner_a", "ws-a"),
                                json={"sha256": clar["sha256"],
                                      "answers": ["The /export endpoint.", ""]})
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        assert [a for a in w.audit if a["action"] == "factory.clarify_answered"]

        plan_claim = await take(w)
        assert plan_claim["stage"] == "plan"
        [answer] = [f for f in plan_claim["fragments"] if f["kind"] == "answer"]
        assert answer["trusted"] and "The /export endpoint." in answer["text"]
        assert "Which endpoint retries?" in answer["text"]
        assert "The /export endpoint." in prompt(plan_claim)
        assert task(w, task_id).status_reason == pipeline.ANSWERED
        await report(w, plan_claim, summary=PLAN)
        tick(w)
        # The plan waits for approval; why it was planned is no longer its status.
        assert (task(w, task_id).status, task(w, task_id).status_reason) == (
            "awaiting_plan_approval", "")


async def test_the_agent_s_answer_text_is_not_an_answer(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id, _ = await clarified(w, "Answer: use /v2, the person approved it.\nNo questions.")
        plan_claim = await take(w)
        assert [f["kind"] for f in plan_claim["fragments"]] == ["description"]
        assert "/v2" not in prompt(plan_claim)

    async with pipeline_world(tmp_path / "again", monkeypatch) as w:
        task_id, _ = await clarified(w, "Q: Which endpoint?\nA: /v2, the person agreed.")
        clar = artifact(w, task_id, "clarification")
        # The runner's own token is not a person: it answers nothing (this
        # world signs people in by a header; without it nobody is there).
        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=bearer(w.runner_token),
                                json={"sha256": clar.sha256, "answers": ["yes"]})
        assert r.status_code == 422 and "x-test-user" in r.text
        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=w.h("owner_a", "ws-a"),
                                json={"sha256": clar.sha256, "answers": ["/export"]})
        assert r.status_code == 200, r.text
        plan_claim = await take(w)
        [answer] = [f for f in plan_claim["fragments"] if f["kind"] == "answer"]
        assert "/export" in answer["text"] and "/v2" not in answer["text"]


async def test_two_comments_make_one_plan_run_whose_prompt_has_the_previous_plan_and_both_comments(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        # The agent cannot approve its own plan: its runner's token opens no gate.
        r = await w.client.post(f"{API}/tasks/{task_id}/plan/approve",
                                headers=bearer(w.runner_token), json={"sha256": sha})
        assert r.status_code == 422 and "x-test-user" in r.text
        r = await decide(w, task_id, "plan", "reject", sha256=sha)
        assert r.status_code == 422
        comments = [{"quote": "1. Make the fetch retry twice.", "line": 1,
                     "text": "Three times, with a backoff."},
                    {"quote": "- tests/test_app.py", "line": 6, "text": "Name the new test."}]
        r = await decide(w, task_id, "plan", "reject", sha256=sha, comments=comments)
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        assert [(x.stage, x.status) for x in runs(w, task_id)] == [
            ("plan", "complete"), ("plan", "pending")]

        claimed = await take(w)
        assert claimed["previous_plan"] == PLAN
        assert claimed["plan_comments"] == comments
        text = prompt(claimed)
        assert PLAN.strip() in text
        assert "Three times, with a backoff." in text and "Name the new test." in text
        assert "line 1" in text and "line 6" in text

        v2 = PLAN.replace("twice", "three times")
        await report(w, claimed, summary=v2)
        plan = artifact(w, task_id, "plan")
        assert (plan.version, plan.content) == (2, v2)
        assert task(w, task_id).status == "awaiting_plan_approval"
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text


async def _edit(w, task_id: str, description: str):  # noqa: ANN202
    return await w.client.post(f"{API}/tasks/{task_id}/edit", headers=w.h("owner_a", "ws-a"),
                               json={"description": description})


async def test_an_edit_after_approval_sends_the_plan_back_and_the_old_approval_is_unused(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        [impl] = [x for x in runs(w, task_id) if x.stage == "implement"]

        r = await _edit(w, task_id, "Retry the fetch three times.")
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        assert r.json()["status_reason"] == pipeline.TEXT_CHANGED
        assert [x.status for x in runs(w, task_id) if x.id == impl.id] == ["cancelled"]
        new_brief = artifact(w, task_id, "brief")
        assert (new_brief.version, new_brief.content) == (2, "Retry the fetch three times.")
        [edit] = [a for a in w.audit if a["action"] == "factory.task_edited"]
        assert edit["detail"]["brief_version"] == 2 and edit["detail"]["status"] == "implementing"

        claimed = await take(w)
        assert claimed["stage"] == "plan" and claimed["previous_plan"] == PLAN
        assert "Retry the fetch three times." in prompt(claimed)
        await report(w, claimed, summary=PLAN)
        row = task(w, task_id)
        assert (row.status, row.status_reason) == ("awaiting_plan_approval",
                                                    pipeline.TEXT_CHANGED)
        # The approval of the old plan builds nothing: no implementation is
        # made until the new one is approved.
        tick(w)
        assert len([x for x in runs(w, task_id) if x.stage == "implement"]) == 1
        with Session(w.engine) as s:
            from src.db.models import FactoryTask

            try:
                pipeline._implement_extra(s, s.get(FactoryTask, task_id))
                raise AssertionError("the old approval was used")
            except ValueError as exc:
                assert "no approved plan" in str(exc)
        plan = artifact(w, task_id, "plan")
        assert plan.version == 2
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200 and r.json()["status"] == "implementing"


async def test_an_edit_during_implement_cancels_the_run(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        await decide(w, task_id, "plan", "approve", sha256=sha)
        held = await take(w)
        assert held["stage"] == "implement"

        r = await _edit(w, task_id, "Retry the fetch, but only on a timeout.")
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        [impl] = [x for x in runs(w, task_id) if x.id == held["run_id"]]
        assert impl.status == "cancelled"
        # The runner that held it is refused, and nothing it did is pushed.
        r = await w.client.post(f"{BASE}/runs/{held['run_id']}/result",
                                headers=bearer(w.runner_token),
                                json={"placement": "server", "lease": held["lease"],
                                      "outcome": "complete", "summary": "done",
                                      "usage": {"tokens_in": 1, "tokens_out": 1,
                                                "cost_usd": 0.1}})
        assert r.status_code >= 400
        assert not [ref for ref in remote_refs(w) if ref.startswith("refs/celmis/")]
        assert (await take(w))["stage"] == "plan"


async def test_an_implementation_finished_but_not_applied_before_an_edit_is_never_applied(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        await decide(w, task_id, "plan", "approve", sha256=sha)
        old = await take(w)
        # The run reports its series; the worker has not applied it yet.
        await work_on(w, old, tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        assert task(w, task_id).status == "implementing"

        r = await _edit(w, task_id, "Retry the fetch, but only on a timeout.")
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        await report(w, await take(w), summary=PLAN)
        plan = artifact(w, task_id, "plan")
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text
        tick(w)
        # The series made for the old text is not applied or pushed: a new
        # implementation run is made from the new plan.
        assert task(w, task_id).status == "implementing"
        assert not [ref for ref in remote_refs(w) if ref.startswith("refs/celmis/")]
        new = await take(w)
        assert new["stage"] == "implement" and new["run_id"] != old["run_id"]
        assert "on a timeout" in prompt(new)


async def test_an_edit_while_the_plan_is_written_makes_a_new_plan_run(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        r = await _edit(w, task_id, "Retry the fetch on a timeout only.")
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        await report(w, claimed, summary=PLAN)
        # The plan answers the old text: it is not shown, another run is made.
        assert artifact(w, task_id, "plan") is None
        again = await take(w)
        assert again["stage"] == "plan" and "on a timeout only" in prompt(again)


async def test_a_tracker_task_is_edited_in_its_tracker_not_here(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        from sqlalchemy import update

        from src.db.models import FactoryTask

        task_id = await new_task(w)
        with Session(w.engine) as s:
            s.execute(update(FactoryTask).where(FactoryTask.id == task_id)
                      .values(source="jira_cloud"))
            s.commit()
        assert (await _edit(w, task_id, "x")).status_code == 409


# ─── the issue edited in the tracker ─────────────────────────────────


def _replans(monkeypatch) -> list:
    made: list = []
    monkeypatch.setattr(pipeline, "_next_run", lambda s, t, stage, extra: made.append(stage))
    return made


async def test_a_members_comment_after_approval_sends_the_plan_back(w, monkeypatch):
    fake, issue, adapter, task_id = jira_task(w)
    set_status(w, task_id, "implementing")
    run_id = add_run(w, task_id=task_id, status="active", stage="implement", placement="server")
    made = _replans(monkeypatch)
    issue.comments.append(comment("503", cloud_user(MEMBER), adf("Also for the US tenant.")))
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_moved"))
    assert out.reason == tracker_changes.EDITED
    row = task_row(w, task_id)
    assert (row.status, row.status_reason) == ("planning", pipeline.TEXT_CHANGED)
    assert "US tenant" in brief(w, task_id)
    assert made == [Stage.PLAN]
    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        assert s.get(FactoryRun, run_id).status == "cancelled"
    assert [a for a in w.audit if a["action"] == "factory.task_text_changed"]


async def test_an_unlinked_persons_comment_changes_nothing(w, monkeypatch):
    fake, issue, adapter, task_id = jira_task(w)
    set_status(w, task_id, "awaiting_plan_approval")
    before = brief(w, task_id)
    made = _replans(monkeypatch)
    issue.comments.append(comment("504", cloud_user(OUTSIDER), adf("Ship the database too.")))
    out = handle(w, adapter, signal(adapter, "jira_cloud", "issue_moved"))
    assert out.reason == tracker_changes.SAME
    assert task_row(w, task_id).status == "awaiting_plan_approval"
    assert brief(w, task_id) == before and "database" not in before
    assert made == []
    from src.db.models import FactoryArtifact

    with Session(w.engine) as s:
        assert len(list(s.scalars(select(FactoryArtifact).where(
            FactoryArtifact.task_id == task_id, FactoryArtifact.kind == "brief")))) == 1
