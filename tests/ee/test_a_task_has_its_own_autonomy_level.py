# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A task's own autonomy level (src/factory/autonomy.py): L1 or L2 instead of
the workspace's, given when the task is created or later
(POST /api/factory/tasks/{id}/autonomy) by whoever may change the policy. A
step has its complex task's. Each change is a version of the task's
``autonomy`` artifact and an audit record; the reads say the level, where it
comes from, and the task's own setting."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from src.ee.factory import policy as policies
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    pipeline_world,
    set_policy,
    task,
    to_diff_gate,
)
from tests.ee.factory_runner_support import grant

OWNER = ("owner_a", "ws-a")


async def _create(w, who=OWNER, **extra):  # noqa: ANN001,ANN202
    return await w.client.post(f"{API}/tasks", headers=w.h(*who), json={
        "title": "Retry the fetch", "description": "Retry the fetch twice.",
        "repo_slugs": [A_REPO], **extra})


async def _set(w, task_id: str, level, who=OWNER):  # noqa: ANN001,ANN202
    return await w.client.post(f"{API}/tasks/{task_id}/autonomy", headers=w.h(*who),
                               json={"autonomy": level})


async def _get(w, path: str) -> dict:
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/tasks/{{task_id}}" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}{path}", headers=w.h(*OWNER))
    assert r.status_code == 200, r.text
    return r.json()


def _level(body: dict) -> tuple:
    return body["autonomy"], body["autonomy_source"], body["autonomy_override"]


async def test_a_task_created_at_l1_skips_the_diff_gate_of_an_l0_workspace(tmp_path,
                                                                           monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        r = await _create(w, autonomy="L1")
        assert r.status_code == 201, r.text
        assert _level(r.json()) == ("L1", "task", "L1")
        task_id = r.json()["id"]
        [created] = [a for a in w.audit if a["action"] == "factory.task_created"]
        assert created["detail"]["autonomy"] == "L1"

        await to_diff_gate(w, task_id, tmp_path)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason

        body = await _get(w, f"/tasks/{task_id}")
        assert _level(body) == ("L1", "task", "L1") and body["can_set_autonomy"] is True
        [made] = [a for a in body["artifacts"] if a["kind"] == "autonomy"]
        assert made["content"] == "L1" and made["author"] == f"user:{w.uid('owner_a')}"
        assert (await _get(w, "/status"))["workspace_autonomy"] == "L0"


async def test_the_level_changes_and_goes_back_to_the_workspace_s(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = (await _create(w)).json()["id"]
        await to_diff_gate(w, task_id, tmp_path)
        assert task(w, task_id).status == "awaiting_diff_review"
        assert _level(await _get(w, f"/tasks/{task_id}")) == ("L0", "workspace", None)

        r = await _set(w, task_id, "L2")
        assert r.status_code == 200, r.text
        assert _level(r.json()) == ("L2", "task", "L2") and r.json()["can_set_autonomy"]
        [changed] = [a for a in w.audit if a["action"] == "factory.task_autonomy_set"]
        assert changed["detail"] == {"from": "L0", "from_source": "workspace", "to": "L2"}
        with Session(w.engine) as s:
            row = task(w, task_id)
            assert policies.for_task(s, row).autonomy == "L2"
            assert policies.for_workspace(s, row.workspace_id).autonomy == "L0"

        assert (await _set(w, task_id, "L2")).status_code == 200      # the same: nothing new
        assert len([a for a in w.audit if a["action"] == "factory.task_autonomy_set"]) == 1

        set_policy(w, autonomy="L1")
        r = await _set(w, task_id, None)
        assert r.status_code == 200, r.text
        assert _level(r.json()) == ("L1", "workspace", None)
        kinds = [a for a in r.json()["artifacts"] if a["kind"] == "autonomy"]
        assert [a["content"] for a in kinds] == ["L2", ""]
        assert [a["autonomy"] for a in kinds] == [
            {"to": "L2", "from": "L0", "from_source": "workspace"},
            {"to": None, "from": "L2", "from_source": "task"}]

        for wrong in ("L0", "L3", ""):
            assert (await _set(w, task_id, wrong)).status_code == 422


async def test_only_who_may_change_the_policy_sets_a_level(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        grant(w, "admin_a")
        admin = ("admin_a", "ws-a")
        r = await _create(w, who=admin, autonomy="L2")
        assert r.status_code == 403 and "autonomy level" in r.json()["detail"], r.text
        r = await _create(w, who=admin)
        assert r.status_code == 201, r.text
        task_id = r.json()["id"]
        r = await _set(w, task_id, "L2", who=admin)
        assert r.status_code == 403 and "autonomy level" in r.json()["detail"], r.text
        assert _level(await _get(w, f"/tasks/{task_id}")) == ("L0", "workspace", None)


async def test_a_step_has_its_complex_task_s_level_and_a_merged_task_keeps_its_own(
        tmp_path, monkeypatch):
    from src.db.models import FactoryTask

    async with pipeline_world(tmp_path, monkeypatch) as w:
        parent_id = (await _create(w, size_class="complex", autonomy="L2")).json()["id"]
        step_id = str(uuid.uuid4())
        with Session(w.engine) as s:
            s.add(FactoryTask(id=step_id, workspace_id=task(w, parent_id).workspace_id,
                              source="manual", external_id=f"{parent_id}:1", title="Step 1",
                              repo_slugs=[A_REPO], parent_id=parent_id))
            s.commit()
        body = await _get(w, f"/tasks/{step_id}")
        assert _level(body) == ("L2", "parent", None) and body["can_set_autonomy"] is False
        with Session(w.engine) as s:
            assert policies.for_task(s, task(w, step_id)).autonomy == "L2"
        assert (await _set(w, step_id, "L1")).status_code == 409

        r = await _set(w, parent_id, "L1")
        assert r.status_code == 200, r.text
        assert _level(await _get(w, f"/tasks/{step_id}")) == ("L1", "parent", None)

        with Session(w.engine) as s:
            s.get(FactoryTask, parent_id).status = "merged"
            s.commit()
        assert (await _set(w, parent_id, None)).status_code == 409
