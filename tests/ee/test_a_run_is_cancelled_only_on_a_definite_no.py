# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Cancelling a run is for good, so only a definite "no" cancels one.

A rule that cannot be read just now (the repository registry is busy, the
account store fails) leaves the run as it is, and the next attempt asks
again; so does an engine this build does not know. Every run the factory
cancels on its own is audited. Taking a person's access away cancels a run
that a claim took a moment before. An idle claim does not read the same runs
again, and the pass that retires untakeable runs runs at most every 30 s.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_runner_support import (
    BASE,
    WS_A,
    add_run,
    bearer,
    claim,
    grant,
    register,
    run_row,
    runner_world,
    server_runner,
)


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


def _cancel_audits(fw) -> list[dict]:
    return [row for row in fw.audit if row["action"] == "factory.run_cancelled"]


def _server(runner_id: str, repos=("*",)):  # noqa: ANN202
    from src.ee.factory.runner_service import RunnerRef

    return RunnerRef(id=runner_id, workspace_id=WS_A, placement="server", owner_user_id=None,
                     repo_slugs=tuple(repos))


class Hiccup:
    """Stands in for a store method: fails while ``on``, else does the real thing."""

    def __init__(self, real) -> None:  # noqa: ANN001
        self.real, self.on = real, True

    def __call__(self, *a, **k):  # noqa: ANN204
        if self.on:
            raise sqlite3.OperationalError("database is locked")
        return self.real(*a, **k)


# ─── an unreadable rule cancels nothing ──────────────────────────────


async def test_a_busy_repository_registry_leaves_every_run_pending(fw, monkeypatch) -> None:
    from src.api.auto_review import get_auto_review_store

    _sid, token = server_runner(fw)
    start = datetime(2026, 12, 21, 9, tzinfo=UTC)
    runs = [add_run(fw, placement="server", created_at=start + timedelta(minutes=i))
            for i in range(5)]
    store = get_auto_review_store()
    hiccup = Hiccup(store.list_for_workspace)
    monkeypatch.setattr(store, "list_for_workspace", hiccup)
    assert (await claim(fw, token)).status_code == 204
    assert {run_row(fw, r).status for r in runs} == {"pending"}
    assert _cancel_audits(fw) == []
    hiccup.on = False
    r = await claim(fw, token)
    assert r.status_code == 200, r.text
    assert r.json()["run_id"] == runs[0]


async def test_an_unreadable_account_refuses_the_report_and_ends_nothing(fw, monkeypatch) -> None:
    from src.users import get_user_store

    r = await register(fw)
    token = r.json()["token"]
    run_id = add_run(fw)
    body = (await claim(fw, token)).json()
    hiccup = Hiccup(get_user_store().get_by_id)
    monkeypatch.setattr(get_user_store(), "get_by_id", hiccup)
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": body["lease"]},
                             headers=bearer(token))
    assert r.status_code == 503
    assert run_row(fw, run_id).status == "active"
    assert _cancel_audits(fw) == []
    hiccup.on = False
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": body["lease"]},
                             headers=bearer(token))
    assert r.status_code == 200


async def test_a_definite_no_is_cancelled_and_audited_with_who_asked(fw) -> None:
    from src.ee.factory.runner_service import NO_READ

    runner_id, token = server_runner(fw)
    run_id = add_run(fw, placement="server", repos=(B_REPO,))
    assert (await claim(fw, token)).status_code == 204
    assert run_row(fw, run_id).status == "cancelled"
    [row] = _cancel_audits(fw)
    assert (row["target"], row["workspace_id"], row["actor"]) == (
        f"run:{run_id}", WS_A, f"runner:{runner_id}")
    assert (row["detail"]["run_id"], row["detail"]["reason"]) == (run_id, NO_READ)


async def test_a_run_on_an_engine_this_build_does_not_know_is_left_pending(fw) -> None:
    from types import SimpleNamespace

    from src.ee.factory import runner_service as svc
    from src.ee.factory.runner_service import NO_PERSON, Unsure, untakeable

    _sid, token = server_runner(fw)
    newer = add_run(fw, placement="server", engine="engine-of-next-year")
    orphan = add_run(fw, placement="server", accountable=None)
    assert (await claim(fw, token, engines=("engine-of-next-year", "claude-code"))
            ).status_code == 204
    assert run_row(fw, newer).status == "pending"
    assert (run_row(fw, orphan).status, run_row(fw, orphan).status_reason) == (
        "cancelled", NO_PERSON)
    with Session(fw.engine) as s, pytest.raises(Unsure):
        untakeable(svc.People(s, WS_A), SimpleNamespace(
            engine="engine-of-next-year", placement="server", model_source="api_key",
            repo_slugs=[A_REPO]), SimpleNamespace(accountable_user_id=fw.uid("owner_a")))


