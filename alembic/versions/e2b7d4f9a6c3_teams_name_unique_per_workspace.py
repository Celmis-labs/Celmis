"""Team names are unique per workspace, not across all of them

``teams.name`` was unique over the whole table. Creating a team named after one
in somebody else's workspace failed, and the failure said so: an oracle for
the names of other tenants' teams. The uniqueness now holds within a
workspace, which is the only place two teams can be confused.

Every existing pair was already unique, so nothing needs repairing. The
database may know the old constraint under the name Postgres gave it
(``teams_name_key``) or under the project's naming convention
(``uq_teams_name``), so it is looked up by its columns rather than its name.

The downgrade restores the table-wide rule and fails, loudly, if two
workspaces have meanwhile used the same team name.

Revision ID: e2b7d4f9a6c3
Revises: d1a6c3e8f5b2
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e2b7d4f9a6c3"
down_revision = "d1a6c3e8f5b2"
branch_labels = None
depends_on = None

NEW = "uq_teams_workspace_name"


def _single_name_uniques(inspector) -> tuple[list[str], list[str]]:
    """(constraint names, unique-index names) that make ``teams.name`` alone unique."""
    constraints = [c["name"] for c in inspector.get_unique_constraints("teams")
                   if c.get("name") and list(c["column_names"]) == ["name"]]
    constraint_set = set(constraints)
    indexes = [i["name"] for i in inspector.get_indexes("teams")
               if i.get("unique") and list(i["column_names"]) == ["name"]
               and i["name"] not in constraint_set]
    return constraints, indexes


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("teams"):
        return
    constraints, indexes = _single_name_uniques(inspector)
    for name in constraints:
        op.drop_constraint(name, "teams", type_="unique")
    for name in indexes:
        op.drop_index(name, table_name="teams")
    existing = {c["name"] for c in inspector.get_unique_constraints("teams")}
    if NEW not in existing:
        op.create_unique_constraint(NEW, "teams", ["workspace_id", "name"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("teams"):
        return
    if NEW in {c["name"] for c in inspector.get_unique_constraints("teams")}:
        op.drop_constraint(NEW, "teams", type_="unique")
    constraints, indexes = _single_name_uniques(sa.inspect(op.get_bind()))
    if not constraints and not indexes:
        op.create_unique_constraint("uq_teams_name", "teams", ["name"])
