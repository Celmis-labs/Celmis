# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The enterprise licence: an offline, signed token, checked at start-up.

WHAT A LICENCE IS
-----------------
A JWT signed with Ed25519 (``alg: EdDSA``) by a private key that never enters
this repository. Its claims:

    iss       "celmis-licensing" — nothing else is a Celmis licence
    sub       the customer, as it is shown to an administrator
    features  the enterprise features it grants, e.g. ["sso", "analytics", "sharing"]
    iat, exp  required; nbf optional
    seats     optional, a positive integer — how many people the installation
              may hold. Absent: unlimited ONLY on a key issued before modules
              were sold one by one (:func:`is_legacy_key`: no ``kid`` in its
              header and ``iat`` before :data:`LEGACY_UNLIMITED_SEATS_BEFORE`),
              so every licence issued before seats existed keeps working
              unchanged. On any newer key an absent claim adds NO seats (the
              key gives FREE_SEATS), so buying one module does not lift the
              installation's seat limit. Without a licence the limit is
              FREE_SEATS (src/users/seats.py). A licence never gives LESS than
              that: the limit in force is the larger of the claim and
              FREE_SEATS.
    sso_seats optional, a positive integer — how many people may sign in
              through single sign-on. Absent on a licence that grants "sso":
              unlimited. A licence that does not grant "sso" leaves the free
              SSO allowance in force (FREE_SSO_SEATS), and a licence never
              gives less than that either.

Both limits only ever refuse ADDING a person (src/users/seats.py); nobody who
already has an account is disabled by a limit or by the end of a licence.

    kid       (JWT header) optional; ``trial-…`` marks a trial key (below).
              ``scripts/ee_mint_license.py`` writes :data:`MAIN_KID` on every
              paid key it mints, which is what tells a new key from a legacy
              one for the seats rule above.
    trial     optional on a paid key: absent, false or null.
    jti       optional, the key's id: how the UI names it and removes it from the
              set. A key without one (minted before it existed) is named by
              the first 16 hex digits of the sha256 of the token instead —
              never by the token.

A claim that is PRESENT but not a positive integer up to MAX_SEATS (a float, a
string, a boolean, zero, null, too large) fails CLOSED: it is read as the
community limit, and logged at ERROR by claim name — never by token, never by
value. A malformed limit must not be the way to unlimited seats; refusing the
whole licence for it would instead take SSO and analytics away from somebody
who paid for them, so the rest of the licence stays in force. A claim that is
absent is the only unlimited (for ``seats``: only on a legacy key).

It is verified here, against :data:`PUBLIC_KEY_PEM`, and nowhere else. There
is no call home and no revocation list: self-hosting has to work in a closed
network, so the only facts a licence can carry are the ones signed into it.

A SET OF KEYS
-------------
An installation holds several keys at once, so that paid modules can be
bought one by one and a trial key can sit beside a paid licence. Each key is
verified on its own; one that does not verify (or has expired) is reported
by its id and reason and takes away only its own features. What is in force
is the AGGREGATE (:func:`combine`):

* features — the union of the features of every valid key;
* seats / sso_seats — from the PAID keys only, the most generous of them
  (an unlimited key wins). No paid key: the community limits. Each key's
  limit lapses with that key, so the limit in force follows the keys that
  are still valid (src/users/seats.py, src/ee/sso/allowance.py).

A TRIAL KEY
-----------
A key whose JWT header ``kid`` starts with ``trial-`` and that claims
``trial: true``. It is verified against :data:`TRIAL_PUBLIC_KEYS` selected by
``kid`` — never against :data:`PUBLIC_KEY_PEM` — and a ``trial-`` kid without
``trial: true``, or ``trial: true`` under any other kid, is refused.

The trial issuer is an online service, so its signing key is the one more
likely to leak; what that key can sign is therefore pinned HERE, not trusted
from the token. Anything else signed with it is refused:

    features        exactly ["factory"] (:data:`TRIAL_FEATURES`)
    exp - iat       at most TRIAL_MAX_DAYS (14) days, plus LEEWAY_SECONDS
    installation_id the installation it was issued for (src/ee/installation.py)
    jti             its id
    limits          exactly the names of :data:`TRIAL_MAX_LIMITS`, each a whole
                    number no larger than that: {"tasks": 2, "repos": 1}
    nothing else    a claim outside :data:`TRIAL_CLAIMS` (``seats``, say) is
                    refused, not ignored: the schema is closed
    iat             no later than the last day of its ``kid``
                    (:data:`TRIAL_KEY_LAST_DAY`): each trial issuer key signs
                    trials for 12 months, then a new kid ships in a new build