# ─── taking access away while a claim takes the run ──────────────────


async def test_access_ending_cancels_a_run_a_claim_took_a_moment_before(fw, monkeypatch) -> None:
    from src.db.models import FactoryRun
    from src.factory import transitions
    from src.factory.access import ACCESS_ENDED

    grant(fw, "editor_a")
    runner_id, _token = server_runner(fw)
    run_id = add_run(fw, placement="server", accountable="editor_a")
    real = transitions.transition
    raced: list[str] = []

    def a_claim_lands_first(session, model, row_id, **kw):  # noqa: ANN001, ANN202
        if model is FactoryRun and row_id == run_id and not raced:
            raced.append(row_id)
            session.execute(sa.update(FactoryRun).where(FactoryRun.id == run_id).values(
                status="active", runner_id=runner_id, lease_hash="h",
                started_at=datetime.now(UTC)))
        return real(session, model, row_id, **kw)

    monkeypatch.setattr(transitions, "transition", a_claim_lands_first)
    r = await fw.client.delete(f"/api/factory/access/{fw.uid('editor_a')}",
                               headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 204, r.text
    assert raced == [run_id]
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("cancelled", ACCESS_ENDED)
    assert [(a["detail"]["run_id"], a["detail"]["reason"]) for a in _cancel_audits(fw)] == [
        (run_id, ACCESS_ENDED)]


# ─── an idle claim, and the retiring pass ────────────────────────────


async def test_an_idle_claim_does_not_read_the_same_runs_again(fw, monkeypatch) -> None:
    from src.ee.factory import runner_service as svc

    monkeypatch.setattr(svc.People, "reads_all", lambda *_a: True)
    runner_id, _token = server_runner(fw, repos=(A_REPO,))
    start = datetime(2026, 12, 21, 9, tzinfo=UTC)
    for i in range(svc.CANDIDATES + 10):
        add_run(fw, placement="server", repos=("github_aco-other",),
                created_at=start + timedelta(seconds=i))
    pages: list[str] = []

    def _count(_conn, _cursor, statement, *_a) -> None:  # noqa: ANN001
        # The candidate pages (the retiring pass reads with a `member` column).
        if statement.lstrip().startswith("SELECT factory_runs.") and "JOIN factory_tasks" in (
                statement) and "LIMIT" in statement and "AS member" not in statement:
            pages.append(statement)

    sa_event.listen(fw.engine, "before_cursor_execute", _count)
    runner = _server(runner_id, (A_REPO,))
    with Session(fw.engine) as s:
        assert svc.try_claim(s, runner, ["claude-code"]) is None
        first = len(pages)
        pages.clear()
        assert svc.try_claim(s, runner, ["claude-code"]) is None
        assert (first, len(pages)) == (3, 1)
    mine = add_run(fw, placement="server", created_at=start + timedelta(hours=1))
    with Session(fw.engine) as s:
        assert svc.try_claim(s, runner, ["claude-code"]).run_id == mine


async def test_untakeable_runs_are_retired_at_most_every_thirty_seconds(fw) -> None:
    import time

    from src.ee.factory import runner_service as svc

    now = datetime.now(UTC)
    with Session(fw.engine) as s:
        first = add_run(fw, placement="server", accountable=None)
        assert svc.retire_untakeable(s, WS_A, "server", now) == [first]
        second = add_run(fw, placement="server", accountable=None)
        assert svc.retire_untakeable(s, WS_A, "server", now) == []
        assert run_row(fw, second).status == "pending"
        svc._RETIRED_AT[(WS_A, "server")] = time.monotonic() - svc.RETIRE_EVERY_SECONDS
        assert svc.retire_untakeable(s, WS_A, "server", now) == [second]


def test_the_strict_registry_read_raises_and_the_default_one_still_answers_empty(
        monkeypatch) -> None:
    """Strict is the factory's; every other caller still gets "nothing exists"."""
    from src.access import effective
    from src.api import auto_review

    class Broken:
        def list_for_workspace(self, _ws):  # noqa: ANN001, ANN202
            raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(auto_review, "get_auto_review_store", lambda: Broken())
    assert effective.registered_repos(WS_A) == {}
    with pytest.raises(sqlite3.OperationalError):
        effective.registered_repos(WS_A, strict=True)
