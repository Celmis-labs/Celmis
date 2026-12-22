# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A member, an editor or an admin of the workspace without the factory grant
gets 403 from every factory route that does something: creating a task,
starting one (taking a tracker task), approving a plan, registering a runner,
and a runner of theirs claiming work (release test plan §4, Access).

The licence grants ``factory``; only the grant is missing. The workspace's
owner has access by role, so the same calls by the owner are not 403.
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from src.factory.protocol import RegisterIn
from tests.api.rbac_world import A_REPO
from tests.ee.factory_runner_support import WS_A, claim, register, runner_world

API = "/api/factory"
#: A task id that names no task: the access check answers before any lookup.
TASK = "a0000000-0000-4000-8000-0000000000aa"
SHA = "a" * 64
PEOPLE = ["member_a", "editor_a", "admin_a"]


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


async def _create(w, who):
    return await w.client.post(f"{API}/tasks", headers=w.h(who, "ws-a"),
                               json={"title": "Add a retry", "repo_slugs": [A_REPO]})


async def _start(w, who):
    return await w.client.post(f"{API}/tasks/{TASK}/accept", headers=w.h(who, "ws-a"),
                               json={"sha256": SHA})


async def _approve_plan(w, who):
    return await w.client.post(f"{API}/tasks/{TASK}/plan/approve", headers=w.h(who, "ws-a"),
                               json={"sha256": SHA})


async def _start_on_my_machine(w, who):
    return await w.client.post(f"{API}/tasks/{TASK}/placement", headers=w.h(who, "ws-a"),
                               json={"placement": "local"})


async def _register(w, who):
    return await register(w, who)


async def _claim(w, who):
    """A runner of the person's that is still live (made the way registration
    makes one) while they hold no grant: what answers is the claim's own
    access check, not the runner token's."""
    from src.ee.factory.runner_service import register_local_runner

    with Session(w.engine) as s:
        out = register_local_runner(
            s, user=w.users[who], workspace_id=WS_A,
            payload=RegisterIn(name=f"{who}-laptop", engines=[{"name": "claude-code"}]),
            repo_slugs=[A_REPO])
        s.commit()
    return await claim(w, out.token)


ROUTES = {"create task": _create, "start": _start, "approve plan": _approve_plan,
          "register runner": _register, "claim": _claim,
          "start on my machine": _start_on_my_machine}


@pytest.mark.parametrize("route", sorted(ROUTES))
@pytest.mark.parametrize("who", PEOPLE)
async def test_without_the_grant_the_route_is_403(fw, who, route):
    r = await ROUTES[route](fw, who)
    assert r.status_code == 403, (who, route, r.status_code, r.text)
    assert "access" in r.json()["detail"].lower(), r.text


@pytest.mark.parametrize("route", ["create task", "register runner"])
async def test_the_owner_is_not_refused_by_the_same_check(fw, route):
    r = await ROUTES[route](fw, "owner_a")
    assert r.status_code != 403, (route, r.text)
