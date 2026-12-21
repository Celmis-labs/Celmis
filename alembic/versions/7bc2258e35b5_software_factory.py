"""software factory: tasks, artifacts, approvals, runners, runs, evidence, policies, access

Ten new tables for the Software Factory (docs/design/ai-sdlc.md §3, §15,
§16), nothing existing touched. Nothing reads or writes them until the
licence grants "factory".

Self-contained like its neighbours: it repeats the column definitions rather
than importing the models, so a later model change cannot rewrite what this
one did. Idempotent both ways: each create and drop is guarded by an
inspection.

Revision ID: 7bc2258e35b5
Revises: c4d9a7e1b3f6
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "7bc2258e35b5"
down_revision: str | Sequence[str] | None = "c4d9a7e1b3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)

#: In creation order; dropped in reverse (foreign keys point backwards).
TABLES = (
    "factory_tasks", "factory_artifacts", "factory_approvals", "factory_runners",
    "factory_runs", "factory_evidence", "factory_policies", "factory_measurements",
    "factory_access", "tracker_deliveries",
)


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _ts(name: str, *, nullable: bool = True, now: bool = False) -> sa.Column:
    return sa.Column(name, _TS, nullable=nullable, server_default=sa.func.now() if now else None)


def _text(name: str, default: str | None = None, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Text(), nullable=nullable, server_default=default)


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(), nullable=False, server_default=default)


def _fk(name: str, target: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> sa.Column:
    return sa.Column(name, sa.Text(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


INDEXES = (
    ("ix_factory_tasks_ws_status", "factory_tasks", ["workspace_id", "status"]),
    ("ix_factory_approvals_task", "factory_approvals", ["task_id"]),
    ("ix_factory_runners_ws", "factory_runners", ["workspace_id"]),
    ("ix_factory_runs_task", "factory_runs", ["task_id"]),
    ("ix_factory_runs_ws_status", "factory_runs", ["workspace_id", "status"]),
    ("ix_factory_evidence_run", "factory_evidence", ["run_id"]),
    ("ix_factory_measurements_task", "factory_measurements", ["task_id"]),
)


def _has_index(table: str, name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return inspector.has_table(table) and name in {i["name"] for i in inspector.get_indexes(table)}


def upgrade() -> None:
    if not _has_table("factory_tasks"):
        op.create_table(
            "factory_tasks",
            _text("id"), _text("workspace_id"), _text("source"), _text("site", ""),
            _text("external_id"), _text("external_key", ""), _text("external_url", ""),
            _text("title"), _text("status", "new"), _text("status_reason", ""),
            _text("size_class", "small"), _text("accountable_user_id", nullable=True),
            _json("repo_slugs", "[]"), _text("snapshot_hash", ""),
            _json("approved_fragments", "{}"),
            _ts("created_at", nullable=False, now=True), _ts("updated_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("workspace_id", "source", "site", "external_id",
                                name="uq_factory_tasks_external"),
        )
    if not _has_table("factory_artifacts"):
        op.create_table(
            "factory_artifacts",
            _text("id"), _text("workspace_id"), _fk("task_id", "factory_tasks.id"),
            _text("kind"), sa.Column("version", sa.Integer(), nullable=False),
            _text("content", ""), _json("structured", "{}"), _text("sha256"), _text("author"),
            _ts("created_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("task_id", "kind", "version", name="uq_factory_artifacts_version"),
        )
    if not _has_table("factory_approvals"):
        op.create_table(
            "factory_approvals",
            _text("id"), _text("workspace_id"), _fk("task_id", "factory_tasks.id"),
            _fk("artifact_id", "factory_artifacts.id", nullable=True),
            _text("artifact_sha256", ""), _text("snapshot_hash", ""), _text("gate"),
            _text("decision"), _json("comments", "[]"), _text("decided_by"),
            _ts("decided_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("factory_runners"):
        op.create_table(
            "factory_runners",
            _text("id"), _text("workspace_id"), _text("owner_user_id", nullable=True),
            _text("placement"), _text("name", ""), _text("token_hash"),
            _json("repo_slugs", "[]"), _json("capabilities", "{}"),
            _ts("created_at", nullable=False, now=True), _ts("last_seen_at"), _ts("revoked_at"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name="uq_factory_runners_token_hash"),
            sa.CheckConstraint("placement IN ('local', 'server')",
                               name="ck_factory_runners_placement"),
        )
    if not _has_table("factory_runs"):
        op.create_table(
            "factory_runs",
            _text("id"), _text("workspace_id"), _fk("task_id", "factory_tasks.id"),
            _text("stage"), sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            _fk("runner_id", "factory_runners.id", nullable=True, ondelete="SET NULL"),
            _text("placement"), _text("engine"), _text("engine_version", ""), _text("model_source"),
            _text("lease_hash", ""),
            sa.Column("last_seq", sa.Integer(), nullable=False, server_default="-1"),
            _text("agent_session_id", nullable=True), _text("status", "pending"),
            _text("status_reason", ""), _text("branch", ""), _text("pr_url", ""),
            _text("review_run_id", nullable=True),
            sa.Column("budget_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("spent_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("tokens_in", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("tokens_out", sa.BigInteger(), nullable=False, server_default="0"),
            _ts("created_at", nullable=False, now=True), _ts("heartbeat_at"),
            _ts("started_at"), _ts("finished_at"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("task_id", "stage", "attempt", name="uq_factory_runs_attempt"),
            sa.CheckConstraint("placement IN ('local', 'server')", name="ck_factory_runs_placement"),
            sa.CheckConstraint("model_source IN ('subscription', 'api_key', 'local_model')",
                               name="ck_factory_runs_model_source"),
            sa.CheckConstraint("NOT (placement = 'server' AND model_source = 'subscription')",
                               name="ck_factory_runs_no_subscription_on_server"),
        )
    if not _has_table("factory_evidence"):
        op.create_table(
            "factory_evidence",
            _text("id"), _text("workspace_id"), _fk("run_id", "factory_runs.id"),
            _text("kind"), _text("title", ""), _text("outcome"), _text("source"),
            _json("detail", "{}"), _ts("created_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("factory_policies"):
        op.create_table(
            "factory_policies",
            _text("workspace_id"), _json("policy", "{}"), _text("updated_by", ""),
            _ts("updated_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("workspace_id"),
        )
    if not _has_table("factory_measurements"):
        op.create_table(
            "factory_measurements",
            _text("id"), _text("workspace_id"), _fk("task_id", "factory_tasks.id"),
            _text("metric"), _json("baseline", "{}"), _json("observed", "{}"),
            _text("status", "waiting_for_deploy"), _ts("deployed_at"), _ts("started_at"),
            _ts("finished_at"),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("factory_access"):
        op.create_table(
            "factory_access",
            _text("workspace_id"), _text("user_id"), _text("granted_by"),
            _ts("granted_at", nullable=False, now=True),
            _text("revoked_by", nullable=True), _ts("revoked_at"),
            sa.PrimaryKeyConstraint("workspace_id", "user_id"),
        )
    if not _has_table("tracker_deliveries"):
        op.create_table(
            "tracker_deliveries",
            _text("source"), _text("site"), _text("delivery_id"), _text("workspace_id"),
            _ts("received_at", nullable=False, now=True),
            sa.PrimaryKeyConstraint("source", "site", "delivery_id"),
        )
    for name, table, cols in INDEXES:
        if not _has_index(table, name):
            op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _cols in INDEXES:
        if _has_index(table, name):
            op.drop_index(name, table_name=table)
    for name in reversed(TABLES):
        if _has_table(name):
            op.drop_table(name)
