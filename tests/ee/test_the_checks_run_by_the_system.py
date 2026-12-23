# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Checks run by the system (design §4.3, §17.8 item 5, D9).

Over the real routes, with the server runner played by the test
(tests/ee/factory_pipeline_support.py): the plan's ``## Verify`` commands are
read at approval; once the series is bot commits, a VERIFY run is made whose
bundle holds the applied commit (not anything of the runner's tree), with the
plan's commands, the policy's and its hidden checks; each reported command is
an evidence row; all passed, the diff waits for a person and the PR body names
the checks that passed; red, the task makes a new attempt whose prompt says
what failed, a hidden check only as "a hidden check failed", and once
``max_attempts`` attempts failed the task fails.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.routers.factory import artifact_out
from src.ee.factory import pipeline
from src.factory import clones, run_files
from src.factory.acp_engine import default_prompt
from src.factory.protocol import PLAN_FORMAT, Claim
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    artifact,
    decide,
    new_task,
    pipeline_world,
    remote_refs,
    report,
    runs,
    set_policy,
    sh,
    take,
    task,
    tick,
    work_on,
)

PLAN = ("1. Make the fetch retry twice.\n\n## Verify\n\n- `python -m pytest -q`\n"
        "- make lint\n\n## Files\n\n- `app.py`\n")
HIDDEN = "./ci/hidden-check.sh --strict"
SECRET = "HIDDEN-OUTPUT-7f3a"


def _policy(w) -> None:
    set_policy(w, verify_commands=["ruff check ."], hidden_checks=[HIDDEN])


async def _to_checks(w, task_id: str, tmp: Path, *, approve: bool = True) -> tuple[dict, dict]:
    """An approved plan with a Verify section, its implementation applied:
    returns the implementation's claim and the VERIFY run's."""
    if approve:
        tick(w)
        await report(w, await take(w), summary=PLAN)
        plan = artifact(w, task_id, "plan")
        r = await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        assert r.status_code == 200, r.text
    claimed = await take(w)
    assert claimed["stage"] == "implement"
    await work_on(w, claimed, tmp, {"app.py": "def fetch():\n    return 2\n"})
    tick(w)
    assert task(w, task_id).status == "verifying", task(w, task_id).status_reason
    verify = await take(w)
    assert verify["stage"] == "verify"
    return claimed, verify


async def _answer(w, verify: dict, failing: dict[str, str] | None = None) -> None:
    failing = failing or {}
    checks = [{"kind": "check", "command": c, "outcome": "failed" if c in failing else "passed",
               "exit_code": 1 if c in failing else 0,
               "output": failing.get(c, f"output of {c}")}
              for c in verify["verify_commands"]]
    passed = sum(c["outcome"] == "passed" for c in checks)
    await report(w, verify, summary=f"{passed} of {len(checks)} passed", checks=checks,
                 usage={"tokens_in": 0, "tokens_out": 0, "cost_usd": 0})
    tick(w)


async def _on_base(w, implement: dict, verify: dict,
                   failing: dict[str, str] | None = None) -> dict:
    """The failed checks run again on the base of the change: answer them,
    ``failing`` failing there too. Returns the baseline run's claim."""
    baseline = await take(w)
    assert baseline["stage"] == "verify" and baseline["run_id"] != verify["run_id"]
    assert [r["base_sha"] for r in baseline["repos"]] == [
        r["base_sha"] for r in implement["repos"]]
    await _answer(w, baseline, failing)
    return baseline


def _evidence(w, run_id: str) -> list:
    from src.db.models import FactoryEvidence

    with Session(w.engine) as s:
        rows = list(s.scalars(select(FactoryEvidence).where(
            FactoryEvidence.run_id == run_id, FactoryEvidence.kind == "check")
            .order_by(FactoryEvidence.created_at)))
        for row in rows:
            s.expunge(row)
        return rows


async def test_the_verify_section_is_shown_at_approval(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PLAN)
        assert task(w, task_id).status == "awaiting_plan_approval"
        shown = artifact_out(artifact(w, task_id, "plan"))
        assert shown["verify_commands"] == ["python -m pytest -q", "make lint"]
        assert "## Verify" in shown["content"]
        assert "`## Verify`" in PLAN_FORMAT and "offline" in PLAN_FORMAT
        assert pipeline.plan_checks("## Verify\n- a\n- `b`\n- a\n## Files\n- c\n") == ["a", "b"]


