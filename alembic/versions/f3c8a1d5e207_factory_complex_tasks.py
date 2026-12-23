"""factory complex tasks: steps, their order, and the kept artefacts

A complex task (``size_class = 'complex'``) is decomposed into steps, which
are factory tasks of their own:

* ``factory_tasks.parent_id``: the complex task a step belongs to (cascade:
  the steps go with it), indexed for listing a task's steps.
* ``factory_tasks.depends_on``: ids of the sibling steps that merge first.
* ``factory_artefacts``: the ADRs, blockers, nuances and doc changes the
  pipeline keeps on a complex task, one row per ``(task_id, kind,
  dedup_key)`` so that a report seen again is an upsert.

Self-contained like its neighbours. Idempotent both ways: each add and drop
is guarded by an inspection.

Revision ID: f3c8a1d5e207
Revises: e2b7c4d9a153
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f3c8a1d5e207"
down_revision: str | Sequence[str] | None = "e2b7c4d9a153"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TASKS = "factory_tasks"
ARTEFACTS = "factory_artefacts"
PARENT_INDEX = "ix_factory_tasks_parent"
PARENT_FK = "fk_factory_tasks_parent_id"


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def _columns(table: str) -> set[str]:
    inspector = _inspector()
    if not inspector.has_table(table):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def _has_index(table: str, name: str) -> bool:
    inspector = _inspector()
    return inspector.has_table(table) and name in {i["name"] for i in inspector.get_indexes(table)}


def _json() -> sa.types.TypeEngine:
    return postgresql.JSONB()


def upgrade() -> None:
    columns = _columns(TASKS)
    if "parent_id" not in columns:
        op.add_column("factory_tasks", sa.Column("parent_id", sa.Text(), nullable=True))
        if op.get_bind().dialect.name != "sqlite":
            op.create_foreign_key(PARENT_FK, TASKS, TASKS, ["parent_id"], ["id"],
                                  ondelete="CASCADE")
    if "depends_on" not in columns:
        op.add_column("factory_tasks", sa.Column("depends_on", _json(), nullable=False,
                                       server_default="[]"))
    if not _has_index(TASKS, PARENT_INDEX):
        op.create_index(PARENT_INDEX, TASKS, ["parent_id"])
    if not _inspector().has_table(ARTEFACTS):
        op.create_table(
            "factory_artefacts",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("workspace_id", sa.Text(), nullable=False),
            sa.Column("task_id", sa.Text(),
                      sa.ForeignKey("factory_tasks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("step_id", sa.Text(), nullable=True),
            sa.Column("kind", sa.Text(), nullable=False),
            sa.Column("dedup_key", sa.Text(), nullable=False),
            sa.Column("title", sa.Text(), nullable=False, server_default=""),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("body", sa.Text(), nullable=False, server_default=""),
            sa.Column("state", sa.Text(), nullable=False, server_default="open"),
            sa.Column("owner_kind", sa.Text(), nullable=False, server_default="system"),
            sa.Column("owner_user_id", sa.Text(), nullable=True),
            sa.Column("owner_action", sa.Text(), nullable=False, server_default=""),
            sa.Column("owner_link", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_label", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_href", sa.Text(), nullable=False, server_default=""),
            sa.Column("seen", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.UniqueConstraint("task_id", "kind", "dedup_key", name="uq_factory_artefacts_key"),
        )
        op.create_index("ix_factory_artefacts_ws_owner", ARTEFACTS,
                        ["workspace_id", "owner_user_id", "state"])


def downgrade() -> None:
    if _inspector().has_table(ARTEFACTS):
        op.drop_table(ARTEFACTS)
    if _has_index(TASKS, PARENT_INDEX):
        op.drop_index(PARENT_INDEX, table_name=TASKS)
    columns = _columns(TASKS)
    if "depends_on" in columns:
        op.drop_column(TASKS, "depends_on")
    if "parent_id" in columns:
        if op.get_bind().dialect.name != "sqlite":
            fks = {fk["name"] for fk in _inspector().get_foreign_keys(TASKS)}
            if PARENT_FK in fks:
                op.drop_constraint(PARENT_FK, TASKS, type_="foreignkey")
        op.drop_column(TASKS, "parent_id")
