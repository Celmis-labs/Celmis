"""Following a GitLab project from an uploaded repository, over HTTP.

The superadmin alone sets, checks and removes it; a repository that is not an
upload has nothing to follow; setting it checks the project and the branch at
once and queues the first update.
"""

from __future__ import annotations

import pytest

from tests.api.rbac_world import A_REPO
from tests.api.test_a_new_version_of_an_uploaded_repository_over_http import vw  # noqa: F401
from tests.repos.test_an_upload_follows_a_gitlab_project import CRED, HEAD1, PROJECT, GitLab

DENIED = ["gadmin", "owner_a", "admin_a", "member_a", "loner"]


@pytest.fixture
def gl(monkeypatch):
    from src.sync import gitlab_instance as gi

    server = GitLab()
    monkeypatch.setattr(gi, "_resolve", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("src.http.build_client", server.build_client)
    monkeypatch.setattr("src.credentials.resolve_git_credential", lambda *a, **kw: CRED)
    return server


async def test_the_superadmin_follows_checks_and_stops(vw, gl):  # noqa: F811
    url = "/api/repos/upload-shop/follow"
    r = await vw.client.get(url, headers=vw.h("su", "ws-a"))
    assert r.status_code == 200 and r.json()["following"] is False

    r = await vw.client.put(url, headers=vw.h("su", "ws-a"),
                            json={"project": "https://git.example.com/grp/erp.git"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["following"] and body["project"] == PROJECT and body["state"] == "queued"
    assert body["head"] == HEAD1 and body["web_url"].endswith("/grp/erp")
    assert [j["kind"] for j in vw.jobs][-1] == "upload_follow"

    r = await vw.client.post(f"{url}/check", headers=vw.h("su", "ws-a"))
    assert r.status_code == 200 and r.json()["state"] == "queued"

    r = await vw.client.delete(url, headers=vw.h("su", "ws-a"))
    assert r.status_code == 204
    assert (await vw.client.get(url, headers=vw.h("su", "ws-a"))).json()["following"] is False
    r = await vw.client.post(f"{url}/check", headers=vw.h("su", "ws-a"))
    assert r.status_code == 404


async def test_a_wrong_project_or_branch_is_refused_before_anything_is_saved(vw, gl):  # noqa: F811
    url = "/api/repos/upload-shop/follow"
    for body in ({"project": "erp"}, {"project": "https://elsewhere.example/grp/erp"},
                 {"project": "grp/missing"}, {"project": PROJECT, "branch": "nope"},
                 {"project": PROJECT, "path": "../x"}):
        r = await vw.client.put(url, headers=vw.h("su", "ws-a"), json=body)
        assert r.status_code == 422, (body, r.text)
    assert (await vw.client.get(url, headers=vw.h("su", "ws-a"))).json()["following"] is False


async def test_without_a_gitlab_connection_nothing_is_saved(vw, gl, monkeypatch):  # noqa: F811
    monkeypatch.setattr("src.credentials.resolve_git_credential", lambda *a, **kw: None)
    r = await vw.client.put("/api/repos/upload-shop/follow", headers=vw.h("su", "ws-a"),
                            json={"project": PROJECT})
    assert r.status_code == 400 and "GitLab" in r.json()["detail"]


@pytest.mark.parametrize("who", DENIED)
async def test_nobody_else_may_see_or_set_it(vw, gl, who):  # noqa: F811
    url = "/api/repos/upload-shop/follow"
    assert (await vw.client.get(url, headers=vw.h(who, "ws-a"))).status_code in (403, 404)
    r = await vw.client.put(url, headers=vw.h(who, "ws-a"), json={"project": PROJECT})
    assert r.status_code in (403, 404)
    assert (await vw.client.delete(url, headers=vw.h(who, "ws-a"))).status_code in (403, 404)


async def test_a_repository_that_is_not_an_upload_follows_nothing(vw, gl):  # noqa: F811
    r = await vw.client.put(f"/api/repos/{A_REPO}/follow", headers=vw.h("su", "ws-a"),
                            json={"project": PROJECT})
    assert r.status_code == 404
