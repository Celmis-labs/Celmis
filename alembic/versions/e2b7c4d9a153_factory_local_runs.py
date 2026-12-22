"""factory local runs: who started a run on their own machine

One column and one index on ``factory_runs`` (design §18, "Start on my
machine"):

* ``started_by_user_id``: set on a local run only, the person who chose to
  run the task on their own machine. Only that person's runners take it.
* ``uq_factory_runs_one_subscription_run_per_person``: a partial unique index
  on it, so one person holds at most one run on their own subscription
  (active or awaiting_input) at a time.

Self-contained like its neighbours. Idempotent both ways: each add and drop
is guarded by an inspection.

Revision ID: e2b7c4d9a153
Revises: d4a8f1c6b372
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e2b7c4d9a153"
down_revision: str | Sequence[str] | None = "d4a8f1c6b372"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "factory_runs"
ONE_PER_PERSON = "uq_factory_runs_one_subscription_run_per_person"
HELD_WHERE = "model_source = 'subscription' AND status IN ('active', 'awaiting_input')"


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def _columns() -> set[str]:
    inspector = _inspector()
    if not inspector.has_table(TABLE):
        return set()
    return {c["name"] for c in inspector.get_columns(TABLE)}


def _has_index(name: str) -> bool:
    inspector = _inspector()
    return inspector.has_table(TABLE) and name in {i["name"] for i in inspector.get_indexes(TABLE)}


def upgrade() -> None:
    if "started_by_user_id" not in _columns():
        op.add_column("factory_runs", sa.Column("started_by_user_id", sa.Text(), nullable=True))
    if not _has_index(ONE_PER_PERSON):
        op.create_index(ONE_PER_PERSON, TABLE, ["started_by_user_id"], unique=True,
                        postgresql_where=sa.text(HELD_WHERE),
                        sqlite_where=sa.text(HELD_WHERE))


def downgrade() -> None:
    if _has_index(ONE_PER_PERSON):
        op.drop_index(ONE_PER_PERSON, table_name=TABLE)
    if "started_by_user_id" in _columns():
        op.drop_column("factory_runs", "started_by_user_id")