(The design document draft names the installation claim ``inst`` and the
limits ``factory_limits``; this verifier, and the mint script's trial mode
that pins the format from the issuer's side, use ``installation_id`` and
``limits``.) The limits are carried and shown here; the Software Factory
pipeline enforces them, with ``license_trials.tasks_used``, when it exists —
TODO(factory pipeline): nothing enforces them yet.

A trial never grants seats: whatever it claims, its seats and sso_seats are
the free limits and it is left out of the seat aggregate. A trial issued for
another installation is refused, and so is a second trial on an installation
that already used one, and every trial while the clock is more than a day
behind the latest time seen (src/ee/installation.py). "One per installation"
is as strong as the database it is recorded in: a copy of the database
carries the same installation id and the same record, so the same trial
works on the copy too. Nothing offline can tell the two apart.

WHERE IT COMES FROM
-------------------
``CELMIS_LICENSE_KEY`` (the tokens themselves) or ``CELMIS_LICENSE_FILE`` (a
path to a file holding them), or — when neither is set — the tokens a global
admin entered on ``/admin/health`` (``src/ee/license_store.py``). Several
tokens are separated by commas and/or whitespace (a JWT holds neither). The
variable wins over the file — it is the one a container orchestrator injects,
and a stale file left in a volume must not outrank it — and either
environment source wins over the UI, which refuses to save while one is set.

