# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A complex task (src/ee/factory/complex.py, docs/factory-complex-tasks.md).

Over the real routes, with the server runner played by the test: a task made
with ``size_class: "complex"`` is specified first (a read-only SPEC run whose
answer is context, research and ADRs); its ADRs are artefacts a person
decides at the spec gate, or sends back with comments for another spec; the
approved spec goes with a decomposition (a PLAN run with ``decompose``) whose
steps, once approved, are tasks of their own with their order, plus a docs
step after every other; a step starts once every step it depends on merged,
its plan carrying the spec; once every step merged, the complex task is
merged; its page and the overview read it. At autonomy L2 the spec and the
steps pass without a person.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    artifact,
    decide,
    pipeline_world,
    poll,
    report,
    set_policy,
    take,
    task,
    tick,
)

SPEC = """## Context

The fetch gives up after one try.

## Research

Retry in the client, or in a wrapper. The wrapper keeps the client simple.

## Decisions

### ADR-1: Retry in a wrapper
Decision: wrap the fetch in a retrying helper.

Options considered: the client, a wrapper. Consequences: one more module.
"""

STEPS = """Two steps.

## Steps

### 1. Add the retrying helper
Repos: github_aco-app
Depends on: none
Add `retry.py` with a helper, and its test.

### 2. Use it in the fetch
Depends on: 1
Make `fetch` call the helper.
"""


async def _new_complex(w) -> str:
    r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
        "title": "Make the fetch reliable", "description": "Retry the fetch.",
        "repo_slugs": [A_REPO], "size_class": "complex"})
    assert r.status_code == 201, r.text
    assert r.json()["size_class"] == "complex"
    return r.json()["id"]


def _steps(w, task_id: str) -> list:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryTask).where(FactoryTask.parent_id == task_id)
                              .order_by(FactoryTask.external_id)))
        for row in rows:
            s.expunge(row)
        return rows


def _merge(w, step_id: str, status: str = "merged") -> None:
    """The step's own way to a merged PR, and to its deploy, is the ordinary
    task's (tested on its own): here it is only set."""
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        s.get(FactoryTask, step_id).status = status
        s.commit()


