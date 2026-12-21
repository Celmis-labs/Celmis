"""installation id and the ledger of licence trials

``installation`` holds one row: this installation's id, a UUID created here
once and never changed, and ``clock_high_water``, the latest time the trial
check has seen (a clock set back more than a day behind it turns trial
access off; src/ee/installation.py).

``license_trials`` records every trial key ever accepted, by its ``jti``,
and at most one per installation (a unique index on ``installation_id``, so
two replicas admitting two trials at once cannot both succeed). Removing the
key does not remove the row, so a second trial on the same installation can
be refused. ``tasks_used`` is for the pipeline that counts a trial's use;
nothing writes it yet.

Idempotent both ways, like its neighbours: each create and drop is guarded
by an inspection, and the installation row is written only into an empty
table, so running the upgrade again never gives the installation a second
id.

Revision ID: b8e4f1a6c2d7
Revises: 7bc2258e35b5
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "b8e4f1a6c2d7"
down_revision: str | Sequence[str] | None = "7bc2258e35b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNIQUE_INSTALLATION = "uq_license_trials_installation"


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def _has_table(name: str) -> bool:
    return _inspector().has_table(name)


def _has_index(table: str, name: str) -> bool:
    inspector = _inspector()
    return inspector.has_table(table) and name in {i["name"] for i in inspector.get_indexes(table)}


def upgrade() -> None:
    if not _has_table("installation"):
        op.create_table(
            "installation",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      server_default=sa.func.now(), nullable=False),
            sa.Column("clock_high_water", sa.DateTime(timezone=True), nullable=True),
        )
    # Created here, once, so every process of this installation reads the same
    # id; the application creates one only if this row is missing. Never a
    # second row: an id that changed would void a trial issued for the first.
    installation = sa.table(
        "installation",
        sa.column("id", sa.Text()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    bind = op.get_bind()
    if bind.execute(sa.select(sa.func.count()).select_from(installation)).scalar() == 0:
        op.bulk_insert(installation,
                       [{"id": str(uuid.uuid4()), "created_at": datetime.now(UTC)}])
    if not _has_table("license_trials"):
        op.create_table(
            "license_trials",
            sa.Column("jti", sa.Text(), primary_key=True),
            sa.Column("installation_id", sa.Text(), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True),
                      server_default=sa.func.now(), nullable=False),
            sa.Column("tasks_used", sa.Integer(), nullable=False, server_default="0"),
        )
    if not _has_index("license_trials", UNIQUE_INSTALLATION):
        op.create_index(UNIQUE_INSTALLATION, "license_trials", ["installation_id"],
                        unique=True)


def downgrade() -> None:
    if _has_index("license_trials", UNIQUE_INSTALLATION):
        op.drop_index(UNIQUE_INSTALLATION, table_name="license_trials")
    if _has_table("license_trials"):
        op.drop_table("license_trials")
    if _has_table("installation"):
        op.drop_table("installation")
