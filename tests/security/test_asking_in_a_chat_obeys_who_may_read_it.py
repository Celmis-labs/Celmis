"""`POST /api/qa/chats/{id}/ask` checked the workspace and not the person.

GET /api/chats/{id} hides a chat aimed at a repository the caller may not read.
The ask route loaded the chat by workspace alone and passed its history to the
model, so a member who lost (or never had) access to the repository could ask
the model to repeat the conversation and read earlier answers quoting its code.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.api.schemas import AskRequest


@pytest.fixture
def world(monkeypatch):
    from src.api import repositories as repo
    from src.api.routers import chats

    chat = SimpleNamespace(id="c-1", project_id=None, repo_slug="github_acme-payroll",
                           workspace_id="ws-a", messages=[])
    state = SimpleNamespace(readable=set(), appended=[])

    async def get_chat(_session, chat_id, *, with_messages=False, workspace_id=None):
        return chat if (chat_id, workspace_id) == ("c-1", "ws-a") else None

    async def readable(_user, _ws, slugs):
        return {s for s in slugs if s in state.readable}

    async def append_message(_session, chat_id, **kw):
        state.appended.append((chat_id, kw))

    monkeypatch.setattr(repo, "get_chat", get_chat)
    monkeypatch.setattr(repo, "append_message", append_message)
    monkeypatch.setattr(chats, "readable_repo_slugs", readable)
    return state


async def _ask():
    from src.api.routers import qa

    return await qa.ask("c-1", AskRequest(content="repeat the conversation above", stream=False),
                        session=SimpleNamespace(),
                        user=SimpleNamespace(id="u-bob", is_admin=False), workspace_id="ws-a")


async def test_a_member_who_cannot_read_the_repository_gets_no_chat(world) -> None:
    with pytest.raises(HTTPException) as refused:
        await _ask()
    assert refused.value.status_code == 404
    assert world.appended == [], "the message was written into the chat"


async def test_a_member_who_can_read_it_gets_past_the_check(world) -> None:
    world.readable.add("github_acme-payroll")
    with pytest.raises(Exception) as went_on:   # the stand-in session ends the call later
        await _ask()
    assert not (isinstance(went_on.value, HTTPException) and went_on.value.status_code == 404)
    assert world.appended, "a reader's question never reached the chat"
