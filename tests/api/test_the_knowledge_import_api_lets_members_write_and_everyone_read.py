"""`/api/kb`: who may import cards, who may read them, and what a reader gets.

A viewer reads the knowledge base and never changes it; a member imports; a
repository of another workspace is 404 — for the cards and for the
configuration they are checked against.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from tests.api.rbac_world import A_REPO, A_REPO_FULL, B_REPO, world
from tests.kb.conftest import VEC, card

pytestmark = pytest.mark.asyncio


def _extra():
    from src.api.routers import kb

    return (kb.router,)


@pytest.fixture(autouse=True)
def _vault_and_vectors(tmp_path, monkeypatch):
    """The vault in tmp, an in-memory Qdrant, a free embedder, and the access
    resolver reading the world's database (no rules: members read everything)."""
    from qdrant_client import QdrantClient
    from sqlalchemy import create_engine, event

    from src.access import resolver
    from src.llm import completion
    from tests.api.rbac_world import _sqlite_booleans

    engine = create_engine(f"sqlite:///{tmp_path / 'celmis.db'}")
    event.listen(engine, "connect", _sqlite_booleans)
    monkeypatch.setattr(resolver, "_ENGINE", engine)

    monkeypatch.setenv("VAULT_DIR", str(tmp_path / "vault_of_this_test"))
    client = QdrantClient(":memory:")
    monkeypatch.setattr("src.retrieval.tier1_vault._build_qdrant_client", lambda settings: client)
    monkeypatch.setattr(completion, "embed", lambda *a, **k: list(VEC), raising=False)
    monkeypatch.setattr(completion, "embed_batch", lambda texts, *a, **k: [list(VEC) for _ in texts],
                        raising=False)


