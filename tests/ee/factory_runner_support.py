# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The runner protocol's world: two tenants, a licence that grants `factory`.

Not a test module (no ``test_`` prefix). It rides on `tests/api/rbac_world.py`
(two workspaces, the cast, SQLite, real routers) and mounts the factory routes
the way production does: ``mount_enterprise`` with a licence signed by the
suite's throwaway key, so the routes under test are the ones
``_router_for("factory")`` returns, behind the per-request licence check. The
validation handler of the real app is installed too, so a 422 answers as it
does in production.

``owner_a`` owns workspace A and so has factory access without a grant;
``member_a`` has none until :func:`grant` gives it. ``A_REPO`` is A's
repository, ``B_REPO`` B's.

The instance is set up for server runs on an API key: a LiteLLM proxy
(``w.litellm``, the in-memory fake of tests/llm/litellm_fake.py), a model
forwarder (:data:`FORWARDER`), a LiteLLM that signs in to Postgres as a role of
its own (``LITELLM_DATABASE_URL``), and each workspace has an Anthropic agent
model with its own stored key (``w.store``). A run is made with a budget.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from src.ee import license as lic
from src.ee import mount_enterprise
from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_VERSION
from tests.api.rbac_world import A_REPO, _sqlite_booleans, world
from tests.ee.licensing import mint_test_license, trust_test_key
from tests.llm import litellm_fake

WS_A, WS_B = "wsid-a", "wsid-b"
SECRET = "test-secret-long-enough-for-hs256-aaaaaaaaaaaa"
BASE = "/api/factory/runner"
SHA = "a" * 40
FORWARDER = "http://factory-forwarder:4100"
BUDGET = 5.0


@contextlib.asynccontextmanager
async def runner_world(tmp_path, monkeypatch, features=("factory",), *, factory: bool = True):
    from src.access import resolver
    from src.api.main import _install_validation_redaction
    from src.ee.factory import runner_service
    from src.mcp_server import token_store

    trust_test_key(monkeypatch)
    monkeypatch.delenv(lic.ENV_KEY, raising=False)
    monkeypatch.delenv(lic.ENV_FILE, raising=False)
    monkeypatch.setenv("MCP_JWT_SECRET", SECRET)
    # What one process remembers between claims starts empty in every world.
    monkeypatch.setattr(runner_service, "_RETIRED_AT", {})
    fake_litellm, store = litellm_fake.install(monkeypatch)
    monkeypatch.setenv("CELMIS_FACTORY_FORWARDER_URL", FORWARDER)
    # LiteLLM signs in to Postgres as its own role (litellm-init), and compose
    # tells the api the URL it signs in with.
    monkeypatch.setenv("LITELLM_DATABASE_URL",
                       "postgresql://litellm:" + "l" * 48 + "@postgres:5432/litellm")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p" * 48)
    for ws in (WS_A, WS_B):
        litellm_fake.give_workspace_a_key(ws)
    # The pipeline's result hook, as its worker registers it at start-up
    # (pipeline.start_worker); none at all with the factory off.
    monkeypatch.setattr(runner_service, "_RESULT_HOOKS", [])
    if factory:
        from src.ee.factory import pipeline

        pipeline.register_hooks()
    async with world(tmp_path, monkeypatch, factory=factory) as w:
        engine = create_engine(f"sqlite:///{tmp_path / 'celmis.db'}")
        event.listen(engine, "connect", _sqlite_booleans)
        monkeypatch.setattr(resolver, "_ENGINE", engine)
        _events_table_with_a_cursor(engine)
        token_store.invalidate()
        names = list(features)
        mount_enterprise(w.app, env={lic.ENV_KEY: mint_test_license(names)} if names else {})
        _install_validation_redaction(w.app)
        w.engine = engine
        w.litellm, w.store = fake_litellm, store
        try:
            yield w
        finally:
            engine.dispose()
            token_store.invalidate()


def _events_table_with_a_cursor(engine) -> None:
    """`agent_session_events.id` is a BIGINT identity in Postgres; SQLite numbers
    rows by itself only for a column declared exactly INTEGER PRIMARY KEY, so
    the table the models made here would refuse every insert. Made again, the
    same columns, the way SQLite counts."""
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE agent_session_events")
        conn.exec_driver_sql(
            "CREATE TABLE agent_session_events (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "session_id TEXT NOT NULL, event TEXT NOT NULL, data JSON NOT NULL DEFAULT '{}', "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)")


