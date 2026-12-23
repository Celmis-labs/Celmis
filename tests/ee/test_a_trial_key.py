# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A trial key (src/ee/license.py "A TRIAL KEY", src/ee/installation.py).

What is pinned:

* it is verified against the trial public keys, chosen by `kid`, and never
  against the main licensing key; with none configured (the repository's
  state) every trial is refused with a reason that says so;
* the `trial-` kid and the `trial: true` claim come together or not at all;
* it is bound to this installation's id, and an installation takes one trial:
  the same trial again is accepted, a different one is refused, and removing
  the key does not reset that;
* what the trial signing key may sign is pinned by the verifier, not taken
  from the token: features exactly ["factory"], at most 14 days, limits no
  more than {"tasks": 2, "repos": 1} (Review of #13, B1);
* the mint script's trial mode signs exactly that format;
* a clock set back more than a day behind the latest time seen turns trials
  off (I4); two processes cannot both take the installation's trial (I2); a
  failed save does not use it up;
* its claims are a closed set: one it does not name (``seats``) refuses it,
  and each trial kid signs trials only up to its built-in last day;
* it never grants seats;
* its limits are kept and shown, its token never.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.api  # noqa: F401  (the app first: src.ee.license_router imports it back)
from src.api.deps import get_current_user
from src.api.routers import capabilities as caps
from src.ee import apply_license, installation, license_store, mount_enterprise, runtime
from src.ee import license as lic
from src.ee.sso import allowance
from src.users import User, seats
from tests.ee.licensing import (
    TEST_KEY,
    TRIAL_KEY,
    TRIAL_KID,
    mint_legacy_license,
    mint_test_license,
    mint_test_trial,
    trust_test_key,
    trust_test_trial_key,
)

ADMIN = User(id="u-admin", email="admin@example.com", is_admin=True)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    trust_test_key(monkeypatch)
    monkeypatch.delenv(lic.ENV_KEY, raising=False)
    monkeypatch.delenv(lic.ENV_FILE, raising=False)


@pytest.fixture()
def trusted_trials(monkeypatch):
    trust_test_trial_key(monkeypatch)


@pytest.fixture()
def here() -> str:
    return installation.installation_id()


def _app(env: dict[str, str] | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(caps.router)
    mount_enterprise(app, env={} if env is None else env)
    app.dependency_overrides[get_current_user] = lambda: ADMIN
    return app


def _verify(token: str, inst: str | None) -> lic.License:
    return lic.verify(token, installation_id=inst)


# ─── the installation id ─────────────────────────────────────────────


def test_the_installation_id_is_created_once_and_kept(here):
    assert len(here) == 36
    assert installation.installation_id() == here
    assert installation.installation_id() == here


def test_the_installation_id_is_created_when_the_row_is_missing(monkeypatch, tmp_path):
    import sqlalchemy as sa

    from src.db.models import Installation, LicenseTrial

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'bare.db'}")
    Installation.__table__.create(engine)
    LicenseTrial.__table__.create(engine)
    monkeypatch.setattr(installation, "_engine", lambda: engine)
    first = installation.installation_id()
    assert installation.installation_id() == first
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM installation")).scalar() == 1


def test_an_unreadable_database_is_an_unknown_id_not_an_error(monkeypatch):
    def broken():
        raise OSError("database is down")

    monkeypatch.setattr(installation, "_engine", broken)
    assert installation.try_installation_id() is None


# ─── which key it is checked against ─────────────────────────────────


def test_the_repository_ships_only_the_trial_issuer_s_production_key(here):
    assert set(lic.TRIAL_PUBLIC_KEYS) == {"trial-2027-1"}
    assert all(kid.startswith(lic.TRIAL_KID_PREFIX) for kid in lic.TRIAL_PUBLIC_KEYS)
    assert lic.TRIAL_PUBLIC_KEYS["trial-2027-1"] != lic.PUBLIC_KEY_PEM
    # A trial signed by the tests' throwaway pair is no trial here.
    with pytest.raises(lic.LicenseError, match="unknown issuer key"):
        _verify(mint_test_trial(here), here)
    with pytest.raises(lic.LicenseError, match="signature"):
        _verify(mint_test_trial(here, kid="trial-2027-1"), here)


def test_each_trial_kid_signs_trials_for_twelve_months(trusted_trials, here, monkeypatch):
    """Design §17.6 item 3: a kid's last day is built in, a year after the key was
    made, and a kid without one signs nothing."""
    assert set(lic.TRIAL_KEY_LAST_DAY) >= set(lic.TRIAL_PUBLIC_KEYS)
    assert lic.TRIAL_KEY_LAST_DAY["trial-2027-1"] == datetime(2027, 12, 22, tzinfo=UTC)
    # The whole of the last day still signs, not only its first instant.
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    monkeypatch.setitem(lic.TRIAL_KEY_LAST_DAY, TRIAL_KID, today)
    assert _verify(mint_test_trial(here), here).trial
    last = int(time.time()) - 86_400
    monkeypatch.setitem(lic.TRIAL_KEY_LAST_DAY, TRIAL_KID, datetime.fromtimestamp(last, UTC))
    assert _verify(mint_test_trial(here, now=last - 3_600), here).trial
    with pytest.raises(lic.LicenseError, match="signs no trial issued after"):
        _verify(mint_test_trial(here), here)
    monkeypatch.delitem(lic.TRIAL_KEY_LAST_DAY, TRIAL_KID)
    with pytest.raises(lic.LicenseError, match="signs no trial issued after its last day"):
        _verify(mint_test_trial(here, now=last - 3_600), here)


def test_with_no_trial_key_configured_every_trial_is_refused(monkeypatch, here):
    monkeypatch.setattr(lic, "TRIAL_PUBLIC_KEYS", {})
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_KEYS_NOT_CONFIGURED):
        _verify(mint_test_trial(here), here)


