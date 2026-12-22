# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Cancelling a run is for good, so only a definite "no" cancels one.

A rule that cannot be read just now (the repository registry is busy, the
account store fails) leaves the run as it is, and the next attempt asks
again; so does an engine this build does not know. Every run the factory
cancels on its own is audited. Taking a person's access away cancels a run
that a claim took a moment before. Every claim reads the pending runs from
the oldest again, and the pass that retires untakeable runs runs at most
every 30 s. "Strict" reaches every registry read of the access decision, and
every other caller still narrows on an unreadable registry as before.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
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


# ─── paging, and the retiring pass ───────────────────────────────────


async def test_a_takeable_run_that_sorts_before_an_unfit_one_is_still_claimed(
        fw, monkeypatch) -> None:
    """Runs are not made in (created_at, id) order: a run made later may sort
    first. Every claim reads from the oldest pending run again, so nothing
    this runner has paged past once hides a run it may take."""
    from src.ee.factory import runner_service as svc

    monkeypatch.setattr(svc.People, "reads_all", lambda *_a: True)
    runner_id, _token = server_runner(fw, repos=(A_REPO,))
    start = datetime(2026, 12, 21, 9, tzinfo=UTC)
    unfit = add_run(fw, placement="server", repos=("github_aco-other",),
                    created_at=start + timedelta(minutes=10))
    runner = _server(runner_id, (A_REPO,))
    with Session(fw.engine) as s:
        assert svc.try_claim(s, runner, ["claude-code"]) is None
    earlier = add_run(fw, placement="server", created_at=start + timedelta(minutes=5))
    with Session(fw.engine) as s:
        assert svc.try_claim(s, runner, ["claude-code"]).run_id == earlier
    assert run_row(fw, unfit).status == "pending"


