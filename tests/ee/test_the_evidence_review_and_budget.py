# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""What a factory PR is shown with, and what a run's budget does (design §4.3,
§9.4 item 2, §10, D11).

An applied implementation leaves evidence read from the commits, not from the
agent: the files that run in CI it changed and the existing tests it deleted
or changed, beside the agent's summary as its claim. The PR body carries the
same. The Celmis review of the PR is read back on the task as advice (findings
and a link), never as a passed check. A run's spend is what LiteLLM counted
on its key, so an engine that reports no cost still counts; a run that ended
on its budget says so; the task shows its spending against its limit.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.api.review_runs import ReviewRun, ReviewRunStore
from src.ee.factory import evidence
from src.factory import model_key
from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    decide,
    new_task,
    pipeline_world,
    report,
    runs,
    set_policy,
    take,
    task,
    tick,
    to_diff_gate,
    to_plan_gate,
    work_on,
)

BUDGET_REFUSAL = ('API Error: 429 {"error":{"message":"Budget has been exceeded! Current cost: '
                  '0.0512, Max budget: 0.05","type":"budget_exceeded","code":"429"}}')


def _repos(*files: tuple[str, str]) -> dict:
    return {A_REPO: {"files": [list(f) for f in files]}}


def test_a_ci_file_change_is_an_evidence_row() -> None:
    repos = _repos(("M", ".github/workflows/ci.yml"), ("A", ".gitlab-ci.yml"), ("M", "app.py"))
    ci, tests, claim = evidence.rows(repos, "Made the fetch retry twice.")
    assert ci[0] == "ci_files" and ci[2] == "failed" and ci[3] == "harness"
    assert ci[4]["files"] == [f"{A_REPO}: .github/workflows/ci.yml", f"{A_REPO}: .gitlab-ci.yml"]
    assert tests[2] == "passed"
    # The agent's summary is its claim, shown apart from the checks.
    assert claim[0] == "agent_summary" and claim[3] == "agent_claim"
    assert "Made the fetch retry twice." in claim[1]
    ok = evidence.rows(_repos(("M", "src/app.py")), "")[0]
    assert ok[2] == "passed" and ok[4]["files"] == []


def test_a_deleted_test_is_flagged() -> None:
    repos = _repos(("D", "tests/test_app.py"), ("M", "web/a.test.ts"),
                   ("A", "tests/test_new.py"), ("M", "src/latest.py"), ("M", "pkg/x_test.go"))
    changed = evidence.test_changes(repos)
    assert changed == {"deleted": [f"{A_REPO}: tests/test_app.py"],
                       "changed": [f"{A_REPO}: web/a.test.ts", f"{A_REPO}: pkg/x_test.go"],
                       "extended": []}
    row = evidence.rows(repos, "")[1]
    assert row[0] == "test_changes" and row[2] == "failed"
    body = "\n".join(evidence.pr_lines(repos, lambda t: f"```\n{t}\n```"))
    assert "Existing tests deleted, read" in body and "tests/test_app.py" in body
    assert "tests/test_new.py" not in body          # a new test is not flagged


def _diff(path: str, *body: str) -> str:
    return "".join([f"diff --git a/{path} b/{path}\n", f"--- a/{path}\n", f"+++ b/{path}\n",
                    "@@ -1,2 +1,3 @@\n", *(line + "\n" for line in body)])


