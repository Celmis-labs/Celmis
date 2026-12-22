"""Migration d4a8f1c6b372: the factory device codes arrive and leave.

Executed against SQLite like its siblings: it chains off the head it was cut
from, makes exactly the columns the model maps, keeps one row per user code,
and reverses idempotently.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy.orm import Session

REVISION = "d4a8f1c6b372"
VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
TABLE = "factory_device_codes"


def _migration():
    spec = importlib.util.spec_from_file_location(
        f"migration_{REVISION}", VERSIONS / f"{REVISION}_factory_device_codes.py")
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


def test_it_follows_the_tracker_account_links_revision() -> None:
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "c7d2e9a4f816"


def test_the_table_matches_the_model(engine) -> None:
    from src.db.models import FactoryDeviceCode

    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    assert ({c["name"] for c in inspector.get_columns(TABLE)}
            == {c.name for c in FactoryDeviceCode.__table__.columns})
    assert inspector.get_pk_constraint(TABLE)["constrained_columns"] == ["device_code_hash"]


def test_a_user_code_names_one_login(engine) -> None:
    from src.db.models import FactoryDeviceCode

    _run(engine, "upgrade")
    now = datetime.now(UTC)
    with Session(engine) as s:
        s.add(FactoryDeviceCode(device_code_hash="d1", user_code_hash="u", expires_at=now))
        s.commit()
        s.add(FactoryDeviceCode(device_code_hash="d2", user_code_hash="u", expires_at=now))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_it_reverses_and_both_ways_are_idempotent(engine) -> None:
    _run(engine, "upgrade")
    _run(engine, "upgrade")
    assert sa.inspect(engine).has_table(TABLE)
    _run(engine, "downgrade")
    _run(engine, "downgrade")
    assert not sa.inspect(engine).has_table(TABLE)
