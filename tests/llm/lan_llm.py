"""A self-hosted model server on the LAN that the operator has listed.

The base URL of a self-hosted profile is checked before it is saved and before
each call (src/llm/self_hosted_url.py): a private address is accepted only for
a host in LOCAL_LLM_ALLOWED_HOSTS. The tests that exercise the self-hosted
route itself stand on this fixture; the check has its own tests in
tests/security/test_a_self_hosted_llm_url_cannot_reach_inward.py.
"""

from __future__ import annotations

import pytest

LAN_HOSTS = ("vllm.internal", "llm.lan")


@pytest.fixture
def lan_llm(monkeypatch):
    from src.config import get_settings
    from src.llm import self_hosted_url

    monkeypatch.setenv("LOCAL_LLM_ALLOWED_HOSTS", '["' + '", "'.join(LAN_HOSTS) + '"]')
    monkeypatch.setattr(self_hosted_url, "_resolve", lambda _host, _port: ["10.0.0.5"])
    get_settings.cache_clear()
    self_hosted_url.reset_cache()
    yield
    get_settings.cache_clear()
    self_hosted_url.reset_cache()
