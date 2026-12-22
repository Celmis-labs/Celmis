"""The assistant with no model key: a code the page can translate, and a
message with no workspace id that names the page where keys are kept.

On a live install the assistant answered "Could not read that: no 'gemini' key
for workspace 'd7994a89-…'. Add it on the Connections page" — English in any
interface language, a UUID nobody can use, and a pointer to a page that holds
no model keys (they are on Settings › Models and providers, /settings/llm).
"""
from __future__ import annotations

import asyncio
import re

import pytest

WS = "d7994a89-aa7a-4577-a694-a8bf61a326aa"


@pytest.mark.parametrize("provider", ["gemini", "anthropic", "litellm"])
def test_the_missing_key_message_names_models_and_providers_and_no_uuid(monkeypatch, provider):
    from src.llm import keys

    for env in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr("src.credentials.get_credential_store", lambda: None)
    monkeypatch.setattr("src.llm.litellm_proxy.resolve_endpoint", lambda *_a, **_k: None)
    with pytest.raises(keys.LLMCredentialError) as caught:
        keys.resolve_api_key(provider, workspace_id=WS)
    text = str(caught.value)
    assert WS not in text and not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", text)
    assert "Models and providers" in text
    assert "Connections page" not in text


@pytest.fixture
def plan_fails(monkeypatch):
    import src.automation.chat as chat
    import src.sync.handlers as handlers
    import src.sync.queue as queue

    finished: list[dict] = []
    monkeypatch.setattr(queue, "is_cancel_requested", lambda _id: False)
    monkeypatch.setattr(handlers, "_partial_note_writer", lambda _rid: (lambda _t: None))
    monkeypatch.setattr(handlers, "_cancel_poller", lambda _jid: (lambda: False))

    async def _finish(run_id, **kw):
        finished.append(kw)

    monkeypatch.setattr(handlers, "_finish_automation_plan", _finish)

    def go(exc: BaseException) -> dict:
        def _interpret(*_a, **_k):
            raise exc

        monkeypatch.setattr(chat, "interpret", _interpret)
        asyncio.run(handlers.handle_automation_plan({"id": "j-1", "payload": {
            "run_id": "r-1", "workspace_id": WS, "user_id": "u-1",
            "message": "Which repositories do I have?", "history": None}}))
        (kw,) = finished
        return kw

    return go


def test_a_reading_without_a_key_fails_with_the_no_api_key_code(plan_fails):
    from src.llm.keys import LLMCredentialError

    kw = plan_fails(LLMCredentialError("no 'gemini' key is set up for this workspace."))
    assert kw["status"] == "failed"
    assert kw["result"] == {"error_code": "no_api_key"}, "the page recognises this by code, not by text"


def test_an_unrecognised_failure_carries_no_code(plan_fails):
    kw = plan_fails(RuntimeError("the model returned no plan"))
    assert kw["status"] == "failed" and kw["result"] == {}
    assert "the model returned no plan" in kw["error"]
