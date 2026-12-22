"""factory device codes: `runner login` through the browser

One new table, ``factory_device_codes`` (design §18.3 c): a device code the
companion polls with and a user code a signed-in person confirms, both kept
only as hashes, with who confirmed it, in which workspace, on which
repositories, and when the runner token was handed out (once).

Self-contained like its neighbours: the columns are repeated here rather than
imported from the models. Idempotent both ways: the create and the drop are
guarded by an inspection.

Revision ID: d4a8f1c6b372
Revises: c7d2e9a4f816
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d4a8f1c6b372"
down_revision: str | Sequence[str] | None = "c7d2e9a4f816"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "factory_device_codes"
JSON = postgresql.JSONB()


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table(TABLE)


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        "factory_device_codes",
        sa.Column("device_code_hash", sa.Text(), primary_key=True),
        sa.Column("user_code_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("request", JSON, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("workspace_id", sa.Text(), nullable=True),
        sa.Column("confirmed_by", sa.Text(), nullable=True),
        sa.Column("repo_slugs", JSON, nullable=False, server_default="[]"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    if _has_table():
        op.drop_table(TABLE)
