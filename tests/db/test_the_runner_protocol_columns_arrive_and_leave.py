"""Migration e5c1a9d47b23: one live run per task, one held run per runner, and
the run's repositories, work and result — executed against SQLite like its
siblings.

It chains off the head it was cut from, adds exactly the columns the model
maps, holds one live run per task and one active-or-waiting run per runner
with partial unique indexes (a finished run does not count), and reverses
idempotently.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

REVISION = "e5c1a9d47b23"
VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
NEW_COLUMNS = {"repo_slugs", "claim_spec", "result", "claim_nonce_hash", "claimed_at"}
INDEX = "uq_factory_runs_one_live_per_task"
HELD = "uq_factory_runs_one_held_per_runner"


@compiles(JSONB, "sqlite")
def _jsonb_as_json_on_sqlite(type_, compiler, **kw) -> str:  # pragma: no cover
    return "JSON"


def _load(revision: str, name: str):
    spec = importlib.util.spec_from_file_location(f"migration_{revision}",
                                                  VERSIONS / f"{revision}_{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration():
    return _load(REVISION, "factory_runner_protocol")


@pytest.fixture
def engine(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/celmis.db")
    base = _load("7bc2258e35b5", "software_factory")
    with e.begin() as conn:
        base.op = Operations(MigrationContext.configure(conn))
        base.upgrade()
    try:
        yield e
    finally:
        e.dispose()


#: Later revisions on the same tables (e2b7c4d9a153, local runs;
#: f3c8a1d5e207, complex tasks), run with this one, so the ORM (which maps
#: every column the model has) can write runs and tasks.
LATER = (("e2b7c4d9a153", "factory_local_runs"), ("f3c8a1d5e207", "factory_complex_tasks"))


def _run(engine, direction: str) -> None:
    modules = [_migration(), *(_load(*later) for later in LATER)]
    for module in modules if direction == "upgrade" else reversed(modules):
        with engine.begin() as conn:
            module.op = Operations(MigrationContext.configure(conn))
            getattr(module, direction)()


def test_it_follows_the_installation_revision() -> None:
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "b8e4f1a6c2d7"


def test_the_runs_table_matches_the_model_after_it(engine) -> None:
    from src.db.models import FactoryRun

    before = {c["name"] for c in sa.inspect(engine).get_columns("factory_runs")}
    assert not before & NEW_COLUMNS
    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    assert ({c["name"] for c in inspector.get_columns("factory_runs")}
            == {c.name for c in FactoryRun.__table__.columns})
    indexes = {i["name"]: i for i in inspector.get_indexes("factory_runs")}
    assert indexes[INDEX]["column_names"] == ["task_id"]
    assert indexes[INDEX]["unique"]
    assert indexes[HELD]["column_names"] == ["runner_id"]
    assert indexes[HELD]["unique"]


def _task(s):
    from src.db.models import FactoryTask

    task = FactoryTask(workspace_id="ws", source="manual", external_id="m1", title="t")
    s.add(task)
    s.flush()
    return task


def _attempt(task, n: int, status: str):
    from src.db.models import FactoryRun

    return FactoryRun(workspace_id="ws", task_id=task.id, stage="plan", attempt=n, status=status,
                      placement="server", engine="claude-code", model_source="api_key")


@pytest.mark.parametrize("second", ["pending", "active", "awaiting_input"])
def test_a_task_has_at_most_one_live_run(engine, second) -> None:
    _run(engine, "upgrade")
    with Session(engine) as s:
        task = _task(s)
        s.add(_attempt(task, 1, "active"))
        s.commit()
        s.add(_attempt(task, 2, second))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_finished_runs_do_not_hold_the_task(engine) -> None:
    from src.db.models import FactoryRun

    _run(engine, "upgrade")
    with Session(engine) as s:
        task = _task(s)
        for n, status in enumerate(("stale", "error", "cancelled", "complete", "pending"), 1):
            s.add(_attempt(task, n, status))
        s.commit()
        run = s.query(FactoryRun).filter_by(status="pending").one()
        assert (run.repo_slugs, run.claim_spec, run.result) == ([], {}, {})


@pytest.mark.parametrize("second", ["active", "awaiting_input"])
def test_a_runner_holds_at_most_one_run(engine, second) -> None:
    _run(engine, "upgrade")
    with Session(engine) as s:
        one, two = _task(s), _task_named(s, "m2")
        s.add(_held(one, 1, "active", "r1"))
        s.commit()
        s.add(_held(two, 1, second, "r1"))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_finished_and_unassigned_runs_do_not_hold_the_runner(engine) -> None:
    _run(engine, "upgrade")
    with Session(engine) as s:
        tasks = [_task_named(s, f"t{n}") for n in range(6)]
        for task, status in zip(tasks, ("stale", "error", "cancelled", "complete", "active"),
                                strict=False):
            s.add(_held(task, 1, status, "r1"))
        s.add(_held(tasks[5], 1, "active", "r2"))
        s.commit()


def _task_named(s, external_id: str):
    from src.db.models import FactoryTask

    task = FactoryTask(workspace_id="ws", source="manual", external_id=external_id, title="t")
    s.add(task)
    s.flush()
    return task


def _held(task, n: int, status: str, runner_id: str):
    run = _attempt(task, n, status)
    run.runner_id = runner_id
    return run


def test_it_reverses_idempotently(engine) -> None:
    _run(engine, "upgrade")
    _run(engine, "upgrade")
    _run(engine, "downgrade")
    _run(engine, "downgrade")
    inspector = sa.inspect(engine)
    assert not {c["name"] for c in inspector.get_columns("factory_runs")} & NEW_COLUMNS
    assert not {INDEX, HELD} & {i["name"] for i in inspector.get_indexes("factory_runs")}
    assert inspector.has_table("factory_runs")
