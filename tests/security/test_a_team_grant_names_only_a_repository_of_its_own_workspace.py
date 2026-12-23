"""A team grant is looked up by slug across every workspace.

The bulk route `POST /teams/{id}/repos` stores a grant only on a repository of
the workspace. The single route `PUT /teams/{id}/repos/{slug}` stored any
string, and `enforce_repo_permission` (a review trigger, apply-fix, memories,
rules) never asked whose repository the slug was. So an administrator of one
workspace granted their own team "review" on another tenant's repository and
ran reviews that loaded that tenant's policy, rules and memories.

The world (tests/api/rbac_world.py) is multi_tenant: A_REPO is A's, B_REPO is
B's, and team_a is A's team.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO, A_REPO_FULL, B_REPO, B_REPO_FULL


def _grants(sw, team: str) -> set[str]:
    from src.db.models import RepoTeamAccess

    with Session(sw.engine) as s:
        return set(s.scalars(select(RepoTeamAccess.repo_slug)
                             .where(RepoTeamAccess.team_id == team)).all())


@pytest.mark.parametrize("target", [B_REPO, B_REPO_FULL, "github_nobody-nothing"])
async def test_a_grant_on_another_workspaces_repository_is_refused(sw, target) -> None:
    team = sw.ids["team_a"]
    r = await sw.client.put(f"/api/teams/{team}/repos/{target}", json={"permission": "review"},
                            headers=sw.h("admin_a", "ws-a"))
    assert r.status_code == 400, r.text
    assert target not in _grants(sw, team)


async def test_a_grant_on_its_own_repository_is_stored_under_the_indexed_slug(sw) -> None:
    team = sw.ids["team_a"]
    r = await sw.client.put(f"/api/teams/{team}/repos/{A_REPO_FULL}", json={"permission": "read"},
                            headers=sw.h("admin_a", "ws-a"))
    assert r.status_code == 200, r.text
    assert r.json()["repo_slug"] == A_REPO
    assert A_REPO_FULL not in _grants(sw, team)


async def test_a_grant_stored_before_the_check_opens_nothing_elsewhere(sw) -> None:
    """A row written by the old route is inert: the check asks whose repository it is."""
    from src.api.deps import enforce_repo_permission
    from src.db.models import RepoTeamAccess
    from tests.api.sharing_world import WS_A

    with Session(sw.engine) as s:
        s.add(RepoTeamAccess(repo_slug=B_REPO_FULL, team_id=sw.ids["team_a"], permission="admin"))
        s.commit()
    with pytest.raises(HTTPException) as refused:
        await enforce_repo_permission(B_REPO_FULL, sw.users["editor_a"], "review", WS_A)
    assert refused.value.status_code == 404
