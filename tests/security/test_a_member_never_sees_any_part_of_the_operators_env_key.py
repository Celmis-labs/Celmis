"""GET /api/llm/config answers every member, and it masked the env keys too.

For a workspace with no key of its own the effective key is the operator's
env key, and the answer carried its first and last four characters (and, for
most providers, called its source "none"). Eight characters of an
installation-wide credential went to every tenant. Now an env key is reported
as connected from env with nothing shown; a key the workspace keeps is masked
as before.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import current_workspace_id, get_current_user, require_workspace_admin
from src.api.routers import llm as llm_router
from src.llm.keys import workspace_slot

HOUSE = "sk-ant-house-AAAA-0123456789-ZZZZ"
OWN = "sk-own-BBBB-9876543210-YYYY"


class _Store:
    def __init__(self) -> None:
        self.rows: dict = {}

    def save(self, *, provider, secret, metadata=None, user_id="", account_label="default"):
        self.rows[(provider, user_id, account_label)] = SimpleNamespace(secret=secret, metadata={})

    def load(self, *, provider, user_id="", account_label="default"):
        return self.rows.get((provider, user_id, account_label))


@pytest.fixture
def config(monkeypatch):
    for var in ("LITELLM_PROXY_URL", "LITELLM_MASTER_KEY", "OPENAI_API_KEY",
                "OPENAI_COMPATIBLE_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", HOUSE)
    store = _Store()
    user = SimpleNamespace(id="u-member", email="m@acme.io", is_admin=False, is_active=True)
    app = FastAPI()
    app.include_router(llm_router.router)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[current_workspace_id] = lambda: "ws-b"
    app.dependency_overrides[require_workspace_admin] = lambda: user
    with patch("src.credentials.get_credential_store", return_value=store):
        yield SimpleNamespace(http=TestClient(app), store=store)


def _anthropic(body: dict) -> dict:
    return next(k for k in body["provider_keys"] if k["provider"] == "anthropic")


def test_the_env_key_is_connected_and_shows_nothing(config) -> None:
    r = config.http.get("/api/llm/config")
    assert r.status_code == 200, r.text
    row = _anthropic(r.json())
    assert row["connected"] is True
    assert row["source"] == "env"
    assert row["masked"] == ""
    assert HOUSE[:4] not in r.text and HOUSE[-4:] not in r.text


def test_the_workspaces_own_key_is_still_masked(config) -> None:
    config.store.save(provider="anthropic", secret=OWN, user_id=workspace_slot("ws-b"))
    row = _anthropic(config.http.get("/api/llm/config").json())
    assert row["source"] == "ui"
    assert row["masked"] == f"{OWN[:4]}…{OWN[-4:]}"
