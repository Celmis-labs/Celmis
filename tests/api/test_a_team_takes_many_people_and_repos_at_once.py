"""A team takes several people, and several repositories, in one step.

The Teams page added one person and one repository per click. A workspace with
forty repositories took forty clicks to open them to a team, and a loop of
forty requests from the browser can stop half way (the API rate limit). So
`POST /api/teams/{id}/members` and `POST /api/teams/{id}/repos` take a list and
write it in one transaction.

The rules stay the ones of the single routes: only members of THIS workspace
join its teams, and only THIS workspace's repositories are granted. A
repository that another workspace shares is open to every member through the
share; a grant on it would change nothing, so it is refused like a repository
that does not exist. One bad entry writes nothing.
"""

from __future__ import annotations

import pytest

from tests.api.rbac_world import A_REPO, A_REPO_FULL, B_REPO, B_REPO_FULL, world

pytestmark = pytest.mark.asyncio


def _members(w) -> str:
    return f"/api/teams/{w.ids['team_a']}/members"


def _repos(w) -> str:
    return f"/api/teams/{w.ids['team_a']}/repos"


async def _team_members(w) -> dict[str, str]:
    r = await w.client.get(_members(w), headers=w.h("admin_a"))
    assert r.status_code == 200, r.text
    return {m["user_id"]: m["role"] for m in r.json()}


async def _team_repos(w) -> dict[str, str]:
    r = await w.client.get(_repos(w), headers=w.h("admin_a"))
    assert r.status_code == 200, r.text
    return {g["repo_slug"]: g["permission"] for g in r.json()}


# ─── people ──────────────────────────────────────────────────────────


async def test_several_members_join_with_one_role(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(
            _members(w),
            json={"users": [w.uid("member_a"), "VIEWER-A@acme-corp.io"], "role": "reviewer"},
            headers=w.h("admin_a"))
        assert r.status_code == 200, r.text
        assert {m["user_id"] for m in r.json()} == {w.uid("member_a"), w.uid("viewer_a")}
        got = await _team_members(w)
        assert got[w.uid("member_a")] == got[w.uid("viewer_a")] == "reviewer"


async def test_a_repeated_person_is_added_once(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(
            _members(w),
            json={"users": [w.uid("viewer_a"), "viewer-a@acme-corp.io"], "role": "member"},
            headers=w.h("admin_a"))
        assert r.status_code == 200, r.text
        assert [m["user_id"] for m in r.json()] == [w.uid("viewer_a")]


async def test_one_stranger_adds_nobody(tmp_path, monkeypatch):
    """member_b has an account, in B. The whole request fails and the member
    of A in the same list is not added either."""
    async with world(tmp_path, monkeypatch) as w:
        before = await _team_members(w)
        r = await w.client.post(
            _members(w), json={"users": [w.uid("viewer_a"), "member-b@acme-corp.io"]},
            headers=w.h("admin_a"))
        assert r.status_code == 404, r.text
        assert await _team_members(w) == before


async def test_an_unknown_role_adds_nobody(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        before = await _team_members(w)
        r = await w.client.post(_members(w), json={"users": [w.uid("viewer_a")], "role": "god"},
                                headers=w.h("admin_a"))
        assert r.status_code == 400, r.text
        assert await _team_members(w) == before


async def test_an_empty_list_is_refused(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_members(w), json={"users": []}, headers=w.h("admin_a"))
        assert r.status_code == 422, r.text


async def test_a_member_cannot_add_people(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_members(w), json={"users": [w.uid("viewer_a")]},
                                headers=w.h("member_a"))
        assert r.status_code == 403, r.text


async def test_another_workspaces_admin_cannot_add_people_to_this_team(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_members(w), json={"users": [w.uid("member_b")]},
                                headers=w.h("admin_b"))
        assert r.status_code in (403, 404), r.text
        assert w.uid("member_b") not in await _team_members(w)


# ─── repositories ────────────────────────────────────────────────────


async def test_repositories_are_granted_under_the_indexed_slug(tmp_path, monkeypatch):
    """`owner/name` is accepted, and the grant is stored under the slug that
    every enforcement point looks up."""
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_repos(w), json={"repos": [A_REPO_FULL, A_REPO], "permission": "read"},
                                headers=w.h("admin_a"))
        assert r.status_code == 200, r.text
        assert r.json() == [{"repo_slug": A_REPO, "permission": "read"}]
        assert (await _team_repos(w))[A_REPO] == "read"


async def test_another_workspaces_repository_grants_nothing(tmp_path, monkeypatch):
    """B's repository, by either spelling, reads like one that does not exist,
    and the request does not grant A's repository in the same list either."""
    async with world(tmp_path, monkeypatch) as w:
        await w.client.delete(f"{_repos(w)}/{A_REPO}", headers=w.h("admin_a"))
        for foreign in (B_REPO, B_REPO_FULL, "nobody/nothing"):
            r = await w.client.post(_repos(w), json={"repos": [A_REPO, foreign]},
                                    headers=w.h("admin_a"))
            assert r.status_code == 400, r.text
            assert "shares" in r.json()["detail"]
        assert A_REPO not in await _team_repos(w)


async def test_a_bad_permission_grants_nothing(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        await w.client.delete(f"{_repos(w)}/{A_REPO}", headers=w.h("admin_a"))
        r = await w.client.post(_repos(w), json={"repos": [A_REPO], "permission": "owner"},
                                headers=w.h("admin_a"))
        assert r.status_code == 400, r.text
        assert A_REPO not in await _team_repos(w)


async def test_a_member_cannot_grant_repositories(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_repos(w), json={"repos": [A_REPO], "permission": "admin"},
                                headers=w.h("member_a"))
        assert r.status_code == 403, r.text


async def test_another_workspaces_admin_cannot_grant_on_this_team(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        r = await w.client.post(_repos(w), json={"repos": [B_REPO], "permission": "admin"},
                                headers=w.h("admin_b"))
        assert r.status_code in (403, 404), r.text
        assert B_REPO not in await _team_repos(w)