def test_a_trial_key_is_accepted_against_its_own_public_key(trusted_trials, here):
    got = _verify(mint_test_trial(here, jti="t-1"), here)
    assert got.trial and got.kind == "trial"
    assert got.key_id == "t-1"
    assert got.features == frozenset({"factory"})
    assert dict(got.limits) == {"tasks": 2, "repos": 1}
    assert got.installation_id == here


def test_a_trial_signed_with_the_main_key_is_refused(trusted_trials, here):
    """The main licensing key must not be able to mint a trial: a trial kid
    is checked against the trial keys only."""
    with pytest.raises(lic.LicenseError, match="signature"):
        _verify(mint_test_trial(here, key=TEST_KEY), here)


def test_an_unknown_trial_kid_is_refused(trusted_trials, here):
    with pytest.raises(lic.LicenseError, match="unknown"):
        _verify(mint_test_trial(here, kid="trial-somebody-else"), here)


@pytest.mark.parametrize("claim", [None, False, "true", 1])
def test_a_trial_kid_without_the_trial_claim_is_refused(trusted_trials, here, claim):
    with pytest.raises(lic.LicenseError, match="without the trial claim"):
        _verify(mint_test_trial(here, trial=claim), here)


@pytest.mark.parametrize("kid", [None, "main-2027"])
def test_the_trial_claim_on_a_key_not_signed_as_a_trial_is_refused(trusted_trials, here, kid):
    token = mint_test_trial(here, key=TEST_KEY, kid=kid)
    with pytest.raises(lic.LicenseError, match="not signed as a trial"):
        _verify(token, here)


@pytest.mark.parametrize("claim", [False, None])
def test_a_paid_key_may_say_trial_false_or_null(claim):
    import time

    import jwt

    now = int(time.time())
    token = jwt.encode({"iss": lic.ISSUER, "sub": "Acme", "features": ["sso"], "trial": claim,
                        "iat": now, "exp": now + 3600}, TEST_KEY, algorithm="EdDSA")
    assert lic.verify(token).trial is False


# ─── what a trial key may grant (Review of #13, B1) ──────────────────


@pytest.mark.parametrize("features", [
    ["factory", "sso", "analytics", "sharing"],
    ["sso"],
    ["factory", "factory_outcomes"],
    ["factory", "from-a-newer-build"],
])
def test_a_trial_may_grant_only_factory(trusted_trials, here, features):
    with pytest.raises(lic.LicenseError, match="may grant only factory"):
        _verify(mint_test_trial(here, features=features), here)


