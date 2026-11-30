# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Generic OIDC (Keycloak et al.) id_token verification.

The web app (next-auth) runs the OIDC dance and forwards the id_token to
``POST /api/auth/oidc`` (src/ee/sso/router.py). Here the token is checked against the issuer's own
signing keys — not against a tokeninfo endpoint, which a self-hosted IdP may
not have — and the claims are handed back only if all of these hold:

  * the signature verifies with a key from the issuer's JWKS,
  * ``iss`` equals the configured issuer (a trailing slash on either side is
    ignored: Auth0 and Azure AD v1 put one in ``iss``, Keycloak does not),
  * ``aud`` contains the client id, as OIDC Core requires of an id_token; when
    ``aud`` names several audiences, ``azp`` must also be the client id,
  * a Keycloak ``typ`` claim, when present, is ``ID``: a Keycloak access token
    for the same client carries the user's email too and must not pass as an
    id_token,
  * ``exp`` is in the future (PyJWT, with a small leeway).

Configuration is env-only and the feature is off unless both the issuer and
the client id are set:

    OIDC_ISSUER        e.g. https://sso.example.com/realms/celmis
    OIDC_CLIENT_ID     e.g. celmis-web
    OIDC_ADMIN_ROLE    optional — a role/group that grants global is_admin
    OIDC_ADMIN_ROLE_SYNC  optional "true" — also REVOKE is_admin when absent
    OIDC_TRUSTED_EMAIL_DOMAINS  optional — comma list of domains whose
                       addresses count as verified (the IdP admin hands them out)
    OIDC_REQUIRE_VERIFIED_EMAIL  optional "false" — trust every address the
                       IdP sends, verified or not
    OIDC_LINK_TRUSTED_DOMAINS  optional "true" — an address on a trusted
                       domain may also link an account that has never been
                       signed in to, and redeem its invites, without
                       email_verified (see `may_attach_by_domain`)

The web side reads the same values as ``AUTH_OIDC_ISSUER`` /
``AUTH_OIDC_CLIENT_ID``; those names are accepted here as a fallback so one
``.env`` can serve both containers.

Discovery and JWKS are fetched through :func:`src.http.build_client` with
the issuer's host as the one extra allowed destination — it came from the
operator's configuration, not from the token.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt

logger = logging.getLogger(__name__)

#: How long a fetched JWKS is trusted before it is fetched again. An unknown
#: ``kid`` forces a refetch regardless (key rotation), rate-limited below.
JWKS_TTL_SECONDS = 3600
#: Minimum gap between forced refetches, so a stream of tokens with a junk
#: ``kid`` cannot turn the endpoint into a JWKS-fetching amplifier.
JWKS_MIN_REFRESH_SECONDS = 30
#: Clock skew tolerated on exp/iat/nbf.
LEEWAY_SECONDS = 30

_ALLOWED_ALGS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
                 "ES256", "ES384", "ES512"]


class OidcError(Exception):
    """The token was refused. The message is safe to log, not to echo."""


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    admin_role: str = ""
    admin_role_sync: bool = False
    require_verified_email: bool = True
    trusted_email_domains: frozenset[str] = frozenset()
    link_trusted_domains: bool = False


def _env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def oidc_config() -> OidcConfig | None:
    """The configured provider, or None when OIDC sign-in is off."""
    # Stripped once here: it is the identity key stored in users.oidc_iss and
    # the base of the discovery URL. The `iss` comparison ignores the slash.
    issuer = _env("OIDC_ISSUER", "AUTH_OIDC_ISSUER").rstrip("/")
    client_id = _env("OIDC_CLIENT_ID", "AUTH_OIDC_CLIENT_ID")
    if not issuer or not client_id:
        return None
    return OidcConfig(
        issuer=issuer,
        client_id=client_id,
        admin_role=_env("OIDC_ADMIN_ROLE"),
        admin_role_sync=_env("OIDC_ADMIN_ROLE_SYNC").lower() in ("1", "true", "yes"),
        require_verified_email=_env(
            "OIDC_REQUIRE_VERIFIED_EMAIL", "AUTH_OIDC_REQUIRE_VERIFIED_EMAIL",
        ).lower() not in ("0", "false", "no"),
        trusted_email_domains=frozenset(
            d.strip().lower().lstrip("@")
            for d in _env("OIDC_TRUSTED_EMAIL_DOMAINS",
                          "AUTH_OIDC_TRUSTED_EMAIL_DOMAINS").split(",")
            if d.strip().lstrip("@")
        ),
        link_trusted_domains=_env("OIDC_LINK_TRUSTED_DOMAINS").lower() in ("1", "true", "yes"),
    )


# ─── JWKS cache ─────────────────────────────────────────────────────


