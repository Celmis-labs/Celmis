"""A database error never reaches the caller, and a team name is the workspace's own.

`POST /api/teams`, `PUT /api/access/rules` and `POST /api/workspaces` answered
a failed write with `str(exc)`: the SQL, its parameters and the clashing key.
Because `teams.name` was unique over ALL workspaces, creating a team named
after one in somebody else's workspace answered "Key (name)=(...) already
exists", which told the caller that another tenant has a team of that name.
"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.api.rbac_world import world

pytestmark = pytest.mark.asyncio

SQL_MARKERS = ("INSERT", "UPDATE", "SQL", "Key (", "violates", "unique", "constraint", "parameters")


def _clean(text: str) -> None:
    for marker in SQL_MARKERS:
        assert marker.lower() not in text.lower(), f"{marker!r} in {text!r}"


async def test_a_team_name_taken_in_the_same_workspace_is_a_fixed_conflict(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post("/api/teams", json={"name": "alpha-team"}, headers=w.h("admin_a"))
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == "A team with that name already exists in this workspace."
        _clean(r.text)


async def test_a_name_used_in_another_workspace_is_free_and_says_nothing(tmp_path, monkeypatch):
    """B has a team called `team <marker>`; naming one of A's teams the same must
    just work, and must not reveal that B has it."""
    async with world(tmp_path, monkeypatch) as w:
        b_team = (await w.scalar(__import__("src.db.models", fromlist=["Team"]).Team,
                                 w.ids["team_b"])).name
        r = await w.client.post("/api/teams", json={"name": b_team}, headers=w.h("admin_a"))
        assert r.status_code == 201, r.text
        # And B's admin can still have theirs: the same name exists in two workspaces.
        again = await w.client.post("/api/teams", json={"name": "alpha-team"},
                                    headers=w.h("admin_b"))
        assert again.status_code == 201, again.text


def _failing_commit(monkeypatch, exc: Exception) -> None:
    async def commit(self):
        raise exc

    monkeypatch.setattr(AsyncSession, "commit", commit)
    monkeypatch.setattr(AsyncSession, "flush", commit)


def _integrity() -> IntegrityError:
    return IntegrityError("INSERT INTO teams (id, name) VALUES (%s, %s)",
                          {"name": "SECRET-PARAM"}, Exception("duplicate key value violates "
                                                              "unique constraint \"uq_teams\""))


async def test_a_database_error_on_team_create_is_not_echoed(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        _failing_commit(monkeypatch, RuntimeError("could not connect to server at 10.0.0.5"))
        r = await w.client.post("/api/teams", json={"name": "fresh"}, headers=w.h("admin_a"))
        assert r.status_code == 400
        assert r.json()["detail"] == "Could not create the team."
        assert "10.0.0.5" not in r.text


async def test_an_integrity_error_on_an_access_rule_is_not_echoed(tmp_path, monkeypatch):
    import src.api.routers.access as access

    async with world(tmp_path, monkeypatch, extra_routers=(access.router,)) as w:
        monkeypatch.setattr(access, "_registry_slug", lambda value, ws: value)
        _failing_commit(monkeypatch, _integrity())
        r = await w.client.put(
            "/api/access/rules",
            json={"team_id": w.ids["team_a"], "repo_slug": "github_aco-app",
                  "visibility": "code"},
            headers=w.h("admin_a"))
        assert r.status_code == 409, r.text
        assert "SECRET-PARAM" not in r.text
        _clean(r.text)


async def test_any_other_error_on_an_access_rule_is_not_echoed(tmp_path, monkeypatch):
    import src.api.routers.access as access

    async with world(tmp_path, monkeypatch, extra_routers=(access.router,)) as w:
        monkeypatch.setattr(access, "_registry_slug", lambda value, ws: value)
        _failing_commit(monkeypatch, RuntimeError("/var/lib/postgresql/secret-path exploded"))
        r = await w.client.put(
            "/api/access/rules",
            json={"team_id": w.ids["team_a"], "repo_slug": "github_aco-app"},
            headers=w.h("admin_a"))
        assert r.status_code == 400
        assert r.json()["detail"] == "Could not save the rule."
        assert "postgresql" not in r.text


async def test_an_integrity_error_on_workspace_create_is_not_echoed(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        _failing_commit(monkeypatch, _integrity())
        r = await w.client.post("/api/workspaces", json={"name": "New", "slug": "new-one"},
                                headers=w.h("su"))
        # 400, as before: a taken slug has always been a 400 (see
        # tests/security/test_no_takeover_through_membership.py).
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == "A workspace with that name or slug already exists."
        assert "SECRET-PARAM" not in r.text
        _clean(r.text)


async def test_the_engines_hide_parameters():
    """So an exception's text, wherever it ends up, does not hold the bound values."""
    import inspect

    import src.db.session as session
    import src.llm.budget as budget

    assert "hide_parameters=True" in inspect.getsource(session.init_engine)
    assert "hide_parameters=True" in inspect.getsource(budget._engine)