async def _get(w, path: str) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/overview" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}{path}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_complex_task_is_specified_decided_split_and_built_step_by_step(
        tmp_path, monkeypatch):
    from src.db.models import FactoryArtefact

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _new_complex(w)
        tick(w)
        assert task(w, task_id).status == "specifying"
        claimed = await take(w)
        assert claimed["stage"] == "spec" and claimed["decompose"] is False
        await report(w, claimed, summary=SPEC)
        assert task(w, task_id).status == "awaiting_spec_approval"
        with Session(w.engine) as s:
            [adr] = s.scalars(select(FactoryArtefact).where(FactoryArtefact.task_id == task_id))
            assert (adr.kind, adr.dedup_key, adr.state) == ("adr", "adr:1", "proposed")
            assert adr.summary == "wrap the fetch in a retrying helper."

        # Sent back: another spec run with this spec and the comment.
        spec = artifact(w, task_id, "spec")
        r = await decide(w, task_id, "spec", "reject", sha256=spec.sha256,
                         reason="Say how many retries.")
        assert r.status_code == 200 and r.json()["status"] == "specifying", r.text
        again = await take(w)
        assert again["stage"] == "spec" and again["previous_plan"] == SPEC
        assert again["plan_comments"][0]["text"] == "Say how many retries."
        await report(w, again, summary=SPEC + "\nTwo retries.\n")
        spec = artifact(w, task_id, "spec")
        r = await decide(w, task_id, "spec", "approve", sha256=spec.sha256)
        assert r.status_code == 200 and r.json()["status"] == "planning", r.text
        assert [a for a in w.audit if a["action"] == "factory.spec_approved"]

        # The decomposition carries the approved spec.
        claimed = await take(w)
        assert claimed["stage"] == "plan" and claimed["decompose"] is True
        assert "Two retries." in claimed["spec"]
        await report(w, claimed, summary=STEPS)
        assert task(w, task_id).status == "awaiting_plan_approval"
        plan = artifact(w, task_id, "plan")
        assert [s["n"] for s in plan.structured["steps"]] == [1, 2]
        assert plan.structured["steps"][1]["depends_on"] == [1]
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text

        first, second, docs = _steps(w, task_id)
        assert first.title == "Add the retrying helper" and first.depends_on == []
        assert second.depends_on == [first.id]
        assert docs.title.startswith("Docs:") and sorted(docs.depends_on) == sorted(
            [first.id, second.id])
        assert all(s.status == "new" and s.repo_slugs == [A_REPO] for s in (first, second, docs))

        # Only the first step starts; it is not clarified, its plan has the spec.
        # The limit is raised after the task decomposed: its steps run under it.
        set_policy(w, clarify="auto", task_cost_multiple=7)
        tick(w)
        assert [task(w, s.id).status for s in (first, second, docs)] == ["planning", "new", "new"]
        step_plan = await take(w)
        assert step_plan["task_id"] == first.id and step_plan["stage"] == "plan"
        assert "Two retries." in step_plan["spec"] and step_plan["decompose"] is False
        assert "Add `retry.py`" in step_plan["fragments"][0]["text"]

        # Its PR merged: the second step starts, the docs step waits for it.
        _merge(w, first.id)
        tick(w)
        assert [task(w, s.id).status for s in (second, docs)] == ["planning", "new"]
        _merge(w, second.id)
        tick(w)
        assert task(w, docs.id).status == "planning"
        assert task(w, task_id).status == "implementing"
        _merge(w, docs.id)
        tick(w)
        row = task(w, task_id)
        assert (row.status, row.status_reason) == ("merged", "every step merged")

        detail = await _get(w, f"/tasks/{task_id}")
        [plan_out] = [a for a in detail["artifacts"] if a["kind"] == "plan"]
        assert plan_out["decompose"] is True
        assert [(s["n"], s["depends_on"]) for s in plan_out["steps"]] == [(1, []), (2, [1])]
        assert plan_out["docs_step"]["depends_on"] == [1, 2]
        spec_out = [a for a in detail["artifacts"] if a["kind"] == "spec"][-1]
        assert spec_out["adrs"][0]["decision"] == "wrap the fetch in a retrying helper."
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert page["stage"] == "done" and page["steps_total"] == 3 and page["steps_done"] == 3
        assert page["eta"] is None      # done: in production, no time left to guess
        # The limit its last runs were held to, not the one it decomposed under.
        assert page["money"]["cap_usd"] == 35.0
        # Its runs all made in one instant: a step's is still the last.
        from datetime import UTC, datetime

        from sqlalchemy import update

        from src.db.models import FactoryRun

        with Session(w.engine) as s:
            s.execute(update(FactoryRun).where(FactoryRun.task_id.in_(
                [task_id, first.id, second.id, docs.id])).values(
                    created_at=datetime(2026, 12, 24, tzinfo=UTC)))
            s.commit()
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert page["money"]["cap_usd"] == 35.0
        assert [s["id"] for s in page["steps"]] == [first.id, second.id, docs.id]
        assert page["steps"][1]["depends_on"] == [first.id]
        [adr] = [a for a in page["artefacts"] if a["kind"] == "adr"]
        assert adr["state"] == "accepted"
        assert adr["source"]["kind"] == "decision"
        assert "wrapper keeps the client simple" in page["research_note"]
        overview = await _get(w, "/overview")
        assert [c["id"] for c in overview["complex"]] == [task_id]
        assert overview["standalone_tasks"] == 0

        # The complex task follows its steps' deploys to production.
        _merge(w, first.id, "measuring")
        poll(w)
        assert task(w, task_id).status == "measuring"
        for step in (first, second, docs):
            _merge(w, step.id, "measured")
        poll(w)
        row = task(w, task_id)
        assert (row.status, row.status_reason) == ("measured", "the merge was deployed")


