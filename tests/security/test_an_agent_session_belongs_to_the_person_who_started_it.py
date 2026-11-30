"""A Claude Code session is one person's: it runs with their Claude connection
and their checkout, and its transcript is the code of the repositories they
cloned. Belonging to the workspace used to be the whole check, so any member
could read a colleague's transcript, drive their agent and make it push.

Now every handler addressed by session id asks who started it. A session of
somebody else reads as one that does not exist (404). Owners and admins of the
workspace are the one widening: they may READ and STOP (to free the
workspace's single live slot), never drive.

The same file covers what an attachment may contain and what a failed store
may say.
"""

from __future__ import annotations

import uuid

import pytest

from tests.api.rbac_world import world

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _router():
    from src.api.routers import claude_code

    return claude_code.router


async def _session(w, owner: str, *, status: str = "running", title: str = "t") -> str:
    from src.db.models import AgentSession

    sid = str(uuid.uuid4())
    async with w.factory() as s:
        s.add(AgentSession(
            id=sid, workspace_id=w.ws["ws-a"], user_id=w.uid(owner), repo_slug="github_aco-app",
            repo_slugs=["github_aco-app"], title=title, prompt=f"prompt of {owner}",
            status=status))
        await s.commit()
    return sid


@pytest.fixture
def runner(monkeypatch, tmp_path):
    """The in-process registry, replaced: what was asked of it is recorded."""
    import src.agent.runner as runner_mod

    calls: dict[str, list] = {"stop": [], "turn": [], "finish": []}
    root = tmp_path / "session-root"
    root.mkdir()

    async def stop(sid):
        calls["stop"].append(sid)
        return True

    def turn(sid, text):
        calls["turn"].append((sid, text))
        return True

    def finish(sid):
        calls["finish"].append(sid)
        return True

    monkeypatch.setattr(runner_mod, "stop_session", stop)
    monkeypatch.setattr(runner_mod, "send_turn", turn)
    monkeypatch.setattr(runner_mod, "finish_session", finish)
    monkeypatch.setattr(runner_mod, "is_running", lambda sid: True)
    monkeypatch.setattr(runner_mod, "session_root", lambda sid: root)
    monkeypatch.setattr(runner_mod, "subscribe", lambda sid: None)
    calls["root"] = root
    return calls


def _file(name: str, data: bytes) -> dict:
    return {"file": (name, data)}


# ─── by id ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("who", ["member_a", "viewer_a", "editor_a"])
async def test_a_member_cannot_reach_a_colleagues_session_by_id(tmp_path, monkeypatch, runner, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "owner_a")
        h = w.h(who, "ws-a")
        base = f"/api/agent-sessions/{sid}"
        answers = {
            "get": await w.client.get(base, headers=h),
            "stream": await w.client.get(f"{base}/stream", headers=h),
            "stop": await w.client.post(f"{base}/stop", headers=h),
            "messages": await w.client.post(f"{base}/messages", json={"text": "do it"}, headers=h),
            "finish": await w.client.post(f"{base}/finish", headers=h),
            "attachments": await w.client.post(f"{base}/attachments", files=_file("a.txt", b"x"),
                                               headers=h),
        }
        # Never 403: that would say the id exists.
        assert {k: r.status_code for k, r in answers.items()} == dict.fromkeys(answers, 404)
        assert "prompt of owner_a" not in "".join(r.text for r in answers.values())
        assert runner["stop"] == [] and runner["turn"] == [] and runner["finish"] == []
        assert list(runner["root"].iterdir()) == []


async def test_the_owner_still_uses_their_own_session(tmp_path, monkeypatch, runner):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        h = w.h("editor_a", "ws-a")
        base = f"/api/agent-sessions/{sid}"
        assert (await w.client.get(base, headers=h)).status_code == 200
        assert (await w.client.get(f"{base}/stream", headers=h)).status_code == 200
        assert (await w.client.post(f"{base}/stop", headers=h)).status_code == 202
        assert (await w.client.post(f"{base}/messages", json={"text": "go"},
                                    headers=h)).status_code == 202
        assert (await w.client.post(f"{base}/finish", headers=h)).status_code == 202
        r = await w.client.post(f"{base}/attachments", files=_file("a.txt", b"hello"), headers=h)
        assert r.status_code == 201, r.text
        assert runner["stop"] == [sid] and runner["finish"] == [sid]


