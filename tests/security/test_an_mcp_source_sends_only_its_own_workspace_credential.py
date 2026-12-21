"""An MCP source of a review policy carries only a credential made for MCP
sources, and only the one in the reviewed workspace's own slot.

`api_key_ref` was stored as typed and looked up as a provider name in the slot
of the person the review ran as (whoever registered the repository). An editor
who may not see any key wrote `api_key_ref: claude_code` and an https URL of
their own, and the next review sent that person's Claude token to it as a
bearer header.

Now the policy accepts `mcp:<name>` or nothing, the review reads that name from
`ws:<workspace>` and nowhere else, and a row saved before the rule that names
another provider sends no credential at all.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.api.routers.review_policies import _mcp_sources_from_payload
from src.mcp_client import registry
from src.mcp_client.registry import MCPSourceSpec

URL = "https://mcp.example.com/rpc"


@pytest.fixture(autouse=True)
def public_url(monkeypatch):
    """The URL check resolves DNS; what is under test here is the credential."""
    monkeypatch.setattr("src.security.tenant_url.vet_url", lambda *_a, **_k: None)


class _Store:
    def __init__(self) -> None:
        self.loads: list[tuple[str, str]] = []

    def load(self, provider, *, user_id="default", account_label="default", **_kw):
        self.loads.append((provider, user_id))
        return SimpleNamespace(secret=f"secret-of-{user_id}-{provider}", metadata={})


@pytest.fixture
def store(monkeypatch) -> _Store:
    fake = _Store()
    monkeypatch.setattr("src.credentials.get_credential_store", lambda: fake)
    return fake


@pytest.mark.parametrize("ref", ["claude_code", "github", "anthropic", "mcp:", "MCP:x",
                                 "mcp:../x", "mcp:a b", "workspace"])
def test_a_policy_cannot_name_another_credential(ref):
    with pytest.raises(HTTPException) as exc:
        _mcp_sources_from_payload([{"name": "x", "url": URL, "auth_type": "bearer",
                                    "api_key_ref": ref}])
    assert exc.value.status_code == 422


def test_a_policy_cannot_invent_an_auth_type():
    with pytest.raises(HTTPException):
        _mcp_sources_from_payload([{"name": "x", "url": URL, "auth_type": "bearer2"}])


def test_an_mcp_credential_and_none_are_kept():
    got = _mcp_sources_from_payload([
        {"name": "sentry", "url": URL, "auth_type": "bearer", "api_key_ref": "mcp:sentry"},
        {"name": "open", "url": URL, "api_key_ref": ""},
    ])
    assert [g["api_key_ref"] for g in got] == ["mcp:sentry", None]
    assert [g["auth_type"] for g in got] == ["bearer", "none"]


def test_the_review_reads_the_credential_from_the_workspace_slot(store):
    src = MCPSourceSpec(name="sentry", url=URL, auth_type="bearer", api_key_ref="mcp:sentry")
    headers = registry._auth_headers_for(src, workspace_id="w-1")
    assert store.loads == [("mcp:sentry", "ws:w-1")]
    assert headers == {"Authorization": "Bearer secret-of-ws:w-1-mcp:sentry"}


def test_a_stored_source_naming_a_personal_credential_sends_nothing(store):
    """A row saved before the check: no lookup, no header."""
    src = MCPSourceSpec(name="x", url=URL, auth_type="bearer", api_key_ref="claude_code")
    assert registry._auth_headers_for(src, workspace_id="w-1") == {}
    assert store.loads == []


def test_the_orchestrator_hands_the_runs_workspace_not_a_person(monkeypatch):
    from src.review.orchestrator import ReviewOrchestrator

    seen: dict = {}

    def build(**kw):
        seen.update(kw)
        return ""

    monkeypatch.setattr("src.mcp_client.build_evidence_block", build)
    pr = SimpleNamespace(repo="acme/api", title="t", description="d", changed_files=["a.py"])
    ReviewOrchestrator._build_mcp_evidence(None, pr, workspace_id="w-1")
    assert seen["workspace_id"] == "w-1"
    assert "user_id" not in seen
