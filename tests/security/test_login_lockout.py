"""Ten failed sign-ins lock the ACCOUNT for an hour, whoever sent them.

The rate limiter counts requests per address, and behind the web server every
sign-in came from one address, so a guesser had the whole installation's
allowance to try passwords at any one account, for ever. Here the counter is
per account and survives a restart (it lives in `login_lockouts`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from src.security import login_lockout

GOOD = "Vq7#mLz2-Rk9wTp4!"
MASTER_KEY = "a-long-enough-master-key-for-the-gate"
MASTER_EMAIL = "master@acme-corp.io"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for var in ("AUTH_PASSWORD_LOGIN", "CELMIS_LOGIN_MAX_FAILURES", "CELMIS_LOGIN_LOCKOUT_SECONDS"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A throwaway engine with the counters and the refresh credentials."""
    import src.llm.budget as budget
    from src.db.models import LoginLockout, OAuthRefreshToken
    from tests.api.rbac_world import _sqlite_booleans

    eng = create_engine(f"sqlite:///{tmp_path / 'lock.db'}")
    event.listen(eng, "connect", _sqlite_booleans)
    LoginLockout.__table__.create(eng)
    OAuthRefreshToken.__table__.create(eng)
    monkeypatch.setattr(budget, "_ENGINE", eng)
    return eng


@pytest.fixture
def users(tmp_path):
    from src.users import UserStore

    return UserStore(tmp_path / "users.db")


@pytest.fixture
def audit():
    return []


@pytest.fixture
def client(engine, users, audit, monkeypatch):
    from src.api.deps import get_users
    from src.api.routers import auth as auth_router

    monkeypatch.setattr("src.api.workspace_provision.provision_personal_workspace",
                        lambda *a, **k: None)
    monkeypatch.setattr(auth_router, "record_action", lambda **k: audit.append(k))
    app = FastAPI()
    app.include_router(auth_router.router)
    app.dependency_overrides[get_users] = lambda: users
    return TestClient(app)


def _account(users, email="dev@example.com"):
    from src.users import User, UserAuthMethod, hash_password

    users.create(User(id="pw-1", email=email, auth_method=UserAuthMethod.PASSWORD,
                      password_hash=hash_password(GOOD)))