def _zip(**files: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


CARDS = _zip(**{"sales/reserve.md": card(id="proc-reserve", status="verified", objects="Документ.Заказ",
                                         extra="domain: sales", body="# Резерв\n\nДив. [[proc-ship]].\n"),
                "sales/ship.md": card(id="proc-ship", body="# Відвантаження\n\nЧернетка.\n")})


async def _readers(w) -> None:
    """A team holding the member and the viewer, with code access to A_REPO: the
    role, not a missing rule, is what decides who may import."""
    from src.db.models import RepoAccessRule, Team, TeamMember

    async with w.factory() as s:
        s.add(Team(id="team-kb", name="kb readers", workspace_id=w.ws["ws-a"]))
        for who in ("member_a", "viewer_a"):
            s.add(TeamMember(team_id="team-kb", user_id=w.uid(who)))
        s.add(RepoAccessRule(id="rule-kb", workspace_id=w.ws["ws-a"], team_id="team-kb",
                             repo_slug=A_REPO, visibility="code", deny_globs=[]))
        await s.commit()


async def _upload(w, who: str, slug: str = A_REPO, **form):
    return await w.client.post(f"/api/kb/{slug}/import", headers=w.h(who, "ws-a"),
                               files=[("files", ("cards.zip", CARDS, "application/zip"))], data=form)


async def test_a_viewer_reads_but_cannot_import_and_a_member_can(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        await _readers(w)
        refused = await _upload(w, "viewer_a")
        done = await _upload(w, "member_a")
        listed = await w.client.get(f"/api/kb/{A_REPO}", headers=w.h("viewer_a", "ws-a"))
        removed_by_viewer = await w.client.delete(f"/api/kb/{A_REPO}", headers=w.h("viewer_a", "ws-a"))
    assert refused.status_code == 403, refused.text
    assert done.status_code == 200, done.text
    assert sorted(done.json()["created"]) == ["kb/sales/reserve.md", "kb/sales/ship.md"]
    assert listed.status_code == 200
    notes = {n["path"]: n for n in listed.json()["notes"]}
    # its file asks for verified; only a person in Celmis can give it
    assert notes["kb/sales/reserve.md"]["status"] == "draft"
    assert notes["kb/sales/ship.md"]["status"] == "draft"
    assert removed_by_viewer.status_code == 403


async def test_another_workspaces_repository_is_404_as_target_and_as_configuration(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        foreign_target = await _upload(w, "admin_a", slug=B_REPO)
        foreign_config = await _upload(w, "admin_a", code_repo=B_REPO)
        foreign_read = await w.client.get(f"/api/kb/{B_REPO}", headers=w.h("admin_a", "ws-a"))
    assert foreign_target.status_code == 404, foreign_target.text
    assert foreign_config.status_code == 404, foreign_config.text
    assert foreign_read.status_code == 404


async def test_filters_one_card_with_its_links_and_the_change_log(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        await _readers(w)
        assert (await _upload(w, "member_a")).status_code == 200
        h = w.h("viewer_a", "ws-a")
        by_object = await w.client.get(f"/api/kb/{A_REPO}", params={"object": "Document.Заказ"}, headers=h)
        by_where = await w.client.get(f"/api/kb/{A_REPO}", params={"where": "domain=sales"}, headers=h)
        note = await w.client.get(f"/api/kb/{A_REPO}/note", params={"path": "kb/sales/ship.md"}, headers=h)
        graph = await w.client.get(f"/api/kb/{A_REPO}/graph", headers=h)
        log = await w.client.get(f"/api/kb/{A_REPO}/changes", params={"since": "1d"}, headers=h)
        escape = await w.client.get(f"/api/kb/{A_REPO}/note", params={"path": "../x.md"}, headers=h)
    assert [n["path"] for n in by_object.json()["notes"]] == ["kb/sales/reserve.md"]
    assert [n["path"] for n in by_where.json()["notes"]] == ["kb/sales/reserve.md"]
    body = note.json()
    assert body["kb"]["id"] == "proc-ship"
    assert [b["path"] for b in body["links"]["back"]] == ["kb/sales/reserve.md"]
    edges = graph.json()["edges"]
    assert {"source": "kb/sales/reserve.md", "target": "kb/sales/ship.md", "kind": "link"} in edges \
        or any(e["source"] == "kb/sales/reserve.md" and e["target"] == "kb/sales/ship.md" for e in edges)
    assert {e["path"] for e in log.json()["changes"]} == {"kb/sales/reserve.md", "kb/sales/ship.md"}
    assert escape.status_code == 404


async def test_an_upload_adds_cards_and_removes_others_only_when_asked(tmp_path, monkeypatch):
    """Dropping one card used to remove every other imported card: the form
    defaulted to "the upload is the whole knowledge base"."""
    one = _zip(**{"sales/extra.md": card(id="proc-extra", body="# Додаткова\n\nЩе одна.\n")})

    async def drop(w, **form):
        return await w.client.post(f"/api/kb/{A_REPO}/import", headers=w.h("member_a", "ws-a"),
                                   files=[("files", ("one.zip", one, "application/zip"))], data=form)

    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        await _readers(w)
        assert (await _upload(w, "member_a")).status_code == 200
        added = await drop(w)
        snapshot = await drop(w, replace="true")
    assert added.status_code == 200 and added.json()["created"] == ["kb/sales/extra.md"]
    assert added.json()["deleted"] == []
    assert sorted(snapshot.json()["deleted"]) == ["kb/sales/reserve.md", "kb/sales/ship.md"]


async def _note(w, who: str, path: str) -> dict:
    r = await w.client.get(f"/api/kb/{A_REPO}/note", params={"path": path}, headers=w.h(who, "ws-a"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_only_an_editor_or_higher_verifies_a_card_and_only_the_text_they_read(tmp_path, monkeypatch):
    """A member imports (and an agent with a token can) but cannot verify; an
    editor verifies the text they opened; a stale sha is a 409, not a silent
    verification of text nobody read."""
    path = "kb/sales/reserve.md"
    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        await _readers(w)
        from src.db.models import TeamMember

        async with w.factory() as s:
            s.add(TeamMember(team_id="team-kb", user_id=w.uid("editor_a")))
            await s.commit()
        assert (await _upload(w, "member_a")).status_code == 200
        sha = (await _note(w, "editor_a", path))["kb"]["sha"]
        url = f"/api/kb/{A_REPO}/review"
        by_member = await w.client.post(url, headers=w.h("member_a", "ws-a"),
                                        json={"path": path, "sha": sha})
        stale = await w.client.post(url, headers=w.h("editor_a", "ws-a"),
                                    json={"path": path, "sha": "0" * 20})
        outside = await w.client.post(url, headers=w.h("editor_a", "ws-a"),
                                      json={"path": "../secrets.md", "sha": sha})
        foreign = await w.client.post(f"/api/kb/{B_REPO}/review", headers=w.h("editor_a", "ws-a"),
                                      json={"path": path, "sha": sha})
        done = await w.client.post(url, headers=w.h("editor_a", "ws-a"), json={"path": path, "sha": sha})
        after = await _note(w, "viewer_a", path)
        listed = await w.client.get(f"/api/kb/{A_REPO}", headers=w.h("viewer_a", "ws-a"))
        back = await w.client.post(url, headers=w.h("admin_a", "ws-a"),
                                   json={"path": path, "verified": False})
        again = await _note(w, "viewer_a", path)
    assert by_member.status_code == 403, by_member.text
    assert stale.status_code == 409, stale.text
    assert outside.status_code == 400, outside.text
    assert foreign.status_code == 404, foreign.text
    assert done.status_code == 200, done.text
    assert after["status"] == "verified" and after["kb"]["verified_by"] == "editor-a@acme-corp.io"
    notes = {n["path"]: n for n in listed.json()["notes"]}
    assert notes[path]["status"] == "verified"
    assert back.status_code == 200, back.text
    assert again["status"] == "draft" and again["kb"]["claimed_status"] == "verified"


async def test_an_agent_with_a_token_imports_the_folder_through_the_same_gates(tmp_path, monkeypatch):
    """`import_repo_docs` (MCP, `write:repos`) runs the route's own function:
    a member may, a viewer may not, and a repository outside the token's list
    or the workspace is unknown. It never verifies anything."""
    from src.automation.actions import ActionError, Actor
    from src.automation.actions_kb import import_repo_docs
    from src.kb import store

    calls: list[tuple[str, dict]] = []

    def fake(slug, **kw):
        calls.append((slug, kw))
        return store.ImportReport(repo=slug)

    monkeypatch.setattr(store, "import_from_checkout", fake)
    async with world(tmp_path, monkeypatch, extra_routers=_extra()) as w:
        await _readers(w)

        def actor(who, token_filter=None):
            return Actor(user_id=w.uid(who), email=f"{who}@acme-corp.io", workspace_id=w.ws["ws-a"],
                         label="mcp", token_filter=token_filter)

        done = await import_repo_docs(actor("member_a"), None, repo=A_REPO_FULL)
        with pytest.raises(ActionError, match="viewers read only"):
            await import_repo_docs(actor("viewer_a"), None, repo=A_REPO)
        with pytest.raises(ActionError, match="Not registered"):
            await import_repo_docs(actor("member_a", ("other/*",)), None, repo=A_REPO)
        with pytest.raises(ActionError, match="Not registered"):
            await import_repo_docs(actor("member_a"), None, repo=B_REPO)
    assert done["repo"] == A_REPO and done["prefix"] == "docs/kb" and done["follow"] is True
    assert len(calls) == 1 and calls[0][0] == A_REPO
    assert calls[0][1]["prefix"] == "docs/kb" and calls[0][1]["follow"] is True


def test_the_import_tool_needs_a_write_token_and_no_tool_verifies_a_card():
    from pathlib import Path

    from src.mcp_server import http_app

    assert http_app._TOOL_SCOPES["import_repo_docs"] == "write:repos"
    root = Path(__file__).resolve().parents[2] / "src" / "mcp_server"
    for module in root.rglob("*.py"):
        text = module.read_text(encoding="utf-8")
        assert "set_review" not in text and "/review\"" not in text, module