def grant(w, who: str, ws: str = WS_A) -> None:
    from src.db.models import FactoryAccess

    with Session(w.engine) as s:
        s.add(FactoryAccess(workspace_id=ws, user_id=w.uid(who), granted_by="master-admin",
                            granted_at=datetime.now(UTC)))
        s.commit()


async def register(w, who: str = "owner_a", ws: str = "ws-a", repos=(A_REPO,), **over):
    body = {"name": f"{who}-laptop", "engines": [{"name": "claude-code"}],
            "repo_slugs": list(repos)}
    body.update(over)
    headers = {**w.h(who, ws), PROTOCOL_HEADER: str(PROTOCOL_VERSION)}
    return await w.client.post(f"{BASE}/register", json=body, headers=headers)


def server_runner(w, ws: str = WS_A, repos=("*",)) -> tuple[str, str]:
    """A server runner, made the way the command line makes one."""
    from src.ee.factory.runner_service import OPERATOR, provision_server_runner

    with Session(w.engine) as s:
        out = provision_server_runner(s, by=OPERATOR, workspace_id=ws, name="sandbox",
                                      repo_slugs=list(repos))
        s.commit()
    return out.runner_id, out.token


def spec(placement: str, repos=(A_REPO,), **over) -> dict:
    where = ({"bundle_url": "/api/factory/runner/bundles/x"} if placement == "server"
             else {"remote_url": "https://github.com/aco/app.git"})
    out = {"repos": [{"slug": r, "base_sha": SHA, **where} for r in repos],
           "deadline_seconds": 3600}
    out.update(over)
    return out


def add_run(w, *, ws: str = WS_A, placement: str = "local", accountable: str | None = "owner_a",
            repos=(A_REPO,), engine: str = "claude-code", model_source: str = "api_key",
            stage: str = "plan", status: str = "pending", claim_spec: dict | None = None,
            task_id: str | None = None, created_at: datetime | None = None,
            budget_usd: float = BUDGET, started_by: str | None = "accountable") -> str:
    """A task (unless ``task_id`` names one) and a run of it; returns the run id.
    ``created_at`` orders runs exactly (the column's default counts seconds).
    A local run is started by the accountable person unless ``started_by``
    names another (None: by nobody)."""
    from src.db.models import FactoryRun, FactoryTask

    with Session(w.engine) as s:
        if task_id is None:
            task = FactoryTask(id=str(uuid.uuid4()), workspace_id=ws, source="manual",
                               external_id=str(uuid.uuid4()), title="Fix the thing",
                               accountable_user_id=w.uid(accountable) if accountable else None,
                               repo_slugs=list(repos))
            s.add(task)
            s.flush()
            task_id = task.id
        starter = accountable if started_by == "accountable" else started_by
        run = FactoryRun(id=str(uuid.uuid4()), workspace_id=ws, task_id=task_id, stage=stage,
                         placement=placement, engine=engine, model_source=model_source,
                         started_by_user_id=(w.uid(starter) if placement == "local" and starter
                                             else None),
                         status=status, repo_slugs=list(repos), budget_usd=budget_usd,
                         claim_spec=claim_spec if claim_spec is not None else spec(placement, repos))
        if created_at is not None:
            run.created_at = created_at
        s.add(run)
        s.commit()
        return run.id


def run_row(w, run_id: str):  # noqa: ANN201
    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        row = s.get(FactoryRun, run_id)
        s.expunge(row)
        return row


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", PROTOCOL_HEADER: str(PROTOCOL_VERSION)}


async def claim(w, token: str, engines=("claude-code",), nonce: str | None = None):
    """A claim; each with a fresh nonce unless ``nonce`` names the one to retry."""
    body = {"engines": list(engines), "nonce": nonce or uuid.uuid4().hex}
    return await w.client.post(f"{BASE}/claim?wait=0", json=body, headers=bearer(token))


def event_batch(lease: str, start: int = 0, n: int = 1, kind: str = "message") -> dict:
    return {"lease": lease, "events": [
        {"seq": start + i, "type": kind, "at": "2026-12-21T10:00:00Z", "text": f"event {start + i}"}
        for i in range(n)]}


def plan_result(lease: str, placement: str = "local", **over) -> dict:
    body = {"placement": placement, "lease": lease, "outcome": "complete", "summary": "planned",
            "usage": {"tokens_in": 10, "tokens_out": 20, "cost_usd": 0.5}}
    body.update(over)
    return body
