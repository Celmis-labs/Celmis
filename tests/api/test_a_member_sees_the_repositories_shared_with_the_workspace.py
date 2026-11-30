"""`GET /api/sharing/received`: every member of the workspace a repository is shared
WITH sees it in the list, with the owner's name and when the share ends. The list
is about the caller only: a share that switches the caller off, a share that has
ended, and a share for another workspace are not in it. What the owner hides is
a count, never the patterns.

World: `tests/api/sharing_world.py` (B gives A one repository).
"""

from __future__ import annotations

import pytest

from tests.api.sharing_world import B_REPO, B_REPO_FULL, add_share

URL = "/api/sharing/received"


@pytest.mark.parametrize("who", ["owner_a", "admin_a", "member_a", "viewer_a"])
async def test_every_member_of_the_receiving_workspace_sees_the_share(sw, who):
    share_id = add_share(sw, deny=["secrets/**", "*.pem"], ask=True, people=1)
    r = await sw.client.get(URL, headers=sw.h(who, "ws-a"))
    assert r.status_code == 200, r.text
    [row] = r.json()
    assert row["share_id"] == share_id
    assert row["slug"] == B_REPO and row["full_name"] == B_REPO_FULL
    assert row["owner_name"]
    assert row["allow_ask"] is True
    assert row["deny_count"] == 2
    assert "deny_globs" not in row and "people" not in row


async def test_the_owners_side_does_not_see_its_own_share_as_received(sw):
    add_share(sw)
    r = await sw.client.get(URL, headers=sw.h("member_b", "ws-b"))
    assert r.status_code == 200
    assert r.json() == []


async def test_a_person_the_owner_switched_off_does_not_see_it(sw):
    add_share(sw, blocked=[sw.uid("member_a")])
    r = await sw.client.get(URL, headers=sw.h("member_a", "ws-a"))
    assert r.status_code == 200
    assert r.json() == []


@pytest.mark.parametrize("kw", [{"revoked": True}, {"days": -1}])
async def test_an_ended_share_is_not_listed(sw, kw):
    add_share(sw, **kw)
    r = await sw.client.get(URL, headers=sw.h("member_a", "ws-a"))
    assert r.status_code == 200
    assert r.json() == []


async def test_a_person_in_no_workspace_gets_nothing(sw):
    add_share(sw)
    r = await sw.client.get(URL, headers=sw.h("loner", "ws-a"))
    assert r.status_code in (200, 403, 404)
    if r.status_code == 200:
        assert r.json() == []
