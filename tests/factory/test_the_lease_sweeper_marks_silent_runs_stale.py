"""The lease sweeper (design §17.7 item 7): a held run whose runner stopped
sending heartbeats is marked stale, its MCP token revoked; a fresh one, a
pending one and a finished one are left alone. It is started with the API."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from src.db.models import FactoryRun, FactoryTask, McpToken
from src.factory import run_token
from src.factory.sweeper import STALE_REASON, stale_after_seconds, sweep_stale_runs

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.fixture
def session(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/s.db")
    for model in (FactoryTask, FactoryRun, McpToken):
        model.__table__.create(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


def _run(s, status: str, heartbeat_ago: timedelta | None, *, n: int) -> str:
    task = FactoryTask(workspace_id="ws", source="manual", external_id=f"m{n}", title="t")
    s.add(task)
    s.flush()
    run = FactoryRun(workspace_id="ws", task_id=task.id, stage="plan", placement="server",
                     engine="claude-code", model_source="api_key", status=status,
                     runner_id=None, started_at=NOW - timedelta(hours=2),
                     heartbeat_at=None if heartbeat_ago is None else NOW - heartbeat_ago)
    s.add(run)
    s.flush()
    s.add(McpToken(id=f"tok-{n}", kind=run_token.RUN_KIND, workspace_id="ws", user_id="u",
                   issued_by=run_token.issuer(run.id), label="", repo_patterns=["r"],
                   allow_write=False, scopes=[], profile="full", created_at=NOW,
                   expires_at=NOW + timedelta(hours=1)))
    s.commit()
    return run.id


def test_a_silent_run_goes_stale_and_a_fresh_one_does_not(session) -> None:
    silent = _run(session, "active", timedelta(minutes=10), n=1)
    waiting = _run(session, "awaiting_input", timedelta(minutes=10), n=2)
    fresh = _run(session, "active", timedelta(seconds=20), n=3)
    pending = _run(session, "pending", None, n=4)
    done = _run(session, "complete", timedelta(hours=1), n=5)
    never = _run(session, "active", None, n=6)       # claimed, no heartbeat since: started_at

    marked = sweep_stale_runs(session, now=NOW)

    assert sorted(marked) == sorted([silent, waiting, never])
    status = {r.id: (r.status, r.status_reason) for r in session.query(FactoryRun)
              .execution_options(populate_existing=True)}
    for run_id in (silent, waiting, never):
        assert status[run_id] == ("stale", STALE_REASON)
    assert status[fresh][0] == "active"
    assert status[pending][0] == "pending"
    assert status[done][0] == "complete"
    revoked = {t.id for t in session.query(McpToken).execution_options(populate_existing=True)
               if t.revoked_at is not None}
    assert revoked == {"tok-1", "tok-2", "tok-6"}


def test_a_heartbeat_that_lands_after_the_read_keeps_its_run(session, monkeypatch) -> None:
    """The cutoff is in the UPDATE, not only in the SELECT before it."""
    from src.factory import transitions

    run_id = _run(session, "active", timedelta(minutes=10), n=1)
    real = transitions.transition

    def heartbeat_first(s, model, row_id, **kw):  # noqa: ANN001, ANN202
        s.execute(sa.update(FactoryRun).where(FactoryRun.id == row_id)
                  .values(heartbeat_at=NOW))
        return real(s, model, row_id, **kw)

    monkeypatch.setattr(transitions, "transition", heartbeat_first)
    assert sweep_stale_runs(session, now=NOW) == []
    assert session.get(FactoryRun, run_id, populate_existing=True).status == "active"


def test_sweeping_twice_marks_once(session) -> None:
    run_id = _run(session, "active", timedelta(minutes=10), n=1)
    assert sweep_stale_runs(session, now=NOW) == [run_id]
    assert sweep_stale_runs(session, now=NOW) == []


def test_the_limit_never_falls_below_two_sweeps(monkeypatch) -> None:
    monkeypatch.setenv("CELMIS_FACTORY_LEASE_SECONDS", "5")
    assert stale_after_seconds() == 60
    monkeypatch.setenv("CELMIS_FACTORY_LEASE_SECONDS", "nonsense")
    assert stale_after_seconds() == 120


def test_the_api_starts_the_sweeper() -> None:
    main = Path(__file__).resolve().parents[2] / "src" / "api" / "main.py"
    calls = {node.func.id for node in ast.walk(ast.parse(main.read_text()))
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert "start_lease_sweeper" in calls


def test_with_the_factory_off_every_held_run_is_ended_once_and_its_keys_swept(
        session, monkeypatch) -> None:
    """Off, there is no runner API: a held run could never be finished, so
    ``wind_down`` ends it at start-up, fresh heartbeat or not, and has the
    keys of ended runs deleted on LiteLLM."""
    from src.factory import model_key, sweeper

    swept: list[int] = []
    forgotten: list[list[str]] = []
    monkeypatch.setattr(model_key, "sweep_orphans", lambda s, now=None: swept.append(1) or [])
    monkeypatch.setattr(model_key, "forget_run_keys", lambda ids, **kw: forgotten.append(list(ids)))
    fresh = _run(session, "active", timedelta(seconds=5), n=1)
    waiting = _run(session, "awaiting_input", timedelta(seconds=5), n=2)
    pending = _run(session, "pending", None, n=3)
    done = _run(session, "complete", timedelta(hours=1), n=4)

    marked = sweeper.wind_down(session, now=NOW)

    assert sorted(marked) == sorted([fresh, waiting])
    status = {r.id: (r.status, r.status_reason) for r in session.query(FactoryRun)
              .execution_options(populate_existing=True)}
    assert status[fresh] == status[waiting] == ("stale", sweeper.OFF_REASON)
    assert status[pending][0] == "pending" and status[done][0] == "complete"
    revoked = {t.id for t in session.query(McpToken).execution_options(populate_existing=True)
               if t.revoked_at is not None}
    assert revoked == {"tok-1", "tok-2"}
    assert sorted(forgotten[0]) == sorted(marked) and swept == [1]


def test_with_no_run_ever_the_wind_down_does_nothing(session, monkeypatch) -> None:
    from src.factory import model_key, sweeper

    monkeypatch.setattr(model_key, "sweep_orphans",
                        lambda s, now=None: pytest.fail("LiteLLM asked with no run"))
    assert sweeper.wind_down(session, now=NOW) == []


def test_the_wind_down_on_its_own_engine_ends_a_held_run(tmp_path, monkeypatch) -> None:
    from src.access import resolver
    from src.factory import model_key, sweeper

    monkeypatch.setattr(model_key, "sweep_orphans", lambda s, now=None: [])
    monkeypatch.setattr(model_key, "forget_run_keys", lambda ids, **kw: None)
    url = f"sqlite:///{tmp_path}/w.db"
    engine = sa.create_engine(url)
    for model in (FactoryTask, FactoryRun, McpToken):
        model.__table__.create(engine)
    with Session(engine) as s:
        run_id = _run(s, "active", timedelta(seconds=5), n=1)
    monkeypatch.setenv("DATABASE_URL", url)
    before = resolver._ENGINE
    assert sweeper.wind_down_once() == [run_id]
    assert resolver._ENGINE is before          # the shared engine is not made or changed
    monkeypatch.delenv("DATABASE_URL")
    assert sweeper.wind_down_once() == []
    engine.dispose()