def test_a_trial_may_last_at_most_fourteen_days(trusted_trials, here):
    assert _verify(mint_test_trial(here, days=14), here).trial
    with pytest.raises(lic.LicenseError, match="at most 14 days"):
        _verify(mint_test_trial(here, days=365), here)
    with pytest.raises(lic.LicenseError, match="at most 14 days"):
        _verify(mint_test_trial(here, days=15), here)


@pytest.mark.parametrize("limits, reason", [
    ({"tasks": 3, "repos": 1}, "tasks above 2"),
    ({"tasks": 2, "repos": 2}, "repos above 1"),
    ({"tasks": 1_000_000, "repos": 1_000_000}, "above"),
    ({"tasks": 2}, "name exactly"),
    ({"tasks": 2, "repos": 1, "seats": 1}, "name exactly"),
    ({}, "name exactly"),
])
def test_a_trial_may_not_raise_its_limits(trusted_trials, here, limits, reason):
    with pytest.raises(lic.LicenseError, match=reason):
        _verify(mint_test_trial(here, limits=limits), here)


def test_a_trial_may_carry_lower_limits(trusted_trials, here):
    got = _verify(mint_test_trial(here, limits={"tasks": 1, "repos": 0}), here)
    assert dict(got.limits) == {"tasks": 1, "repos": 0}


# ─── the issuer's side: the mint script's trial mode ─────────────────


def test_a_trial_minted_by_the_script_verifies(trusted_trials, here):
    from scripts import ee_mint_license

    token = ee_mint_license.mint_trial(TRIAL_KEY, customer="acme.example",
                                       installation_id=here, kid=TRIAL_KID, jti="t-mint")
    import jwt

    assert jwt.get_unverified_header(token)["kid"] == TRIAL_KID
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims == {
        "iss": lic.ISSUER, "sub": "acme.example", "features": ["factory"],
        "iat": claims["iat"], "exp": claims["iat"] + 14 * 86_400, "jti": "t-mint",
        "trial": True, "installation_id": here, "limits": {"tasks": 2, "repos": 1},
    }
    got = _verify(token, here)
    assert got.trial and got.key_id == "t-mint" and got.features == frozenset({"factory"})


def test_the_mint_script_refuses_a_trial_the_verifier_would_refuse(here):
    from scripts import ee_mint_license

    ok = dict(customer="acme.example", installation_id=here, kid=TRIAL_KID)
    for bad in ({"days": 15}, {"kid": "main-1"}, {"installation_id": ""},
                {"limits": {"tasks": 3, "repos": 1}}, {"limits": {"tasks": 2}}):
        with pytest.raises(ValueError):
            ee_mint_license.mint_trial(TRIAL_KEY, **{**ok, **bad})
    with pytest.raises(ValueError, match="trial"):
        ee_mint_license.mint(TEST_KEY, customer="Acme", features=["sso"], days=30,
                             kid=TRIAL_KID)


