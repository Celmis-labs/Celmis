"""A new webhook secret stops every real delivery from verifying until the
provider is updated, and whoever holds it can sign events the workspace will
act on. Only an owner/admin of the workspace may generate one — as for the
per-repository webhook routes next to it."""

from __future__ import annotations

import pytest

from tests.api.rbac_world import world


def _router():
    from src.api.routers import webhooks

    return webhooks.router


@pytest.fixture
def saved(monkeypatch) -> list:
    from src.api.routers import webhooks

    rows: list = []
    monkeypatch.setattr(webhooks, "save_webhook_secret",
                        lambda provider, ws, secret: rows.append((provider, ws, secret)))
    return rows


@pytest.mark.parametrize("who", ["member_a", "viewer_a", "editor_a"])
@pytest.mark.parametrize("provider", ["github", "gitlab", "bitbucket"])
async def test_a_member_cannot_rotate_the_secret(tmp_path, monkeypatch, saved, who, provider):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        r = await w.client.post(f"/api/webhooks/{provider}/secret", headers=w.h(who, "ws-a"))
        assert r.status_code == 403, r.text
        assert saved == []
        assert "secret" not in r.json()


@pytest.mark.parametrize("who", ["admin_a", "owner_a", "gadmin"])
async def test_an_admin_rotates_the_secret_of_their_workspace(tmp_path, monkeypatch, saved, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        r = await w.client.post("/api/webhooks/github/secret", headers=w.h(who, "ws-a"))
        assert r.status_code == 200, r.text
        assert saved == [("github", w.ws["ws-a"], r.json()["secret"])]


async def test_an_admin_of_another_workspace_rotates_only_their_own(tmp_path, monkeypatch, saved):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        # X-Workspace is honoured only with membership: they land in their own.
        r = await w.client.post("/api/webhooks/github/secret", headers=w.h("admin_b", "ws-a"))
        assert r.status_code == 200, r.text
        assert [row[1] for row in saved] == [w.ws["ws-b"]]
