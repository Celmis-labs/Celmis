"""factory runs: one live run per task, one held run per runner, and their work

What the runner protocol (src/ee/factory/runner_api.py) needs on
``factory_runs``:

* ``uq_factory_runs_one_live_per_task``: a partial unique index on
  ``task_id`` over the statuses that hold a task (pending, active,
  awaiting_input). Two triggers that race to start a task make one run; the
  second insert fails rather than both going ahead (design §17.7 item 3).
* ``uq_factory_runs_one_held_per_runner``: a partial unique index on
  ``runner_id`` over the statuses in which a runner holds a run (active,
  awaiting_input). Two claims by one runner at the same moment take one run;
  the second UPDATE fails rather than both succeeding.
* ``repo_slugs``: the run's repositories, fixed when the run is made. The
  run's MCP token reads exactly these.
* ``claim_spec``: the work as the pipeline prepared it, which the claim
  completes with the run's identity and checks against the contract.
* ``result``: what the runner reported.
* ``claim_nonce_hash``: the hash of the nonce the claim that took the run
  came with, so only a retry of that claim is handed the run again.
* ``claimed_at``: when that claim took the run. A retry is handed the run
  again only within one lease of it, and nothing moves it afterwards, so a
  runner that only ever re-claims cannot keep its run alive.

Additive and idempotent both ways, like its neighbours: every add and drop is
guarded by an inspection. The index's condition is repeated here rather than
imported from the models, so a later model change cannot rewrite what this
revision did.

Revision ID: e5c1a9d47b23
Revises: b8e4f1a6c2d7
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5c1a9d47b23"
down_revision: str | Sequence[str] | None = "b8e4f1a6c2d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "factory_runs"
ONE_LIVE_RUN = "uq_factory_runs_one_live_per_task"
LIVE_WHERE = "status IN ('pending', 'active', 'awaiting_input')"
ONE_HELD_RUN = "uq_factory_runs_one_held_per_runner"
HELD_WHERE = "status IN ('active', 'awaiting_input')"
#: In the order they are added. Spelled out again in the loops below, as
#: literals: tests/db/test_migration_chain.py reads the chain as text.
COLUMNS = ("repo_slugs", "claim_spec", "result", "claim_nonce_hash", "claimed_at")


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
    have = _columns()
    for name in ("repo_slugs", "claim_spec", "result"):
        if name not in have:
            op.add_column("factory_runs", sa.Column(
                name, postgresql.JSONB(), nullable=False,
                server_default="[]" if name == "repo_slugs" else "{}"))
    if "claim_nonce_hash" not in have:
        op.add_column("factory_runs", sa.Column("claim_nonce_hash", sa.Text(), nullable=False,
                                                server_default=""))
    if "claimed_at" not in have:
        op.add_column("factory_runs", sa.Column("claimed_at", sa.DateTime(timezone=True),
                                                nullable=True))
    if not _has_index(ONE_LIVE_RUN):
        op.create_index(ONE_LIVE_RUN, TABLE, ["task_id"], unique=True,
                        postgresql_where=sa.text(LIVE_WHERE),
                        sqlite_where=sa.text(LIVE_WHERE))
    if not _has_index(ONE_HELD_RUN):
        op.create_index(ONE_HELD_RUN, TABLE, ["runner_id"], unique=True,
                        postgresql_where=sa.text(HELD_WHERE),
                        sqlite_where=sa.text(HELD_WHERE))


def downgrade() -> None:
    if _has_index(ONE_HELD_RUN):
        op.drop_index(ONE_HELD_RUN, table_name=TABLE)
    if _has_index(ONE_LIVE_RUN):
        op.drop_index(ONE_LIVE_RUN, table_name=TABLE)
    have = _columns()
    for name in ("claimed_at", "claim_nonce_hash", "result", "claim_spec", "repo_slugs"):
        if name in have:
            op.drop_column("factory_runs", name)