def test_the_mint_command_line_mints_a_trial(trusted_trials, here, tmp_path, capsys):
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    from scripts import ee_mint_license

    key = tmp_path / "trial.pem"
    key.write_bytes(TRIAL_KEY.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    code = ee_mint_license.main(["--trial", "--customer", "acme.example", "--key", str(key),
                                 "--installation-id", here, "--kid", TRIAL_KID])
    assert code == 0
    assert _verify(capsys.readouterr().out.strip(), here).trial
    assert ee_mint_license.main(["--trial", "--customer", "acme.example", "--key", str(key),
                                 "--installation-id", here, "--kid", TRIAL_KID,
                                 "--days", "30"]) == 2


def test_the_mint_script_and_the_verifier_agree_on_the_trial_format():
    from scripts import ee_mint_license

    assert ee_mint_license.TRIAL_KID_PREFIX == lic.TRIAL_KID_PREFIX
    assert frozenset(ee_mint_license.TRIAL_FEATURES) == lic.TRIAL_FEATURES
    assert ee_mint_license.TRIAL_MAX_DAYS == lic.TRIAL_MAX_DAYS
    assert ee_mint_license.TRIAL_MAX_LIMITS == lic.TRIAL_MAX_LIMITS
    assert ee_mint_license.MAIN_KID == lic.MAIN_KID


@pytest.mark.parametrize("extra, reason", [
    ({"jti": "bad id with spaces"}, "without an id"),
    ({"installation_id": ""}, "without an installation_id"),
    ({"limits": [2, 1]}, "limits must be an object"),
    ({"limits": {"tasks": -1}}, "whole numbers"),
    ({"limits": {"tasks": 2.5}}, "whole numbers"),
    ({"limits": {"tasks": True}}, "whole numbers"),
])
def test_a_malformed_trial_is_refused(trusted_trials, here, extra, reason):
    kwargs = dict(extra)
    inst = kwargs.pop("installation_id", here)
    with pytest.raises(lic.LicenseError, match=reason):
        _verify(mint_test_trial(inst, **kwargs), here)


# ─── one installation ────────────────────────────────────────────────


def test_a_trial_for_another_installation_is_refused(trusted_trials, here):
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_OTHER_INSTALLATION):
        _verify(mint_test_trial("00000000-0000-4000-8000-000000000000"), here)


def test_a_trial_is_refused_when_this_installation_is_unknown(trusted_trials, here):
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_INSTALLATION_UNKNOWN):
        _verify(mint_test_trial(here), None)


def test_one_trial_per_installation_and_the_same_one_again_is_fine(trusted_trials, here):
    app = _app()
    client = TestClient(app)
    first = mint_test_trial(here, jti="t-1")
    r = client.put("/api/license", json={"token": first})
    assert r.status_code == 200, r.text
    assert installation.trials_used() == ["t-1"]

    # Removing the key does not give the installation its trial back.
    assert client.delete("/api/license/t-1").status_code == 200
    assert installation.trials_used() == ["t-1"]

    second = client.put("/api/license", json={"token": mint_test_trial(here, jti="t-2")})
    assert second.status_code == 422
    assert "already used" in second.json()["detail"]
    assert license_store.read_token() is None

    again = client.put("/api/license", json={"token": first})
    assert again.status_code == 200, again.text
    assert [k["id"] for k in again.json()["keys"]] == ["t-1"]


def test_a_second_trial_in_the_environment_is_refused_too(trusted_trials, here):
    env = {lic.ENV_KEY: mint_test_trial(here, jti="t-1") + "," + mint_test_trial(here, jti="t-2")}
    loaded = lic.load(env, installation_id=installation.installation_id,
                      trial_gate=installation.admit_trial)
    by_id = {k.key_id: k for k in loaded.keys}
    assert by_id["t-1"].problem is None
    assert by_id["t-2"].problem == lic.TRIAL_ALREADY_USED


def test_a_trial_is_refused_when_the_ledger_cannot_be_read(trusted_trials, here, monkeypatch):
    def broken():
        raise OSError("database is down")

    token = mint_test_trial(here)
    monkeypatch.setattr(installation, "_engine", broken)
    loaded = lic.load({lic.ENV_KEY: token}, installation_id=lambda: here,
                      trial_gate=installation.admit_trial)
    assert loaded.license is None
    assert loaded.keys[0].problem == installation.LEDGER_UNREADABLE


def test_two_processes_cannot_both_take_the_installation_s_trial(trusted_trials, here,
                                                                  monkeypatch):
    """Review of #13, I2: the read said "no trial yet" in both processes; the
    unique index lets only one insert through, and the loser is refused."""
    import sqlalchemy as sa

    with installation._engine().begin() as conn:  # the other process won
        conn.execute(sa.text("INSERT INTO license_trials (jti, installation_id, accepted_at) "
                             "VALUES ('t-other', :i, CURRENT_TIMESTAMP)"), {"i": here})
    real = installation._recorded
    calls: list[int] = []

    def stale(conn, inst, jti):
        calls.append(1)
        return (set(), False) if len(calls) == 1 else real(conn, inst, jti)

    monkeypatch.setattr(installation, "_recorded", stale)
    lic_ = _verify(mint_test_trial(here, jti="t-mine"), here)
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_ALREADY_USED):
        installation.admit_trial(lic_)
    assert installation.trials_used() == ["t-other"]


