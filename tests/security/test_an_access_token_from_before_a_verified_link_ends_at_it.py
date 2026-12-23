"""A stranger who signed up under somebody else's address holds a session
access token for that account. When the real owner signs in with Google or
single sign-on and the account is linked to them by the verified address, that
token must stop working there and then, not at the end of its hour: the user
row is re-read on every call, so it would otherwise carry whatever the link
granted, an identity-provider admin role included.

The owner's own token, issued in the very request that made the link, works.
A password reset ends the access tokens already out in the same way.

What was in flight when the link happened ends with it too: a password sign-in
whose password was checked before the link, a refresh credential read a moment
before it was revoked, an OAuth code the stranger consented to and has not yet
exchanged. Each is stamped with when it was proven, not when it was finished.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from tests.ee.test_oidc_sign_in import _app, _token, issuer  # noqa: F401 (fixture)
from tests.security.test_a_password_made_before_a_verified_link_does_not_survive_it import (
    SQUATTER_PASSWORD,
    VICTIM,
    _google_says,
    _users,
)
from tests.security.test_browser_oauth_flow import world  # noqa: F401 (fixture)


def _squatters_access_token(client) -> str:
    r = client.post("/api/auth/signup", json={"email": VICTIM, "password": SQUATTER_PASSWORD})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    assert _me(client, token).status_code == 200
    return token


def _me(client, token: str):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_a_single_sign_on_link_ends_the_squatters_access_token_before_it_sees_the_admin_role(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    monkeypatch.setenv("OIDC_ADMIN_ROLE", "celmis-admin")
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    squatter = _squatters_access_token(client)

    r = client.post("/api/auth/oidc", json={"id_token": _token(
        email=VICTIM, email_verified=True, realm_access={"roles": ["celmis-admin"]})})
    assert r.status_code == 200, r.text
    assert users.get_by_email(VICTIM).is_admin

    refused = _me(client, squatter)
    assert refused.status_code == 401, refused.text
    assert "is_admin" not in refused.text
    owner = _me(client, r.json()["access_token"])
    assert owner.status_code == 200, owner.text
    assert owner.json()["is_admin"] is True


def test_a_google_link_ends_the_squatters_access_token_and_keeps_the_owners(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    squatter = _squatters_access_token(client)

    _google_says(monkeypatch)
    r = client.post("/api/auth/google", json={"id_token": "x"})
    assert r.status_code == 200, r.text

    assert _me(client, squatter).status_code == 401
    assert _me(client, r.json()["access_token"]).status_code == 200
    renewed = client.post("/api/auth/session/refresh",
                          json={"refresh_token": r.json()["refresh_token"]})
    assert renewed.status_code == 200, renewed.text
    assert _me(client, renewed.json()["access_token"]).status_code == 200
    # A later sign-in sets no new cutoff, so the first token keeps working.
    again = client.post("/api/auth/google", json={"id_token": "x"})
    assert again.status_code == 200
    assert _me(client, r.json()["access_token"]).status_code == 200
    assert _me(client, again.json()["access_token"]).status_code == 200


class _NaiveUtcNow(datetime):
    @classmethod
    def now(cls, tz=None):  # noqa: ARG003 — always UTC, without the zone
        return datetime.now(UTC).replace(tzinfo=None)


def test_a_password_reset_ends_the_access_tokens_already_out(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    import src.llm.budget as budget
    from src.api.routers.auth import issue_reset_token
    from src.db.models import PasswordResetToken

    PasswordResetToken.__table__.create(budget._engine(), checkfirst=True)
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    intruder = _squatters_access_token(client)

    raw, _ = issue_reset_token(users.get_by_email(VICTIM).id)
    new_password = "Pn4!wQx8-Lm2#Rt7z"
    with monkeypatch.context() as m:
        # SQLite stands in for Postgres here and hands the expiry back without
        # its zone; the route compares it with an aware "now".
        m.setattr("src.api.routers.auth.datetime", _NaiveUtcNow)
        r = client.post("/api/auth/reset-password",
                        json={"token": raw, "password": new_password})
    assert r.status_code == 204, r.text

    assert _me(client, intruder).status_code == 401
    login = client.post("/api/auth/login", json={"email": VICTIM, "password": new_password})
    assert login.status_code == 200, login.text
    assert _me(client, login.json()["access_token"]).status_code == 200


def test_putting_back_a_copy_of_the_account_read_before_the_link_does_not_undo_the_cutoff(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    squatter = _squatters_access_token(client)
    stale = users.get_by_email(VICTIM)

    _google_says(monkeypatch)
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 200
    stale.name = "renamed from a copy read before the link"
    users.update(stale)

    assert users.get_by_email(VICTIM).credentials_valid_after_ms
    assert _me(client, squatter).status_code == 401


def test_the_cutoff_only_moves_forward(tmp_path):
    from src.users import User

    users = _users(tmp_path)
    users.create(User(id="u-1", email="a@example.com"))
    now = datetime.now(UTC)
    later = users.end_sessions_before("u-1", now)
    assert users.end_sessions_before("u-1", now - timedelta(hours=1)) == later
    assert users.get_by_id("u-1").credentials_valid_after_ms == later
    assert users.end_sessions_before("missing") is None


def _claims_at(moment: datetime, *, precise: bool) -> dict:
    from src.users.models import epoch_ms

    claims = {"iat": int(moment.timestamp())}
    if precise:
        claims["auth_ms"] = epoch_ms(moment)
    return claims


def test_a_token_is_judged_to_the_millisecond_and_an_older_one_by_whole_seconds():
    from src.users import User
    from src.users.models import epoch_ms

    cutoff = datetime(2026, 12, 22, 10, 0, 0, 500_000, tzinfo=UTC)
    user = User(id="u", email="u@example.com", credentials_valid_after_ms=epoch_ms(cutoff))
    just_before = cutoff - timedelta(milliseconds=1)

    assert user.session_token_predates_cutoff(_claims_at(just_before, precise=True))
    assert not user.session_token_predates_cutoff(_claims_at(cutoff, precise=True))
    # Without auth_ms only the second is known: the same second passes, the
    # one before does not, and a token with no issue time at all does not.
    assert not user.session_token_predates_cutoff(_claims_at(just_before, precise=False))
    assert user.session_token_predates_cutoff(
        _claims_at(cutoff - timedelta(seconds=1), precise=False))
    assert user.session_token_predates_cutoff({})
    assert not User(id="n", email="n@example.com").session_token_predates_cutoff({})


def test_a_session_token_carries_when_its_sign_in_was_proven_to_the_millisecond(monkeypatch):
    from src.api import jwt_auth
    from src.users.models import epoch_ms

    monkeypatch.setenv("CELMIS_JWT_SECRET", "a" * 40)
    monkeypatch.setattr(jwt_auth, "_secret_cache", None)
    token, _ = jwt_auth.issue_token(user_id="u", email="u@example.com")
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["auth_ms"] // 1000 == claims["iat"]

    earlier = datetime.now(UTC) - timedelta(minutes=5)
    token, _ = jwt_auth.issue_token(user_id="u", email="u@example.com",
                                    signed_in_at=earlier.replace(tzinfo=None))
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["auth_ms"] == epoch_ms(earlier)
    # Never later than the token itself.
    token, _ = jwt_auth.issue_token(user_id="u", email="u@example.com",
                                    signed_in_at=datetime.now(UTC) + timedelta(hours=1))
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["auth_ms"] // 1000 <= claims["iat"]


def test_a_password_sign_in_checked_before_the_link_is_refused_though_finished_after_it(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    from src.api.routers import auth as auth_router

    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    _squatters_access_token(client)
    victim_id = users.get_by_email(VICTIM).id
    real_verify = auth_router.verify_password

    def _link_lands_while_the_password_is_checked(password, hashed):
        ok = real_verify(password, hashed)
        users.end_sessions_before(victim_id)
        return ok

    monkeypatch.setattr(auth_router, "verify_password", _link_lands_while_the_password_is_checked)
    r = client.post("/api/auth/login", json={"email": VICTIM, "password": SQUATTER_PASSWORD})
    assert r.status_code == 200, r.text

    assert _me(client, r.json()["access_token"]).status_code == 401
    renewed = client.post("/api/auth/session/refresh",
                          json={"refresh_token": r.json()["refresh_token"]})
    assert renewed.status_code == 401, renewed.text


def test_a_refresh_credential_read_just_before_its_revocation_gives_no_token_past_the_link(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    from src.api import web_session

    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    r = client.post("/api/auth/signup", json={"email": VICTIM, "password": SQUATTER_PASSWORD})
    assert r.status_code == 200, r.text
    held = r.json()["refresh_token"]
    victim_id = users.get_by_email(VICTIM).id

    # The credential is read as live, and the link ends the account's sign-ins
    # before the renewal has made its token.
    real_redeem = web_session.redeem_session

    def _link_lands_after_the_read(raw):
        found = real_redeem(raw)
        users.end_sessions_before(victim_id)
        return found

    with monkeypatch.context() as m:
        m.setattr(web_session, "redeem_session", _link_lands_after_the_read)
        renewed = client.post("/api/auth/session/refresh", json={"refresh_token": held})
    assert renewed.status_code == 401, renewed.text
    # And a credential from before the cutoff that was somehow left unrevoked
    # is refused outright.
    again = client.post("/api/auth/session/refresh", json={"refresh_token": held})
    assert again.status_code == 401, again.text


def test_an_oauth_code_consented_to_before_the_link_is_not_exchanged_after_it(world):  # noqa: F811
    from src.api.jwt_auth import issue_token
    from src.users import get_user_store
    from tests.security.test_browser_oauth_flow import (
        _authorize_params,
        _code_from,
        _consent,
        _exchange,
        _pkce,
        _register,
    )

    reg = _register(world)
    assert reg.status_code == 201, reg.text
    client_id = reg.json()["client_id"]
    verifier, challenge = _pkce()
    code = _code_from(_consent(world, "ann", _authorize_params(client_id, challenge)))

    get_user_store().end_sessions_before("u-ann")
    refused = _exchange(world, client_id, code, verifier)
    assert refused.status_code == 400, refused.text
    assert refused.json()["error"] == "invalid_grant"

    # The owner, signed in after the cutoff, connects as before.
    world.tokens["ann"], _ = issue_token(user_id="u-ann", email="ann@acme.io")
    verifier, challenge = _pkce()
    code = _code_from(_consent(world, "ann", _authorize_params(client_id, challenge)))
    assert _exchange(world, client_id, code, verifier).status_code == 200


def test_a_link_consumes_the_oauth_codes_waiting_for_the_account(
        tmp_path, monkeypatch, issuer):  # noqa: F811
    from sqlalchemy.orm import Session

    import src.llm.budget as budget
    from src.db.models import OAuthAuthCode

    users = _users(tmp_path)
    client = TestClient(_app(users, monkeypatch))
    _squatters_access_token(client)
    victim_id = users.get_by_email(VICTIM).id
    with Session(budget._engine()) as s:
        s.add(OAuthAuthCode(
            code="code-squat", client_id="c", user_id=victim_id, redirect_uri="http://x",
            code_challenge="ch", code_challenge_method="S256", scope="", consumed=False,
            expires_at=datetime.now(UTC) + timedelta(seconds=60)))
        s.commit()

    _google_says(monkeypatch)
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 200
    with Session(budget._engine()) as s:
        assert s.get(OAuthAuthCode, "code-squat").consumed is True


def test_a_users_database_from_before_the_cutoff_gains_the_column(tmp_path):
    from src.users import UserStore

    db = tmp_path / "users.db"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        CREATE TABLE users (
            id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, auth_method TEXT NOT NULL,
            password_hash BLOB, google_sub TEXT UNIQUE,
            is_admin INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1,
            scopes TEXT NOT NULL, created_at TEXT NOT NULL, last_login_at TEXT,
            name TEXT NOT NULL DEFAULT '', oidc_iss TEXT, oidc_sub TEXT
        );
        INSERT INTO users (id, email, auth_method, scopes, created_at)
        VALUES ('old-1', 'old@example.com', 'password', '[]', '2026-01-01T00:00:00+00:00');
        """)

    store = UserStore(db)
    assert store.get_by_id("old-1").credentials_valid_after_ms is None
    assert store.end_sessions_before("old-1") is not None
    UserStore(db)  # opening again is a no-op
    assert store.get_by_id("old-1").credentials_valid_after_ms is not None
