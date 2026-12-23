"""Migration e2b7c4d9a153: who started a local run, and one run on a person's
own subscription at a time — executed against SQLite like its siblings.

It chains off the head it was cut from, adds exactly the column the model
maps, holds one active-or-waiting subscription run per person with a partial
unique index (a pending or finished one, and runs on an API key, do not
count), and reverses idempotently.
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

REVISION = "e2b7c4d9a153"
VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
INDEX = "uq_factory_runs_one_subscription_run_per_person"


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
    return _load(REVISION, "factory_local_runs")


@pytest.fixture
def engine(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/celmis.db")
    with e.begin() as conn:
        for revision, name in (("7bc2258e35b5", "software_factory"),
                               ("e5c1a9d47b23", "factory_runner_protocol")):
            base = _load(revision, name)
            base.op = Operations(MigrationContext.configure(conn))
            base.upgrade()
    try:
        yield e
    finally:
        e.dispose()


def _run(engine, direction: str) -> None:
    module = _migration()
    with engine.begin() as conn:
        module.op = Operations(MigrationContext.configure(conn))
        getattr(module, direction)()


def test_it_follows_the_device_codes_revision() -> None:
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "d4a8f1c6b372"


def test_the_runs_table_matches_the_model_after_it(engine) -> None:
    from src.db.models import FactoryRun

    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    assert ({c["name"] for c in inspector.get_columns("factory_runs")}
            == {c.name for c in FactoryRun.__table__.columns})
    index = {i["name"]: i for i in inspector.get_indexes("factory_runs")}[INDEX]
    assert index["column_names"] == ["started_by_user_id"] and index["unique"]


def _with_the_complex_tasks(engine) -> None:
    """This revision, then f3c8a1d5e207 (task columns the ORM maps), so tasks can be written."""
    _run(engine, "upgrade")
    later = _load("f3c8a1d5e207", "factory_complex_tasks")
    with engine.begin() as conn:
        later.op = Operations(MigrationContext.configure(conn))
        later.upgrade()


def _run_of(s, n: int, status: str, *, person: str | None = "u1",
            source: str = "subscription"):
    from src.db.models import FactoryRun, FactoryTask

    task = FactoryTask(workspace_id="ws", source="manual", external_id=f"m{n}", title="t")
    s.add(task)
    s.flush()
    return FactoryRun(workspace_id="ws", task_id=task.id, stage="plan", status=status,
                      placement="local", engine="claude-code", model_source=source,
                      started_by_user_id=person)


@pytest.mark.parametrize("second", ["active", "awaiting_input"])
def test_one_person_holds_one_subscription_run(engine, second) -> None:
    _with_the_complex_tasks(engine)
    with Session(engine) as s:
        s.add(_run_of(s, 1, "active"))
        s.commit()
        s.add(_run_of(s, 2, second))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_waiting_finished_and_key_runs_do_not_count(engine) -> None:
    _with_the_complex_tasks(engine)
    with Session(engine) as s:
        s.add(_run_of(s, 1, "active"))
        for n, status in enumerate(("pending", "pending", "complete", "error", "stale"), 2):
            s.add(_run_of(s, n, status))
        s.add(_run_of(s, 7, "active", source="api_key"))
        s.add(_run_of(s, 8, "active", person="u2"))
        s.commit()


def test_it_reverses_idempotently(engine) -> None:
    _run(engine, "upgrade")
    _run(engine, "upgrade")
    _run(engine, "downgrade")
    _run(engine, "downgrade")
    inspector = sa.inspect(engine)
    assert "started_by_user_id" not in {c["name"] for c in inspector.get_columns("factory_runs")}
    assert INDEX not in {i["name"] for i in inspector.get_indexes("factory_runs")}