async def test_checks_run_on_the_applied_commit_not_the_runner_s_tree(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _policy(w)
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PLAN)
        plan = artifact(w, task_id, "plan")
        await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        implement = await take(w)
        # The hidden check is the policy's alone: no agent run is given it.
        assert HIDDEN not in implement["verify_commands"]
        await work_on(w, implement, tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        # What the runner's tree holds after it reported is nothing the checks see.
        work = tmp_path / f"work-{implement['run_id'][:8]}"
        (work / "app.py").write_text("tampered\n")
        tick(w)
        verify = await take(w)
        key = pipeline.task_key(task(w, task_id))
        applied = remote_refs(w)[f"refs/celmis/{key}-a1"]
        [repo] = verify["repos"]
        assert repo["base_sha"] == applied != w.base_sha
        assert verify["verify_commands"] == ["python -m pytest -q", "make lint", "ruff check .",
                                             HIDDEN]
        assert verify["model_key"] is None and verify["plan"] == PLAN
        bundle = run_files.path(verify["run_id"], f"bundle/{A_REPO}")
        heads = sh(tmp_path, "bundle", "list-heads", str(bundle)).split()
        assert heads == [applied, clones.verify_ref(task_id)]
        out = tmp_path / "checked"
        out.mkdir()
        sh(out, "init", "-q")
        sh(out, "fetch", "-q", str(bundle), f"{clones.verify_ref(task_id)}:refs/heads/x")
        assert sh(out, "show", f"{applied}:app.py") == "def fetch():\n    return 2\n"
        # The task waits for the checks; nothing is shown for review before them.
        tick(w)
        assert task(w, task_id).status == "verifying"


async def test_the_pr_body_lists_passed_checks(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _policy(w)
        task_id = await new_task(w)
        _implement, verify = await _to_checks(w, task_id, tmp_path)
        await _answer(w, verify)
        assert task(w, task_id).status == "awaiting_diff_review"
        rows = _evidence(w, verify["run_id"])
        assert [(r.title, r.outcome, r.source) for r in rows] == [
            ("Check: python -m pytest -q", "passed", "harness"),
            ("Check: make lint", "passed", "harness"),
            ("Check: ruff check .", "passed", "harness"),
            ("Hidden check (only people see it)", "passed", "harness")]
        assert rows[0].detail["output"] == "output of python -m pytest -q"
        diff = artifact(w, task_id, "diff")
        assert diff.structured["checks_passed"] is True
        r = await decide(w, task_id, "diff", "approve", sha256=diff.sha256)
        assert r.status_code == 200, r.text
        [pull] = w.hosting.pulls
        body = pull["body"]
        assert "Checks run by Celmis on its own server, on this commit, offline; each passed:" in body
        for command in ("python -m pytest -q", "make lint", "ruff check ."):
            assert command in body
        assert "1 hidden check(s)" in body and HIDDEN not in body
        assert "have not run" not in body


async def test_a_red_check_makes_a_new_attempt_and_the_third_fails_the_task(tmp_path,
                                                                            monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _policy(w)
        task_id = await new_task(w)
        implement, verify = await _to_checks(w, task_id, tmp_path)
        await _answer(w, verify, {"make lint": "app.py:2: E501 line too long"})
        assert task(w, task_id).status == "verifying"
        baseline = await _on_base(w, implement, verify)
        assert baseline["verify_commands"] == ["make lint"]
        current = task(w, task_id)
        assert current.status == "implementing"
        assert "did not pass" in current.status_reason
        assert [r.outcome for r in _evidence(w, verify["run_id"])] == [
            "passed", "failed", "passed", "passed"]
        assert artifact(w, task_id, "diff").structured["checks_passed"] is False
        # Attempt 2 is told what failed, with the check's own output.
        second, verify2 = await _to_checks(w, task_id, tmp_path, approve=False)
        assert second["branch"].endswith("-a2")
        assert "- The check `make lint` failed (exit 1):" in second["previous_checks"]
        assert "E501 line too long" in default_prompt(Claim.model_validate(second))
        # Red again: max_attempts (2) attempts failed, so no third is made;
        # the runs on the base are not attempts.
        await _answer(w, verify2, {"python -m pytest -q": "1 failed"})
        await _on_base(w, second, verify2)
        current = task(w, task_id)
        assert current.status == "failed"
        assert "2 of 2 attempts failed" in current.status_reason
        assert len([r for r in runs(w, task_id) if r.stage == "implement"]) == 2
        assert w.hosting.pulls == []
        assert not [ref for ref in remote_refs(w) if ref.startswith("refs/heads/celmis/")]


async def test_a_hidden_check_s_output_never_reaches_the_next_prompt(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _policy(w)
        task_id = await new_task(w)
        implement, verify = await _to_checks(w, task_id, tmp_path)
        await _answer(w, verify, {HIDDEN: f"{SECRET}: expected 3 retries"})
        await _on_base(w, implement, verify)
        assert task(w, task_id).status == "implementing"
        # People see the hidden check's output on its evidence row.
        hidden = _evidence(w, verify["run_id"])[-1]
        assert hidden.outcome == "failed" and SECRET in hidden.detail["output"]
        second = await take(w)
        assert second["stage"] == "implement"
        assert second["previous_checks"] == "- a hidden check failed"
        prompt = default_prompt(Claim.model_validate(second))
        assert "a hidden check failed" in prompt
        assert SECRET not in prompt and HIDDEN not in prompt
        assert SECRET not in str(second) and HIDDEN not in str(second)


async def test_no_checks_run_starts_once_the_factory_is_switched_off(tmp_path, monkeypatch):
    """The implementation ended before the switch: its commits are applied,
    but the VERIFY run is a new run, and none starts in a switched-off workspace."""
    from src.ee.factory import winddown

    async with pipeline_world(tmp_path, monkeypatch) as w:
        _policy(w)
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PLAN)
        plan = artifact(w, task_id, "plan")
        await decide(w, task_id, "plan", "approve", sha256=plan.sha256)
        implement = await take(w)
        await work_on(w, implement, tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        with Session(w.engine) as s:
            winddown.switch_off(s, "wsid-a", by="test")
            s.commit()
        tick(w)
        current = task(w, task_id)
        assert current.status == "cancelled"
        assert current.status_reason == winddown.SWITCHED_OFF
        assert not [r for r in runs(w, task_id) if r.stage == "verify"]
        assert w.hosting.pulls == []


async def test_a_check_this_place_cannot_run_sends_the_diff_to_a_person_not_the_agent(
        tmp_path, monkeypatch):
    """A program the verify image lacks (``uv: not found``, exit 127) says
    nothing of the change: no new attempt, and the diff waits for a person
    whatever the policy's diff gate, told which checks did not run."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, push_before_diff_review=True)
        task_id = await new_task(w)
        _implement, verify = await _to_checks(w, task_id, tmp_path)
        checks = [{"kind": "check", "command": c,
                   "outcome": "not_run" if c == "make lint" else "passed",
                   "exit_code": 127 if c == "make lint" else 0,
                   "output": "/bin/sh: 1: make: not found\n" if c == "make lint" else ""}
                  for c in verify["verify_commands"]]
        await report(w, verify, summary="1 of 2 passed", checks=checks,
                     usage={"tokens_in": 0, "tokens_out": 0, "cost_usd": 0})
        tick(w)
        current = task(w, task_id)
        assert current.status == "awaiting_diff_review", current.status_reason
        assert "could not run every check here: make lint" in current.status_reason
        assert len([r for r in runs(w, task_id) if r.stage == "implement"]) == 1
        assert artifact(w, task_id, "diff").structured["checks_passed"] is False
        assert w.hosting.pulls == []


async def test_a_check_that_fails_on_the_base_too_sends_the_diff_to_a_person(
        tmp_path, monkeypatch):
    """A failed check is run again on the base the change was made on before
    the agent is told: failing there too (the place lacks something, the
    repository was red already), it says nothing of the change. No new
    attempt, no money spent on one: the diff waits for a person, told which."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, push_before_diff_review=True)
        task_id = await new_task(w)
        implement, verify = await _to_checks(w, task_id, tmp_path)
        denied = "PermissionError: [Errno 13] /tmp/pytest-of-x/bin/claude"
        await _answer(w, verify, {"python -m pytest -q": denied})
        baseline = await _on_base(w, implement, verify, {"python -m pytest -q": denied})
        current = task(w, task_id)
        assert current.status == "awaiting_diff_review", current.status_reason
        assert current.status_reason.startswith(
            "These checks fail on the base too, before this change: python -m pytest -q.")
        assert len([r for r in runs(w, task_id) if r.stage == "implement"]) == 1
        diff = artifact(w, task_id, "diff").structured
        assert diff["failing_on_base"] == ["python -m pytest -q"]
        assert diff["checks_passed"] is False
        [on_base] = _evidence(w, baseline["run_id"])
        assert (on_base.title, on_base.outcome) == ("On the base: python -m pytest -q", "failed")
        assert len(_evidence(w, verify["run_id"])) == 2      # kept once, not again
        r = await decide(w, task_id, "diff", "approve", sha256=artifact(w, task_id, "diff").sha256)
        assert r.status_code == 200, r.text
        [pull] = w.hosting.pulls
        assert "some fail on the base too" in pull["body"]


async def test_a_check_the_change_broke_goes_back_to_the_agent_beside_one_that_was_red(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        implement, verify = await _to_checks(w, task_id, tmp_path)
        await _answer(w, verify, {"python -m pytest -q": "1 failed", "make lint": "E501"})
        await _on_base(w, implement, verify, {"make lint": "E501"})
        current = task(w, task_id)
        assert current.status == "implementing", current.status_reason
        assert artifact(w, task_id, "diff").structured["failing_on_base"] == ["make lint"]
        second = await take(w)
        assert "- The check `python -m pytest -q` failed (exit 1):" in second["previous_checks"]
        assert "`make lint` fails on the base too" in second["previous_checks"]
