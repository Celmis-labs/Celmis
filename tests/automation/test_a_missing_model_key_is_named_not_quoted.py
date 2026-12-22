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

    def go(exc: BaseException, *, on: str = "interpret") -> dict:
        """Fail the reading with ``exc``: in ``interpret`` (the model reading
        the sentence) or in ``reads`` (running the reads of a question)."""
        if on == "interpret":
            def _interpret(*_a, **_k):
                raise exc
        else:
            def _interpret(*_a, **_k):
                return chat.Plan(note="Here they are.", steps=[chat.Step(action="list_repos")])

            async def _no_repos(*_a, **_k):
                return []

            async def _reads(*_a, **_k):
                raise exc

            monkeypatch.setattr(chat, "add_ui_safety_net", lambda plan, *_a, **_k: plan)
            monkeypatch.setattr(chat, "resolve_scope", lambda plan, **_k: plan)
            monkeypatch.setattr(handlers, "_repos_for_net", _no_repos)
            monkeypatch.setattr(handlers, "_run_automation_reads", _reads)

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


def test_a_failed_read_without_a_key_also_carries_the_code(plan_fails):
    """The second place a reading fails: the plan was read, and running its
    reads (a question's answer) needed the model and found no key."""
    from src.llm.keys import LLMCredentialError

    kw = plan_fails(LLMCredentialError("no 'gemini' key is set up for this workspace."), on="reads")
    assert kw["status"] == "failed"
    assert kw["steps"], "the plan that was read is kept on the row"
    assert kw["result"] == {"error_code": "no_api_key"}


def _store_that_cannot_decrypt():
    from src.credentials.store import CredentialStoreError

    class _Store:
        def load(self, **_k):
            raise CredentialStoreError("InvalidToken")

    return _Store()


def test_a_stored_key_that_cannot_be_read_is_not_a_missing_key(monkeypatch):
    """A key that is saved but cannot be decrypted raises its own kind of
    credential error, still an ``LLMCredentialError`` for every other caller."""
    from src.llm import keys

    monkeypatch.setattr("src.credentials.get_credential_store", _store_that_cannot_decrypt)
    with pytest.raises(keys.LLMCredentialUnreadable) as caught:
        keys.resolve_api_key("gemini", workspace_id=WS)
    assert isinstance(caught.value, keys.LLMCredentialError)
    text = str(caught.value)
    assert WS not in text and "Models and providers" in text


@pytest.mark.parametrize("on", ["interpret", "reads"])
def test_a_reading_with_an_unreadable_key_says_so_not_no_key(monkeypatch, plan_fails, on):
    """The page says "the model has no API key yet" for ``no_api_key``; for a
    key that was saved and cannot be read that sentence is wrong."""
    from src.llm import keys

    monkeypatch.setattr("src.credentials.get_credential_store", _store_that_cannot_decrypt)
    with pytest.raises(keys.LLMCredentialUnreadable) as caught:
        keys.resolve_api_key("gemini", workspace_id=WS)
    kw = plan_fails(caught.value, on=on)
    assert kw["status"] == "failed"
    assert kw["result"] == {"error_code": "key_unreadable"}


def test_the_assistant_client_keeps_the_unreadable_key_over_the_empty_alias(monkeypatch):
    """"google" and "gemini" name one key and the client tries both. A saved
    "google" key that cannot be read, then no "gemini" key at all, is an
    unreadable key — not "no key", which the second attempt alone would say."""
    from src.credentials.store import CredentialStoreError
    from src.llm import keys
    from src.llm.client import build_llm_client

    class _Store:
        def load(self, *, provider, **_k):
            if provider == "google":
                raise CredentialStoreError("InvalidToken")
            return None

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("src.credentials.get_credential_store", lambda: _Store())
    client = build_llm_client("u-1", WS, surface="chat")
    with pytest.raises(keys.LLMCredentialUnreadable):
        client._resolve_key("gemini")
