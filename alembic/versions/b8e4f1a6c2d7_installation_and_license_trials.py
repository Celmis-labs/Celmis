"""installation id and the ledger of licence trials

``installation`` holds one row: this installation's id, a UUID created here
once and never changed. A trial licence key names the installation it was
issued for, and is refused anywhere else.

``license_trials`` records every trial key ever accepted, by its ``jti``.
Removing the key does not remove the row, so a second trial on the same
installation can be refused. ``tasks_used`` is for the module that counts a
trial's use; nothing writes it yet.

Revision ID: b8e4f1a6c2d7
Revises: c4d9a7e1b3f6
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "b8e4f1a6c2d7"
down_revision: str | Sequence[str] | None = "c4d9a7e1b3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    installation = op.create_table(
        "installation",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    # Created here, once, so every process of this installation reads the same
    # id; the application creates one only if this row is missing.
    op.bulk_insert(installation, [{"id": str(uuid.uuid4()), "created_at": datetime.now(UTC)}])
    op.create_table(
        "license_trials",
        sa.Column("jti", sa.Text(), primary_key=True),
        sa.Column("installation_id", sa.Text(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("tasks_used", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("license_trials")
    op.drop_table("installation")
