# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A person asks for changes on an open PR (POST /api/factory/tasks/{id}/request-changes).

Over the real routes, with the server runner played by the test: the request
names the PR it was made on; the implementation run that follows is a rework
(``rework``, the person's words in ``changes_requested``) whose base is the
PR's head and whose branch is the PR's own; its commit goes on top of that
head, the diff shows only the new change, and once approved the branch moves
forward without a force push and the same PR is updated, no second one
opened. A request on a task without an open PR, or naming another PR, is a 409.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from src.ee.factory import pipeline
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    artifact,
    decide,
    new_task,
    pipeline_world,
    remote_refs,
    sh,
    take,
    task,
    tick,
    to_diff_gate,
    work_on,
)


async def _ask(w, task_id: str, **body):  # noqa: ANN202
    return await w.client.post(f"{API}/tasks/{task_id}/request-changes", json=body,
                               headers=w.h("owner_a", "ws-a"))


async def _to_open_pr(w, task_id: str, tmp) -> str:  # noqa: ANN001
    await to_diff_gate(w, task_id, tmp)
    r = await decide(w, task_id, "diff", "approve", sha256=artifact(w, task_id, "diff").sha256)
    assert r.status_code == 200 and r.json()["status"] == "pr_open", r.text
    return artifact(w, task_id, "pr").sha256


async def test_a_rework_puts_a_new_commit_on_the_pr_s_head_and_updates_the_same_pr(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        r = await _ask(w, task_id, sha256="0" * 64, text="Make it three.")
        assert r.status_code == 409          # no open PR yet
        pr_sha = await _to_open_pr(w, task_id, tmp_path)
        key = pipeline.task_key(task(w, task_id))
        branch = f"celmis/{key}-a1"
        head1 = remote_refs(w)[f"refs/heads/{branch}"]

        assert (await _ask(w, task_id, sha256="0" * 64, text="x")).status_code == 409
        assert (await _ask(w, task_id, sha256=pr_sha, text="  ")).status_code == 422
        r = await _ask(w, task_id, sha256=pr_sha, text="Retry three times, not two.",
                       comments=[{"path": "app.py", "line": 2, "text": "return 3"}])
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "implementing"
        assert [a for a in w.audit if a["action"] == "factory.changes_requested"]

        claimed = await take(w)
        assert claimed["stage"] == "implement" and claimed["rework"] is True
        assert claimed["reviewed"] is True      # a person approved the diff of the PR
        assert claimed["branch"] == branch
        [repo] = claimed["repos"]
        assert repo["base_sha"] == head1 and repo["base_ref"] == branch
        assert "Retry three times, not two." in claimed["changes_requested"]
        assert "On app.py:2:\nreturn 3" in claimed["changes_requested"]

        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 3\n"},
                      message="Retry three times")
        tick(w)
        assert task(w, task_id).status == "awaiting_diff_review", task(w, task_id).status_reason
        diff = artifact(w, task_id, "diff")
        assert diff.structured["repos"][A_REPO]["base_sha"] == head1
        assert "-    return 2" in diff.content and "+    return 3" in diff.content

        r = await decide(w, task_id, "diff", "approve", sha256=diff.sha256)
        assert r.status_code == 200 and r.json()["status"] == "pr_open", r.text
        head2 = remote_refs(w)[f"refs/heads/{branch}"]
        assert head2 != head1
        assert sh(w.origin, "rev-parse", f"{head2}^").strip() == head1      # on top, not forced
        assert len(w.hosting.pulls) == 1                             # the same PR
        # The request was answered: the next implementation is no rework.
        with Session(w.engine) as s:
            assert pipeline._rework(s, task(w, task_id)) is None


async def test_only_a_reviewer_of_the_task_s_repositories_asks_for_changes(tmp_path,
                                                                          monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        pr_sha = await _to_open_pr(w, task_id, tmp_path)
        r = await w.client.post(f"{API}/tasks/{task_id}/request-changes",
                                json={"sha256": pr_sha, "text": "x"},
                                headers=w.h("viewer_a", "ws-a"))
        assert r.status_code in (403, 404)
        assert task(w, task_id).status == "pr_open"
