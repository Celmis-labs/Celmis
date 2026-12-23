# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Autonomy L2 (src/ee/factory/deploy.py): an open PR merges on green CI and
a clean Celmis review, and the deploy the repository's own CD reports ends
the task; a failed deploy opens a revert PR. A hard stop keeps the PR for a
person at every level."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from src.ee.factory import artefacts, deploy
from src.ee.factory.hosting import Deploy
from tests.ee.factory_pipeline_support import (
    PLAN,
    TESTS,
    artifact,
    decide,
    new_task,
    pass_checks,
    pipeline_world,
    poll,
    report,
    set_policy,
    take,
    task,
    tick,
    to_diff_gate,
    work_on,
)


@dataclass
class _Review:
    critical: int = 0
    error_count: int = 0
    status: str = "completed"
    finished_at: datetime | None = datetime(2026, 12, 23, tzinfo=UTC)


def _reviews(monkeypatch, **by_id: _Review) -> None:
    class Store:
        def get(self, review_id: str):  # noqa: ANN202
            return by_id.get(review_id)

        def findings_of(self, review_id: str) -> list:
            return []

    monkeypatch.setattr("src.api.review_runs.get_review_run_store", lambda: Store())


def _blockers(w, task_id: str) -> list:
    from sqlalchemy.orm import Session

    with Session(w.engine) as s:
        rows = artefacts.of(s, task_id, kind="blocker", open_only=True)
        for row in rows:
            s.expunge(row)
        return rows


async def _open(w, task_id: str, tmp) -> None:  # noqa: ANN001
    """At L2 with a check that runs the tests, the plan passes on its own."""
    tick(w)
    await report(w, await take(w), summary=PLAN)
    assert task(w, task_id).status == "implementing", task(w, task_id).status_reason
    await work_on(w, await take(w), tmp, {"app.py": "def fetch():\n    return 2\n"})
    tick(w)
    await pass_checks(w, task_id)
    assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason


async def test_at_l2_a_green_pr_merges_and_its_deploy_ends_the_task(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await new_task(w)
        await _open(w, task_id, tmp_path)
        head = artifact(w, task_id, "pr").structured["repos"]
        [pull] = head.values()

        w.hosting.ci = "pending"
        poll(w)
        assert task(w, task_id).status == "pr_open" and w.hosting.merged == []

        w.hosting.ci = "success"
        poll(w)
        assert w.hosting.merged == [(1, pull["head_sha"])]   # the head it was checked at
        assert task(w, task_id).status == "merged"
        merge = artifact(w, task_id, "merge").structured["repos"]
        sha = next(iter(merge.values()))["merge_sha"]

        poll(w)                                     # no deploy reported yet
        assert task(w, task_id).status == "merged"
        w.hosting.deploys[sha] = [Deploy("production", "in_progress")]
        poll(w)
        assert task(w, task_id).status == "measuring"
        w.hosting.deploys[sha] = [Deploy("production", "success", "https://app.example.test")]
        poll(w)
        current = task(w, task_id)
        assert (current.status, current.status_reason) == ("measured", "the merge was deployed")
        assert w.hosting.reverts == []


async def test_at_l2_a_failed_deploy_opens_a_revert_pr_and_fails_the_task(tmp_path,
                                                                          monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await new_task(w)
        await _open(w, task_id, tmp_path)
        poll(w)
        assert task(w, task_id).status == "merged"
        sha = next(iter(artifact(w, task_id, "merge").structured["repos"].values()))["merge_sha"]
        w.hosting.deploys[sha] = [Deploy("production", "failure", "https://ci.example.test/1")]
        poll(w)
        current = task(w, task_id)
        assert current.status == "failed"
        assert "the deploy failed (" in current.status_reason
        assert "revert PR: https://git.example.test/aco/app/pull/101" in current.status_reason
        [revert] = w.hosting.reverts
        assert (revert["number"], revert["merge_sha"], revert["base"]) == (1, sha, "main")
        assert [b.dedup_key for b in _blockers(w, task_id)
                if b.dedup_key.startswith("deploy:")] == ["deploy:production"]


async def test_a_hard_stop_keeps_the_pr_for_a_person_at_l2(tmp_path, monkeypatch):
    """A review that did not finish, or no review at all: no merge, and a
    blocker says why. A red CI, or a review's error findings, are no merge
    either: the agent reworks the PR
    (tests/ee/test_a_pr_whose_ci_fails_is_reworked_by_the_agent.py)."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review(status="error")})
        task_id = await new_task(w)
        await _open(w, task_id, tmp_path)
        poll(w)
        assert task(w, task_id).status == "pr_open" and w.hosting.merged == []
        [blocker] = [b for b in _blockers(w, task_id) if b.dedup_key.startswith("policy:")]
        assert "did not finish" in blocker.summary

        _reviews(monkeypatch, **{"review-1": _Review()})
        w.hosting.ci = "failure"
        poll(w)
        current = task(w, task_id)
        assert current.status == "implementing" and w.hosting.merged == []
        assert current.status_reason.startswith(deploy.REWORK_ASKED)


async def test_below_l2_nothing_merges_but_the_deploy_is_still_followed(tmp_path,
                                                                        monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path)
        r = await decide(w, task_id, "diff", "approve", sha256=artifact(w, task_id, "diff").sha256)
        assert r.status_code == 200, r.text
        poll(w)
        assert task(w, task_id).status == "pr_open" and w.hosting.merged == []
        w.hosting.states[1] = "merged"              # a person merged it
        poll(w)
        assert task(w, task_id).status == "merged"
        sha = next(iter(artifact(w, task_id, "merge").structured["repos"].values()))["merge_sha"]
        w.hosting.deploys[sha] = [Deploy("production", "error")]
        poll(w)
        current = task(w, task_id)
        assert current.status == "failed" and "revert the merge or fix it forward" in (
            current.status_reason)
        assert w.hosting.reverts == []              # only L2 opens one


async def test_at_l1_a_diff_whose_checks_pass_needs_nobody_but_ci_files_stop_it(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1")
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path)    # the plan waits at L1; no diff gate
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason

        second = await new_task(w, "Change the pipeline")
        (tmp_path / "b").mkdir()
        tick(w)
        await report(w, await take(w), summary="1. Build twice.\n\n## Files\n\n- Jenkinsfile\n")
        r = await decide(w, second, "plan", "approve", sha256=artifact(w, second, "plan").sha256)
        assert r.status_code == 200, r.text
        await work_on(w, await take(w), tmp_path / "b", {"Jenkinsfile": "pipeline {}\n"})
        tick(w)
        current = task(w, second)
        assert current.status == "awaiting_diff_review", current.status_reason
        assert current.status_reason.startswith("files that run in CI changed:")
        [blocker] = [b for b in _blockers(w, second) if b.dedup_key.startswith("policy:")]
        assert "Jenkinsfile" in blocker.summary