The environment is read at start-up only. A key taken out of
``CELMIS_LICENSE_KEY`` / ``CELMIS_LICENSE_FILE`` stays in force in a running
process until it restarts: the per-request check in src/ee/__init__.py asks
the set read at start-up (and each key's expiry), not the variable. A key
removed in the UI is taken out at once.

WHAT IT IS NOT
--------------
Not an authorisation boundary. A licence decides which routers are MOUNTED
(see ``src/ee/__init__.py``); every endpoint behind it still does its own
401/403. It is also not secret: the token names a customer and some features,
so it is kept out of the logs anyway, but holding one grants nothing a
signature check did not.

THE FAILURE DIRECTION
---------------------
Anything that is not a valid licence — absent, unreadable, wrong signature,
wrong algorithm, wrong issuer, expired, not yet valid, no features — is the
community edition. The process starts either way: an expired licence must not
take an installation down, it must take the enterprise features away and say
so in the log.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from src.ee.sso.allowance import FREE_SSO_SEATS
from src.users.seats import FREE_SEATS

logger = logging.getLogger(__name__)

#: The licensing public key. The matching private key is held by the owner,
#: outside the repository. Replacing this constant is the only way to accept
#: a licence somebody else signed — which is exactly what LICENSE_EE §2
#: forbids, and what tests do with a throwaway keypair.
PUBLIC_KEY_PEM = """\
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAu7TmMc2m1o3FT2UEXgZoQ6c+DE9gInyHyp0xDEfsYbs=
-----END PUBLIC KEY-----
"""

#: Trial verification keys: JWT header ``kid`` → Ed25519 public key (PEM).
#: The trial issuer's production key, one kid a year: a new key ships under a
#: new kid in a new build, and the old kid goes once no trial it signed can
#: still be in force. With none here every trial key is refused, with a reason
#: that says so. A trial key is never checked against PUBLIC_KEY_PEM.
TRIAL_PUBLIC_KEYS: dict[str, str] = {
    "trial-2027-1": """\
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEA9FpDvU194+6nXkKqjsBZIaauu8Ln+TpiNKEKdu3tddg=
-----END PUBLIC KEY-----
""",
}

#: The last day each trial kid signs a trial on (its ``iat``), 12 months
#: after the key was made; a kid not named here signs none. A trial it signed
#: on that day still runs out by its own ``exp``, at most 14 days later.
TRIAL_KEY_LAST_DAY: dict[str, datetime] = {
    "trial-2027-1": datetime(2027, 12, 22, tzinfo=UTC),
}

#: The ``kid`` prefix that marks a trial key.
TRIAL_KID_PREFIX = "trial-"
#: The ``kid`` scripts/ee_mint_license.py writes on every paid key. Any kid
#: that is not a trial kid is checked against PUBLIC_KEY_PEM; its presence is
#: what makes a key "new" for the seats rule (:func:`is_legacy_key`).
MAIN_KID = "celmis-main-1"

#: What a trial key may grant, at most (see "A TRIAL KEY"): the features,
#: exactly; the lifetime; and each limit, by name, exactly these names.
TRIAL_FEATURES: frozenset[str] = frozenset({"factory"})
TRIAL_MAX_DAYS = 14
TRIAL_MAX_LIMITS: dict[str, int] = {"tasks": 2, "repos": 1}
#: Every claim a trial key may carry; any other one refuses the key.
TRIAL_CLAIMS: frozenset[str] = frozenset({
    "iss", "sub", "iat", "exp", "nbf", "jti", "trial", "features", "installation_id", "limits",
})

#: A paid key without a ``seats`` claim is unlimited only when it was issued
#: before this date AND carries no ``kid`` — i.e. it was minted before keys
#: were sold one module at a time (release after 3.2.10). Every key minted
#: since carries MAIN_KID, and without ``seats`` it adds no seats.
LEGACY_UNLIMITED_SEATS_BEFORE = datetime(2026, 12, 22, tzinfo=UTC)

ISSUER = "celmis-licensing"
ALGORITHM = "EdDSA"

#: Enterprise features this build knows. A licence may name others (a newer
#: licence on an older build); they are ignored, not refused. A known feature
#: with nothing to mount yet (``factory_outcomes``) is granted and mounts nothing.
KNOWN_FEATURES: tuple[str, ...] = ("sso", "analytics", "sharing", "factory",
                                   "factory_outcomes")

#: The largest `seats` / `sso_seats` a licence may carry. A bigger number is
#: not a limit anybody meant, so the claim is ignored like any malformed one.
MAX_SEATS = 1_000_000

ENV_KEY = "CELMIS_LICENSE_KEY"
ENV_FILE = "CELMIS_LICENSE_FILE"

#: Clock skew tolerated on exp / nbf / iat.
LEEWAY_SECONDS = 60
#: A licence token is a few hundred bytes. Anything far larger is not one,
#: and is not worth handing to a parser.
_MAX_TOKEN_BYTES = 16 * 1024
#: Keys one installation holds at most; the rest are reported and ignored.
MAX_KEYS = 32
#: A licence file holds at most MAX_KEYS tokens.
_MAX_FILE_BYTES = MAX_KEYS * _MAX_TOKEN_BYTES
#: A `jti` (or a trial `limits` name) used as the key's id must look like one:
#: it is shown in the UI, written to the log and used in a URL.
_ID_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
_LIMIT_NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
#: Limit values a trial may carry; above this it is not a limit anybody meant.
_MAX_LIMIT = 1_000_000

#: Reasons a trial is refused that the UI words for the administrator.
TRIAL_KEYS_NOT_CONFIGURED = "trial keys are not accepted by this build"
TRIAL_ALREADY_USED = "a trial was already used on this installation"
TRIAL_OTHER_INSTALLATION = "the trial was issued for another installation"
TRIAL_INSTALLATION_UNKNOWN = "this installation's id could not be read"
TRIAL_CLOCK_BEHIND = "the clock is more than a day behind the latest time seen"


class LicenseError(Exception):
    """The token is not a valid Celmis licence. The message never contains it."""


@dataclass(frozen=True)
class License:
    """One verified key — or, built by :func:`combine`, the aggregate of a
    set of them (then ``paid_keys`` is not None)."""

    customer: str
    features: frozenset[str]
    issued_at: datetime
    expires_at: datetime
    not_before: datetime | None = None
    #: How many people the installation may hold under this licence — the
    #: limit in force, never below FREE_SEATS; None = unlimited.
    seats: int | None = None
    #: How many may sign in through single sign-on — never below
    #: FREE_SSO_SEATS; None = unlimited (only meaningful when the licence
    #: grants "sso").
    sso_seats: int | None = None
    #: The key's id: its `jti`, or a hash of the token for a key without one.
    key_id: str = ""
    #: A trial key (see the module docstring): never any seats.
    trial: bool = False
    #: The installation a trial was issued for.
    installation_id: str | None = None
    #: A trial's `limits`, as (name, value) pairs — kept, not enforced here.
    limits: tuple[tuple[str, int], ...] = ()
    #: The aggregate only: feature → the latest expiry among the keys that
    #: grant it, so a feature lapses with the last key that carried it.
    feature_expiry: tuple[tuple[str, datetime], ...] = ()
    #: The aggregate only: the valid PAID keys its seats come from.
    paid_keys: tuple[License, ...] | None = None
    #: The aggregate only: every valid key, paid or trial, so what depends on
    #: the keys in force NOW (a key can lapse while the process runs) is decided
    #: per request from them and not from this snapshot.
    all_keys: tuple[License, ...] | None = None

    def grants(self, feature: str) -> bool:
        return feature in self.features

    def expired(self, now: datetime | None = None) -> bool:
        return (now or datetime.now(UTC)) >= self.expires_at

    def expires_for(self, feature: str) -> datetime:
        """When `feature` lapses: on the aggregate, with the last key granting it."""
        return dict(self.feature_expiry).get(feature, self.expires_at)

    def factory_terms(self, now: datetime | None = None) -> tuple[bool, bool, dict[str, int] | None]:
        """``(in_force, trial, limits)`` for the Software Factory at ``now``.

        Decided per feature from the keys that are live now and grant ``factory``:
        a PAID key that grants it lifts the trial's limits; a paid key for another
        module (sharing, sso) does not, and one that has lapsed does not either. A
        factory that only trial keys grant is held to the trial's ``limits``."""
        now = now or datetime.now(UTC)
        live = [k for k in (self.all_keys if self.all_keys is not None else (self,))
                if k.grants("factory") and not k.expired(now)]
        if not live:
            return False, False, None
        if any(not k.trial for k in live):
            return True, False, None
        trial = next(k for k in live)
        return True, True, (dict(trial.limits) if trial.limits else None)

    def seat_sources(self) -> tuple[License, ...]:
        """The keys whose seat claims count: the paid keys of an aggregate,
        a single paid key itself, never a trial."""
        if self.paid_keys is not None:
            return self.paid_keys
        return () if self.trial else (self,)

    @property
    def kind(self) -> str:
        return "trial" if self.trial else "paid"

    def summary(self) -> dict[str, Any]:
        """What the rest of the process may know: never the token."""
        return {
            "edition": "enterprise",
            "customer": self.customer,
            "issued_at": self.issued_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "features": sorted(self.features),
            "seats": self.seats,
            "sso_seats": self.sso_seats,
            # What the Software Factory status needs: a trial is only a trial
            # (its limits are not enforced on a paid licence) and a feature
            # lapses with its own last key, which is not the aggregate's expiry.
            "trial": self.factory_terms()[1],
            "limits": self.factory_terms()[2],
            "feature_expires": {f: self.expires_for(f).isoformat() for f in sorted(self.features)},
        }

    def sso_allowance(self, free: int) -> int | None:
        """The SSO limit this licence puts in force: its `sso_seats` claim
        (None = unlimited) when it grants single sign-on, else the free
        allowance `free` — a licence for other features lifts nothing here."""
        return self.sso_seats if self.grants("sso") else free


def _load_ed25519(pem: str) -> Ed25519PublicKey:
    key = load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, Ed25519PublicKey):  # pragma: no cover — a bad edit
        raise LicenseError("the embedded licensing key is not an Ed25519 key")
    return key