def test_two_claims_at_once_make_one_retiring_pass(monkeypatch) -> None:
    """The throttle's read and write are one step: two worker threads that
    look at the same moment do not both find the pass due."""
    import threading
    import time

    from src.ee.factory import runner_service as svc

    gate = threading.Barrier(2)

    class Slow(dict):
        def get(self, *a):  # noqa: ANN002, ANN202
            found = super().get(*a)
            time.sleep(0.05)            # both threads would read before either writes
            return found

    monkeypatch.setattr(svc, "_RETIRED_AT", Slow())
    due: list[bool] = []

    def look() -> None:
        gate.wait()
        due.append(svc._retire_due((WS_A, "server")))

    threads = [threading.Thread(target=look) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(due) == [False, True]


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


# ─── strict reaches the whole access decision ────────────────────────


def _only_the_owner_bypass(fw) -> None:
    """``owner_a`` leaves team A, so A_REPO is theirs only as the owner of
    workspace A: no team grant, no rule."""
    from src.db.models import TeamMember

    with Session(fw.engine) as s:
        s.execute(sa.delete(TeamMember).where(TeamMember.user_id == fw.uid("owner_a")))
        s.commit()


class FailsOnce:
    """The registry read: answers, except the ``nth`` call, which fails."""

    def __init__(self, real, nth: int) -> None:  # noqa: ANN001
        self.real, self.nth, self.calls = real, nth, 0

    def __call__(self, *a, **k):  # noqa: ANN204
        self.calls += 1
        if self.calls == self.nth:
            raise sqlite3.OperationalError("database is locked")
        return self.real(*a, **k)


async def test_an_owner_bypass_unread_for_a_moment_leaves_the_run_pending(
        fw, monkeypatch) -> None:
    """``owner_a`` reads A_REPO only as the owner of workspace A (no team, no
    rule). The first registry read answers; the second, the owner bypass's,
    is locked. That is not a "no": the run stays pending, nothing audited."""
    from src.api.auto_review import get_auto_review_store

    _only_the_owner_bypass(fw)
    _sid, token = server_runner(fw)
    run_id = add_run(fw, placement="server", accountable="owner_a")
    store = get_auto_review_store()
    hiccup = FailsOnce(store.list_for_workspace, nth=2)
    monkeypatch.setattr(store, "list_for_workspace", hiccup)
    assert (await claim(fw, token)).status_code == 204
    assert hiccup.calls >= 2
    assert run_row(fw, run_id).status == "pending"
    assert _cancel_audits(fw) == []
    r = await claim(fw, token)
    assert r.status_code == 200, r.text
    assert r.json()["run_id"] == run_id


async def test_every_other_caller_still_narrows_on_an_unreadable_registry(
        fw, monkeypatch) -> None:
    """The default is unchanged: the owner bypass and the grant spellings
    narrow on a registry that cannot be read; only ``strict`` raises."""
    from src.access.effective import Principal, effective_access_sync
    from src.access.resolver import _owned_by_workspace_admin, resolve_access_sync
    from src.api import auto_review
    from src.api.deps import repo_grant_candidates

    class Broken:
        def list_for_workspace(self, _ws):  # noqa: ANN001, ANN202
            raise sqlite3.OperationalError("database is locked")

    _only_the_owner_bypass(fw)
    owner = fw.uid("owner_a")
    with Session(fw.engine) as s:
        before = effective_access_sync(s, Principal(user_id=owner), WS_A, [A_REPO])
        assert before[A_REPO].code_visible
        real = auto_review.get_auto_review_store().list_for_workspace
        monkeypatch.setattr(auto_review.get_auto_review_store(), "list_for_workspace",
                            FailsOnce(real, nth=2))
        narrowed = effective_access_sync(s, Principal(user_id=owner), WS_A, [A_REPO])
        assert not narrowed[A_REPO].code_visible
        monkeypatch.setattr(auto_review, "get_auto_review_store", lambda: Broken())
        assert _owned_by_workspace_admin(s, owner, WS_A, [A_REPO]) == set()
        assert not resolve_access_sync(s, user_id=owner, is_admin=False, workspace_id=WS_A,
                                       repos=[A_REPO])[A_REPO].code_visible
        assert repo_grant_candidates(A_REPO, WS_A) == [A_REPO]
        for strict_read in (
                lambda: _owned_by_workspace_admin(s, owner, WS_A, [A_REPO], strict=True),
                lambda: resolve_access_sync(s, user_id=owner, is_admin=False,
                                            workspace_id=WS_A, repos=[A_REPO], strict=True),
                lambda: repo_grant_candidates(A_REPO, WS_A, strict=True)):
            with pytest.raises(sqlite3.OperationalError):
                strict_read()


# ─── an engine no server runner offers ───────────────────────────────


async def test_a_server_run_on_an_engine_no_server_runner_offers_is_cancelled_with_why(
        fw) -> None:
    """CELMIS_FACTORY_RUNNER_ENGINES without the policy's engine: the run is
    cancelled at the runner's first claim, with the reason the task shows,
    not left pending for ever."""
    from src.ee.factory.runner_service import ENGINE_NOT_OFFERED

    runner_id, token = server_runner(fw)
    run_id = add_run(fw, placement="server", engine="claude-code")
    assert (await claim(fw, token, engines=("opencode",))).status_code == 204
    row = run_row(fw, run_id)
    reason = ENGINE_NOT_OFFERED.format(engine="claude-code")
    assert (row.status, row.status_reason) == ("cancelled", reason)
    assert "CELMIS_FACTORY_RUNNER_ENGINES" in reason
    [audit] = _cancel_audits(fw)
    assert (audit["target"], audit["actor"], audit["detail"]["reason"]) == (
        f"run:{run_id}", f"runner:{runner_id}", reason)


async def test_a_run_another_live_server_runner_offers_is_left_for_it(fw, monkeypatch) -> None:
    from src.db.models import FactoryRunner
    from src.ee.factory import runner_service as svc

    monkeypatch.setattr(svc, "RETIRE_EVERY_SECONDS", 0.0)
    _a, opencode_only = server_runner(fw)
    b_id, claude = server_runner(fw)
    assert (await claim(fw, claude, engines=("claude-code",))).status_code == 204
    run_id = add_run(fw, placement="server", engine="claude-code")
    assert (await claim(fw, opencode_only, engines=("opencode",))).status_code == 204
    assert run_row(fw, run_id).status == "pending"
    # A runner neither claiming nor seen for a while offers nothing any more.
    long_ago = datetime.now(UTC) - timedelta(seconds=svc.OFFER_FRESH_SECONDS + 5)
    with Session(fw.engine) as s:
        row = s.get(FactoryRunner, b_id)
        row.capabilities = {**row.capabilities, "offered_at": long_ago.isoformat()}
        row.last_seen_at = long_ago
        s.commit()
    assert (await claim(fw, opencode_only, engines=("opencode",))).status_code == 204
    assert run_row(fw, run_id).status == "cancelled"


async def test_a_runner_busy_on_a_run_still_offers_its_engines(fw, monkeypatch) -> None:
    """A runner working a long run claims nothing, but its heartbeats say it
    is up: a run on its engine waits for it rather than being cancelled
    because another runner, offering other engines, claims meanwhile."""
    from src.db.models import FactoryRunner
    from src.ee.factory import runner_service as svc

    monkeypatch.setattr(svc, "RETIRE_EVERY_SECONDS", 0.0)
    _a, opencode_only = server_runner(fw)
    b_id, claude = server_runner(fw)
    assert (await claim(fw, claude, engines=("claude-code",))).status_code == 204
    run_id = add_run(fw, placement="server", engine="claude-code")
    long_ago = datetime.now(UTC) - timedelta(seconds=svc.OFFER_FRESH_SECONDS + 5)
    with Session(fw.engine) as s:
        row = s.get(FactoryRunner, b_id)
        row.capabilities = {**row.capabilities, "offered_at": long_ago.isoformat()}
        row.last_seen_at = datetime.now(UTC) - timedelta(seconds=20)   # a heartbeat
        s.commit()
    assert (await claim(fw, opencode_only, engines=("opencode",))).status_code == 204
    assert run_row(fw, run_id).status == "pending"


async def test_with_no_server_runner_up_nothing_is_cancelled_for_its_engine(fw) -> None:
    """Only a claim says what a runner offers: a run made before any runner
    claimed is not judged on a guess."""
    from src.ee.factory import runner_service as svc

    server_runner(fw)
    run_id = add_run(fw, placement="server", engine="claude-code")
    with Session(fw.engine) as s:
        assert svc.retire_not_offered(s, WS_A, datetime.now(UTC)) == []
    assert run_row(fw, run_id).status == "pending"