class _JwksCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._issuer: str | None = None
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0

    def clear(self) -> None:
        with self._lock:
            self._issuer = None
            self._keys = {}
            self._fetched_at = 0.0

    def get(self, issuer: str, kid: str | None) -> jwt.PyJWK:
        now = time.monotonic()
        with self._lock:
            stale = (self._issuer != issuer
                     or now - self._fetched_at > JWKS_TTL_SECONDS)
            missing = kid is not None and kid not in self._keys
            if stale or (missing and now - self._fetched_at > JWKS_MIN_REFRESH_SECONDS):
                self._keys = _fetch_jwks(issuer)
                self._issuer = issuer
                self._fetched_at = now
            if kid is None:
                # A token without kid is acceptable only when the issuer
                # publishes exactly one key — otherwise it is a guess.
                if len(self._keys) == 1:
                    return next(iter(self._keys.values()))
                raise OidcError("token has no kid and the issuer has several keys")
            key = self._keys.get(kid)
            if key is None:
                raise OidcError(f"unknown signing key kid={kid!r}")
            return key


_cache = _JwksCache()


def reset_cache() -> None:
    """For tests and for an operator changing OIDC_ISSUER at runtime."""
    _cache.clear()


def _get_json(url: str, issuer: str) -> dict[str, Any]:
    from src.http import build_client

    host = urlsplit(url).hostname or ""
    issuer_host = urlsplit(issuer).hostname or ""
    with build_client(timeout=10.0,
                      extra_allowed_hosts=tuple({host, issuer_host})) as client:
        resp = client.get(url)
    resp.raise_for_status()
    return resp.json()


def _fetch_jwks(issuer: str) -> dict[str, jwt.PyJWK]:
    try:
        discovery = _get_json(f"{issuer}/.well-known/openid-configuration", issuer)
        jwks_uri = discovery.get("jwks_uri")
        if not jwks_uri:
            raise OidcError("discovery document has no jwks_uri")
        jwks = _get_json(jwks_uri, issuer)
    except (httpx.HTTPError, ValueError) as exc:
        raise OidcError(f"cannot fetch issuer keys: {exc}") from exc

    keys: dict[str, jwt.PyJWK] = {}
    for raw in jwks.get("keys", []):
        if raw.get("use", "sig") != "sig":
            continue
        try:
            key = jwt.PyJWK.from_json(json.dumps(raw))
        except jwt.PyJWTError:
            # An encryption key or an algorithm PyJWT cannot load — skip it,
            # the signing key is usually next to it.
            continue
        keys[str(raw.get("kid", ""))] = key
    if not keys:
        raise OidcError("issuer JWKS has no usable signing keys")
    return keys


# ─── verification ───────────────────────────────────────────────────


def verify_id_token(token: str, config: OidcConfig) -> dict[str, Any]:
    """Return the verified claims, or raise :class:`OidcError`."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise OidcError(f"malformed token: {exc}") from exc
    alg = header.get("alg")
    if alg not in _ALLOWED_ALGS:
        # Refuses "none" and every HMAC alg: an HS256 token "signed" with the
        # public key is the classic confusion attack.
        raise OidcError(f"algorithm {alg!r} not accepted")

    key = _cache.get(config.issuer, header.get("kid"))
    try:
        claims = jwt.decode(
            token,
            key=key.key,
            algorithms=[alg],
            leeway=LEEWAY_SECONDS,
            # iss and aud are checked by hand below: PyJWT compares iss
            # byte-for-byte, and the configured issuer has its trailing slash
            # stripped.
            options={"verify_aud": False, "verify_iss": False,
                     "require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise OidcError("token expired") from exc
    except jwt.PyJWTError as exc:
        raise OidcError(f"invalid token: {exc}") from exc

    iss = claims.get("iss")
    if not isinstance(iss, str) or iss.removesuffix("/") != config.issuer:
        raise OidcError("issuer mismatch")

    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else list(aud or [])
    if config.client_id not in audiences:
        raise OidcError("audience mismatch")
    if len(audiences) > 1 and claims.get("azp") != config.client_id:
        raise OidcError("azp mismatch for a multi-audience token")
    typ = claims.get("typ")
    if typ is not None and typ != "ID":
        raise OidcError(f"token typ {typ!r} is not an id_token")
    return claims


def email_is_verified(claims: dict[str, Any]) -> bool:
    """`email_verified` is a boolean in the spec; some IdPs send "true"."""
    value = claims.get("email_verified")
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return value is True


_ADDRESS = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PLAIN_SUBJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def address_of(claims: dict[str, Any], config: OidcConfig) -> tuple[str, bool]:
    """The account address for these claims, and whether it is a stand-in.

    ``email`` first. A directory that has no address for a person often signs
    them in with an address-shaped ``preferred_username``, so that is next.
    Failing both, a stand-in built from the subject under the issuer's host:
    no mailbox answers it, so it may create an account but never link one or
    redeem an invite. The person is still found by (iss, sub) afterwards.
    """
    email = str(claims.get("email") or "").strip()
    if email:
        return email, False
    username = str(claims.get("preferred_username") or "").strip()
    if _ADDRESS.fullmatch(username):
        return username, False
    return stand_in_address(str(claims.get("sub") or ""), config), True


def stand_in_address(sub: str, config: OidcConfig) -> str:
    """The stand-in `address_of` builds for ``sub``: ``sso-<sub>@<issuer host>``,
    the subject hashed when it is not a plain name."""
    sub = sub.strip()
    local = sub if _PLAIN_SUBJECT.fullmatch(sub) else hashlib.sha256(sub.encode()).hexdigest()[:32]
    host = urlsplit(config.issuer).hostname or "sso.invalid"
    return f"sso-{local}@{host}"


def email_is_idp_verified(email: str, claims: dict[str, Any]) -> bool:
    """Did the IdP itself mark THIS address verified?

    Only the ``email`` claim can be verified: an address taken from
    ``preferred_username`` is a name the directory chose, whatever
    ``email_verified`` says about the (different) ``email`` claim. This is the
    one signal that is about the mailbox rather than about operator policy, so
    it alone decides whether a sign-in may attach to an account that already
    exists (see `email_is_trusted` for the weaker rule that may create one).
    """
    return email_is_claimed(email, claims) and email_is_verified(claims)


def email_is_claimed(email: str, claims: dict[str, Any]) -> bool:
    """Is ``email`` the token's ``email`` claim (not a login name or a stand-in)?"""
    return bool(email) and email == str(claims.get("email") or "").strip()


