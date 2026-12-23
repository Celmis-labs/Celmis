"""Every account owns a workspace, so "a workspace administrator" is anybody.

`POST /oauth/clients` stored its redirect URIs verbatim, and the consent page
called any client with a registrant "registered by an administrator", which
drops its "this app registered itself" warning. So a stranger registered
`https://attacker.example/cb`, which the anonymous endpoint refuses, sent the
authorize link to somebody in another workspace, and that person was asked to
Allow with no warning. The code went to the stranger's host.

In the `world` below, ann owns ws-a and is a member of ws-b, eve is a member of
ws-b only, and root is a platform administrator.
"""

from __future__ import annotations

from tests.security.test_browser_oauth_flow import (  # noqa: F401 — `world` is a fixture
    LOOPBACK,
    _authorize_params,
    _pkce,
    world,
)

ELSEWHERE = "https://attacker.example/cb"


def _register_as(world, who: str, redirect: str):  # noqa: F811
    return world.http.post("/oauth/clients", headers=world.headers(who), json={
        "name": "Celmis for VS Code", "redirect_uris": [redirect],
        "allowed_scopes": [], "public": True})


def _consent_info(world, who: str, client_id: str, redirect: str, workspace: str):  # noqa: F811
    _v, challenge = _pkce()
    params = _authorize_params(client_id, challenge, redirect)
    query = {k: v for k, v in params.items() if k not in ("response_type", "state")}
    query["workspace"] = workspace
    r = world.http.get("/oauth/consent-info", params=query, headers=world.headers(who))
    assert r.status_code == 200, r.text
    return r.json()


def test_a_workspace_owner_cannot_register_a_host_outside_the_allowlist(world) -> None:  # noqa: F811
    r = _register_as(world, "ann", ELSEWHERE)
    assert r.status_code == 400, r.text
    assert "not allowed on this server" in r.text


def test_a_workspace_owner_cannot_register_plain_http_to_a_remote_host(world) -> None:  # noqa: F811
    assert _register_as(world, "ann", "http://attacker.example/cb").status_code == 400


def test_a_workspace_owner_may_still_register_loopback(world) -> None:  # noqa: F811
    assert _register_as(world, "ann", LOOPBACK).status_code == 201


def test_a_platform_administrator_may_register_any_https_host(world) -> None:  # noqa: F811
    assert _register_as(world, "root", ELSEWHERE).status_code == 201


def test_another_workspace_sees_a_strangers_client_as_unverified(world) -> None:  # noqa: F811
    client_id = _register_as(world, "ann", LOOPBACK).json()["client_id"]
    info = _consent_info(world, "eve", client_id, LOOPBACK, "ws-b")
    assert info["workspace"]["slug"] == "ws-b"
    assert info["client"]["registered_by_administrator"] is False


def test_a_member_of_the_registrants_own_workspace_is_told_an_administrator_vouched(world) -> None:  # noqa: F811
    client_id = _register_as(world, "ann", LOOPBACK).json()["client_id"]
    info = _consent_info(world, "bob", client_id, LOOPBACK, "ws-a")
    assert info["client"]["registered_by_administrator"] is True


def test_the_registrants_membership_elsewhere_vouches_for_nothing(world) -> None:  # noqa: F811
    """ann is only a member of ws-b: her client is unverified to ws-b, herself included."""
    client_id = _register_as(world, "ann", LOOPBACK).json()["client_id"]
    info = _consent_info(world, "ann", client_id, LOOPBACK, "ws-b")
    assert info["client"]["registered_by_administrator"] is False


def test_a_platform_administrators_client_is_vouched_for_everywhere(world) -> None:  # noqa: F811
    client_id = _register_as(world, "root", ELSEWHERE).json()["client_id"]
    info = _consent_info(world, "eve", client_id, ELSEWHERE, "ws-b")
    assert info["client"]["registered_by_administrator"] is True