def _public_key() -> Ed25519PublicKey:
    return _load_ed25519(PUBLIC_KEY_PEM)


def _ts(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value), tz=UTC)


def _seat_claim(claims: dict[str, Any], name: str, free: int, *,
                absent: int | None = None) -> int | None:
    """`seats` / `sso_seats`: the limit this claim puts in force.

    ABSENT is `absent`: unlimited (None), except `seats` on a key that is not
    legacy (:func:`is_legacy_key`), where it is ``free``. A positive integer
    up to MAX_SEATS is that number, but never below ``free`` — a licence
    does not take away what the community edition has. PRESENT and anything
    else (a float, a string, a boolean, zero, a negative, null, a huge
    number) fails closed to ``free``, logged at ERROR BY NAME: never the
    token, never the value."""
    if name not in claims:
        return absent
    raw = claims[name]
    if type(raw) is not int or not 1 <= raw <= MAX_SEATS:
        logger.error("license_claim_malformed claim=%s — not a positive integer up "
                     "to %d; read as the community limit of %d", name, MAX_SEATS, free)
        return free
    return max(raw, free)


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()[:16]


def key_id(token: str) -> str:
    """The id a key is listed and removed by: its `jti` when it has a usable
    one, else the first 16 hex digits of the sha256 of the token. Read
    WITHOUT verifying — an id names a key, it grants nothing — so a key that
    does not verify can still be named and removed. Never the token."""
    token = (token or "").strip()
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except Exception:  # noqa: BLE001 — not a JWT: named by its hash
        return _fingerprint(token)
    jti = claims.get("jti") if isinstance(claims, dict) else None
    if isinstance(jti, str) and _ID_RE.fullmatch(jti):
        return jti
    return _fingerprint(token)


