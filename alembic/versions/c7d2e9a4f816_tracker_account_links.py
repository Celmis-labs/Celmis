"""tracker account links: which Celmis member a tracker account is

One new table, ``tracker_account_links`` (design §15.3, §17.10 item 3,
§17.11 item 1): a tracker account (Jira ``accountId``, a Linear user id, a
GitHub or GitLab user id) linked explicitly to a Celmis user in one workspace,
for one tracker and site. A tracker trigger starts work only when the account
that caused it is linked here to a member with factory access, and only the
linked members' text reaches a prompt. One person per account and one account
per person, per workspace, tracker and site.

Self-contained like its neighbours: the columns are repeated here rather than
imported from the models. Idempotent both ways: the create and the drop are
guarded by an inspection.

Revision ID: c7d2e9a4f816
Revises: e5c1a9d47b23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c7d2e9a4f816"
down_revision: str | Sequence[str] | None = "e5c1a9d47b23"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "tracker_account_links"
ONE_ACCOUNT_PER_PERSON = "uq_tracker_account_links_user"


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table(TABLE)


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        "tracker_account_links",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("site", sa.Text(), nullable=False),
        sa.Column("account_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Text(), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("workspace_id", "source", "site", "account_id"),
        sa.UniqueConstraint("workspace_id", "source", "site", "user_id",
                            name=ONE_ACCOUNT_PER_PERSON),
    )


def downgrade() -> None:
    if _has_table():
        op.drop_table(TABLE)
