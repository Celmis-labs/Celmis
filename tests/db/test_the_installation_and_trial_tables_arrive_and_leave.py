"""`installation` and `license_trials` — executed, not just read.

`tests/db/test_migration_chain.py` holds the chain as text. This runs the
revision itself: both tables arrive, the installation gets exactly one id
(created by the migration, so every process of the installation reads the
same one), the models describe the same columns, and the downgrade removes
both.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from src.db.models import Installation, LicenseTrial

REVISION = "b8e4f1a6c2d7"
MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic" / "versions" / f"{REVISION}_installation_and_license_trials.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location(f"migration_{REVISION}", MIGRATION)
    assert spec and spec.loader, f"cannot load {MIGRATION}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def engine(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/celmis.db")
    try:
        yield e
    finally:
        e.dispose()


def _run(engine, direction: str) -> None:
    module = _migration()
    with engine.begin() as conn:
        module.op = Operations(MigrationContext.configure(conn))
        getattr(module, direction)()


def test_it_follows_the_head_it_was_written_on():
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "c4d9a7e1b3f6"


def test_both_tables_arrive_with_one_installation_id_and_leave(engine):
    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    assert {"installation", "license_trials"} <= set(inspector.get_table_names())
    for model in (Installation, LicenseTrial):
        on_disk = {c["name"] for c in inspector.get_columns(model.__tablename__)}
        assert on_disk == {c.name for c in model.__table__.columns}, model.__tablename__

    with engine.connect() as conn:
        rows = conn.execute(sa.text("SELECT id FROM installation")).all()
    assert len(rows) == 1
    assert str(uuid.UUID(rows[0][0])) == rows[0][0]

    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO license_trials (jti, installation_id, accepted_at) "
                             "VALUES ('t-1', :i, CURRENT_TIMESTAMP)"), {"i": rows[0][0]})
        used = conn.execute(sa.text("SELECT tasks_used FROM license_trials")).scalar()
    assert used == 0

    _run(engine, "downgrade")
    left = set(sa.inspect(engine).get_table_names())
    assert "installation" not in left and "license_trials" not in left