def _unverified_header(token: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise LicenseError("not a JWT") from exc
    return header if isinstance(header, dict) else {}


def is_trial_token(token: str) -> bool:
    """The token's header says it is a trial (``kid`` starts with ``trial-``).
    Unverified — only which key to check it against follows from it."""
    try:
        kid = _unverified_header((token or "").strip()).get("kid")
    except LicenseError:
        return False
    return isinstance(kid, str) and kid.startswith(TRIAL_KID_PREFIX)


def is_legacy_key(header: dict[str, Any], issued_at: datetime) -> bool:
    """A paid key minted before modules were sold one by one: no ``kid`` in
    its header and issued before :data:`LEGACY_UNLIMITED_SEATS_BEFORE`. Only
    such a key is unlimited without a ``seats`` claim."""
    return header.get("kid") is None and issued_at < LEGACY_UNLIMITED_SEATS_BEFORE


def _trial_limits(raw: Any) -> tuple[tuple[str, int], ...]:
    if not isinstance(raw, dict):
        raise LicenseError("trial limits must be an object")
    out: list[tuple[str, int]] = []
    for name, value in raw.items():
        if not isinstance(name, str) or not _LIMIT_NAME_RE.fullmatch(name):
            raise LicenseError("trial limits must be an object")
        if type(value) is not int or not 0 <= value <= _MAX_LIMIT:
            raise LicenseError("trial limits must be whole numbers")
        out.append((name, value))
    if {n for n, _ in out} != set(TRIAL_MAX_LIMITS):
        raise LicenseError("trial limits must name exactly "
                           + ", ".join(sorted(TRIAL_MAX_LIMITS)))
    for name, value in out:
        if value > TRIAL_MAX_LIMITS[name]:
            raise LicenseError(f"trial limit {name} above {TRIAL_MAX_LIMITS[name]}")
    return tuple(sorted(out))


def verify(token: str, *, installation_id: str | None = None) -> License:
    """Check `token` and return the licence it carries, or raise LicenseError.

    The algorithm is pinned to EdDSA before anything else is read, so an
    ``alg: none`` or an HS256 token "signed" with the public key is refused
    without being tried. A trial key (header ``kid`` ``trial-…``) is checked
    against :data:`TRIAL_PUBLIC_KEYS` only, and only for this installation:
    `installation_id` is this installation's id, and a trial is refused when
    it is not given.
    """
    token = (token or "").strip()
    if not token:
        raise LicenseError("empty")
    if len(token.encode("utf-8", "replace")) > _MAX_TOKEN_BYTES:
        raise LicenseError("too large to be a licence")
    header = _unverified_header(token)
    if header.get("alg") != ALGORITHM:
        raise LicenseError(f"algorithm {header.get('alg')!r} is not accepted")

    kid = header.get("kid")
    trial_kid = isinstance(kid, str) and kid.startswith(TRIAL_KID_PREFIX)
    if trial_kid:
        pem = TRIAL_PUBLIC_KEYS.get(kid)
        if not pem:
            raise LicenseError(TRIAL_KEYS_NOT_CONFIGURED if not TRIAL_PUBLIC_KEYS
                               else "trial key from an unknown issuer key")
        key = _load_ed25519(pem)
    else:
        key = _public_key()

    options: dict[str, Any] = {"require": ["exp", "iat", "iss", "sub"]}
    try:
        claims = jwt.decode(
            token, key, algorithms=[ALGORITHM], issuer=ISSUER,
            leeway=LEEWAY_SECONDS, options=options,
        )
    except jwt.ExpiredSignatureError as exc:
        raise LicenseError("expired") from exc
    except jwt.ImmatureSignatureError as exc:
        raise LicenseError("not valid yet") from exc
    except jwt.InvalidIssuerError as exc:
        raise LicenseError("wrong issuer") from exc
    except jwt.InvalidSignatureError as exc:
        raise LicenseError("signature does not verify") from exc
    except jwt.PyJWTError as exc:
        raise LicenseError(f"invalid ({type(exc).__name__})") from exc

    trial_claim = claims.get("trial", False)
    if trial_kid and trial_claim is not True:
        raise LicenseError("a trial key without the trial claim")
    # A paid key may leave the claim out or say false or null; only a trial
    # kid may say anything else (and then only true, above).
    if not trial_kid and trial_claim is not False and trial_claim is not None:
        raise LicenseError("a trial claim on a key not signed as a trial")

    try:
        issued_at = _ts(claims["iat"])
        expires_at = _ts(claims["exp"])
        not_before = _ts(claims["nbf"]) if "nbf" in claims else None
    except (TypeError, ValueError, OverflowError) as exc:
        raise LicenseError("malformed time claim") from exc

    customer = claims.get("sub")
    if not isinstance(customer, str) or not customer.strip():
        raise LicenseError("no customer")
    raw = claims.get("features")
    if not isinstance(raw, list) or not all(isinstance(f, str) for f in raw):
        raise LicenseError("features must be a list of names")
    unknown = sorted(set(raw) - set(KNOWN_FEATURES))
    if unknown:
        logger.info("license_unknown_features ignored=%s", unknown)
    features = frozenset(raw) & frozenset(KNOWN_FEATURES)
    if not features:
        raise LicenseError("grants no feature this build has")

    jti = claims.get("jti")
    if not (isinstance(jti, str) and _ID_RE.fullmatch(jti)):
        # A paid key is named by its hash instead; a trial needs a real id.
        jti = None

    if not trial_kid:
        return License(
            customer=customer.strip()[:200],
            features=features,
            issued_at=issued_at,
            expires_at=expires_at,
            not_before=not_before,
            seats=_seat_claim(claims, "seats", FREE_SEATS,
                              absent=None if is_legacy_key(header, issued_at) else FREE_SEATS),
            sso_seats=_seat_claim(claims, "sso_seats", FREE_SSO_SEATS),
            key_id=jti or _fingerprint(token),
        )

    if jti is None:
        raise LicenseError("a trial key without an id (jti)")
    extra = sorted(set(claims) - TRIAL_CLAIMS)
    if extra:
        raise LicenseError("a trial key may not carry " + ", ".join(extra))
    last_day = TRIAL_KEY_LAST_DAY.get(kid)
    # The whole of the last day still signs: compare days, not instants.
    if last_day is None or issued_at.date() > last_day.date():
        raise LicenseError(f"the trial issuer key {kid} signs no trial issued after "
                           + (last_day.date().isoformat() if last_day else "its last day"))
    # What the trial signing key may sign is pinned here, not taken from the
    # token: a leaked issuer key must not be a year of every module.
    if set(raw) != TRIAL_FEATURES:
        raise LicenseError("a trial key may grant only "
                           + ", ".join(sorted(TRIAL_FEATURES)))
    if (expires_at - issued_at).total_seconds() > TRIAL_MAX_DAYS * 86_400 + LEEWAY_SECONDS:
        raise LicenseError(f"a trial key may last at most {TRIAL_MAX_DAYS} days")
    bound = claims.get("installation_id")
    if not isinstance(bound, str) or not bound.strip():
        raise LicenseError("a trial key without an installation_id")
    if installation_id is None:
        raise LicenseError(TRIAL_INSTALLATION_UNKNOWN)
    if bound.strip() != installation_id:
        raise LicenseError(TRIAL_OTHER_INSTALLATION)
    return License(
        customer=customer.strip()[:200],
        features=features,
        issued_at=issued_at,
        expires_at=expires_at,
        not_before=not_before,
        # Never any seats, whatever the claims say.
        seats=FREE_SEATS,
        sso_seats=FREE_SSO_SEATS,
        key_id=jti,
        trial=True,
        installation_id=installation_id,
        limits=_trial_limits(claims.get("limits")),
    )


def _most_generous(limits: Iterable[int | None]) -> int | None:
    values = list(limits)
    if any(v is None for v in values):
        return None
    return max(v for v in values if v is not None)


def combine(keys: Sequence[License]) -> License | None:
    """The aggregate of the VALID keys `keys`, or None when there is none.

    Features: the union. Seats and sso_seats: the most generous of the paid
    keys (None = unlimited wins); with no paid key, the community limits.
    Expiry: the latest — and per feature the latest of the keys granting it.
    """
    keys = list(keys)
    if not keys:
        return None
    features = frozenset().union(*(k.features for k in keys))
    paid = tuple(k for k in keys if not k.trial)
    if paid:
        seats = _most_generous(k.seats for k in paid)
        sso_seats = _most_generous(k.sso_allowance(FREE_SSO_SEATS) for k in paid)
    else:
        seats, sso_seats = FREE_SEATS, FREE_SSO_SEATS
    customers = list(dict.fromkeys(k.customer for k in keys))
    return License(
        customer=", ".join(customers)[:200],
        features=features,
        issued_at=min(k.issued_at for k in keys),
        expires_at=max(k.expires_at for k in keys),
        seats=seats,
        sso_seats=sso_seats,
        trial=not paid,
        limits=next((k.limits for k in keys if k.trial), ()),
        feature_expiry=tuple(sorted(
            (f, max(k.expires_at for k in keys if f in k.features)) for f in features)),
        paid_keys=paid,
        all_keys=tuple(keys),
    )


def split_tokens(text: str | None) -> list[str]:
    """Tokens separated by commas and/or whitespace (a JWT holds neither)."""
    return [t for t in re.split(r"[\s,]+", text or "") if t]


def configured_token(env: dict[str, str] | None = None) -> tuple[str | None, str]:
    """``(text, where)`` — the raw text of the variable or the file, which may
    hold several tokens (:func:`split_tokens`). `where` names the source for
    the log, never the value."""
    env = os.environ if env is None else env
    value = (env.get(ENV_KEY) or "").strip()
    if value:
        return value, ENV_KEY
    path = (env.get(ENV_FILE) or "").strip()
    if path:
        try:
            p = Path(path).expanduser()
            if p.stat().st_size > _MAX_FILE_BYTES:
                raise LicenseError("licence file too large")
            return p.read_text(encoding="utf-8").strip() or None, ENV_FILE
        except (OSError, LicenseError) as exc:
            logger.warning(
                "license_file_unreadable %s=%s err=%s — running as the community "
                "edition", ENV_FILE, path, type(exc).__name__,
            )
            return None, ENV_FILE
    return None, ""


#: Where the licence in force came from. Labels, never values.
SOURCE_ENV_KEY = "env_key"
SOURCE_ENV_FILE = "env_file"
SOURCE_UI = "ui"
_SOURCE_OF = {ENV_KEY: SOURCE_ENV_KEY, ENV_FILE: SOURCE_ENV_FILE}

#: `Loaded.problem` when the UI slot exists but could not be read.
STORED_UNREADABLE = "stored licence unreadable"


def env_source(env: dict[str, str] | None = None) -> str | None:
    """Which environment variable manages the licence, if any — set and
    non-empty, whether or not what it holds verifies. An operator who set one
    owns the licence; the UI must not store something it would shadow."""
    env = os.environ if env is None else env
    if (env.get(ENV_KEY) or "").strip():
        return SOURCE_ENV_KEY
    if (env.get(ENV_FILE) or "").strip():
        return SOURCE_ENV_FILE
    return None


@dataclass(frozen=True)
class KeyState:
    """One key of the set: its id, and either the licence it carries or why
    it is not in force. Never the token."""

    key_id: str
    license: License | None
    problem: str | None = None
    #: Read WITHOUT verifying, for a key that did not verify — so the
    #: administrator can tell which one it is. Never trusted for anything.
    kind: str = "paid"
    customer: str | None = None
    expires_at: datetime | None = None
    #: The features the key claims, read without verifying; set only for a key
    #: that did not verify. A hint for the page ("a factory key ended"), never
    #: a grant.
    features: tuple[str, ...] = ()


def _unverified_state(token: str, problem: str) -> KeyState:
    """What can be shown about a key that did not verify: its id, whether it
    says it is a trial, and the customer and expiry it claims."""
    customer: str | None = None
    expires_at: datetime | None = None
    features: tuple[str, ...] = ()
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
        raw = claims.get("features")
        if isinstance(raw, list):
            features = tuple(f for f in raw if isinstance(f, str))[:20]
        sub = claims.get("sub")
        if isinstance(sub, str) and sub.strip():
            customer = sub.strip()[:200]
        if "exp" in claims:
            expires_at = _ts(claims["exp"])
    except Exception:  # noqa: BLE001 — nothing more can be said about it
        pass
    return KeyState(key_id(token), None, problem,
                    kind="trial" if is_trial_token(token) else "paid",
                    customer=customer, expires_at=expires_at, features=features)


@dataclass(frozen=True)
class Loaded:
    """The outcome of looking for a licence: what is in force (the aggregate
    of the valid keys), where the keys came from, and — when keys were given
    and refused — why, per key in `keys` and summed up in `problem`. Never
    the token."""

    license: License | None
    source: str | None
    problem: str | None = None
    keys: tuple[KeyState, ...] = ()


#: `trial_gate(lic)`: raises LicenseError when the trial `lic` may not be in
#: force on this installation (one trial per installation), and records it
#: as used when it may. src/ee/installation.py.
TrialGate = Callable[[License], None]


def verify_set(
    tokens: Sequence[str],
    *,
    installation_id: Callable[[], str | None] | None = None,
    trial_gate: TrialGate | None = None,
) -> list[KeyState]:
    """Verify each token on its own. The installation id is asked for once,
    and only when a trial key is in the set. Duplicates count once, by the
    id of a VERIFIED key: a token that does not verify never hides a valid
    key that claims the same id (it is listed only when no key with its id
    is); beyond MAX_KEYS the rest are reported and not verified."""
    by_id: dict[str, KeyState] = {}
    inst: list[str | None] = []

    def this_installation() -> str | None:
        if not inst:
            try:
                inst.append(installation_id() if installation_id else None)
            except Exception as exc:  # noqa: BLE001 — a trial then fails closed
                logger.warning("installation_id_unreadable err=%s", type(exc).__name__)
                inst.append(None)
        return inst[0]

    def refused(state: KeyState) -> None:
        by_id.setdefault(state.key_id, state)

    for verified, token in enumerate(tokens):
        if verified >= MAX_KEYS:
            refused(_unverified_state(token, f"more than {MAX_KEYS} keys"))
            continue
        try:
            trial = is_trial_token(token)
            lic = verify(token, installation_id=this_installation() if trial else None)
            if lic.trial:
                if trial_gate is None:
                    raise LicenseError(TRIAL_INSTALLATION_UNKNOWN)
                trial_gate(lic)
        except LicenseError as exc:
            refused(_unverified_state(token, str(exc)))
            continue
        held = by_id.get(lic.key_id)
        if held is not None and held.license is not None:
            continue  # the same key again
        # A valid key takes its id over from a refused token that claimed it.
        by_id[lic.key_id] = KeyState(lic.key_id, lic, None, kind=lic.kind,
                                     customer=lic.customer, expires_at=lic.expires_at)
    return list(by_id.values())


def _problem(states: Sequence[KeyState]) -> str | None:
    reasons = list(dict.fromkeys(s.problem for s in states if s.problem))
    return "; ".join(reasons) if reasons else None


def load(
    env: dict[str, str] | None = None,
    *,
    stored: Callable[[], str | None] | None = None,
    installation_id: Callable[[], str | None] | None = None,
    trial_gate: TrialGate | None = None,
) -> Loaded:
    """The licence in force. Precedence: ``CELMIS_LICENSE_KEY`` >
    ``CELMIS_LICENSE_FILE`` > the tokens stored from the UI (`stored`).

    The environment wins even when what it holds does not verify: falling
    back to the stored tokens then would make the licence in force depend on
    whether the operator's variable happens to be valid today.

    `installation_id` and `trial_gate` are needed for a trial key only
    (without them a trial is refused); see :func:`verify_set`.
    """
    text, where = configured_token(env)
    source = _SOURCE_OF.get(where)
    if source is None and stored is not None:
        try:
            text = stored()
        except Exception as exc:  # noqa: BLE001 — a licence problem never stops the process
            # A licence may be stored but could not be read. Say so, rather
            # than look exactly like an installation that never had one.
            logger.warning("license_stored_unreadable err=%s — running as the "
                           "community edition", type(exc).__name__)
            return Loaded(None, SOURCE_UI, STORED_UNREADABLE)
        source = SOURCE_UI if split_tokens(text) else None
    tokens = split_tokens(text)
    if not tokens:
        if source is None:
            logger.info("license_absent — community edition (set %s or %s, or "
                        "enter a licence on /admin/health, to enable enterprise "
                        "features)", ENV_KEY, ENV_FILE)
            return Loaded(None, None)
        return Loaded(None, source, "licence file unreadable"
                      if source == SOURCE_ENV_FILE else "empty")

    states = verify_set(tokens, installation_id=installation_id, trial_gate=trial_gate)
    for s in states:
        if s.license is None:
            # The reason and the key's id, never the token: it names a customer.
            logger.warning(
                "license_invalid source=%s key=%s reason=%s — the features of "
                "this key are NOT mounted", source, s.key_id, s.problem,
            )
            continue
        k = s.license
        logger.info(
            "license_valid source=%s key=%s type=%s customer=%s features=%s "
            "expires_at=%s seats=%s sso_seats=%s",
            source, k.key_id, k.kind, k.customer, ",".join(sorted(k.features)),
            k.expires_at.isoformat(),
            k.seats if k.seats is not None else "unlimited",
            k.sso_seats if k.sso_seats is not None else "unlimited",
        )
    aggregate = combine([s.license for s in states if s.license is not None])
    if aggregate is None:
        logger.warning("license_none_in_force source=%s — enterprise features are "
                       "NOT mounted; running as the community edition", source)
    return Loaded(aggregate, source, _problem(states), tuple(states))


def load_license(
    env: dict[str, str] | None = None,
    *,
    stored: Callable[[], str | None] | None = None,
) -> License | None:
    """The configured licence, or None for the community edition. Logs why."""
    return load(env, stored=stored).license


__all__ = [
    "ALGORITHM",
    "ISSUER",
    "KNOWN_FEATURES",
    "LEGACY_UNLIMITED_SEATS_BEFORE",
    "MAIN_KID",
    "MAX_KEYS",
    "MAX_SEATS",
    "PUBLIC_KEY_PEM",
    "SOURCE_ENV_FILE",
    "SOURCE_ENV_KEY",
    "SOURCE_UI",
    "STORED_UNREADABLE",
    "TRIAL_ALREADY_USED",
    "TRIAL_CLOCK_BEHIND",
    "TRIAL_FEATURES",
    "TRIAL_INSTALLATION_UNKNOWN",
    "TRIAL_KEYS_NOT_CONFIGURED",
    "TRIAL_KID_PREFIX",
    "TRIAL_MAX_DAYS",
    "TRIAL_MAX_LIMITS",
    "TRIAL_OTHER_INSTALLATION",
    "TRIAL_PUBLIC_KEYS",
    "KeyState",
    "License",
    "LicenseError",
    "Loaded",
    "TrialGate",
    "combine",
    "configured_token",
    "env_source",
    "is_legacy_key",
    "is_trial_token",
    "key_id",
    "load",
    "load_license",
    "split_tokens",
    "verify",
    "verify_set",
]
