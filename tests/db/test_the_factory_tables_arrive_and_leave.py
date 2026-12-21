"""Migration 7bc2258e35b5: the Software Factory tables arrive and leave.

Executed against SQLite like its siblings: it chains off the head it was cut
from, every model's columns, indexes and unique keys are in the tables the
migration makes, the ORM writes through them with their defaults, the keys
that stop duplicates hold, and it reverses idempotently.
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

REVISION = "7bc2258e35b5"
MIGRATION = (Path(__file__).resolve().parents[2] / "alembic" / "versions"
             / f"{REVISION}_software_factory.py")


@compiles(JSONB, "sqlite")
def _jsonb_as_json_on_sqlite(type_, compiler, **kw) -> str:  # pragma: no cover
    return "JSON"


def _migration():
    spec = importlib.util.spec_from_file_location(f"migration_{REVISION}", MIGRATION)
    assert spec and spec.loader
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


def _models():
    from src.db import models as m

    return (m.FactoryTask, m.FactoryArtifact, m.FactoryApproval, m.FactoryRunner,
            m.FactoryRun, m.FactoryEvidence, m.FactoryPolicy, m.FactoryMeasurement,
            m.FactoryAccess, m.TrackerDelivery)


def test_it_chains_off_the_head_it_was_cut_from() -> None:
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "c4d9a7e1b3f6"


def test_the_migration_creates_every_model_and_nothing_else() -> None:
    assert set(_migration().TABLES) == {m.__tablename__ for m in _models()}


def test_every_table_arrives_with_exactly_the_columns_the_model_maps(engine) -> None:
    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    for model in _models():
        table = model.__tablename__
        assert inspector.has_table(table), table
        assert ({c["name"] for c in inspector.get_columns(table)}
                == {c.name for c in model.__table__.columns}), table


def test_the_indexes_and_unique_keys_the_models_declare_arrive_too(engine) -> None:
    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    for model in _models():
        wanted = {i.name for i in model.__table__.indexes}
        have = {i["name"] for i in inspector.get_indexes(model.__tablename__)}
        assert wanted <= have, (model.__tablename__, wanted - have)
        uniques = {u["name"] for u in inspector.get_unique_constraints(model.__tablename__)}
        declared = {c.name for c in model.__table__.constraints
                    if isinstance(c, sa.UniqueConstraint) and c.name}
        assert declared <= uniques, (model.__tablename__, declared - uniques)


def test_the_orm_writes_through_the_migrated_tables_with_their_defaults(engine) -> None:
    from src.db.models import FactoryRun, FactoryTask

    _run(engine, "upgrade")
    with Session(engine) as s:
        task = FactoryTask(workspace_id="ws", source="jira_cloud", site="x.atlassian.net",
                           external_id="10001", title="Fix the thing")
        s.add(task)
        s.flush()
        s.add(FactoryRun(workspace_id="ws", task_id=task.id, stage="plan", placement="server",
                         engine="claude-code", model_source="api_key"))
        s.commit()
        task = s.query(FactoryTask).one()
        run = s.query(FactoryRun).one()
        assert (task.status, task.size_class, task.repo_slugs, task.approved_fragments) == (
            "new", "small", [], [])
        assert (run.status, run.lease, run.last_seq, run.attempt, run.spent_usd) == (
            "pending", 0, -1, 1, 0)


def test_one_tracker_issue_is_one_task(engine) -> None:
    """A redelivered webhook must not make a second task; the immutable id plus
    the site is the key, not PROJ-123, which changes on a move."""
    from src.db.models import FactoryTask

    _run(engine, "upgrade")
    with Session(engine) as s:
        for key in ("PROJ-1", "OTHER-7"):
            s.add(FactoryTask(workspace_id="ws", source="jira_cloud", site="x.atlassian.net",
                              external_id="10001", external_key=key, title="t"))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_an_artifact_version_is_written_once(engine) -> None:
    from src.db.models import FactoryArtifact, FactoryTask

    _run(engine, "upgrade")
    with Session(engine) as s:
        task = FactoryTask(workspace_id="ws", source="manual", external_id="m1", title="t")
        s.add(task)
        s.flush()
        for text in ("plan A", "plan B"):
            s.add(FactoryArtifact(workspace_id="ws", task_id=task.id, kind="plan", version=1,
                                  content=text, sha256="0" * 64, author="user:u1"))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_a_delivery_is_recorded_once(engine) -> None:
    from src.db.models import TrackerDelivery

    _run(engine, "upgrade")
    with Session(engine) as s:
        s.add(TrackerDelivery(source="linear", site="acme", delivery_id="d1", workspace_id="ws"))
        s.commit()
        s.add(TrackerDelivery(source="linear", site="acme", delivery_id="d1", workspace_id="ws"))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_it_reverses_idempotently_and_touches_nothing_else(engine) -> None:
    other = sa.Table("agent_sessions", sa.MetaData(), sa.Column("id", sa.Text, primary_key=True))
    other.metadata.create_all(engine)
    _run(engine, "upgrade")
    _run(engine, "upgrade")
    _run(engine, "downgrade")
    _run(engine, "downgrade")
    inspector = sa.inspect(engine)
    assert not [m.__tablename__ for m in _models() if inspector.has_table(m.__tablename__)]
    assert inspector.has_table("agent_sessions")
