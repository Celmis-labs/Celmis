# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""An installation holds a SET of licence keys (src/ee/license.py).

What is pinned:

* the features in force are the union of the valid keys' features — from the
  variable (commas or whitespace between keys), the file, or the UI;
* a key that does not verify is reported by id and reason, takes away only
  its own features, and its token is in no response and no log line;
* seats come from the PAID keys only, the most generous of them (unlimited
  wins), a paid key without `seats` is unlimited, and each key's seats and
  features lapse with that key;
* a key is named by its `jti`, or by a hash of the token — never the token.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import src.api  # noqa: F401  (the app first: src.ee.license_router imports it back)
from src.api.deps import get_current_user
from src.api.routers import capabilities as caps
from src.ee import apply_license, mount_enterprise, runtime
from src.ee import license as lic
from src.ee.sso import allowance
from src.users import User, seats
from tests.ee.licensing import (
    TEST_KEY,
    mint_legacy_license,
    mint_test_license,
    trust_test_key,
)

ADMIN = User(id="u-admin", email="admin@example.com", is_admin=True)


@pytest.fixture(autouse=True)
def _trusted(monkeypatch):
    trust_test_key(monkeypatch)
    monkeypatch.delenv(lic.ENV_KEY, raising=False)
    monkeypatch.delenv(lic.ENV_FILE, raising=False)


