"""Mint a Celmis Enterprise licence — an EdDSA (Ed25519) JWT.

    python scripts/ee_mint_license.py --customer "Acme Corp" \
        --features sso,analytics,sharing --days 365 \
        --key ~/.celmis-ee/license-signing-key.pem

    # optional limits (people the installation may hold / sign in via SSO):
        --seats 50 --sso-seats 25

    # a trial key, as the trial issuer signs it, with the TRIAL signing key:
    python scripts/ee_mint_license.py --trial --customer "acme.example" \
        --installation-id 0f8c...-... --kid trial-2027-1 \
        --key ~/.celmis-ee/trial-signing-key.pem

Prints the token on stdout and nothing else, so it can be piped straight into
a secret store. The private key is read from `--key` and never printed; it
belongs outside this repository (the public half is embedded in
src/ee/license.py, which is the only place a licence is verified).

The claims are exactly what `src.ee.license.verify` requires: iss
"celmis-licensing", sub (the customer), features, iat, exp, and nbf when
`--not-before` is given. Each licence also gets a `jti` — a fresh random id,
or `--jti` — which is how an installation that holds several keys lists and
removes this one. `--seats` and `--sso-seats` add the optional `seats`
and `sso_seats` claims. Every paid key carries the header `kid`
"celmis-main-1": a key with a kid and no `seats` claim adds NO seats (only a
key minted before this, with no kid, is unlimited without the claim), so a
key for one module leaves the installation's seat limit where the other keys
put it. For no practical limit, give `--seats 1000000`. Leaving out
`--sso-seats` on a key that grants `sso` is still unlimited single sign-on
(bounded by the seats).

`--trial` mints a trial key in the one format the verifier accepts from the
trial signing key (src/ee/license.py, "A TRIAL KEY"): header `kid` starting
with `trial-`, `trial: true`, `features` exactly ["factory"], at most 14 days,
`installation_id`, a `jti`, and `limits` {"tasks": 2, "repos": 1} (or lower).
The trial issuer service signs the same claims; this mode is how the format
is pinned from the issuer's side and tried against a test key.

This script is AGPL: minting is not the enterprise feature, and anybody can
run it — a token signed with any key but the owner's does not verify.
"""

from __future__ import annotations

import argparse
import re
import sys
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

ISSUER = "celmis-licensing"
#: Kept in step with src/ee/license.py KNOWN_FEATURES by
#: tests/ee/test_the_licence_gate.py, rather than imported: this script must
#: run on a machine that has only the script and the key.
KNOWN_FEATURES = ("sso", "analytics", "sharing", "factory", "factory_outcomes")
#: Kept in step with src/ee/license.py MAX_SEATS by the same test.
MAX_SEATS = 1_000_000
#: The shape of a `jti` the verifier uses as the key's id (src/ee/license.py).
_JTI_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
#: Kept in step with src/ee/license.py by tests/ee/test_the_licence_gate.py.
MAIN_KID = "celmis-main-1"
TRIAL_KID_PREFIX = "trial-"
TRIAL_FEATURES = ("factory",)
TRIAL_MAX_DAYS = 14
TRIAL_MAX_LIMITS = {"tasks": 2, "repos": 1}


def mint(
    private_key: Ed25519PrivateKey,
    *,
    customer: str,
    features: Iterable[str],
    days: int,
    now: datetime | None = None,
    not_before: datetime | None = None,
    seats: int | None = None,
    sso_seats: int | None = None,
    jti: str | None = None,
    kid: str | None = MAIN_KID,
) -> str:
    """Sign a licence. Raises ValueError on input that could not verify.

    `kid=None` leaves the header out, as every key minted before 3.3 did
    (for tests of such a key; with a current `iat` it is not legacy anyway)."""
    customer = customer.strip()
    if not customer:
        raise ValueError("--customer is required")
    feats = sorted({f.strip() for f in features if f.strip()})
    if not feats:
        raise ValueError("at least one feature is required")
    unknown = sorted(set(feats) - set(KNOWN_FEATURES))
    if unknown:
        raise ValueError(f"unknown feature(s): {', '.join(unknown)}; "
                         f"known: {', '.join(KNOWN_FEATURES)}")
    if days <= 0:
        raise ValueError("--days must be positive")
    issued = (now or datetime.now(UTC)).replace(microsecond=0)
    claims: dict[str, object] = {
        "iss": ISSUER,
        "sub": customer,
        "features": feats,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(days=days)).timestamp()),
    }
    if not_before is not None:
        claims["nbf"] = int(not_before.timestamp())
    jti = uuid.uuid4().hex if jti is None else jti
    if not _JTI_RE.fullmatch(jti):
        raise ValueError("--jti must be 1-64 letters, digits or . _ : -")
    claims["jti"] = jti
    for name, value in (("seats", seats), ("sso_seats", sso_seats)):
        if value is None:
            continue
        # type(...) is int: a float or a string that compares like a number
        # would be signed, and the verifier would then read the claim as
        # malformed.
        if type(value) is not int or not 1 <= value <= MAX_SEATS:
            raise ValueError(f"--{name.replace('_', '-')} must be a whole number between 1 and {MAX_SEATS}")
        claims[name] = value
    if kid is not None and kid.startswith(TRIAL_KID_PREFIX):
        raise ValueError("a paid key's kid must not mark it as a trial")
    return jwt.encode(claims, private_key, algorithm="EdDSA",
                      headers={"kid": kid} if kid is not None else None)


