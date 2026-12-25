# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""An open PR whose CI fails, or whose Celmis review finds errors, is fixed
without a person at L1 and L2 (src/ee/factory/deploy.py ``pr_rework``): the agent reworks the PR, told
which jobs failed and what their logs say; a job still running is waited
for; past the policy's max_attempts the PR waits for a person, its reason
naming the failing jobs. At L0 a person decides. A held PR's reason names
every hold at once, not the first."""

from __future__ import annotations

from src.ee.factory import deploy, pipeline
from src.ee.factory.hosting import FailedCheck, log_excerpt
from tests.api.rbac_world import A_REPO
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
        assert current.status_reason.startswith(deploy.REWORK_ASKED)
        assert [a for a in w.audit if a["action"] == "factory.pr_rework"]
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


async def test_a_ci_log_with_nul_bytes_is_reworked_all_the_same(tmp_path, monkeypatch):
    """A test that prints raw bytes puts NUL into its job's log, which no
    text column takes: the rework is asked with them made visible."""
    raw = FailedCheck("companion / test (macos-latest)", "https://git.example.test/job/9",
                      "AssertionError: assert 'celmis-ead6' not in '\x04\x00\x00nfig=0x0\x00'")
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [raw]

        poll(w)
        current = task(w, task_id)
        assert current.status == "implementing", current.status_reason
        asked = (await take(w))["changes_requested"]
        assert "\x00" not in asked and "\ufffd\ufffd\ufffdnfig=0x0\ufffd" in asked
        assert "\x00" not in artifact(w, task_id, "changes_requested").content


async def test_a_rework_that_fails_poll_after_poll_is_handed_to_a_person(tmp_path,
                                                                      monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [WINDOWS]

        def broken(*_a, **_k):  # noqa: ANN002,ANN003,ANN202
            raise ValueError("A string literal cannot contain NUL (0x00) characters.")

        monkeypatch.setattr(deploy, "pr_rework", broken)
        for _ in range(pipeline.MAX_REWORK_FAILURES - 1):
            poll(w)
            assert not task(w, task_id).status_reason.startswith(deploy.REWORK_FAILED)
        poll(w)
        row = task(w, task_id)
        assert row.status == "pr_open"
        assert row.status_reason.startswith(deploy.REWORK_FAILED)
        assert "cannot contain NUL" in row.status_reason and w.hosting.merged == []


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
        assert not [a for a in w.audit if a["action"] == "factory.pr_rework"]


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
        assert current.status_reason.startswith(deploy.REWORKS_SPENT)
        assert "1 rework(s)" in current.status_reason
        assert "CI / test (windows-latest)" in current.status_reason
        assert len([a for a in w.audit if a["action"] == "factory.pr_rework"]) == 1
        w.hosting.ci = "success"
        poll(w)
        assert task(w, task_id).status_reason == ""           # green again: nothing holds


BILLING = ("The job was not started because recent account payments have failed or your "
           "spending limit needs to be increased.")
NOT_RUN = FailedCheck("CI / test (ubuntu-latest)", "https://git.example.test/job/8", BILLING,
                      started=False)


async def test_a_ci_that_never_ran_is_not_reworked_and_waits_for_its_jobs(tmp_path,
                                                                          monkeypatch):
    """Jobs that failed without running (the account's minutes or payments)
    are not the change's: no rework, no attempt spent. The PR waits, saying
    why, and goes on once the jobs run."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1", verify_commands=[TESTS])
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [NOT_RUN]
        poll(w)
        held = task(w, task_id)
        assert held.status == "pr_open"
        assert held.status_reason.startswith(deploy.CI_NOT_STARTED), held.status_reason
        assert BILLING in held.status_reason and "test (ubuntu-latest)" in held.status_reason
        assert not [a for a in w.audit if a["action"] == "factory.pr_rework"]

        # The jobs run again, and one fails of the change's own: that is reworked,
        # told the job that did not run apart.
        w.hosting.failed = [WINDOWS, NOT_RUN]
        poll(w)
        assert task(w, task_id).status == "implementing"
        asked = (await take(w))["changes_requested"]
        assert "test (windows-latest)" in asked and "did not run at all" in asked


