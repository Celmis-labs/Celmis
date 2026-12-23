"""Migration c7d2e9a4f816: the tracker account links arrive and leave.

Executed against SQLite like its siblings: it chains off the head it was cut
from, makes exactly the columns and keys the model maps (one person per
account and one account per person, per workspace, tracker and site), and
reverses idempotently.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy.orm import Session

REVISION = "c7d2e9a4f816"
VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"
TABLE = "tracker_account_links"


def _migration():
    spec = importlib.util.spec_from_file_location(
        f"migration_{REVISION}", VERSIONS / f"{REVISION}_tracker_account_links.py")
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


def test_it_follows_the_workspace_keyed_policy_revision() -> None:
    module = _migration()
    assert module.revision == REVISION
    assert module.down_revision == "a8e2c6f4d1b9"


def test_the_table_matches_the_model(engine) -> None:
    from src.db.models import TrackerAccountLink

    _run(engine, "upgrade")
    inspector = sa.inspect(engine)
    assert ({c["name"] for c in inspector.get_columns(TABLE)}
            == {c.name for c in TrackerAccountLink.__table__.columns})
    assert inspector.get_pk_constraint(TABLE)["constrained_columns"] == [
        "workspace_id", "source", "site", "account_id"]
    uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(TABLE)}
    assert uniques["uq_tracker_account_links_user"] == ["workspace_id", "source", "site", "user_id"]
    model_uniques = {c.name for c in TrackerAccountLink.__table__.constraints
                     if isinstance(c, sa.UniqueConstraint)}
    assert model_uniques == set(uniques)


def _link(account: str, user: str, site: str = "acme.atlassian.net"):
    from src.db.models import TrackerAccountLink

    return TrackerAccountLink(workspace_id="ws", source="jira_cloud", site=site,
                              account_id=account, user_id=user, linked_by="owner")


@pytest.mark.parametrize(("first", "second"), [
    (("acc-1", "u1"), ("acc-1", "u2")),       # one person per account
    (("acc-1", "u1"), ("acc-2", "u1")),       # one account per person
])
def test_a_link_is_one_to_one(engine, first, second) -> None:
    _run(engine, "upgrade")
    with Session(engine) as s:
        s.add(_link(*first))
        s.commit()
        s.add(_link(*second))
        with pytest.raises(sa.exc.IntegrityError):
            s.commit()


def test_another_site_is_another_link(engine) -> None:
    _run(engine, "upgrade")
    with Session(engine) as s:
        s.add_all([_link("acc-1", "u1"), _link("acc-1", "u2", site="other.atlassian.net")])
        s.commit()
        assert s.get(type(_link("a", "b")), ("ws", "jira_cloud", "acme.atlassian.net",
                                             "acc-1")).linked_at is not None


def test_it_reverses_and_both_ways_are_idempotent(engine) -> None:
    _run(engine, "upgrade")
    _run(engine, "upgrade")
    assert sa.inspect(engine).has_table(TABLE)
    _run(engine, "downgrade")
    _run(engine, "downgrade")
    assert not sa.inspect(engine).has_table(TABLE)