async def test_a_task_that_is_not_complex_has_no_complex_page(tmp_path, monkeypatch):
    from tests.ee.factory_pipeline_support import new_task

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        r = await w.client.get(f"{API}/tasks/{task_id}/complex", headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 404


async def test_at_autonomy_l2_the_spec_and_the_steps_pass_without_a_person(tmp_path,
                                                                          monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2")
        task_id = await _new_complex(w)
        tick(w)
        await report(w, await take(w), summary=SPEC)
        assert task(w, task_id).status == "planning"
        await report(w, await take(w), summary=STEPS)
        assert task(w, task_id).status == "implementing"
        assert len(_steps(w, task_id)) == 3
        # A step's plan that names its files passes too.
        tick(w)
        claimed = await take(w)
        await report(w, claimed, summary="1. Add it.\n\n## Verify\n\n- python -m pytest -q\n\n## Files\n\n- retry.py\n")
        assert task(w, claimed["task_id"]).status == "implementing"


async def test_a_complex_task_s_questions_wait_for_me_on_the_overview(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, clarify="auto")
        task_id = await _new_complex(w)
        tick(w)
        claimed = await take(w)
        assert claimed["stage"] == "clarify"
        await report(w, claimed, summary="Q: Check every repository, or only repos.json's?\n")
        assert task(w, task_id).status == "clarifying"
        [item] = (await _get(w, "/overview"))["complex"]
        assert item["needs_you"] == 1
        asked = artifact(w, task_id, "clarification")
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert [a["kind"] for a in page["artefacts"] if a["kind"] == "blocker"] == ["blocker"]
        r = await w.client.post(f"{API}/tasks/{task_id}/answers", headers=w.h("owner_a", "ws-a"),
                                json={"sha256": asked.sha256, "answers": ["Only repos.json's."]})
        assert r.status_code == 200, r.text
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert [a for a in page["artefacts"]
                if a["kind"] == "blocker" and a["state"] != "resolved"] == []


def test_a_spec_s_blocker_and_nuance_lines_are_read():
    from src.ee.factory import complex as cx

    text = ("## Context\n\n**Blocker: whether the instance accepts the token cannot be "
            "checked.**\n- Nuance: detect sees ANTHROPIC_API_KEY from the shell, the run does "
            "not.\nBlocker: whether the instance accepts the token cannot be checked.\n"
            "Not a blocker: this line.\n")
    assert cx.flags(text) == {
        "blocker": ["whether the instance accepts the token cannot be checked."],
        "nuance": ["detect sees ANTHROPIC_API_KEY from the shell, the run does not."]}


async def test_a_spec_s_blockers_hold_until_the_spec_is_decided_and_old_adrs_go(
        tmp_path, monkeypatch):
    from src.db.models import FactoryArtefact

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _new_complex(w)
        tick(w)
        first = SPEC + "\n### ADR-2: Log each retry\n\nDecision: log it.\n"
        await report(w, await take(w), summary=first + "\nBlocker: the token check.\n"
                     "Nuance: the shell's key is not the run's.\n")
        page = await _get(w, f"/tasks/{task_id}/complex")
        [blocker] = [a for a in page["artefacts"] if a["kind"] == "blocker"]
        assert blocker["title"] == "the token check." and blocker["state"] == "open"
        assert [a["title"] for a in page["artefacts"] if a["kind"] == "nuance"] == [
            "the shell's key is not the run's."]
        r = await decide(w, task_id, "spec", "reject", sha256=artifact(w, task_id, "spec").sha256,
                         reason="One ADR is enough.")
        assert r.status_code == 200, r.text
        await report(w, await take(w), summary=SPEC)
        r = await decide(w, task_id, "spec", "approve", sha256=artifact(w, task_id, "spec").sha256)
        assert r.status_code == 200, r.text
        poll(w)                                     # the blockers are reconciled
        with Session(w.engine) as s:
            rows = {a.dedup_key: a for a in s.scalars(select(FactoryArtefact).where(
                FactoryArtefact.task_id == task_id))}
            assert (rows["adr:1"].state, rows["adr:1"].owner_action) == ("accepted", "")
            assert rows["adr:2"].state == "superseded"
            assert rows[f"spec:{task_id}:1"].resolved_at is not None
        [item] = (await _get(w, "/overview"))["complex"]
        assert item["money"]["cap_usd"] == 25.0


async def test_a_long_spec_reaches_the_plan_whole(tmp_path, monkeypatch):
    """A spec past 16k characters is neither cut where the run reports it nor
    where the next run is handed it: a step built from a cut spec builds blind."""
    from src.factory.protocol import MAX_TEXT, protocol_needed

    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _new_complex(w)
        tick(w)
        long_spec = SPEC + "\n" + "\n".join(f"Detail {i}: " + "x" * 80 for i in range(350))
        assert len(long_spec) > 30_000
        await report(w, await take(w), summary=long_spec)
        spec = artifact(w, task_id, "spec")
        assert spec.content == long_spec
        r = await decide(w, task_id, "spec", "approve", sha256=spec.sha256)
        assert r.status_code == 200, r.text
        plan = await take(w)
        assert plan["stage"] == "plan" and plan["spec"] == long_spec
        assert protocol_needed({"spec": long_spec}) == 3
        assert protocol_needed({"spec": "x" * MAX_TEXT}) == 2


async def test_a_failed_step_stops_its_complex_task_and_says_what_a_person_can_do(
        tmp_path, monkeypatch):
    """A step that failed leaves its complex task implementing, yet nothing
    goes on: the task says it is stopped and why, shows no time to
    production, and the step waits for a person on the overview."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", max_attempts=1)
        task_id = await _new_complex(w)
        tick(w)
        await report(w, await take(w), summary=SPEC)
        await report(w, await take(w), summary=STEPS)
        tick(w)
        claimed = await take(w)
        await report(w, claimed, outcome="error", summary="the engine crashed")
        step = task(w, claimed["task_id"])
        assert step.status == "failed" and task(w, task_id).status == "implementing"

        body = await _get(w, "/overview")
        [item] = body["complex"]
        held = item["stopped"]
        assert [(s["task_id"], s["status"]) for s in held["steps"]] == [(step.id, "failed")]
        assert "the engine crashed" in held["steps"][0]["reason"]
        assert held["actions"] == ["retry_step"] and held["over_cap"] is False
        assert item["eta"] is None and item["needs_you"] >= 1
        assert (step.id, "step_failed") in [(n["task_id"], n["what"]) for n in body["needs_you"]]
        assert step.id not in [b["task_id"] for b in body["blocked"]]
        page = await _get(w, f"/tasks/{task_id}/complex")
        assert page["stopped"] == held


def test_a_complex_task_whose_next_run_its_money_limit_refuses_is_stopped():
    from types import SimpleNamespace

    from src.ee.factory import complex as cx

    open_task = SimpleNamespace(status="implementing")
    step = SimpleNamespace(id="s", title="s", status="implementing", external_id="t:step:2",
                           status_reason="")
    held = cx.stopped(open_task, [step], spent=12.5, cap=14.0, run_budget=2.0)
    assert held is not None and held["over_cap"] is True and held["actions"] == ["raise_cap"]
    assert held["steps"] == [] and (held["spent_usd"], held["cap_usd"]) == (12.5, 14.0)
    assert cx.stopped(open_task, [step], spent=11.0, cap=14.0, run_budget=2.0) is None
    assert cx.stopped(SimpleNamespace(status="merged"), [step], spent=20.0, cap=14.0,
                      run_budget=2.0) is None


async def test_a_step_over_its_complex_task_s_limit_is_not_tried_again_until_it_is_raised(
        tmp_path, monkeypatch):
    """No retry resets what a complex task spent, so a step it stopped on its
    money limit is refused (402, from either start) until the limit is raised."""
    from src.db.models import FactoryRun

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", max_attempts=1, run_budget_usd=2.0, task_cost_multiple=7)
        await _new_complex(w)
        tick(w)
        await report(w, await take(w), summary=SPEC)
        await report(w, await take(w), summary=STEPS)
        tick(w)
        claimed = await take(w)
        await report(w, claimed, outcome="error", summary="the run reached its budget of 2 USD")
        step_id = claimed["task_id"]
        with Session(w.engine) as s:
            s.get(FactoryRun, claimed["run_id"]).spent_usd = 13.0
            s.commit()
        headers = w.h("owner_a", "ws-a")
        for start in ("implement", "start"):
            r = await w.client.post(f"{API}/tasks/{step_id}/retry", headers=headers,
                                    json={"from": start})
            assert r.status_code == 402, r.text
            assert "$13." in r.json()["detail"] and "of its $14.00 limit" in r.json()["detail"]
        assert task(w, step_id).status == "failed"
        set_policy(w, autonomy="L2", max_attempts=1, run_budget_usd=2.0, task_cost_multiple=10)
        # The step failed at its plan: it starts again from its start.
        r = await w.client.post(f"{API}/tasks/{step_id}/retry", headers=headers,
                                json={"from": "start"})
        assert r.status_code == 200, r.text
        assert task(w, step_id).status != "failed"
