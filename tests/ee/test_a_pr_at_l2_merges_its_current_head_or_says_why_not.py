# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What keeps an open PR from merging on its own at L2 is seen, and what
can be done without a person is (src/ee/factory/deploy.py):

* CI checks the git connection may not read hold the PR with a reason and a
  blocker that names the permission; a move to L2 warns of it up front;
* a head pushed outside Celmis is merged only at that head, after a Celmis
  review of it and its CI, and its files are held to the hard stops;
* a step whose PR conflicts with its base (a sibling merged first) is closed
  and starts again from the new base, a bounded number of times; any other
  task's conflict waits for a person, and the blocker goes once it merges
  cleanly again;
* a running complex task's money limit is the policy's now, raised or not."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ee.factory import artefacts, deploy, pipeline
from src.ee.factory import complex as cx
from src.ee.factory import policy as policies
from tests.ee.factory_pipeline_support import (
    API,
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
from tests.ee.test_a_complex_task_s_steps_share_files_money_and_checks import SPEC, STEPS


@dataclass
class _Review:
    critical: int = 0
    error_count: int = 0
    status: str = "completed"
    finished_at: datetime | None = datetime(2026, 12, 23, tzinfo=UTC)
    #: What the task's page reads of a review run.
    id: str = "review-1"
    workspace_id: str = "wsid-a"
    findings_count: int = 0
    cost_usd: float = 0.0
    #: What the review stored of its findings (ReviewRunStore.findings_of).
    findings: tuple = ()


def _reviews(monkeypatch, **by_id: _Review) -> None:
    class Store:
        def get(self, review_id: str):  # noqa: ANN202
            return by_id.get(review_id)

        def findings_of(self, review_id: str):  # noqa: ANN202
            found = by_id.get(review_id)
            return list(found.findings) if found is not None else None

    monkeypatch.setattr("src.api.review_runs.get_review_run_store", lambda: Store())


def _blockers(w, task_id: str) -> list:
    with Session(w.engine) as s:
        rows = artefacts.of(s, task_id, kind="blocker", open_only=True)
        for row in rows:
            s.expunge(row)
        return rows


def _hard_stop(w, task_id: str) -> str | None:
    from src.db.models import FactoryTask

    with Session(w.engine) as s:
        return cx.hard_stop_of(s, s.get(FactoryTask, task_id))


async def _page(w, task_id: str) -> dict:
    import src.ee.factory.complex_routes  # noqa: F401 — the licensed build's hooks
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/tasks/{{task_id}}" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def _open(w, tmp) -> str:  # noqa: ANN001
    task_id = await new_task(w)
    tick(w)
    await report(w, await take(w), summary=PLAN)
    assert task(w, task_id).status == "implementing", task(w, task_id).status_reason
    await work_on(w, await take(w), tmp, {"app.py": "def fetch():\n    return 2\n"})
    tick(w)
    await pass_checks(w, task_id)
    assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
    return task_id


# ─── CI checks the token may not read ────────────────────────────────


async def test_checks_the_token_may_not_read_hold_the_pr_and_say_what_to_grant(tmp_path,
                                                                             monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.checks_unreadable = "HTTP 403/403"
        poll(w)
        poll(w)                                     # read again: still one blocker
        current = task(w, task_id)
        assert current.status == "pr_open" and w.hosting.merged == []
        assert current.status_reason.startswith(deploy.MERGE_HELD)
        assert deploy.CHECKS_UNREADABLE in current.status_reason
        assert "HTTP 403/403" in current.status_reason
        assert _hard_stop(w, task_id) == "policy"
        from src.api.routers.factory import attention_word

        assert attention_word("pr_open", None, current.status_reason) == "needs_you"
        assert attention_word("pr_open", None, "") == "waiting"
        page = await _page(w, task_id)
        assert page["attention"] == "needs_you"
        [shown] = page["blockers"]
        assert "Actions: Read-only" in shown["owner"]["action"]
        [blocker] = [b for b in _blockers(w, task_id) if b.dedup_key.startswith("policy:")]
        assert "Actions: Read-only" in blocker.owner_action

        w.hosting.checks_unreadable = ""            # a person granted the permission
        poll(w)
        current = task(w, task_id)
        assert current.status == "merged" and current.status_reason == ""
        assert [b for b in _blockers(w, task_id) if b.dedup_key.startswith("policy:")] == []


async def test_a_move_to_l2_warns_of_a_token_that_may_not_read_checks(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1")
        w.hosting.checks_unreadable = "HTTP 403/403"
        r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                               json={"autonomy": "L2"})
        assert r.status_code == 200, r.text
        [warning] = r.json()["warnings"]
        assert deploy.CHECKS_UNREADABLE in warning and "Commit statuses" in warning

        r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                               json={"language": "uk"})
        assert "warnings" not in r.json()           # only a move to L2 reads them
        w.hosting.checks_unreadable = ""
        await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                           json={"autonomy": "L1"})
        r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                               json={"autonomy": "L2"})
        assert r.json()["warnings"] == []