def test_a_test_that_only_gained_lines_is_named_apart_and_does_not_fail() -> None:
    added = _diff("tests/test_app.py", " def test_fetch():", "     assert fetch() == 2",
                  "+    assert fetch() != 3")
    repos = {A_REPO: {"files": [["M", "tests/test_app.py"]], "diff": added, "not_shown": []}}
    assert evidence.test_changes(repos) == {"deleted": [], "changed": [],
                                            "extended": [f"{A_REPO}: tests/test_app.py"]}
    row = evidence.rows(repos, "")[1]
    assert row[2] == "passed" and row[1].startswith("Existing tests only gained lines")
    body = "\n".join(evidence.pr_lines(repos, lambda t: t))
    assert "Existing tests that only gained lines" in body

    # An expectation changed is a line taken and one added: that is flagged.
    changed = _diff("tests/test_app.py", " def test_fetch():", "-    assert fetch() == 1",
                    "+    assert fetch() == 2")
    repos[A_REPO]["diff"] = changed
    assert evidence.test_changes(repos)["changed"] == [f"{A_REPO}: tests/test_app.py"]
    assert evidence.rows(repos, "")[1][2] == "failed"

    # An import line rewritten as a longer block takes nothing of a test.
    imports = _diff("tests/test_app.py", "-from app import cli, fetch",
                    "+from app import (", "+    cli,", "+    fetch,", "+    retry,", "+)",
                    " ", " def test_fetch():")
    repos[A_REPO]["diff"] = imports
    assert evidence.test_changes(repos)["extended"] == [f"{A_REPO}: tests/test_app.py"]
    # A name taken out of a block of imports is one of them too ...
    block = _diff("tests/test_app.py", " from app import (", "-    cli,", "     fetch,", " )")
    repos[A_REPO]["diff"] = block
    assert evidence.test_changes(repos)["extended"] == [f"{A_REPO}: tests/test_app.py"]
    # ... but an indented import inside a test is the test's own code.
    inner = _diff("tests/test_app.py", " def test_fetch():", "-    from app import fetch",
                  "+    from app import retry")
    repos[A_REPO]["diff"] = inner
    assert evidence.test_changes(repos)["changed"] == [f"{A_REPO}: tests/test_app.py"]

    # A diff that is not shown whole is never read as only added.
    repos[A_REPO].update(diff=added, not_shown=["tests/test_app.py"])
    assert evidence.test_changes(repos)["changed"] == [f"{A_REPO}: tests/test_app.py"]


async def _read(w, task_id: str) -> dict:
    """The task as the page reads it (the AGPL reads, mounted beside the writes)."""
    from src.api.routers import factory as reads

    if not any(getattr(r, "path", "") == f"{API}/tasks/{{task_id}}" for r in w.app.routes):
        w.app.include_router(reads.router)
    r = await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def reviews(tmp_path, monkeypatch) -> ReviewRunStore:
    store = ReviewRunStore(tmp_path / "review_runs.db")
    monkeypatch.setattr("src.api.review_runs.get_review_run_store", lambda: store)
    return store


async def test_a_finished_review_updates_the_evidence_as_advice(tmp_path, monkeypatch, reviews):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, push_before_diff_review=True)
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path, files={"app.py": "def fetch():\n    return 2\n",
                                                        "tests/test_app.py": "def test(): pass\n"})
        assert task(w, task_id).status == "pr_open"
        [pull] = w.hosting.pulls
        assert "Files that run in CI: none changed" in pull["body"]
        assert "no existing test was deleted or changed" in pull["body"]
        assert "advice from an LLM, not a passed check" in pull["body"]

        async def review_row() -> dict:
            impl = next(x for x in (await _read(w, task_id))["runs"] if x["stage"] == "implement")
            return next(e for e in impl["evidence"] if e["kind"] == "review")

        row = await review_row()
        assert row["source"] == "review" and row["outcome"] != "passed"
        assert row["detail"]["reviews"] == {A_REPO: {"id": None, "finished": False}}

        reviews.insert(ReviewRun(id="review-1", user_id="u", pr_ref="github:aco/app#1",
                                 status="complete", findings_count=3, workspace_id="wsid-a",
                                 finished_at=datetime.now(UTC).isoformat()))
        row = await review_row()
        assert row["outcome"] != "passed"
        got = row["detail"]["reviews"][A_REPO]
        assert (got["finished"], got["findings"], got["url"]) == (True, 3, "/reviews/review-1")

        # Another workspace's review run is never read back here.
        reviews.insert(ReviewRun(id="review-x", user_id="u", pr_ref="github:aco/app#9",
                                 status="complete", findings_count=9, workspace_id="wsid-b",
                                 finished_at=datetime.now(UTC).isoformat()))
        from src.api.routers.factory import evidence_out

        class _Row:
            kind, workspace_id, detail = "review", "wsid-a", {"review_run_ids": {A_REPO: "review-x"}}
            id = title = outcome = source = ""
            created_at = None

        assert evidence_out(_Row())["detail"]["reviews"][A_REPO]["id"] is None


