"""Migration f3c8a1d5e207: a complex task's steps and their order, and the
artefacts kept on it, executed against SQLite like its siblings.

It chains off the head it was cut from, adds exactly the columns and the
table the model maps, holds one artefact per (task, kind, dedup key), and
reverses idempotently.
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

REVISION = "f3c8a1d5e207"
VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


@compiles(JSONB, "sqlite")
def _jsonb_as_json_on_sqlite(type_, compiler, **kw) -> str:  # pragma: no cover
    return "JSON"


def _load(revision: str, name: str):
    spec = importlib.util.spec_from_file_location(f"migration_{revision}",
                                                  VERSIONS / f"{revision}_{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def engine(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/celmis.db")
    with e.begin() as conn:
        base = _load("7bc2258e35b5", "software_factory")
        base.op = Operations(MigrationContext.configure(conn))
        base.upgrade()
    try:
        yield e
    finally:
        e.dispose()


def _run(engine, direction: str) -> None:
    m = _load(REVISION, "factory_complex_tasks")
    with engine.begin() as conn:
        m.op = Operations(MigrationContext.configure(conn))
        getattr(m, direction)()


def test_it_chains_off_the_local_runs_head():
    m = _load(REVISION, "factory_complex_tasks")
    assert m.down_revision == "e2b7c4d9a153"


def test_the_columns_and_the_table_arrive_as_the_model_maps_them_and_leave(engine):
    from src.db.models import FactoryArtefact, FactoryTask

    _run(engine, "upgrade")
    _run(engine, "upgrade")                       # idempotent
    insp = sa.inspect(engine)
    cols = {c["name"] for c in insp.get_columns("factory_tasks")}
    assert {"parent_id", "depends_on"} <= cols
    assert {c.name for c in FactoryTask.__table__.columns} <= cols
    assert {c["name"] for c in insp.get_columns("factory_artefacts")} == {
        c.name for c in FactoryArtefact.__table__.columns}
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO factory_artefacts (id, workspace_id, task_id, kind, "
                             "dedup_key) VALUES ('a', 'w', 't', 'blocker', 'run_failed:t')"))
        with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
            conn.execute(sa.text(
                "INSERT INTO factory_artefacts (id, workspace_id, task_id, kind, dedup_key) "
                "VALUES ('b', 'w', 't', 'blocker', 'run_failed:t')"))
    _run(engine, "downgrade")
    _run(engine, "downgrade")                     # idempotent
    insp = sa.inspect(engine)
    assert not insp.has_table("factory_artefacts")
    assert "parent_id" not in {c["name"] for c in insp.get_columns("factory_tasks")}