def _login(client, email="dev@example.com", password=GOOD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _fail(client, times, email="dev@example.com"):
    for _ in range(times):
        assert _login(client, email, "not-the-password").status_code == 401


def test_the_tenth_failure_locks_the_account_and_the_right_password_is_refused(client, users):
    _account(users)
    _fail(client, 10)
    r = _login(client)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 3600 - 5
    assert GOOD not in r.text


def test_nine_failures_do_not_lock(client, users):
    _account(users)
    _fail(client, 9)
    assert _login(client).status_code == 200


def test_a_success_starts_the_count_again(client, users):
    _account(users)
    _fail(client, 9)
    assert _login(client).status_code == 200
    _fail(client, 9)
    assert _login(client).status_code == 200


def test_another_account_is_not_locked(client, users):
    _account(users)
    _fail(client, 10)
    assert _login(client).status_code == 429
    from src.users import User, UserAuthMethod, hash_password

    users.create(User(id="pw-2", email="other@example.com", auth_method=UserAuthMethod.PASSWORD,
                      password_hash=hash_password(GOOD)))
    assert _login(client, "other@example.com").status_code == 200


def test_an_address_nobody_has_locks_the_same_way(client):
    """A lock only real accounts had would say which addresses are real."""
    _fail(client, 10, email="nobody@example.com")
    r = _login(client, "nobody@example.com")
    assert r.status_code == 429
    assert r.json()["detail"] == "Too many failed sign-in attempts. Try again later."


def test_case_and_padding_of_the_address_do_not_dodge_the_lock(client, users):
    _account(users)
    for variant in ("DEV@example.com", " dev@example.com", "Dev@Example.com "):
        for _ in range(3):
            _login(client, variant, "nope")
    _login(client, "dev@example.com", "nope")
    assert _login(client, "DEV@EXAMPLE.COM").status_code == 429


def test_the_master_account_is_locked_too(client, users, monkeypatch):
    monkeypatch.setenv("CELMIS_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("CELMIS_MASTER_EMAIL", MASTER_EMAIL)
    assert _login(client, MASTER_EMAIL, MASTER_KEY).status_code == 200
    _fail(client, 10, email=MASTER_EMAIL)
    assert _login(client, MASTER_EMAIL, MASTER_KEY).status_code == 429


def test_the_lock_is_audited_once_and_every_refusal_is_recorded(client, users, audit):
    _account(users)
    _fail(client, 10)
    assert [a["action"] for a in audit].count("auth.account_locked") == 1
    locked = next(a for a in audit if a["action"] == "auth.account_locked")
    assert locked["detail"] == {"failures": 10, "seconds": 3600}
    assert GOOD not in repr(audit) and "not-the-password" not in repr(audit)
    _login(client)
    assert audit[-1]["action"] == "auth.login_failed"
    assert audit[-1]["error"] == "account-locked"


def test_attempts_while_locked_do_not_extend_the_lock(engine):
    from src.db.models import LoginLockout

    key = login_lockout.key_for("dev@example.com")
    t0 = datetime.now(UTC)
    for _ in range(10):
        login_lockout.record_failure(key, now=t0)
    first = login_lockout.locked_for(key, now=t0)
    assert 3599 <= first <= 3600
    assert login_lockout.record_failure(key, now=t0 + timedelta(minutes=30)) is False
    with Session(engine) as s:
        until = s.get(LoginLockout, key).locked_until
    assert until.replace(tzinfo=UTC) <= t0 + timedelta(seconds=3601)


def test_the_lock_ends_after_an_hour_and_counting_restarts(engine):
    key = login_lockout.key_for("dev@example.com")
    t0 = datetime.now(UTC)
    for _ in range(10):
        login_lockout.record_failure(key, now=t0)
    assert login_lockout.locked_for(key, now=t0 + timedelta(minutes=59)) > 0
    later = t0 + timedelta(minutes=61)
    assert login_lockout.locked_for(key, now=later) == 0
    # One failure after the lock is one failure, not the eleventh.
    assert login_lockout.record_failure(key, now=later) is False
    assert login_lockout.locked_for(key, now=later) == 0


def test_failures_more_than_an_hour_apart_do_not_add_up(engine):
    key = login_lockout.key_for("dev@example.com")
    t0 = datetime.now(UTC)
    for i in range(9):
        login_lockout.record_failure(key, now=t0 + timedelta(minutes=70 * i))
    assert login_lockout.locked_for(key, now=t0 + timedelta(minutes=70 * 9)) == 0


def test_the_settings_can_only_make_it_stricter(monkeypatch):
    monkeypatch.setenv("CELMIS_LOGIN_MAX_FAILURES", "99")
    monkeypatch.setenv("CELMIS_LOGIN_LOCKOUT_SECONDS", "60")
    assert login_lockout.max_failures() == 10
    assert login_lockout.lock_seconds() == 3600
    monkeypatch.setenv("CELMIS_LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("CELMIS_LOGIN_LOCKOUT_SECONDS", "7200")
    assert login_lockout.max_failures() == 3
    assert login_lockout.lock_seconds() == 7200


def test_old_rows_of_other_accounts_are_purged(engine):
    from src.db.models import LoginLockout

    old, fresh = login_lockout.key_for("old@example.com"), login_lockout.key_for("new@example.com")
    t0 = datetime.now(UTC)
    login_lockout.record_failure(old, now=t0 - timedelta(days=3))
    login_lockout.record_failure(fresh, now=t0)
    with Session(engine) as s:
        keys = set(s.scalars(select(LoginLockout.key)))
    assert keys == {fresh}


def test_a_missing_table_does_not_turn_sign_ins_into_errors(client, users, engine):
    """Like the rate limiter: a broken counter is logged, not enforced."""
    from src.db.models import LoginLockout

    _account(users)
    LoginLockout.__table__.drop(engine)
    _fail(client, 11)
    assert _login(client).status_code == 200