async def test_at_l2_a_ci_that_never_ran_holds_the_merge_saying_so(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.ci, w.hosting.failed = "failure", [NOT_RUN]
        poll(w)
        held = task(w, task_id)
        assert held.status == "pr_open"
        assert held.status_reason.startswith(deploy.MERGE_HELD), held.status_reason
        assert "CI did not start on the PR's commit" in held.status_reason
        assert BILLING in held.status_reason
        assert not [a for a in w.audit if a["action"] == "factory.pr_rework"]
        w.hosting.ci, w.hosting.failed = "success", []
        poll(w)
        assert task(w, task_id).status == "merged", task(w, task_id).status_reason


async def test_a_held_pr_names_every_hold(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review(status="error")})
        task_id = await _open(w, tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        w.hosting.ci, w.hosting.failed = "failure", None     # no rework while a job runs

        poll(w)
        reason = task(w, task_id).status_reason
        assert reason.startswith(deploy.MERGE_HELD), reason
        assert "did not finish" in reason and "CI failed on the PR" in reason


async def test_at_l2_a_workflow_change_is_pushed_and_merged_without_a_person(
        tmp_path, monkeypatch):
    """The owner's word (23.12.2026): at L2 no person is asked about a CI
    file, before the push, at the diff or at the merge; an evidence row says
    it went unasked."""
    import sqlalchemy as sa
    from sqlalchemy.orm import Session

    from src.db.models import FactoryEvidence

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path, {"app.py": "def fetch():\n    return 2\n",
                                            ".github/workflows/ci.yml": "on: push\n"})
        assert artifact(w, task_id, "protected") is None      # nobody was asked
        with Session(w.engine) as s:
            [ev] = s.scalars(sa.select(FactoryEvidence).where(
                FactoryEvidence.kind == "protected_paths")).all()
            assert ev.outcome == "not_run"
            assert ev.detail["paths"] == [f"{A_REPO}: .github/workflows/ci.yml"]
        w.hosting.ci = "success"

        poll(w)
        row = task(w, task_id)
        assert "CI changed" not in (row.status_reason or ""), row.status_reason
        assert row.status in ("merged", "measuring", "measured"), (row.status, row.status_reason)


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


async def test_blocking_review_findings_at_l2_are_reworked_with_where_what_and_the_fix(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        cve = {"file_path": "editors/vscode/package-lock.json", "line": 120,
               "severity": "error", "title": "domutils 3.2.2 has GHSA-42h4-gpjh-8xhf",
               "suggestion": "Raise domutils to 4.1.0 with an npm override."}
        note = {"file_path": "app.py", "line": 1, "severity": "warning", "title": "naming"}
        _reviews(monkeypatch, **{"review-1": _Review(error_count=1, findings=(cve, note))})
        task_id = await _open(w, tmp_path)
        poll(w)
        current = task(w, task_id)
        assert current.status == "implementing", current.status_reason
        assert "1 blocking finding(s)" in current.status_reason
        asked = (await take(w))["changes_requested"]
        assert "editors/vscode/package-lock.json:120 [error] domutils 3.2.2" in asked
        assert "Fix: Raise domutils to 4.1.0 with an npm override." in asked
        assert "naming" not in asked                  # a warning holds nothing
        assert "CI failed" not in asked and w.hosting.merged == []


async def test_a_red_ci_and_review_errors_are_one_rework_once_the_ci_is_done(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1", verify_commands=[TESTS])
        cve = {"file_path": "package.json", "severity": "critical", "title": "a CVE"}
        _reviews(monkeypatch, **{"review-1": _Review(critical=1, findings=(cve,))})
        task_id = await _open(w, tmp_path)
        w.hosting.ci = "pending"
        poll(w)
        assert task(w, task_id).status == "pr_open"       # the CI is waited for
        w.hosting.ci, w.hosting.failed = "failure", [WINDOWS]
        poll(w)
        assert task(w, task_id).status == "implementing"
        asked = (await take(w))["changes_requested"]
        assert "CI / test (windows-latest)" in asked and "a CVE" in asked
