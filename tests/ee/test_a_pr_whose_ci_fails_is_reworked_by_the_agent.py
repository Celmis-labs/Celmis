# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""An open PR whose CI fails is fixed without a person at L1 and L2
(src/ee/factory/deploy.py ``ci_rework``): the agent reworks the PR, told
which jobs failed and what their logs say; a job still running is waited
for; past the policy's max_attempts the PR waits for a person, its reason
naming the failing jobs. At L0 a person decides. A held PR's reason names
every hold at once, not the first."""

from __future__ import annotations

from src.ee.factory import deploy
from src.ee.factory.hosting import FailedCheck, log_excerpt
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
    work_on,
)
from tests.ee.test_a_pr_at_l2_merges_its_current_head_or_says_why_not import (
    _Review,
    _reviews,
)


async def _open(w, tmp, files=None) -> str:  # noqa: ANN001
    """A task's PR opened, a person approving what the autonomy asks them to."""
    task_id = await new_task(w)
    tick(w)
    await report(w, await take(w), summary=PLAN)
    if task(w, task_id).status == "awaiting_plan_approval":
        r = await decide(w, task_id, "plan", "approve",
                         sha256=artifact(w, task_id, "plan").sha256)
        assert r.status_code == 200, r.text
    await work_on(w, await take(w), tmp, files or {"app.py": "def fetch():\n    return 2\n"})
    tick(w)
    if task(w, task_id).status == "awaiting_patch_approval":
        r = await decide(w, task_id, "patches", "approve",
                         sha256=artifact(w, task_id, "protected").sha256)
        assert r.status_code == 200, r.text
    await pass_checks(w, task_id)
    if task(w, task_id).status == "awaiting_diff_review":
        r = await decide(w, task_id, "diff", "approve", sha256=artifact(w, task_id, "diff").sha256)
        assert r.status_code == 200, r.text
    assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
    return task_id


WINDOWS = FailedCheck("CI / test (windows-latest)", "https://git.example.test/job/7",
                      "not ok 13 - dispose ends the running call\n"
                      "  error: EBUSY: resource busy or locked, rmdir C:\\Temp\\celmis-test")


async def test_a_failing_ci_at_l2_is_reworked_with_its_jobs_and_logs_then_merges(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [WINDOWS]

        poll(w)
        current = task(w, task_id)
        assert current.status == "implementing", current.status_reason
        assert current.status_reason == deploy.CI_REWORK
        assert [a for a in w.audit if a["action"] == "factory.ci_rework"]
        claimed = await take(w)
        assert claimed["stage"] == "implement" and claimed["rework"] is True
        asked = claimed["changes_requested"]
        assert "CI / test (windows-latest)" in asked and "EBUSY" in asked
        assert "Windows, macOS and Linux" in asked
        assert w.hosting.merged == []

        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 3\n"},
                      message="Release the directory before removing it")
        tick(w)
        await pass_checks(w, task_id)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
        w.hosting.ci, w.hosting.failed = "success", []
        poll(w)
        assert task(w, task_id).status == "merged"
        assert len(w.hosting.pulls) == 1                   # the same PR, reworked


async def test_a_job_still_running_is_waited_for_and_l0_leaves_it_to_a_person(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1", verify_commands=[TESTS])
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", None      # one failed, one still runs
        poll(w)
        assert task(w, task_id).status == "pr_open"
        set_policy(w, autonomy="L0", verify_commands=[TESTS])
        w.hosting.failed = [WINDOWS]
        poll(w)
        assert task(w, task_id).status == "pr_open"
        assert not [a for a in w.audit if a["action"] == "factory.ci_rework"]


async def test_past_max_attempts_the_pr_waits_for_a_person_naming_the_jobs(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1", verify_commands=[TESTS], max_attempts=1)
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [WINDOWS]
        poll(w)
        claimed = await take(w)
        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 3\n"})
        tick(w)
        await pass_checks(w, task_id)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason

        poll(w)
        poll(w)
        current = task(w, task_id)
        assert current.status == "pr_open"
        assert current.status_reason.startswith(deploy.CI_HELD)
        assert "1 rework(s)" in current.status_reason
        assert "CI / test (windows-latest)" in current.status_reason
        assert len([a for a in w.audit if a["action"] == "factory.ci_rework"]) == 1
        w.hosting.ci = "success"
        poll(w)
        assert task(w, task_id).status_reason == ""           # green again: nothing holds


async def test_a_held_pr_names_every_hold(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path, {"app.py": "def fetch():\n    return 2\n",
                                            ".github/workflows/ci.yml": "on: push\n"})
        w.hosting.ci, w.hosting.failed = "failure", None     # no rework while a job runs

        poll(w)
        reason = task(w, task_id).status_reason
        assert reason.startswith(deploy.MERGE_HELD), reason
        assert "files that run in CI changed: " in reason and "CI failed on the PR" in reason


def test_a_log_excerpt_is_the_lines_that_say_why():
    log = "\n".join([f"2026-12-23T12:00:00.0000000Z ok {i} - fine" for i in range(200)]
                    + ["2026-12-23T12:00:01.0000000Z not ok 13 - dispose",
                       "2026-12-23T12:00:01.0000000Z   \x1b[31merror: EBUSY: busy\x1b[0m",
                       "2026-12-23T12:00:01.0000000Z   at rmdir"]
                    + [f"ok {i} - fine" for i in range(14, 40)])
    out = log_excerpt(log)
    assert out.splitlines() == ["not ok 13 - dispose", "  error: EBUSY: busy", "  at rmdir",
                                "ok 14 - fine"]
    assert log_excerpt("\n".join(f"line {i}" for i in range(100))).splitlines()[0] == "line 70"
    assert len(log_excerpt("error\n" * 5000)) <= 2500
