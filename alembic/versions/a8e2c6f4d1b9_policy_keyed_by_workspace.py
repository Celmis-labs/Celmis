"""A repository review policy belongs to one workspace: key it by (workspace, slug)

``repo_review_policies`` was keyed by ``repo_slug`` alone. A row outlived the
registration of its repository, and the review pipeline loaded it by slug with
no workspace check, so a workspace that registered a repository, wrote its
policy and unregistered it again decided how the next workspace to register
that repository was reviewed: agents switched off, instructions added, MCP
sources of its own choosing. The other workspace could not see or replace it.

The primary key is now ``(workspace_id, repo_slug)`` and every reader asks for
its own workspace's row. Existing rows keep their ``workspace_id`` (NOT NULL
with a default since the column was added), so nothing has to be repaired.

The database may know the old key under the name Postgres gave it or another,
so it is looked up rather than named. Running it again changes nothing. The
downgrade restores the slug-only key and fails, loudly, if two workspaces have
meanwhile written a policy for the same slug.

Revision ID: a8e2c6f4d1b9
Revises: e5c1a9d47b23
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a8e2c6f4d1b9"
down_revision = "e5c1a9d47b23"
branch_labels = None
depends_on = None

TABLE = "repo_review_policies"
NAME = "pk_repo_review_policies"  # the naming rule of src/db/base.py, as a fresh 3.2.10 install has it
NEW = ["workspace_id", "repo_slug"]
OLD = ["repo_slug"]


def _key(inspector) -> tuple[str | None, list[str]]:
    pk = inspector.get_pk_constraint(TABLE) or {}
    return pk.get("name"), list(pk.get("constrained_columns") or [])


def _rekey(columns: list[str]) -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLE):
        return
    name, current = _key(inspector)
    if sorted(current) == sorted(columns):
        return
    if current:
        op.drop_constraint(name or NAME, TABLE, type_="primary")
    op.create_primary_key(NAME, TABLE, columns)


def upgrade() -> None:
    _rekey(NEW)


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLE):
        shared = bind.execute(sa.text(
            f"SELECT repo_slug FROM {TABLE} GROUP BY repo_slug HAVING COUNT(*) > 1 LIMIT 1"
        )).first()
        if shared is not None:
            raise RuntimeError(
                f"Cannot key {TABLE} by repo_slug alone: more than one workspace has a "
                f"policy for {shared[0]!r}. Remove the extra rows first.")
    _rekey(OLD)
