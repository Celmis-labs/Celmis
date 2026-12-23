"""Account pre-hijacking: signup never proves the mailbox, so a stranger can
make an account under somebody else's address and pick its password. When the
real owner later signs in with Google or single sign-on, the provider vouches
for the address and the account is linked to them by it.

What the stranger set up must end at that link: the password no longer signs
in, the refresh credential and MCP tokens issued before it are revoked, and an
identity-provider admin role granted on that sign-in lands on an account only
the owner can enter. Invites waiting for the address are not poured into the
account on that same sign-in either. The stranger's access tokens issued before
the link are refused from it on:
test_an_access_token_from_before_a_verified_link_ends_at_it.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from tests.ee.test_oidc_sign_in import _app, _token, issuer  # noqa: F401 (fixture)

VICTIM = "cto@corp.example"
SQUATTER_PASSWORD = "Vq7#mLz2-Rk9wTp4!"


def _users(tmp_path):
    from src.users import UserStore

    return UserStore(tmp_path / "users.db")


def _squat(client) -> str:
    """The stranger signs up under the victim's address; returns their refresh credential."""
    r = client.post("/api/auth/signup", json={"email": VICTIM, "password": SQUATTER_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["refresh_token"]


def _squatter_mcp_token(user_id: str) -> str:
    from sqlalchemy.orm import Session

    import src.llm.budget as budget
    from src.db.models import McpToken

    token_id = f"tok-{user_id}"
    with Session(budget._engine()) as s:
        s.add(McpToken(id=token_id, kind="pat", workspace_id="ws-squat", user_id=user_id,
                       expires_at=datetime.now(UTC) + timedelta(days=30)))
        s.commit()
    return token_id


def _revoked_at(token_id: str):
    from sqlalchemy.orm import Session

    import src.llm.budget as budget
    from src.db.models import McpToken

    with Session(budget._engine()) as s:
        return s.get(McpToken, token_id).revoked_at


def _google_says(monkeypatch, **claims):
    from src.api.routers import auth as auth_router

    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "g-client")
    payload = {"aud": "g-client", "iss": "https://accounts.google.com",
               "sub": "g-victim", "email": VICTIM, "email_verified": "true", **claims}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return payload

    class _Client:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(auth_router, "build_client", lambda **k: _Client())


def _squatter_is_out(client, users, refresh: str, token_id: str) -> None:
    login = client.post("/api/auth/login", json={"email": VICTIM, "password": SQUATTER_PASSWORD})
    assert login.status_code == 401, login.text
    assert "access_token" not in login.text
    again = client.post("/api/auth/session/refresh", json={"refresh_token": refresh})
    assert again.status_code == 401, again.text
    assert _revoked_at(token_id) is not None
    assert not users.get_by_email(VICTIM).has_password


def test_a_google_link_ends_the_squatters_password_sessions_and_tokens(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    refresh = _squat(client)
    token_id = _squatter_mcp_token(users.get_by_email(VICTIM).id)

    _google_says(monkeypatch)
    r = client.post("/api/auth/google", json={"id_token": "x"})
    assert r.status_code == 200, r.text
    linked = users.get_by_email(VICTIM)
    assert linked.google_sub == "g-victim" and linked.auth_method == "google_oauth"

    _squatter_is_out(client, users, refresh, token_id)
    # The owner's own sign-in still works.
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 200


def test_a_single_sign_on_link_ends_the_squatters_password_before_any_admin_role(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    monkeypatch.setenv("OIDC_ADMIN_ROLE", "celmis-admin")
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    refresh = _squat(client)
    token_id = _squatter_mcp_token(users.get_by_email(VICTIM).id)

    r = client.post("/api/auth/oidc", json={"id_token": _token(
        email=VICTIM, email_verified=True, realm_access={"roles": ["celmis-admin"]})})
    assert r.status_code == 200, r.text
    linked = users.get_by_email(VICTIM)
    assert linked.oidc_sub == "kc-subject-1" and linked.is_admin

    _squatter_is_out(client, users, refresh, token_id)


def test_the_sign_in_that_takes_over_a_password_account_redeems_no_invite(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    from src.api.routers import invites

    seen: list[bool] = []
    monkeypatch.setattr(invites, "redeem_after_verified_sign_in",
                        lambda user, users, *, email, email_verified, ip=None:
                        seen.append(email_verified) or [])
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    _squat(client)
    _google_says(monkeypatch)
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 200
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 200
    # Not on the take-over sign-in; from the next one on, as for any Google account.
    assert seen == [False, True]