async def test_the_evidence_tab_keeps_each_run_s_rows(tmp_path, monkeypatch, reviews):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        await to_diff_gate(w, task_id, tmp_path)
        body = await _read(w, task_id)
        by_stage = {x["stage"]: x for x in body["runs"]}
        assert by_stage["plan"]["evidence"] == []
        kinds = [e["kind"] for e in by_stage["implement"]["evidence"]]
        assert kinds[:5] == ["patches", "file_boundary", "ci_files", "test_changes",
                             "agent_summary"]
        claim = by_stage["implement"]["evidence"][4]
        assert claim["source"] == "agent_claim"
        # Every run's report counted 0.25; the limit is the policy's 5 x $5.
        assert body["budget"] == {"spent_usd": 0.5, "limit_usd": 25.0, "subscription_usd": 0.0}


async def test_an_engine_reporting_no_cost_still_counts_its_spend(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        alias = model_key.alias(claimed["run_id"])
        assert alias in w.litellm.live_aliases()
        w.litellm.spend[alias] = 0.4
        await report(w, claimed, summary="1. Do it.\n\n## Files\n\n- `app.py`\n",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0})
        [plan] = runs(w, task_id)
        assert plan.spent_usd == pytest.approx(0.4)
        # Read before the key went.
        assert alias not in w.litellm.live_aliases()
        assert [s.path for s in w.litellm.sent].index("/key/list") < max(
            i for i, s in enumerate(w.litellm.sent) if s.path == "/key/delete")


async def test_a_run_counts_what_litellm_charged_not_the_engine_s_own_price(tmp_path,
                                                                             monkeypatch):
    """The engine prices its turns from its own table, which can be dearer
    than what was charged (Claude Code reported 2.49 USD for a key LiteLLM
    stopped at 2.00): the run, its task's limit and the person see LiteLLM's
    figure. Until LiteLLM has written any spend, the engine's figure stands."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        claimed = await take(w)
        w.litellm.spend[model_key.alias(claimed["run_id"])] = 0.2
        await report(w, claimed, summary="1. Do it.\n\n## Files\n\n- `app.py`\n",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.25})
        assert runs(w, task_id)[0].spent_usd == pytest.approx(0.2)
        other = await new_task(w)
        tick(w)
        await report(w, await take(w), outcome="error", summary="the engine stopped",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.25})
        assert runs(w, other)[0].spent_usd == pytest.approx(0.25)


async def test_a_litellm_budget_refusal_ends_with_the_budget_reason(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, run_budget_usd=0.05)
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), outcome="error", summary=BUDGET_REFUSAL,
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0})
        first = runs(w, task_id)[0]
        assert first.status == "error"
        assert first.status_reason == "the run reached its budget of 0.05 USD"
        # The next attempt: LiteLLM counted the whole budget, whatever the engine said.
        claimed = await take(w)
        w.litellm.spend[model_key.alias(claimed["run_id"])] = 0.05
        await report(w, claimed, outcome="error", summary="the engine stopped",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0})
        assert runs(w, task_id)[1].status_reason == "the run reached its budget of 0.05 USD"
        row = task(w, task_id)
        assert row.status == "failed" and "reached its budget of 0.05 USD" in row.status_reason


async def test_an_error_that_is_not_the_budget_keeps_its_own_words(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        task_id = await new_task(w)
        tick(w)
        await report(w, await take(w), outcome="error", summary="the engine crashed",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.1})
        assert runs(w, task_id)[0].status_reason == "the engine crashed"


async def test_the_next_attempt_finishes_the_work_an_attempt_left_at_its_budget(tmp_path,
                                                                               monkeypatch):
    """A server implementation that reached its budget handed back what it
    wrote: the next attempt's claim carries it, to apply and finish."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=3)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        r = await decide(w, task_id, "plan", "approve", sha256=sha)
        assert r.status_code == 200, r.text
        first = await take(w)
        await work_on(w, first, tmp_path, {"app.py": "def fetch():\n    return 'half'\n"},
                      outcome="error", summary="the run reached its budget of 1 USD")
        tick(w)
        second = await take(w)
        assert second["stage"] == "implement" and second["run_id"] != first["run_id"]
        assert "return 'half'" in second["previous_work"]
        assert second["previous_work"].startswith(f"# {A_REPO}\n")
        # An attempt that ended otherwise hands nothing on.
        (tmp_path / "b").mkdir()
        await work_on(w, second, tmp_path / "b", {"app.py": "x = 1\n"}, outcome="error",
                      summary="the engine stopped")
        tick(w)
        third = await take(w)
        assert not third.get("previous_work")