def test_the_same_trial_admitted_by_two_processes_at_once_is_accepted(trusted_trials, here,
                                                                       monkeypatch):
    import sqlalchemy as sa

    with installation._engine().begin() as conn:
        conn.execute(sa.text("INSERT INTO license_trials (jti, installation_id, accepted_at) "
                             "VALUES ('t-1', :i, CURRENT_TIMESTAMP)"), {"i": here})
    real = installation._recorded
    calls: list[int] = []

    def stale(conn, inst, jti):
        calls.append(1)
        return (set(), False) if len(calls) == 1 else real(conn, inst, jti)

    monkeypatch.setattr(installation, "_recorded", stale)
    installation.admit_trial(_verify(mint_test_trial(here, jti="t-1"), here))


def test_a_failed_save_does_not_use_up_the_trial(trusted_trials, here, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(license_store, "save_tokens", broken)
    client = TestClient(_app(), raise_server_exceptions=False)
    r = client.put("/api/license", json={"token": mint_test_trial(here, jti="t-1")})
    assert r.status_code == 500
    assert installation.trials_used() == []


def test_a_trial_taken_elsewhere_between_the_check_and_the_record_is_not_kept(
        trusted_trials, here, monkeypatch):
    """The key is saved, then recording it loses to another process: the store
    is put back and the administrator is told."""
    real = installation.admit_trial

    def other_process_won(lic_, *, record=True):
        if record:
            raise lic.LicenseError(lic.TRIAL_ALREADY_USED)
        real(lic_, record=False)

    monkeypatch.setattr(installation, "admit_trial", other_process_won)
    r = TestClient(_app()).put("/api/license", json={"token": mint_test_trial(here)})
    assert r.status_code == 422
    assert "already used" in r.json()["detail"]
    assert license_store.read_tokens() == []


# ─── the clock (Review of #13, I4) ───────────────────────────────────


class _Clock:
    def __init__(self) -> None:
        from datetime import UTC, datetime

        self.now = datetime.now(UTC)

    def __call__(self):
        return self.now


@pytest.fixture()
def clock(monkeypatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(installation, "_now", c)
    return c


def test_a_clock_set_back_more_than_a_day_turns_trials_off(trusted_trials, here, clock):
    from datetime import timedelta

    trial = _verify(mint_test_trial(here, jti="t-1"), here)
    installation.admit_trial(trial)
    clock.now += timedelta(days=5)
    installation.admit_trial(trial)  # read again at a later start-up: the mark moves
    clock.now -= timedelta(days=3)
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_CLOCK_BEHIND):
        installation.admit_trial(trial)
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_CLOCK_BEHIND):
        installation.observe_clock()


def test_a_clock_a_few_hours_behind_is_tolerated(trusted_trials, here, clock):
    from datetime import timedelta

    trial = _verify(mint_test_trial(here, jti="t-1"), here)
    installation.admit_trial(trial)
    clock.now -= timedelta(hours=20)
    installation.admit_trial(trial)


def test_the_acceptance_of_the_trial_is_itself_a_time_seen(trusted_trials, here, clock):
    """Even with no mark stored yet, a clock behind the day the trial was
    accepted is caught."""
    from datetime import timedelta

    import sqlalchemy as sa

    trial = _verify(mint_test_trial(here, jti="t-1"), here)
    installation.admit_trial(trial)
    with installation._engine().begin() as conn:
        conn.execute(sa.text("UPDATE installation SET clock_high_water = NULL"))
    clock.now -= timedelta(days=2)
    with pytest.raises(lic.LicenseError, match=lic.TRIAL_CLOCK_BEHIND):
        installation.admit_trial(trial)


def test_the_page_says_the_clock_is_behind(trusted_trials, here, clock):
    from datetime import timedelta

    installation.observe_clock()
    clock.now -= timedelta(days=2)
    r = TestClient(_app()).put("/api/license", json={"token": mint_test_trial(here)})
    assert r.status_code == 422
    assert "clock" in r.json()["detail"]
    assert installation.trials_used() == []