def email_is_trusted(email: str, claims: dict[str, Any], config: OidcConfig) -> bool:
    """May this address CREATE an account (and replace a stand-in address)?

    When the IdP marked the ``email`` claim verified, yes. Otherwise only when
    the operator vouches for the IdP: ``OIDC_REQUIRE_VERIFIED_EMAIL=false``
    trusts every address it sends, and ``OIDC_TRUSTED_EMAIL_DOMAINS`` the
    addresses on domains that only the IdP's administrator hands out. A
    company directory often never sets ``email_verified`` at all; there the
    flag says nothing about who owns the mailbox.

    Operator trust is enough to make a NEW account; it is not enough to take
    over one that already exists, nor to collect the invites addressed to the
    address. Both need `email_is_idp_verified`: an account made another way
    (password, Google) holds workspaces, roles and stored tokens that a
    look-alike identity in the realm must not inherit.
    """
    if email_is_idp_verified(email, claims):
        return True
    if not config.require_verified_email:
        return True
    domain = email.rpartition("@")[2].lower()
    return bool(domain) and domain in config.trusted_email_domains


def domain_vouches(email: str, claims: dict[str, Any], config: OidcConfig) -> bool:
    """Does the operator's opt-in let this UNVERIFIED address attach to anything?

    ``OIDC_LINK_TRUSTED_DOMAINS=true`` is for a directory that never sets
    ``email_verified``: without it nobody could be linked to an account that
    already exists, or have an invite redeemed at the first sign-in. It is as
    narrow as it can be made. The address must be the token's ``email`` claim
    (not a login name) and on ``OIDC_TRUSTED_EMAIL_DOMAINS`` itself
    (``OIDC_REQUIRE_VERIFIED_EMAIL=false`` does not count).
    """
    if not config.link_trusted_domains or not email_is_claimed(email, claims):
        return False
    domain = email.rpartition("@")[2].lower()
    return bool(domain) and domain in config.trusted_email_domains


def may_attach_by_domain(email: str, claims: dict[str, Any], config: OidcConfig,
                         account: Any) -> bool:
    """May an address the IdP did NOT verify link ``account`` (a `User`)?

    Only when `domain_vouches` and the account is one nobody has used yet:
    never signed in, no password, no Google or SSO identity, not a global admin.
    An account somebody has signed in to (or could, by password) is never handed
    to a different sign-in on the strength of an address the IdP did not verify.
    The master and platform accounts are refused earlier, by the router.
    """
    if not domain_vouches(email, claims, config):
        return False
    return (account.last_login_at is None and not account.has_password
            and not account.has_google and not account.has_oidc and not account.is_admin)


def token_roles(claims: dict[str, Any], client_id: str) -> set[str]:
    """Every role/group name the token carries for THIS client.

    Keycloak: ``realm_access.roles`` and ``resource_access.<client_id>.roles``
    — only Celmis's own client entry. A client-roles mapper without a client
    filter puts every client of the realm into ``resource_access``; merging
    them would let ``admin`` on, say, the Grafana client grant global Celmis
    admin. Others: a flat ``roles`` or ``groups`` claim. Group paths
    ("/admins") are matched both with and without the leading slash.
    """
    found: set[str] = set()

    def add(values: Any) -> None:
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            return
        for v in values:
            if isinstance(v, str) and v:
                found.add(v)
                found.add(v.lstrip("/"))

    realm = claims.get("realm_access")
    if isinstance(realm, dict):
        add(realm.get("roles"))
    resources = claims.get("resource_access")
    if isinstance(resources, dict):
        entry = resources.get(client_id)
        if isinstance(entry, dict):
            add(entry.get("roles"))
    add(claims.get("roles"))
    add(claims.get("groups"))
    return found
