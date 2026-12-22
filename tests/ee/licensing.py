# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Throwaway licensing keypairs for tests.

Every test that needs a licence signs one with a key generated here and
points `src.ee.license.PUBLIC_KEY_PEM` at its public half. Nothing in the
test suite reads, or could produce a token for, the real key — a token minted
here does NOT verify against the embedded public key, which is itself
asserted in tests/ee/test_the_licence_gate.py.

Trial keys are signed by a SECOND throwaway pair, entered in
`src.ee.license.TRIAL_PUBLIC_KEYS` (the production trial key only, in the
repository) under
:data:`TRIAL_KID` for the length of one test.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
)

from scripts.ee_mint_license import mint

TEST_KEY = Ed25519PrivateKey.generate()
TEST_PUBLIC_PEM = TEST_KEY.public_key().public_bytes(
    Encoding.PEM, PublicFormat.SubjectPublicKeyInfo,
).decode("ascii")

CUSTOMER = "Test Customer Ltd"

TRIAL_KEY = Ed25519PrivateKey.generate()
TRIAL_PUBLIC_PEM = TRIAL_KEY.public_key().public_bytes(
    Encoding.PEM, PublicFormat.SubjectPublicKeyInfo,
).decode("ascii")
TRIAL_KID = "trial-test-1"


def mint_test_license(
    features: Iterable[str] = ("sso", "analytics"),
    *,
    days: int = 30,
    customer: str = CUSTOMER,
    now: datetime | None = None,
    not_before: datetime | None = None,
    key: Ed25519PrivateKey = TEST_KEY,
    seats: int | None = None,
    sso_seats: int | None = None,
    jti: str | None = None,
) -> str:
    return mint(key, customer=customer, features=features, days=days,
                now=now, not_before=not_before, seats=seats, sso_seats=sso_seats,
                jti=jti)


def mint_legacy_license(
    features: Iterable[str] = ("sso", "analytics"),
    *,
    days: int = 30,
    customer: str = CUSTOMER,
    seats: int | None = None,
    sso_seats: int | None = None,
    key: Ed25519PrivateKey = TEST_KEY,
) -> str:
    """A paid key as minted before keys were sold one module at a time: no
    `kid` in the header and `iat` before LEGACY_UNLIMITED_SEATS_BEFORE, so it
    is unlimited without a `seats` claim. It expires `days` from NOW, so the
    test does not depend on today's date."""
    from src.ee.license import LEGACY_UNLIMITED_SEATS_BEFORE

    issued = int(LEGACY_UNLIMITED_SEATS_BEFORE.timestamp()) - 30 * 86_400
    claims: dict[str, Any] = {
        "iss": "celmis-licensing", "sub": customer, "features": sorted(set(features)),
        "iat": issued, "exp": int(time.time()) + days * 86_400,
    }
    if seats is not None:
        claims["seats"] = seats
    if sso_seats is not None:
        claims["sso_seats"] = sso_seats
    return jwt.encode(claims, key, algorithm="EdDSA")


def mint_test_trial(
    installation_id: str,
    *,
    jti: str = "trial-0001",
    features: Iterable[str] = ("factory",),
    limits: Any = None,
    days: int = 9,
    key: Ed25519PrivateKey = TRIAL_KEY,
    kid: str | None = TRIAL_KID,
    trial: Any = True,
    now: int | None = None,
    **extra: Any,
) -> str:
    """A trial key as the issuer would sign it. Every claim can be bent, so
    tests can try what the verifier must refuse; `trial=None` / `kid=None`
    leave the claim / the header out."""
    issued = int(time.time()) if now is None else now
    claims: dict[str, Any] = {
        "iss": "celmis-licensing", "sub": "Trial Org", "features": list(features),
        "iat": issued, "exp": issued + days * 86_400, "jti": jti,
        "installation_id": installation_id,
        "limits": {"tasks": 2, "repos": 1} if limits is None else limits,
        **extra,
    }
    if trial is not None:
        claims["trial"] = trial
    headers = {"kid": kid} if kid is not None else None
    return jwt.encode(claims, key, algorithm="EdDSA", headers=headers)


def trust_test_trial_key(mp) -> None:
    """Make src.ee.license accept trial tokens signed with TRIAL_KEY, for one test."""
    from src.ee import license as lic

    mp.setitem(lic.TRIAL_PUBLIC_KEYS, TRIAL_KID, TRIAL_PUBLIC_PEM)
    mp.setitem(lic.TRIAL_KEY_LAST_DAY, TRIAL_KID, datetime(2999, 1, 1, tzinfo=UTC))


def trust_test_key(mp) -> None:
    """Make src.ee.license accept tokens signed with TEST_KEY. `mp` is a
    pytest MonkeyPatch, so the real key comes back when the test ends."""
    from src.ee import license as lic

    mp.setattr(lic, "PUBLIC_KEY_PEM", TEST_PUBLIC_PEM)


def isolate_license_store(mp, directory) -> object:
    """Point the UI licence slot (src/ee/license_store.py) at an empty,
    throwaway credential store under `directory`, so no test reads — or
    writes — the developer's real one. Returns the store."""
    from cryptography.fernet import Fernet

    from src.credentials.store import CredentialStore
    from src.ee import license_store

    store = CredentialStore(Path(directory) / "credentials.db", Fernet.generate_key())
    mp.setattr(license_store, "get_store", lambda: store)
    return store


def isolate_installation_db(mp, directory) -> object:
    """Point src/ee/installation.py at an empty SQLite database under
    `directory`, its tables made by the migration that makes them in
    Postgres. Returns the engine."""
    import importlib.util

    import sqlalchemy as sa
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    from src.ee import installation

    root = Path(__file__).resolve().parents[2]
    path = root / "alembic" / "versions" / "b8e4f1a6c2d7_installation_and_license_trials.py"
    spec = importlib.util.spec_from_file_location("migration_b8e4f1a6c2d7", path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = sa.create_engine(f"sqlite:///{Path(directory) / 'installation.db'}")
    with engine.begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
    mp.setattr(installation, "_engine", lambda: engine)
    return engine
