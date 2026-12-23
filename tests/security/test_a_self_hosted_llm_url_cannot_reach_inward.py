"""A self-hosted LLM base URL is typed by a tenant and called by the API.

Every account administers a workspace of its own, and the base URL of an
`openai_compatible` profile was checked for nothing but an http(s) prefix,
then handed to the litellm SDK, which runs outside the egress transport. Any
user could have the API POST a JSON body to `http://qdrant:6333/...`, to the
cloud metadata address, or to a LAN host, and with a query string in the URL
choose the exact path.

The check now runs when the profile is saved and before each call.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

ADDRESSES = {
    "metadata.internal": ["169.254.169.254"],
    "qdrant": ["172.18.0.4"],
    "ollama": ["172.18.0.9"],
    "vllm.corp.internal": ["10.1.2.3"],
    "api.together.xyz": ["104.18.2.2"],
    "localhost": ["127.0.0.1"],
}


@pytest.fixture
def policy(monkeypatch):
    from src.config import get_settings
    from src.deployment import reset_mode_cache
    from src.llm import self_hosted_url

    monkeypatch.setattr(self_hosted_url, "_resolve",
                        lambda host, _port: ADDRESSES.get(host) or [host])
    monkeypatch.delenv("EGRESS_ALLOW_PRIVATE_NETWORK", raising=False)
    monkeypatch.delenv("LOCAL_LLM_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("CELMIS_DEPLOYMENT_MODE", raising=False)

    def apply(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()
        reset_mode_cache()
        self_hosted_url.reset_cache()

    apply()
    yield apply
    get_settings.cache_clear()
    reset_mode_cache()
    self_hosted_url.reset_cache()


def _refused(url: str) -> bool:
    from src.llm.self_hosted_url import UnsafeSelfHostedURL, check

    try:
        check(url)
    except UnsafeSelfHostedURL:
        return True
    return False


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest", "http://metadata.internal/v1", "http://[fe80::1]:80/v1",
])
def test_the_metadata_address_is_refused_whatever_the_operator_opened(policy, url) -> None:
    policy(EGRESS_ALLOW_PRIVATE_NETWORK="true",
           LOCAL_LLM_ALLOWED_HOSTS='["metadata.internal"]')
    assert _refused(url)


@pytest.mark.parametrize("url", [
    "http://qdrant:6333/v1", "http://localhost:11434/v1", "http://vllm.corp.internal/v1",
])
def test_a_private_address_is_refused_by_default(policy, url) -> None:
    assert _refused(url)


def test_a_query_string_cannot_choose_the_path(policy) -> None:
    assert _refused("https://api.together.xyz/collections/c/points/scroll?x=")
    assert _refused("https://api.together.xyz/v1#x")


def test_a_public_endpoint_is_accepted(policy) -> None:
    assert not _refused("https://api.together.xyz/v1")


def test_an_operator_listed_lan_host_is_accepted(policy) -> None:
    policy(LOCAL_LLM_ALLOWED_HOSTS='["vllm.corp.internal"]')
    assert not _refused("http://vllm.corp.internal/v1")
    assert _refused("http://ollama:11434/v1")


def test_a_single_tenant_lan_opens_with_the_egress_switch_but_never_this_stack(policy) -> None:
    policy(EGRESS_ALLOW_PRIVATE_NETWORK="true")
    assert not _refused("http://ollama:11434/v1")
    assert not _refused("http://localhost:11434/v1")
    assert _refused("http://qdrant:6333/v1")


def test_on_a_multi_tenant_install_only_the_list_opens_the_lan(policy) -> None:
    policy(EGRESS_ALLOW_PRIVATE_NETWORK="true", CELMIS_DEPLOYMENT_MODE="multi_tenant")
    assert _refused("http://ollama:11434/v1")


def test_saving_the_profile_refuses_it(policy) -> None:
    from src.api.routers.llm import _validated_base_url

    with pytest.raises(HTTPException) as err:
        _validated_base_url("http://qdrant:6333/collections/c/points/scroll?x=")
    assert err.value.status_code == 422
    assert _validated_base_url("https://api.together.xyz/v1") == "https://api.together.xyz/v1"


def test_the_call_refuses_a_stored_profile_that_no_longer_passes(policy) -> None:
    """A profile saved before this check, or a name that now resolves inward."""
    from src.llm.completion import completion_route
    from src.llm.profiles import Profile
    from src.llm.self_hosted_url import UnsafeSelfHostedURL

    p = Profile(surface="chat", provider="openai_compatible", model="openai/m",
                api_key="k", api_base="http://qdrant:6333/v1")
    with pytest.raises(UnsafeSelfHostedURL):
        completion_route(p)
    ok = Profile(surface="chat", provider="openai_compatible", model="openai/m",
                 api_key="k", api_base="https://api.together.xyz/v1")
    assert completion_route(ok) == {"api_base": "https://api.together.xyz/v1"}