def test_a_clock_behind_never_touches_a_paid_key(trusted_trials, here, clock):
    from datetime import timedelta

    installation.observe_clock()
    clock.now -= timedelta(days=30)
    r = TestClient(_app()).put("/api/license", json={"token": mint_test_license(["sso"])})
    assert r.status_code == 200, r.text


def test_a_paid_licence_without_factory_after_a_used_trial_leaves_factory_off(
        trusted_trials, here):
    app = _app()
    client = TestClient(app)
    client.put("/api/license", json={"token": mint_test_trial(here, jti="t-1")})
    assert runtime(app).license.grants("factory")
    client.delete("/api/license/t-1")
    r = client.put("/api/license", json={"token": mint_test_license(["sso", "analytics"])})
    assert r.json()["license"]["features"] == ["analytics", "sso"]
    assert not runtime(app).license.grants("factory")


# ─── seats ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("extra", [{"seats": 500}, {"sso_seats": 500}, {"customer": "x"}])
def test_a_trial_with_a_claim_outside_its_format_is_refused(trusted_trials, here, extra):
    """The trial format is closed (design §17.6 item 10): a claim it does not
    name, a seat count above all, refuses the key instead of being ignored."""
    with pytest.raises(lic.LicenseError, match="may not carry " + next(iter(extra))):
        _verify(mint_test_trial(here, **extra), here)


def test_a_trial_never_grants_seats(trusted_trials, here):
    token = mint_test_trial(here)
    got = _verify(token, here)
    assert (got.seats, got.sso_seats) == (seats.FREE_SEATS, allowance.FREE_SSO_SEATS)

    loaded = lic.load({lic.ENV_KEY: token}, installation_id=lambda: here,
                      trial_gate=installation.admit_trial)
    apply_license(FastAPI(), loaded)
    assert seats.current_limits() == seats.COMMUNITY_LIMITS
    assert allowance.effective() == (allowance.FREE_SSO_SEATS, False)


def test_a_trial_beside_a_paid_key_adds_features_and_no_seats(trusted_trials, here):
    paid = mint_test_license(["sso"], seats=12)
    trial = mint_test_trial(here)
    loaded = lic.load({lic.ENV_KEY: paid + "\n" + trial}, installation_id=lambda: here,
                      trial_gate=installation.admit_trial)
    assert loaded.license.features == frozenset({"sso", "factory"})
    assert loaded.license.seats == 12
    apply_license(FastAPI(), loaded)
    assert seats.current_limits().seats == 12


def test_a_trial_beside_an_unlimited_paid_key_leaves_it_unlimited(trusted_trials, here):
    loaded = lic.load({lic.ENV_KEY: mint_legacy_license(["sso"]) + "," + mint_test_trial(here)},
                      installation_id=lambda: here, trial_gate=installation.admit_trial)
    apply_license(FastAPI(), loaded)
    assert seats.current_limits().seats is None


# ─── what the licence page shows ─────────────────────────────────────


def test_the_page_shows_the_trial_its_limits_and_the_installation_id(trusted_trials, here):
    token = mint_test_trial(here, jti="t-1", limits={"tasks": 2, "repos": 1})
    app = _app()
    r = TestClient(app).put("/api/license", json={"token": token})
    assert r.status_code == 200, r.text
    assert token.split(".")[2] not in r.text
    body = r.json()
    assert body["installation_id"] == here
    (key,) = body["keys"]
    assert key["type"] == "trial"
    assert key["limits"] == {"tasks": 2, "repos": 1}
    assert key["features"] == ["factory"]
    assert key["seats"] == seats.FREE_SEATS
    assert key["removable"] is True


def test_with_no_trial_key_configured_the_ui_says_so(monkeypatch, here):
    monkeypatch.setattr(lic, "TRIAL_PUBLIC_KEYS", {})
    r = TestClient(_app()).put("/api/license", json={"token": mint_test_trial(here)})
    assert r.status_code == 422
    assert "does not accept trial keys" in r.json()["detail"]


def test_the_trial_kid_is_the_one_the_tests_trust():
    assert TRIAL_KID.startswith(lic.TRIAL_KID_PREFIX)
