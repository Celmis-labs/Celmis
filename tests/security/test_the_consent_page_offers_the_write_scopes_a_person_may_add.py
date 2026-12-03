"""A browser connection can write what the person may, without a hand-made token.

MCP clients ask for the scopes the endpoint advertises, which are read-only, so
before this a person whose role or whose administrator's grant allowed writing
still got a read-only connection and had to make a token by hand. The consent
page now offers the write scopes the person may add (the role, and the write
switch of a superadmin's grant, are the ceiling), with documentation ticked,
and the token carries exactly what was ticked.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from tests.security.test_browser_oauth_flow import (  # noqa: F401 — `world` is a fixture
    BASE,
    RESOURCE,
    WS_A,
    _authorize_params,
    _claims,
    _code_from,
    _exchange,
    _pkce,
    _register,
    _verify,
    connect,
    world,
)

READS = "read:groups read:graph read:reviews"   # what an MCP client asks for: the advertised set
DEV = f"{BASE}/backend/mcp/dev"


def _info(world, who, params):  # noqa: F811
    return world.http.get("/oauth/consent-info", params={k: v for k, v in params.items()
                                                         if k not in ("response_type", "state")},
                          headers=world.headers(who))


def _allow(world, who, params, extra):  # noqa: F811
    body = {k: params[k] for k in ("client_id", "redirect_uri", "code_challenge",
                                   "code_challenge_method")}
    body.update(scope=params.get("scope", ""), state=params.get("state", ""),
                resource=params.get("resource"), workspace="ws-a", decision="allow",
                extra_scopes=extra)
    return world.http.post("/oauth/authorize/consent", json=body, headers=world.headers(who))


def _start(world, resource=RESOURCE):  # noqa: F811
    client_id = _register(world).json()["client_id"]
    verifier, challenge = _pkce()
    return client_id, verifier, _authorize_params(client_id, challenge, scope=READS, resource=resource)


def _connect_ticking(world, who, extra, resource=RESOURCE):  # noqa: F811
    client_id, verifier, params = _start(world, resource)
    code = _code_from(_allow(world, who, params, extra))
    token = _exchange(world, client_id, code, verifier, resource=resource)
    assert token.status_code == 200, token.text
    return token.json()


def test_a_member_is_offered_documentation_ticked_and_nothing_their_role_cannot_use(world):  # noqa: F811
    _c, _v, params = _start(world)
    info = _info(world, "bob", {**params, "workspace": "ws-a"}).json()       # bob: member of A
    assert info["offer"] == [{"scope": "write:docs", "checked": True}]
    assert all(not s["scope"].startswith("write:") for s in info["scopes"])


def test_an_owner_is_offered_every_write_scope_with_only_documentation_ticked(world):  # noqa: F811
    _c, _v, params = _start(world)
    info = _info(world, "ann", {**params, "workspace": "ws-a"}).json()       # ann: owner of A
    offer = {o["scope"]: o["checked"] for o in info["offer"]}
    assert offer == {"write:repos": False, "write:config": False, "write:reviews": False,
                     "write:docs": True}


def test_the_ticked_scope_is_in_the_token_and_the_server_accepts_it(world):  # noqa: F811
    from src.mcp_server import token_store

    body = _connect_ticking(world, "bob", ["write:docs"])
    assert "write:docs" in body["scope"].split()
    access = _verify(body["access_token"])
    assert access is not None and "write:docs" in access.scopes
    grant = _claims(body["access_token"])["grant"]
    with Session(world.engine) as s:
        view = token_store.lookup_fresh(s, grant)
        assert view.kind == "self" and view.allow_write is True
        assert [x for x in view.scopes if x.startswith("write:")] == ["write:docs"]


def test_nothing_ticked_is_still_a_read_only_token(world):  # noqa: F811
    body = _connect_ticking(world, "bob", [])
    assert not any(s.startswith("write:") for s in body["scope"].split())


def test_a_scope_that_was_not_offered_is_refused_not_dropped(world):  # noqa: F811
    _c, _v, params = _start(world)
    r = _allow(world, "bob", params, ["write:repos"])        # a member may not register repositories
    assert r.status_code == 400 and r.json()["error"] == "invalid_scope"
    assert "redirect_to" not in r.text


def test_the_developer_endpoint_offers_nothing_to_write(world):  # noqa: F811
    _c, _v, params = _start(world, resource=DEV)
    assert _info(world, "ann", {**params, "workspace": "ws-a"}).json()["offer"] == []
    r = _allow(world, "ann", params, ["write:docs"])
    assert r.status_code == 400


def _grant(world, *, allow_write, legacy=False):  # noqa: F811
    from src.mcp_server import token_store

    with Session(world.engine) as s:
        row = token_store.create_row(
            s, kind="oauth_grant", workspace_id=WS_A, user_id="u-bob", issued_by="u-root",
            label="bob", patterns=["*"], profile="full", allow_write=allow_write)
        if legacy:   # a grant issued before write:docs existed
            row.scopes = [x for x in row.scopes if x != "write:docs"]
            s.commit()
        return row.id


def _no_self_service(monkeypatch):
    from src.config import get_settings

    monkeypatch.setenv("CELMIS_MCP_SELF_SERVICE", "false")
    get_settings.cache_clear()


def test_a_superadmins_grant_without_writing_offers_nothing(world, monkeypatch):  # noqa: F811
    _no_self_service(monkeypatch)
    _grant(world, allow_write=False)
    _c, _v, params = _start(world)
    info = _info(world, "bob", {**params, "workspace": "ws-a"}).json()
    assert info["blocked"] is None and info["offer"] == []


def test_a_superadmins_grant_with_writing_is_all_the_person_needs(world, monkeypatch):  # noqa: F811
    _no_self_service(monkeypatch)
    grant_id = _grant(world, allow_write=True)
    _c, _v, params = _start(world)
    info = _info(world, "bob", {**params, "workspace": "ws-a"}).json()
    assert info["offer"] == [{"scope": "write:docs", "checked": True}]   # bob's role: member
    body = _connect_ticking(world, "bob", ["write:docs"])
    assert _claims(body["access_token"])["grant"] == grant_id
    assert "write:docs" in _verify(body["access_token"]).scopes


def test_a_grant_issued_before_write_docs_existed_still_covers_it(world, monkeypatch):  # noqa: F811
    _no_self_service(monkeypatch)
    _grant(world, allow_write=True, legacy=True)
    body = _connect_ticking(world, "bob", ["write:docs"])
    assert "write:docs" in body["scope"].split()


def test_a_token_with_write_repos_may_use_what_write_docs_allows(world):  # noqa: F811
    body, _ = connect(world, who="ann", scope="read:graph write:repos")
    assert {"write:repos", "write:docs"} <= set(_verify(body["access_token"]).scopes)


def test_the_documentation_import_tool_needs_write_docs():
    from src.api.routers.mcp_access import _write_scope_roles
    from src.mcp_server import http_app

    assert http_app._TOOL_SCOPES["import_repo_docs"] == "write:docs"
    assert "member" in _write_scope_roles()["write:docs"]
    assert "viewer" not in _write_scope_roles()["write:docs"]
