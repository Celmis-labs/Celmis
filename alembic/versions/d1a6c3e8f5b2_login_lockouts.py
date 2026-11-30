"""Failed-sign-in counters: lock an account after repeated wrong passwords

``login_lockouts`` holds one row per account address that has failed to sign
in (keyed by a hash of the address typed, real account or not): the failures
counted in the current run, when that run began, and until when the account
is locked. See ``src/security/login_lockout.py``.

Idempotent; the downgrade drops the table.

Revision ID: d1a6c3e8f5b2
Revises: c7e1a9d4b2f8
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d1a6c3e8f5b2"
down_revision = "c7e1a9d4b2f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("login_lockouts"):
        return
    op.create_table(
        "login_lockouts",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_login_lockouts_updated", "login_lockouts", ["updated_at"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("login_lockouts"):
        op.drop_table("login_lockouts")