async def test_work_longer_than_a_text_field_is_still_handed_on(tmp_path, monkeypatch):
    """An attempt that went on from earlier work hands back that work and its
    own, so the series outgrows an ordinary long text (100 KB): the next
    attempt is still handed all of it, not a fresh start."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=3)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        big = "".join(f"line_{n} = {n}\n" for n in range(12_000))
        assert len(big) > 150_000
        await work_on(w, await take(w), tmp_path, {"app.py": big}, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        second = await take(w)
        assert len(second["previous_work"]) > 150_000
        assert "+line_11999 = 11999" in second["previous_work"]


async def test_an_attempt_that_adds_nothing_to_the_work_so_far_stops_the_task(tmp_path,
                                                                              monkeypatch):
    """An attempt handed the work so far that reaches its budget with the
    same change, commit ids and dates aside, would be followed by another
    that does the same: the task stops and says so."""
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=5, task_cost_multiple=20)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        files = {"app.py": "def fetch():\n    return 'half'\n"}
        await work_on(w, await take(w), tmp_path, files, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        second = await take(w)
        assert second["previous_work"]
        (tmp_path / "b").mkdir()
        await work_on(w, second, tmp_path / "b", files, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        row = task(w, task_id)
        assert row.status == "failed"
        assert "attempt 2 went on from the work so far" in row.status_reason
        assert "without adding to it" in row.status_reason
        assert len(runs(w, task_id)) == 3     # plan and two implementations, no third


async def test_a_task_tried_again_from_its_implementation_goes_on_from_its_work(
        tmp_path, monkeypatch):
    """A task that failed with work left at its budget, tried again from its
    implementation (after a person raised the budget), hands that work to the
    new start's first attempt instead of starting from nothing; the series
    stays while the task waits to be tried again."""
    from sqlalchemy.orm import Session

    from src.ee.factory import pipeline
    from src.factory import run_files

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=5, task_cost_multiple=20)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        files = {"app.py": "def fetch():\n    return 'half'\n"}
        await work_on(w, await take(w), tmp_path, files, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        (tmp_path / "b").mkdir()
        second = await take(w)
        await work_on(w, second, tmp_path / "b", files, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        assert task(w, task_id).status == "failed"
        with Session(w.engine) as s:
            pipeline.tidy_run_files(s)
        assert any(n.startswith("patch/") for n in run_files.names(second["run_id"]))

        r = await w.client.post(f"{API}/tasks/{task_id}/retry", json={"from": "implement"},
                                headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200 and r.json()["status"] == "implementing", r.text
        third = await take(w)
        assert third["stage"] == "implement"
        assert "+    return 'half'" in (third.get("previous_work") or "")
        # It is the new start's first attempt: nothing it was handed is stuck yet.
        assert task(w, task_id).status == "implementing"


async def test_work_too_long_to_hand_on_stops_the_task_instead_of_starting_again(
        tmp_path, monkeypatch):
    """Work past what a claim carries cannot be handed on, and a fresh start
    would lose it: the task stops with what to do."""
    from src.ee.factory import pipeline

    monkeypatch.setattr(pipeline, "MAX_PREVIOUS_WORK", 2_000)
    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=3)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        big = "".join(f"line_{n} = {n}\n" for n in range(400))
        await work_on(w, await take(w), tmp_path, {"app.py": big}, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        row = task(w, task_id)
        assert row.status == "failed"
        assert "more than the next attempt can be handed (2 KB)" in row.status_reason


async def test_the_work_so_far_outlives_a_run_that_was_lost(tmp_path, monkeypatch):
    """A run handed the work so far that is lost (stale) hands back nothing:
    the next one is handed what that one was. One that then starts from
    nothing (handed nothing by a runner that could not take it) is weighed
    against the work so far, and the larger goes on."""
    from sqlalchemy.orm import Session

    from src.db.models import FactoryRun

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=5, task_cost_multiple=20)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        assert (await decide(w, task_id, "plan", "approve", sha256=sha)).status_code == 200
        most = "".join(f"step_{n} = {n}\n" for n in range(50))
        await work_on(w, await take(w), tmp_path, {"app.py": most}, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        lost = await take(w)
        assert "+step_49 = 49" in lost["previous_work"]
        await report(w, lost, outcome="lost", summary="",
                     usage={"tokens_in": 0, "tokens_out": 0, "cost_usd": 0})
        tick(w)
        third = await take(w)
        assert third["previous_work"] == lost["previous_work"]
        # Taken by a runner that could not carry it: it starts from nothing.
        with Session(w.engine) as s:
            row = s.get(FactoryRun, third["run_id"])
            row.claim_spec = {k: v for k, v in row.claim_spec.items() if k != "previous_work"}
            s.commit()
        (tmp_path / "c").mkdir()
        await work_on(w, third, tmp_path / "c", {"app.py": "step_0 = 0\n"}, outcome="error",
                      summary="the run reached its budget of 1 USD")
        tick(w)
        fourth = await take(w)
        assert fourth["previous_work"] == lost["previous_work"]


async def test_work_that_goes_on_past_its_run_budget_is_not_a_failed_attempt(tmp_path,
                                                                            monkeypatch):
    """Two implementations that stopped at their budget with new work are two
    budget steps of one piece of work: the third goes on from it, the
    overview says which step runs, and only real failures count toward
    max_attempts, each named in the reason the task failed."""
    from src.api.routers import factory as reads

    async with pipeline_world(tmp_path, monkeypatch) as w:
        set_policy(w, max_attempts=2, run_budget_usd=1.0, task_cost_multiple=20)
        task_id = await new_task(w)
        sha = await to_plan_gate(w, task_id)
        r = await decide(w, task_id, "plan", "approve", sha256=sha)
        assert r.status_code == 200, r.text
        for n, body in enumerate(("'half'", "'most'")):
            claimed = await take(w)
            assert claimed["stage"] == "implement"
            (tmp_path / str(n)).mkdir()
            await work_on(w, claimed, tmp_path / str(n),
                          {"app.py": f"def fetch():\n    return {body}\n"},
                          outcome="error", summary="the run reached its budget of 1 USD")
            tick(w)
        third = await take(w)
        assert third["stage"] == "implement" and "return 'most'" in third["previous_work"]
        assert task(w, task_id).status == "implementing"

        w.app.include_router(reads.router)
        r = await w.client.get(f"{API}/overview", headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200, r.text
        [running] = r.json()["running"]
        assert running["what"] == "implement" and running["budget_step"] == 3

        await report(w, third, outcome="error", summary="the engine crashed",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.1})
        tick(w)
        await report(w, await take(w), outcome="error", summary="the engine stopped",
                     usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.1})
        tick(w)
        row = task(w, task_id)
        assert row.status == "failed"
        assert row.status_reason == ("2 of 2 attempts failed: implement attempt 3: the engine "
                                     "crashed; implement attempt 4: the engine stopped")
