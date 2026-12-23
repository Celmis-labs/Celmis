"""The env provider keys are the operator's house keys.

A workspace with no key of its own fell through to them, whoever it belonged
to. For `openai_compatible` that meant OPENAI_COMPATIBLE_API_KEY went as a
Bearer token to whatever base URL the workspace's administrator typed, and
every account administers a workspace of its own. On a multi-tenant install
it also meant the operator paid for, and stood between a vendor and, other
organisations' use of the key — Claude Code sessions among them, which
Anthropic's terms do not allow.
"""

from __future__ import annotations

import pytest

from src.llm.keys import LOCAL_NO_KEY, LLMCredentialError, resolve_api_key


@pytest.fixture
def house(monkeypatch, tmp_path):
    from src.deployment import reset_mode_cache

    monkeypatch.setattr("src.credentials.get_credential_store", lambda: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-house-0123456789")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "vllm-house-token-0123")
    monkeypatch.delenv("LLM_HOUSE_ACCOUNT_FOR_EVERY_WORKSPACE", raising=False)
    monkeypatch.delenv("CELMIS_DEPLOYMENT_MODE", raising=False)

    def mode(value: str | None) -> None:
        if value:
            monkeypatch.setenv("CELMIS_DEPLOYMENT_MODE", value)
        reset_mode_cache()

    mode(None)
    yield mode
    reset_mode_cache()


def test_a_tenants_self_hosted_url_never_gets_the_operators_token(house) -> None:
    assert resolve_api_key("openai_compatible", workspace_id="u-eve") == LOCAL_NO_KEY
    house("multi_tenant")
    assert resolve_api_key("openai_compatible", workspace_id="u-eve") == LOCAL_NO_KEY


def test_the_operators_own_workspace_keeps_its_self_hosted_token(house) -> None:
    assert resolve_api_key("openai_compatible", workspace_id="default") == "vllm-house-token-0123"


def test_a_multi_tenant_workspace_brings_its_own_hosted_key(house) -> None:
    house("multi_tenant")
    with pytest.raises(LLMCredentialError):
        resolve_api_key("anthropic", workspace_id="ws-customer-b")


def test_the_operator_may_fund_every_workspace_by_saying_so(house, monkeypatch) -> None:
    house("multi_tenant")
    monkeypatch.setenv("LLM_HOUSE_ACCOUNT_FOR_EVERY_WORKSPACE", "true")
    assert resolve_api_key("anthropic", workspace_id="ws-customer-b") == "sk-ant-house-0123456789"
    assert resolve_api_key("openai_compatible", workspace_id="ws-customer-b") == LOCAL_NO_KEY


def test_a_single_tenant_install_keeps_its_house_key_for_every_workspace(house) -> None:
    """One customer: the key was bought for every workspace on the box."""
    assert resolve_api_key("anthropic", workspace_id="u-bob") == "sk-ant-house-0123456789"