@pytest.mark.parametrize("who", ["admin_a", "owner_a", "gadmin"])
async def test_a_workspace_admin_may_read_and_stop_but_not_drive(tmp_path, monkeypatch, runner, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        h = w.h(who, "ws-a")
        base = f"/api/agent-sessions/{sid}"
        assert (await w.client.get(base, headers=h)).status_code == 200
        assert (await w.client.get(f"{base}/stream", headers=h)).status_code == 200
        assert (await w.client.post(f"{base}/stop", headers=h)).status_code == 202
        assert (await w.client.post(f"{base}/messages", json={"text": "go"},
                                    headers=h)).status_code == 404
        assert (await w.client.post(f"{base}/finish", headers=h)).status_code == 404
        assert (await w.client.post(f"{base}/attachments", files=_file("a.txt", b"x"),
                                    headers=h)).status_code == 404
        assert runner["turn"] == [] and runner["finish"] == []


async def test_a_session_of_another_workspace_is_not_found_for_anyone(tmp_path, monkeypatch, runner):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        r = await w.client.get(f"/api/agent-sessions/{sid}", headers=w.h("member_b", "ws-b"))
        assert r.status_code == 404


# ─── the list ────────────────────────────────────────────────────────


async def test_a_member_lists_only_their_own_sessions(tmp_path, monkeypatch, runner):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        mine = await _session(w, "member_a", title="mine")
        theirs = await _session(w, "editor_a", title="theirs", status="done")
        r = await w.client.get("/api/agent-sessions", headers=w.h("member_a", "ws-a"))
        assert [x["id"] for x in r.json()] == [mine]
        assert theirs not in r.text and "prompt of editor_a" not in r.text


@pytest.mark.parametrize("who", ["admin_a", "owner_a", "gadmin"])
async def test_a_workspace_admin_lists_every_session_of_the_workspace(tmp_path, monkeypatch, runner, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        a = await _session(w, "member_a")
        b = await _session(w, "editor_a", status="done")
        r = await w.client.get("/api/agent-sessions", headers=w.h(who, "ws-a"))
        assert {x["id"] for x in r.json()} == {a, b}


# ─── attachments: content, not only the name ────────────────────────


@pytest.mark.parametrize("name, data", [
    ("shot.png", b"this is not a picture"),
    ("shot.jpg", b"<html>not a picture</html>"),
    ("shot.gif", b""),
    ("shot.webp", b"RIFF\x00\x00\x00\x00WAVE"),
    ("log.txt", b"\xff\xfe\x00l\x00o\x00g"),
    ("data.csv", b"a,b\n\xc3\x28,1\n"),
    ("data.json", b'{"a": 1}\x00\x00'),
])
async def test_an_attachment_must_be_what_its_name_says(tmp_path, monkeypatch, runner, name, data):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        h = w.h("editor_a", "ws-a")
        r = await w.client.post(f"/api/agent-sessions/{sid}/attachments",
                                files=_file(name, data), headers=h)
        assert r.status_code == 415, r.text
        assert list(runner["root"].rglob("*")) == [] and runner["turn"] == []


@pytest.mark.parametrize("name, data", [
    ("shot.png", PNG),
    ("shot.jpeg", b"\xff\xd8\xff\xe0" + b"\x00" * 8),
    ("shot.gif", b"GIF89a" + b"\x00" * 8),
    ("shot.webp", b"RIFF\x24\x00\x00\x00WEBPVP8 "),
    ("log.txt", "журнал: помилка\n".encode()),
    ("empty.log", b""),
])
async def test_an_honest_attachment_is_stored(tmp_path, monkeypatch, runner, name, data):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        r = await w.client.post(f"/api/agent-sessions/{sid}/attachments",
                                files=_file(name, data), headers=w.h("editor_a", "ws-a"))
        assert r.status_code == 201, r.text
        assert (runner["root"] / "_attachments" / name).read_bytes() == data


async def test_a_staged_attachment_is_checked_the_same_way(tmp_path, monkeypatch, runner):
    import src.agent.workspace as ws_mod

    monkeypatch.setattr(ws_mod, "staging_root", lambda sid: tmp_path / "staging" / sid)
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        h = w.h("editor_a", "ws-a")
        url = "/api/agent-sessions/staged-attachments"
        bad = await w.client.post(url, files=_file("shot.png", b"not a picture"), headers=h)
        assert bad.status_code == 415, bad.text
        assert not (tmp_path / "staging").exists()
        good = await w.client.post(url, files=_file("shot.png", PNG), headers=h)
        assert good.status_code == 201, good.text


# ─── a failed store names no path ────────────────────────────────────


async def test_a_failed_store_says_nothing_about_the_disk(tmp_path, monkeypatch, runner):
    import src.agent.runner as runner_mod

    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")  # `_attachments` cannot be created under a file
    monkeypatch.setattr(runner_mod, "session_root", lambda sid: blocker)
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        sid = await _session(w, "editor_a")
        r = await w.client.post(f"/api/agent-sessions/{sid}/attachments",
                                files=_file("a.txt", b"x"), headers=w.h("editor_a", "ws-a"))
        assert r.status_code == 500
        assert r.json()["detail"] == "Could not store the attachment."
        assert str(tmp_path) not in r.text and "Errno" not in r.text
