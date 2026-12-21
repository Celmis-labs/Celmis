"""The Software Factory over HTTP: two tenants, the real routers, SQLite.

Not a test module (no ``test_`` prefix). It rides on `tests/api/sharing_world.py`
(two workspaces, a cast of roles, the real `current_workspace_id`) and mounts the
AGPL factory router beside them. The licence is NOT applied here: tests/ee builds
on this world and mounts one.

Workspace A (``wsid-a``): ``owner_a`` owns it, ``admin_a`` administers it,
``editor_a`` holds a grant, ``member_a`` and ``viewer_a`` have none. B (``wsid-b``)
holds a task and a run whose every visible string carries ``B_SECRET``.
Every row that must never reach a response carries one of ``HIDDEN``.
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from tests.api.rbac_world import B_SECRET
from tests.api.sharing_world import WS_A, WS_B, shared_world

HIDDEN = ("LEASE-HASH-SECRET", "RUNNER-TOKEN-HASH-SECRET", "SNAPSHOT-HASH-SECRET")
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

#: Fixed ids, so a test can name them. Tasks and runs have UUID ids, as the
#: models give them; the API answers 404 to anything else before a query.
A_TASK_OLD, A_TASK_NEW = "a0000000-0000-4000-8000-000000000001", "a0000000-0000-4000-8000-000000000002"
B_TASK, B_RUN = "b0000000-0000-4000-8000-000000000001", "b0000000-0000-4000-8000-0000000000f1"
A_RUN_1, A_RUN_2 = "a0000000-0000-4000-8000-0000000000f1", "a0000000-0000-4000-8000-0000000000f2"
A_RUN_OLD = "a0000000-0000-4000-8000-0000000000f0"
#: A's second repository: registered, and granted to no team, so only the owner,
#: the workspace's admins and the superadmin read it.
A_REPO2 = "github_aco-second"


def seed(w) -> None:
    from src.db.models import (
        FactoryAccess,
        FactoryApproval,
        FactoryArtifact,
        FactoryEvidence,
        FactoryRun,
        FactoryRunner,
        FactoryTask,
    )

    def task(id_, ws, title, status, updated, repos, who=None):
        return FactoryTask(
            id=id_, workspace_id=ws, source="jira_cloud", site="x", external_id=id_,
            external_key=f"PROJ-{id_[-3:]}", external_url="https://x/browse/" + id_,
            title=title, status=status, size_class="small", accountable_user_id=who,
            repo_slugs=repos, snapshot_hash=HIDDEN[2], created_at=T0, updated_at=updated)

    def run(id_, ws, task_id, attempt, status, created, **over):
        base = dict(id=id_, workspace_id=ws, task_id=task_id, stage="plan", attempt=attempt,
                    runner_id="runner-a", placement="local", engine="claude_code",
                    model_source="api_key", lease_hash=HIDDEN[0], status=status,
                    branch="celmis/x", pr_url="", budget_usd=2.5, spent_usd=0.5,
                    tokens_in=10, tokens_out=20, created_at=created)
        base.update(over)
        return FactoryRun(**base)

    from src.api.auto_review import RepoConfig, get_auto_review_store

    get_auto_review_store().upsert(RepoConfig(
        user_id=w.uid("admin_a"), repo_slug=A_REPO2, provider="github", full_name="aco/second",
        url="https://github.com/aco/second", workspace_id=WS_A))
    with Session(w.engine) as s:
        s.add(FactoryRunner(id="runner-a", workspace_id=WS_A, owner_user_id=w.uid("editor_a"),
                            placement="local", token_hash=HIDDEN[1]))
        s.add_all([
            task(A_TASK_OLD, WS_A, "Old one", "merged", T0 + timedelta(hours=1),
                 [A_REPO2], w.uid("owner_a")),
            task(A_TASK_NEW, WS_A, "New one", "planning", T0 + timedelta(hours=5),
                 ["github_aco-app"], w.uid("editor_a")),
            task(B_TASK, WS_B, f"{B_SECRET} task", "new", T0 + timedelta(hours=9),
                 ["github_bco-b_secret"]),
        ])
        s.flush()
        s.add_all([
            run(A_RUN_1, WS_A, A_TASK_NEW, 1, "error", T0 + timedelta(hours=2)),
            run(A_RUN_2, WS_A, A_TASK_NEW, 2, "awaiting_input", T0 + timedelta(hours=3),
                started_at=T0 + timedelta(hours=3), heartbeat_at=T0 + timedelta(hours=4)),
            run(A_RUN_OLD, WS_A, A_TASK_OLD, 1, "complete", T0 + timedelta(hours=1)),
            FactoryRun(id=B_RUN, workspace_id=WS_B, task_id=B_TASK, stage="plan", attempt=1,
                       placement="local", engine="claude_code", model_source="api_key",
                       lease_hash=HIDDEN[0], status="pending", status_reason=B_SECRET,
                       created_at=T0),
        ])
        s.flush()
        s.add_all([
            FactoryArtifact(id="art-1", workspace_id=WS_A, task_id=A_TASK_NEW, kind="plan",
                            version=1, content="first plan", sha256="a" * 64, author="agent:run-a-1",
                            created_at=T0 + timedelta(hours=2)),
            FactoryArtifact(id="art-2", workspace_id=WS_A, task_id=A_TASK_NEW, kind="plan",
                            version=2, content="second plan", sha256="b" * 64,
                            author=f"user:{w.uid('owner_a')}", created_at=T0 + timedelta(hours=3)),
            FactoryApproval(id="appr-1", workspace_id=WS_A, task_id=A_TASK_NEW,
                            artifact_id="art-1", artifact_sha256="a" * 64,
                            snapshot_hash=HIDDEN[2], gate="plan", decision="changes_requested",
                            comments=[{"text": "tighter"}], decided_by=w.uid("owner_a"),
                            decided_at=T0 + timedelta(hours=2, minutes=30)),
            FactoryEvidence(id="ev-1", workspace_id=WS_A, run_id=A_RUN_2, kind="tests",
                            title="pytest", outcome="passed", source="harness",
                            detail={"passed": 12}, created_at=T0 + timedelta(hours=3)),
            FactoryEvidence(id="ev-0", workspace_id=WS_A, run_id=A_RUN_2, kind="claim",
                            title="it works", outcome="not_run", source="agent_claim",
                            detail={}, created_at=T0 + timedelta(hours=2)),
            FactoryAccess(workspace_id=WS_A, user_id=w.uid("editor_a"),
                          granted_by=w.uid("owner_a"), granted_at=datetime.now(UTC)),
        ])
        s.commit()


@contextlib.asynccontextmanager
async def factory_world(tmp_path, monkeypatch):
    from src.api.main import _install_validation_redaction
    from src.api.routers import factory

    async with shared_world(tmp_path, monkeypatch, extra_routers=(factory.router,)) as w:
        # The app's own 422 handler, so a test reads the body production sends
        # (and meets the bugs that handler can have: a lone surrogate in the
        # value it echoes used to make it raise, a bare 500).
        _install_validation_redaction(w.app)
        seed(w)
        yield w


API = "/api/factory"


def no_secrets(*responses) -> None:
    """Nothing of B, no hash of a lease, a runner token or a tracker snapshot."""
    for r in responses:
        text = json.dumps(r.json())
        for marker in (B_SECRET, *HIDDEN, "lease_hash", "token_hash", "snapshot_hash"):
            assert marker not in text, marker


#: Path ids no task, run or person has: junk, and the NUL byte PostgreSQL refuses.
JUNK_IDS = ("x%00y", "%00", "not-a-uuid", "a0000000-0000-4000-8000-00000000000g")


@contextlib.contextmanager
def nul_refused_like_postgres():
    """SQLite stores a NUL byte; PostgreSQL refuses the whole statement
    (``psycopg.DataError``), which ended the request in a bare 500. While this
    is on, any statement with a NUL in a parameter fails the same way."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    def refuse(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        rows = parameters if executemany else [parameters]
        for row in rows or []:
            values = row.values() if isinstance(row, dict) else (row or ())
            if any(isinstance(v, str) and "\x00" in v for v in values):
                raise ValueError("PostgreSQL text fields cannot contain NUL (0x00) bytes")

    event.listen(Engine, "before_cursor_execute", refuse)
    try:
        yield
    finally:
        event.remove(Engine, "before_cursor_execute", refuse)