def mint_trial(
    private_key: Ed25519PrivateKey,
    *,
    customer: str,
    installation_id: str,
    kid: str,
    days: int = TRIAL_MAX_DAYS,
    limits: dict[str, int] | None = None,
    jti: str | None = None,
    now: datetime | None = None,
) -> str:
    """Sign a trial key, with the TRIAL signing key. Raises ValueError on
    anything the verifier would refuse from it."""
    customer = customer.strip()
    if not customer:
        raise ValueError("--customer is required")
    installation_id = installation_id.strip()
    if not installation_id:
        raise ValueError("--installation-id is required for a trial")
    if not kid.startswith(TRIAL_KID_PREFIX):
        raise ValueError(f"--kid must start with {TRIAL_KID_PREFIX!r} for a trial")
    if not 1 <= days <= TRIAL_MAX_DAYS:
        raise ValueError(f"a trial lasts 1 to {TRIAL_MAX_DAYS} days")
    limits = dict(TRIAL_MAX_LIMITS if limits is None else limits)
    if set(limits) != set(TRIAL_MAX_LIMITS) or any(
            type(v) is not int or not 0 <= v <= TRIAL_MAX_LIMITS[k] for k, v in limits.items()):
        raise ValueError(f"trial limits are {TRIAL_MAX_LIMITS} or lower")
    jti = uuid.uuid4().hex if jti is None else jti
    if not _JTI_RE.fullmatch(jti):
        raise ValueError("--jti must be 1-64 letters, digits or . _ : -")
    issued = (now or datetime.now(UTC)).replace(microsecond=0)
    claims: dict[str, object] = {
        "iss": ISSUER,
        "sub": customer,
        "features": list(TRIAL_FEATURES),
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(days=days)).timestamp()),
        "jti": jti,
        "trial": True,
        "installation_id": installation_id,
        "limits": limits,
    }
    return jwt.encode(claims, private_key, algorithm="EdDSA", headers={"kid": kid})


def _load_key(path: str) -> Ed25519PrivateKey:
    data = Path(path).expanduser().read_bytes()
    key = load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the signing key is not an Ed25519 private key")
    return key


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--customer", required=True)
    ap.add_argument("--features", help="comma-separated, e.g. sso,analytics,sharing "
                    "(required unless --trial)")
    ap.add_argument("--days", type=int, help="default: 365, or 14 for a trial")
    ap.add_argument("--key", required=True, help="path to the Ed25519 private key (PEM)")
    ap.add_argument("--not-before", help="ISO date the licence starts (optional)")
    ap.add_argument("--seats", type=int,
                    help="people the installation may hold (omit: no seats beyond "
                         "the community limit)")
    ap.add_argument("--sso-seats", type=int, dest="sso_seats",
                    help="people who may sign in through SSO (omit: unlimited)")
    ap.add_argument("--jti", help="the key's id (omit: a random one)")
    ap.add_argument("--trial", action="store_true",
                    help="mint a trial key (needs --installation-id and --kid)")
    ap.add_argument("--installation-id", dest="installation_id",
                    help="the installation a trial is for (shown on /admin/health)")
    ap.add_argument("--kid", help="a trial key's header kid, e.g. trial-2027-1")
    args = ap.parse_args(argv)
    if args.trial:
        try:
            token = mint_trial(_load_key(args.key), customer=args.customer,
                               installation_id=args.installation_id or "",
                               kid=args.kid or "",
                               days=TRIAL_MAX_DAYS if args.days is None else args.days,
                               jti=args.jti)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(token)
        return 0
    if not args.features:
        print("error: --features is required", file=sys.stderr)
        return 2
    try:
        nbf = datetime.fromisoformat(args.not_before) if args.not_before else None
        if nbf is not None and nbf.tzinfo is None:
            nbf = nbf.replace(tzinfo=UTC)
        token = mint(_load_key(args.key), customer=args.customer,
                     features=args.features.split(","),
                     days=365 if args.days is None else args.days,
                     not_before=nbf, seats=args.seats, sso_seats=args.sso_seats,
                     jti=args.jti)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