# ─── a head pushed outside Celmis ────────────────────────────────────


async def test_a_head_pushed_outside_celmis_merges_at_that_head_after_its_review(tmp_path,
                                                                               monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        recorded = next(iter(artifact(w, task_id, "pr").structured["repos"].values()))
        pushed = "f" * 40
        w.hosting.heads[1], w.hosting.files[1] = pushed, ["app.py"]
        w.hosting.ci = "pending"                    # CI of the new head runs
        poll(w)
        assert w.hosting.merged == [] and w.hosting.reviews == [1, 1]
        pr = artifact(w, task_id, "pr").structured
        [pull] = pr["repos"].values()
        assert pull["head_sha"] == pushed and pr["files"] == {next(iter(pr["repos"])): ["app.py"]}
        assert pr["moved_from"] == {next(iter(pr["repos"])): recorded["head_sha"]}

        w.hosting.ci = "success"
        poll(w)
        assert w.hosting.merged == [(1, pushed)]
        assert task(w, task_id).status == "merged"


async def test_a_pushed_head_s_files_are_held_to_the_hard_stops(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.heads[1] = "e" * 40
        w.hosting.files[1] = ["app.py", ".github/workflows/ci.yml"]
        poll(w)                                     # the move is recorded
        poll(w)
        current = task(w, task_id)
        assert current.status == "pr_open" and w.hosting.merged == []
        assert "files that run in CI changed" in current.status_reason
        assert _hard_stop(w, task_id) == "ci_file"


# ─── a PR that no longer merges ──────────────────────────────────────


async def test_a_plain_task_s_conflict_waits_for_a_person_and_clears_once_resolved(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        w.hosting.conflicts.add(1)
        poll(w)
        current = task(w, task_id)
        assert current.status == "pr_open" and w.hosting.closed == [] == w.hosting.merged
        assert current.status_reason.startswith(deploy.CONFLICTS)
        assert _hard_stop(w, task_id) is None       # waits for a person, no hard stop
        assert [b.dedup_key for b in _blockers(w, task_id)] == [f"policy:{task_id}:conflict"]

        w.hosting.conflicts.clear()                 # a person merged the base in
        w.hosting.heads[1], w.hosting.files[1] = "d" * 40, ["app.py"]
        poll(w)
        assert task(w, task_id).status_reason == ""
        assert _blockers(w, task_id) == []
        poll(w)
        assert w.hosting.merged == [(1, "d" * 40)]


async def _step_with_a_pr(w) -> str:
    """A step of a complex task at L2 whose PR #1 is open."""
    from src.db.models import FactoryTask

    set_policy(w, autonomy="L2", verify_commands=[TESTS])
    r = await w.client.post(f"{API}/tasks", headers=w.h("owner_a", "ws-a"), json={
        "title": "Fetch", "description": "Retry and log the fetch.",
        "repo_slugs": ["github_aco-app"], "size_class": "complex"})
    assert r.status_code == 201, r.text
    parent_id = r.json()["id"]
    tick(w)
    await report(w, await take(w), summary=SPEC)
    await report(w, await take(w), summary=STEPS)
    w.hosting.states[1] = "open"
    with Session(w.engine) as s:
        step = sorted(cx.steps_of(s, s.get(FactoryTask, parent_id)),
                      key=lambda t: t.external_id)[0]
        step.status = "pr_open"
        pulls = {"github_aco-app": {"number": 1, "url": "https://git.example.test/aco/app/pull/1",
                                    "branch": "celmis/x-a1", "head_sha": "c" * 40,
                                    "review_run_id": "review-1"}}
        pipeline._add_artifact(s, step, "pr", json.dumps(pulls), {"repos": pulls},
                               author="celmis")
        s.commit()
        return step.id


async def test_a_step_whose_pr_conflicts_starts_again_from_the_new_base(tmp_path,
                                                                        monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        step_id = await _step_with_a_pr(w)
        w.hosting.conflicts.add(1)
        poll(w)
        current = task(w, step_id)
        assert (current.status, current.status_reason) == ("new", deploy.REBUILT)
        assert w.hosting.closed == [1] and w.hosting.merged == []
        rebuilt = artifact(w, step_id, "rebuild").structured
        assert rebuilt["repos"] == ["github_aco-app"]


async def test_a_step_rebuilt_too_often_waits_for_a_person(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        step_id = await _step_with_a_pr(w)
        from src.db.models import FactoryTask

        with Session(w.engine) as s:
            step = s.get(FactoryTask, step_id)
            for _ in range(deploy.MAX_REBUILDS):
                pipeline._add_artifact(s, step, "rebuild", "{}", {"repos": []}, author="celmis")
            s.commit()
        w.hosting.conflicts.add(1)
        poll(w)
        current = task(w, step_id)
        assert current.status == "pr_open" and w.hosting.closed == []
        assert current.status_reason.startswith(deploy.CONFLICTS)
        assert f"{deploy.MAX_REBUILDS} time(s) already" in current.status_reason


async def test_below_l1_a_step_s_conflict_is_a_person_s(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        step_id = await _step_with_a_pr(w)
        set_policy(w, autonomy="L0")
        w.hosting.conflicts.add(1)
        poll(w)
        assert task(w, step_id).status == "pr_open" and w.hosting.closed == []


def test_an_overlap_never_waits_for_a_step_that_waits_for_this_one() -> None:
    one = SimpleNamespace(id="1", depends_on=[])
    two = SimpleNamespace(id="2", depends_on=["1"])
    three = SimpleNamespace(id="3", depends_on=["2"])
    steps = [one, two, three]
    assert cx._waits_on(steps, three, "1") and cx._waits_on(steps, two, "1")
    assert not cx._waits_on(steps, one, "3")


# ─── the money limit ─────────────────────────────────────────────────


async def test_a_running_complex_task_s_limit_is_the_policy_s_now(tmp_path, monkeypatch):
    from src.db.models import FactoryTask

    async with pipeline_world(tmp_path, monkeypatch) as w:
        await _step_with_a_pr(w)
        with Session(w.engine) as s:
            parent = s.scalars(select(FactoryTask).where(
                FactoryTask.size_class == "complex")).one()
            before = cx._cap(s, parent, policies.for_workspace(s, parent.workspace_id))
        set_policy(w, autonomy="L2", task_cost_multiple=9)
        with Session(w.engine) as s:
            parent = s.get(FactoryTask, parent.id)
            after = cx._cap(s, parent, policies.for_workspace(s, parent.workspace_id))
        assert after == before * 9 / 5             # the default multiple is 5


# ─── a plain task's plan at L2, and the checks that count ───────────────


async def _planned(w, plan: str, **pol) -> str:
    set_policy(w, autonomy="L2", **pol)
    task_id = await new_task(w)
    tick(w)
    await report(w, await take(w), summary=plan)
    return task_id


async def test_at_l2_a_plain_task_s_plan_with_a_test_passes_on_its_own(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _planned(w, "1. Retry.\n\n## Verify\n\n- uv run pytest -q\n\n"
                                    "## Files\n\n- app.py\n")
        assert task(w, task_id).status == "implementing"


async def test_at_l2_a_plan_that_only_compiles_waits_for_a_person_and_its_merge_too(
        tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _planned(w, "1. Retry.\n\n## Verify\n\n- python3 -m py_compile app.py\n"
                                    "\n## Files\n\n- app.py\n")
        current = task(w, task_id)
        assert current.status == "awaiting_plan_approval"
        assert current.status_reason.startswith(cx.PLAN_HELD)
        assert "runs no test" in current.status_reason
        # A person approves it all the same: at L2 the merge is still held.
        r = await decide(w, task_id, "plan", "approve",
                         sha256=artifact(w, task_id, "plan").sha256)
        assert r.status_code == 200, r.text
        await work_on(w, await take(w), tmp_path, {"app.py": "def fetch():\n    return 2\n"})
        tick(w)
        await pass_checks(w, task_id)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
        poll(w)
        current = task(w, task_id)
        assert w.hosting.merged == [] and deploy.NO_TEST in current.status_reason


async def test_at_l2_a_plan_naming_a_ci_file_asks_nobody(tmp_path, monkeypatch):
    """The owner's word (23.12.2026): at L2 no person is asked about CI files."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _planned(w, "1. Build.\n\n## Files\n\n- .github/workflows/ci.yml\n",
                                 verify_commands=[TESTS])
        assert task(w, task_id).status == "implementing", task(w, task_id).status_reason



async def test_at_l2_a_docs_only_plan_needs_no_test(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _planned(w, "1. Say it.\n\n## Files\n\n- README.md\n- docs/fetch.md\n")
        assert task(w, task_id).status == "implementing"


async def test_at_l1_a_plain_task_s_plan_still_waits_for_a_person(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L1", verify_commands=[TESTS])
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), summary=PLAN)
        current = task(w, task_id)
        assert current.status == "awaiting_plan_approval" and current.status_reason == ""


def test_a_compile_a_lint_or_a_look_is_not_a_test() -> None:
    from src.ee.factory.evidence import docs_only, runs_tests

    for command in ("python3 -m py_compile app.py", "ruff check .", "npm run lint",
                    "tsc --noEmit", "echo ok", "cd companion && ls", "go vet ./...", ""):
        assert not runs_tests(command), command
    for command in ("uv run --directory companion pytest -q", "npm test", "make check",
                    "ruff check . && pytest", "PYTHONPATH=. python -m pytest", "go test ./..."):
        assert runs_tests(command), command
    assert docs_only(["README.md", "docs/a.png"]) and not docs_only(["README.md", "app.py"])
    assert not docs_only([])


async def test_a_skipped_review_is_asked_for_again_and_never_passes(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, autonomy="L2", verify_commands=[TESTS])
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _open(w, tmp_path)
        _reviews(monkeypatch, **{"review-1": _Review(status="skipped")})
        for _ in range(deploy.MAX_REVIEW_ASKS - 1):
            poll(w)
            assert w.hosting.merged == [] and task(w, task_id).status_reason == ""
        assert w.hosting.reviews == [1] * deploy.MAX_REVIEW_ASKS
        poll(w)                                     # asked enough: a person's now
        current = task(w, task_id)
        assert w.hosting.merged == [] and w.hosting.reviews == [1] * deploy.MAX_REVIEW_ASKS
        assert f"skipped {deploy.MAX_REVIEW_ASKS} times" in current.status_reason

        _reviews(monkeypatch, **{"review-1": _Review()})
        poll(w)
        assert task(w, task_id).status == "merged"


async def test_a_diff_its_agent_did_not_finish_waits_for_a_person(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _planned(w, PLAN.replace("## Files", "## Verify\n\n- uv run pytest\n\n"
                                                 "## Files"))
        await work_on(w, await take(w), tmp_path, {"app.py": "def fetch():\n    return 2\n"},
                      summary="Changed the fetch.\n\nIncomplete: package-lock.json could not "
                              "be made without npm.")
        tick(w)
        await pass_checks(w, task_id)
        current = task(w, task_id)
        assert current.status == "awaiting_diff_review", current.status_reason
        assert current.status_reason.startswith(pipeline.UNFINISHED)
        assert "package-lock.json" in current.status_reason
        assert _hard_stop(w, task_id) == "policy"


async def test_a_diff_that_rests_on_something_unchecked_waits_for_a_person(tmp_path,
                                                                           monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await _planned(w, PLAN.replace("## Files", "## Verify\n\n- uv run pytest\n\n"
                                                 "## Files"))
        await work_on(w, await take(w), tmp_path, {"app.py": "def fetch():\n    return 2\n"},
                      summary="Changed the fetch.\n\n**Unverified:** the shape of the tasks "
                              "answer is the plan's assumption; check it against Celmis.")
        tick(w)
        await pass_checks(w, task_id)
        current = task(w, task_id)
        assert current.status == "awaiting_diff_review", current.status_reason
        assert current.status_reason.startswith(pipeline.UNVERIFIED)
        assert "check it against Celmis" in current.status_reason
        assert _hard_stop(w, task_id) == "policy"


async def test_what_only_the_pr_s_ci_can_check_opens_the_pr_and_the_ci_decides(
        tmp_path, monkeypatch):
    # Code for another OS than the one the run had: the agent says the PR's CI
    # checks it, so the diff goes on, and the merge waits for that CI.
    from sqlalchemy import select as sel

    from src.db.models import FactoryEvidence

    async with pipeline_world(tmp_path, monkeypatch) as w:
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _planned(w, PLAN.replace("## Files", "## Verify\n\n- uv run pytest\n\n"
                                                 "## Files"))
        claimed = await take(w)
        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 2\n"},
                      summary="Changed the fetch.\n\nUnverified: the Windows path handling; "
                              "this run had only Linux (CI: test (windows-latest)).")
        tick(w)
        await pass_checks(w, task_id)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
        with Session(w.engine) as s:
            said = s.scalars(sel(FactoryEvidence).where(
                FactoryEvidence.run_id == claimed["run_id"],
                FactoryEvidence.kind == "unverified")).one()
            assert "Windows path handling" in said.detail["said"]
        w.hosting.ci = "pending"
        poll(w)
        assert task(w, task_id).status == "pr_open" and w.hosting.merged == []
        w.hosting.ci = "success"
        poll(w)
        assert task(w, task_id).status == "merged"


async def test_checks_only_a_person_can_make_by_hand_hold_nothing(tmp_path, monkeypatch):
    """Reload the window, press Ctrl-C on Windows: neither the factory nor CI
    can, and a person before the merge would not. The diff goes on, the
    evidence and the PR carry them, and "Unverified: none" says nothing."""
    from sqlalchemy import select as sel

    from src.db.models import FactoryEvidence

    async with pipeline_world(tmp_path, monkeypatch) as w:
        _reviews(monkeypatch, **{"review-1": _Review()})
        task_id = await _planned(w, PLAN.replace("## Files", "## Verify\n\n- uv run pytest\n\n"
                                                 "## Files"))
        claimed = await take(w)
        await work_on(w, claimed, tmp_path, {"app.py": "def fetch():\n    return 2\n"},
                      summary="Changed the fetch.\n\nIncomplete: none\n**Unverified:** none\n"
                              "Manual check: press Ctrl-C in the terminal on Windows; the run "
                              "stops.\nManual check: reload the window; the panel comes back.")
        tick(w)
        await pass_checks(w, task_id)
        assert task(w, task_id).status == "pr_open", task(w, task_id).status_reason
        with Session(w.engine) as s:
            [ev] = s.scalars(sel(FactoryEvidence).where(
                FactoryEvidence.run_id == claimed["run_id"],
                FactoryEvidence.kind == "manual_check")).all()
            assert ev.outcome == "not_run" and len(ev.detail["checks"]) == 2
        assert "reload the window" in w.hosting.pulls[0]["body"]


def test_the_last_line_that_says_something_is_the_agent_s_word() -> None:
    from types import SimpleNamespace

    def run(summary):  # noqa: ANN001,ANN202
        return SimpleNamespace(result={"summary": summary})

    assert pipeline.unverified(run("Unverified: none")) == ""
    assert pipeline.unverified(run("Unverified: N/A.")) == ""
    assert pipeline.unverified(run(
        "Unverified: real terminal behaviour (draft)\n\nUnverified: the Windows paths")) == \
        "the Windows paths"
    assert pipeline.unfinished(run("**Incomplete:** —")) == ""


def test_only_a_line_that_names_the_ci_moves_the_hold_to_the_merge() -> None:
    assert pipeline.unverified_by_ci("Windows paths (CI: test (windows-latest))")
    assert pipeline.unverified_by_ci("macOS case matching (ci: macos-latest).")
    assert not pipeline.unverified_by_ci("the tasks answer; check it against Celmis")
    assert not pipeline.unverified_by_ci("(CI: windows) but also the vendor's API, by hand")


def test_the_implementation_is_asked_to_say_what_it_could_not_check() -> None:
    from src.factory.protocol import UNFINISHED_FORMAT, UNVERIFIED_PREFIX

    assert f"`{UNVERIFIED_PREFIX} " in UNFINISHED_FORMAT


def test_a_check_the_place_could_not_run_names_the_missing_program() -> None:
    assert pipeline._missing_programs([
        {"kind": "check", "outcome": "not_run", "output": "sh: 1: tsc: not found"},
        {"kind": "check", "outcome": "not_run", "output": "bash: npx: command not found"},
        {"kind": "check", "outcome": "passed", "output": "sh: 1: ok: not found"},
        {"kind": "install", "outcome": "failed", "output": "sh: 1: uv: not found"}]) == [
        "tsc", "npx"]