def _app(env: dict[str, str] | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(caps.router)
    mount_enterprise(app, env={} if env is None else env)
    app.dependency_overrides[get_current_user] = lambda: ADMIN
    return app


def _expired(features=("analytics",), **kw) -> str:
    return mint_test_license(features, days=1, now=datetime.now(UTC) - timedelta(days=3), **kw)


# ─── the union of features ───────────────────────────────────────────


@pytest.mark.parametrize("separator", [",", "\n", " ", " ,\n "])
def test_the_variable_holds_several_keys_and_their_features_add_up(separator):
    env = {lic.ENV_KEY: separator.join([mint_test_license(["sso"]),
                                        mint_test_license(["analytics"])])}
    loaded = lic.load(env)
    assert loaded.license is not None
    assert loaded.license.features == frozenset({"sso", "analytics"})
    assert len(loaded.keys) == 2 and loaded.problem is None


def test_the_file_holds_several_keys_too(tmp_path):
    path = tmp_path / "celmis.license"
    path.write_text(mint_test_license(["sharing"]) + "\n" + mint_test_license(["analytics"]) + "\n")
    loaded = lic.load({lic.ENV_FILE: str(path)})
    assert loaded.license.features == frozenset({"sharing", "analytics"})
    assert loaded.source == lic.SOURCE_ENV_FILE


def test_two_modules_bought_separately_mount_both():
    app = _app({lic.ENV_KEY: mint_test_license(["analytics"]) + "," + mint_test_license(["sharing"])})
    paths = caps.mounted_paths(app)
    assert "/api/analytics/summary" in paths
    assert any(p.startswith("/api/sharing-grants") for p in paths)
    doc = caps.build_capabilities(app, authenticated=True)
    assert doc.license.features == ["analytics", "sharing"]


def test_factory_is_a_feature_this_build_knows():
    got = lic.verify(mint_test_license(["factory", "factory_outcomes"]))
    assert got.features == frozenset({"factory", "factory_outcomes"})
    # Granted, with nothing to mount yet: applying it must not fail.
    app = _app({lic.ENV_KEY: mint_test_license(["factory"])})
    assert app.state.celmis_license["features"] == ["factory"]


# ─── a bad key beside a good one ─────────────────────────────────────


def test_an_invalid_key_takes_only_its_own_features_and_says_why(caplog):
    good = mint_test_license(["sso"], jti="good-1")
    foreign = mint_test_license(["analytics"], key=Ed25519PrivateKey.generate(), jti="foreign-1")
    old = _expired(["sharing"], jti="old-1")
    with caplog.at_level(logging.DEBUG):
        loaded = lic.load({lic.ENV_KEY: ",".join([good, foreign, old])})

    assert loaded.license.features == frozenset({"sso"})
    by_id = {k.key_id: k for k in loaded.keys}
    assert by_id["good-1"].problem is None
    assert by_id["foreign-1"].license is None
    assert by_id["foreign-1"].problem == "signature does not verify"
    assert by_id["old-1"].problem == "expired"
    assert loaded.problem == "signature does not verify; expired"
    for token in (good, foreign, old):
        for part in token.split("."):
            assert part not in caplog.text, "a token, or a piece of it, was logged"
    assert "key=foreign-1" in caplog.text and "NOT mounted" in caplog.text


def test_the_licence_page_lists_every_key_and_never_a_token():
    good = mint_test_license(["sso"], jti="good-1", seats=20)
    old = _expired(["analytics"], jti="old-1", customer="Old Customer")
    app = _app({lic.ENV_KEY: good + "\n" + old})
    body = TestClient(app).get("/api/license")
    assert body.status_code == 200, body.text
    for token in (good, old):
        assert token.split(".")[2] not in body.text
    state = body.json()
    keys = {k["id"]: k for k in state["keys"]}
    assert keys["good-1"]["type"] == "paid"
    assert keys["good-1"]["features"] == ["sso"]
    assert keys["good-1"]["seats"] == 20
    assert keys["good-1"]["problem"] is None
    assert keys["good-1"]["removable"] is False, "a key from the environment"
    assert keys["old-1"]["problem"] == "expired"
    assert keys["old-1"]["customer"] == "Old Customer"
    assert keys["old-1"]["expired"] is True
    assert state["license"]["features"] == ["sso"]
    assert state["license"]["seats"] == 20
    assert isinstance(state["installation_id"], str)


# ─── naming a key ────────────────────────────────────────────────────


def test_a_key_is_named_by_its_jti():
    token = mint_test_license(["sso"], jti="acme-2027-sso")
    assert lic.key_id(token) == "acme-2027-sso"
    assert lic.verify(token).key_id == "acme-2027-sso"


def test_a_key_without_a_jti_is_named_by_a_hash_of_the_token_not_by_the_token():
    import time

    import jwt

    now = int(time.time())
    token = jwt.encode({"iss": lic.ISSUER, "sub": "Old Customer", "features": ["sso"],
                        "iat": now, "exp": now + 3600}, TEST_KEY, algorithm="EdDSA")
    expected = hashlib.sha256(token.encode()).hexdigest()[:16]
    assert lic.key_id(token) == expected
    assert lic.verify(token).key_id == expected
    assert lic.key_id("not a jwt at all") == hashlib.sha256(b"not a jwt at all").hexdigest()[:16]


# ─── seats ───────────────────────────────────────────────────────────


def _loaded(*tokens: str) -> lic.Loaded:
    return lic.load({lic.ENV_KEY: ",".join(tokens)})


def test_seats_are_the_most_generous_paid_key():
    loaded = _loaded(mint_test_license(["sso"], seats=10, sso_seats=6),
                     mint_test_license(["analytics"], seats=40))
    assert (loaded.license.seats, loaded.license.sso_seats) == (40, 6)
    apply_license(FastAPI(), loaded)
    assert (seats.current_limits().seats, seats.current_limits().licensed) == (40, True)
    assert allowance.effective() == (6, True)


def test_an_unlimited_paid_key_wins():
    loaded = _loaded(mint_test_license(["sso"], seats=10), mint_legacy_license(["analytics"]))
    assert loaded.license.seats is None
    apply_license(FastAPI(), loaded)
    assert seats.current_limits().seats is None


def test_a_legacy_paid_key_without_a_seats_claim_stays_unlimited():
    """Pinned: every licence minted before seats existed has no claim, and
    holding it beside another key must not turn it into a limit. (A key
    minted since adds no seats without the claim: Review of #13, I5, in
    test_a_licence_can_carry_a_seat_limit.py.)"""
    loaded = _loaded(mint_legacy_license(["analytics"]))
    assert loaded.license.seats is None
    apply_license(FastAPI(), loaded)
    assert seats.current_limits() == seats.SeatLimits(seats=None, licensed=True)


def test_each_key_s_seats_and_features_lapse_with_that_key():
    """A key that runs out while the process runs takes only what it gave:
    the limit falls back to the next key, then to the community limit."""
    short = mint_test_license(["analytics"], days=1, seats=50)
    long = mint_test_license(["sso"], days=30, seats=20, sso_seats=9)
    app = _app({lic.ENV_KEY: short + "," + long})
    assert seats.current_limits().seats == 50

    in_two_days = datetime.now(UTC) + timedelta(days=2)
    assert seats.current_limits(in_two_days).seats == 20
    assert allowance.effective(in_two_days) == (9, True)
    in_two_months = datetime.now(UTC) + timedelta(days=60)
    assert seats.current_limits(in_two_months) == seats.COMMUNITY_LIMITS
    assert allowance.effective(in_two_months) == (allowance.FREE_SSO_SEATS, False)

    rt_license = runtime(app).license
    assert rt_license.expires_for("analytics") < rt_license.expires_for("sso")


def test_a_feature_lapses_with_the_last_key_that_grants_it(monkeypatch):
    from src.ee import _still_licensed

    app = _app({lic.ENV_KEY: mint_test_license(["analytics"], days=1) + ","
                + mint_test_license(["sso"], days=30)})
    request = SimpleNamespace(app=app)
    _still_licensed("analytics")(request)  # in force now

    later = datetime.now(UTC) + timedelta(days=2)

    class _Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return later

    import src.ee as ee

    monkeypatch.setattr(ee, "datetime", _Later)
    with pytest.raises(HTTPException) as refused:
        _still_licensed("analytics")(request)
    assert refused.value.status_code == 403


def test_without_any_key_the_community_limits_apply():
    apply_license(FastAPI(), _loaded())
    assert seats.current_limits() == seats.COMMUNITY_LIMITS
    assert allowance.effective() == (allowance.FREE_SSO_SEATS, False)


# ─── the UI set ──────────────────────────────────────────────────────


def test_a_set_stored_before_this_change_reads_back_as_one_key():
    from src.ee import license_store

    token = mint_test_license(["analytics"])
    license_store.save_token(token, metadata={})
    assert license_store.read_tokens() == [token]
    app = _app()
    assert runtime(app).license.features == frozenset({"analytics"})
    assert len(runtime(app).keys) == 1


def test_deleting_every_key_still_works():
    from src.ee import license_store

    app = _app()
    client = TestClient(app)
    client.put("/api/license", json={"token": mint_test_license(["sso"])})
    client.put("/api/license", json={"token": mint_test_license(["analytics"])})
    assert len(license_store.read_tokens()) == 2
    r = client.delete("/api/license")
    assert r.status_code == 200
    assert r.json()["keys"] == [] and r.json()["license"] is None
    assert license_store.read_token() is None


def test_deleting_one_key_is_refused_while_the_environment_manages_them():
    app = _app({lic.ENV_KEY: mint_test_license(["sso"], jti="env-1")})
    assert TestClient(app).delete("/api/license/env-1").status_code == 409


# ─── duplicates ──────────────────────────────────────────────────────


def _forged(jti: str, features=("sso", "analytics", "sharing")) -> str:
    """Claims a valid key's jti, signed by somebody else."""
    return mint_test_license(features, jti=jti, key=Ed25519PrivateKey.generate())


def test_a_token_that_does_not_verify_never_hides_a_valid_key_with_its_id():
    """Review of #13: duplicates are dropped by the id of a VERIFIED key, so a
    forged or broken token listed first cannot shadow the real one."""
    real = mint_test_license(["analytics"], jti="k-1")
    loaded = lic.load({lic.ENV_KEY: _forged("k-1") + "," + real})
    assert loaded.license is not None
    assert loaded.license.features == frozenset({"analytics"})
    (key,) = loaded.keys
    assert key.key_id == "k-1" and key.problem is None


def test_the_same_valid_key_twice_counts_once_and_a_refused_one_is_listed_once():
    real = mint_test_license(["analytics"], jti="k-1")
    loaded = lic.load({lic.ENV_KEY: ",".join([real, real, _forged("k-2"), _forged("k-2")])})
    assert [(k.key_id, k.problem is None) for k in loaded.keys] == [("k-1", True),
                                                                     ("k-2", False)]
