# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""``POST /api/auth/oidc`` — company single sign-on (Keycloak / any OIDC IdP).

Mounted by ``src.ee.mount_enterprise`` always (see ``ALLOWANCE_FEATURES``):
LICENSE_EE lets an installation without a licence use single sign-on while no
more than five people sign in through it, and a licence that grants ``sso``
lifts that to its ``sso_seats`` claim (or to no limit). The limit is applied
HERE, per person, by ``src/ee/sso/allowance.py``:

  * a person who is already bound to the identity provider signs in as always,
    however many there are — a limit never switches anybody off;
  * a NEW person, or an existing local account being bound to the provider for
    the first time, takes one place in the allowance, and is refused with 403
    ``{"code": "sso_seat_limit_reached", ...}`` when none is free. A brand-new
    account also needs a free seat (``seat_limit_reached``).

This check is a licence check in the sense of LICENSE_EE section 2: removing or
bypassing it is not permitted.

The path stays under ``/api/auth`` so a web build and an API build of the same
release agree on it whichever edition each is running.

What this module owns is the exchange: verify the id_token, find or link the
account, sync the IdP admin role. What it deliberately does NOT own, because
it is not enterprise and must not disappear with a licence:

  * the ``oidc_iss`` / ``oidc_sub`` columns and ``UserAuthMethod.OIDC``
    (src/users) — an SSO user created under a licence must stay readable
    after it lapses;
  * ``_is_master_account`` (src/api/routers/auth.py) — the break-glass guard
    is a security control and is imported from the AGPL side;
  * the refusal to renew an SSO-only session (``/api/auth/refresh``).
"""

from __future__ import annotations

import dataclasses
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.api.deps import client_ip, get_users
from src.api.jwt_auth import issue_token
from src.api.routers.auth import (
    _MASTER_ADMIN_ID,
    _is_master_account,
    _is_master_email,
    end_unproven_sign_ins,
    seat_limit_refusal,
)
from src.api.schemas import OidcCallbackRequest, TokenResponse
from src.ee.sso import allowance, oidc
from src.security.audit import record_action
from src.users import User, UserAuthMethod, UserExistsError, UserStore, seats
from src.users.scopes import STANDARD_SCOPES, held_scopes

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth", "enterprise"])


@router.post("/oidc", response_model=TokenResponse)
def oidc_callback(
    req: OidcCallbackRequest, request: Request,
    users: UserStore = Depends(get_users),
) -> TokenResponse:
    """Verify an OIDC (Keycloak) id_token, create or link the user, return JWT.

    Same shape as `/google`, with two differences that matter:

      * the token is verified locally against the issuer's JWKS
        (src/ee/sso/oidc.py) — iss, aud (+azp), typ, exp and the signature;
      * an unknown (iss, sub) is accepted ONLY when its address is trusted
        — the IdP says it is verified, or the operator vouches for the IdP
        (OIDC_TRUSTED_EMAIL_DOMAINS, OIDC_REQUIRE_VERIFIED_EMAIL=false) —
        to CREATE a new account. Otherwise anyone who can register an
        unverified address at the IdP could claim the address before its
        owner does (invites resolve accounts by email). A token without an
        address gets a stand-in (oidc.address_of) that only creates, and
        that the first trusted address the IdP sends later replaces.
      * LINKING an account that already exists (made by password or Google,
        never signed in through SSO) needs more than operator trust: the id
        token itself must say ``email_verified`` for that address. A domain
        list names who the IdP's administrator hands addresses to; it does
        not stop a second realm user from carrying the victim's address. The
        same holds for redeeming the invites addressed to the address.
        Without it the person is told to ask an administrator and signs in
        with the method the account already has. The one exception is the
        operator's opt-in OIDC_LINK_TRUSTED_DOMAINS (oidc.may_attach_by_domain):
        an address on a trusted domain may link, and redeem invites at its
        first sign-in, when the account has never been signed in to.

    The user is found by (iss, sub) first; the email is only used to link
    an account that has no OIDC subject yet.
    """
    config = oidc.oidc_config()
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC sign-in is not configured on server",
        )
    try:
        claims = oidc.verify_id_token(req.id_token, config)
    except oidc.OidcError as exc:
        logger.warning("oidc_token_rejected err=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid OIDC ID token",
        ) from exc

    sub = str(claims.get("sub") or "")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing required claims",
        )
    email, stand_in = oidc.address_of(claims, config)
    name = str(claims.get("name") or claims.get("preferred_username") or "")
    verified = not stand_in and oidc.email_is_trusted(email, claims, config)
    # Stricter than `verified`: the IdP vouches for the mailbox itself. Only
    # this attaches a sign-in to an existing account or redeems invites.
    idp_verified = not stand_in and oidc.email_is_idp_verified(email, claims)

    user = users.get_by_oidc(config.issuer, sub)
    linked_over_password = False
    if _is_master_email(email) or (user is not None and _is_master_account(user)):
        # The master account signs in ONLY with CELMIS_MASTER_KEY. An IdP
        # user that carries the master email must not inherit it — and must
        # not CREATE it either: before the first master login no account
        # holds that address, and `_master_login` would adopt the new one.
        # Checked after the subject lookup too, for an identity bound earlier.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account cannot use single sign-on",
        )
    if user is not None and verified and user.email == oidc.stand_in_address(sub, config):
        # Signed up while the IdP sent no address, and it sends a trusted one
        # now: the stand-in names no mailbox, so the account takes the real one.
        user = _replace_stand_in(users, user, email, name, request)
    if user is None:
        existing = users.get_by_email(email)
        if existing is not None and (_is_master_account(existing)
                                     or seats.is_platform_account(existing)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account cannot use single sign-on",
            )
        if existing is not None and not existing.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled",
            )
        if stand_in and existing is not None:
            # A stand-in names no mailbox: it creates an account, never takes one.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Account is linked to a different single sign-on identity",
            )
        if not verified and not stand_in:
            # Refused for a new account too, not only for linking. Celmis
            # treats a stored email as identity: an email invite adds an
            # existing account straight to the workspace, and a later Google
            # sign-in links to it by email. An unverified IdP address would
            # get both under someone else's name.
            record_action(
                action="auth.login_failed", actor=email[:200],
                actor_id=existing.id if existing is not None else None,
                target="oidc", ip=client_ip(request),
                error="unverified-email-link" if existing is not None
                else "unverified-email-signup",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The identity provider has not verified this email address",
            )
        if existing is not None:
            if existing.has_oidc:
                # Already bound to a different subject (or issuer). Rebinding
                # silently would let a second IdP account take this one over.
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Account is linked to a different single sign-on identity",
                )
            by_domain = (not idp_verified and not stand_in
                         and oidc.may_attach_by_domain(email, claims, config, existing))
            if not idp_verified and not by_domain:
                # Trusted by the operator's domain list, not by the IdP: that
                # is enough for a new account but not to take over this one
                # (it may hold workspaces, an admin flag, stored tokens) —
                # unless the operator opted in and the account is unused.
                record_action(
                    action="auth.login_failed", actor=email[:200],
                    actor_id=existing.id, target="oidc", ip=client_ip(request),
                    error="unverified-email-link",
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=("This email already has an account and the identity provider "
                            "has not verified it, so single sign-on cannot be linked to it. "
                            "Sign in the way that account was made, or ask an administrator."),
                )
            if by_domain:
                record_action(
                    action="sso.linked_by_trusted_domain", actor=email[:200],
                    actor_id=existing.id, target="oidc", ip=client_ip(request),
                    detail={"flow": "link", "domain": email.rpartition("@")[2].lower()},
                )
            # The account keeps its seat and takes a place in the allowance.
            # The row is read again inside the check: an account erased or
            # switched off since the lookup above is not put back.
            try:
                user = allowance.bind(users, existing.id, issuer=config.issuer, subject=sub)
            except seats.SeatLimitReached as exc:
                raise seat_limit_refusal(exc, request, flow="sso") from exc
            except allowance.AccountUnavailable as exc:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled",
                ) from exc
            except (allowance.AlreadyBound, UserExistsError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Account is linked to a different single sign-on identity",
                ) from exc
            # Bound by its address: a password and sessions made before this
            # proved nothing about the mailbox, so they end here.
            linked_over_password = user.has_password
            user = end_unproven_sign_ins(users, user, via="oidc", request=request)
        else:
            user = User(
                id=str(uuid.uuid4()),
                email=email,
                name=name or email.split("@", 1)[0],
                auth_method=UserAuthMethod.OIDC,
                oidc_iss=config.issuer,
                oidc_sub=sub,
                is_admin=False,
                scopes=list(STANDARD_SCOPES),
            )
            try:
                allowance.create_person(users, user)
            except seats.SeatLimitReached as exc:
                raise seat_limit_refusal(exc, request, flow="sso") from exc
            except UserExistsError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=str(exc),
                ) from exc

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled",
        )

    # Optional IdP-managed admin flag. Granting is re-applied on every login;
    # revoking only with OIDC_ADMIN_ROLE_SYNC=true, so an admin promoted by
    # hand (CLI) is not demoted the first time they use SSO.
    if config.admin_role:
        has_role = config.admin_role in oidc.token_roles(claims, config.client_id)
        if has_role and not user.is_admin:
            user.is_admin = True
            users.update(user)
            logger.info("oidc_admin_granted id=%s", user.id)
        elif (not has_role and user.is_admin and config.admin_role_sync
              and user.id != _MASTER_ADMIN_ID):
            # Never the master account: it is the break-glass identity, and
            # an IdP that dropped a role must not be able to lock it out.
            user.is_admin = False
            users.update(user)
            logger.info("oidc_admin_revoked id=%s", user.id)

    # Read BEFORE this sign-in is recorded: "first sign-in" is what lets an
    # operator-trusted address (OIDC_LINK_TRUSTED_DOMAINS) redeem invites.
    first_sign_in = user.last_login_at is None
    users.update_last_login(user.id)
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user))
    logger.info("user_oidc_login id=%s", user.id)
    record_action(
        action="auth.login", actor=user.email, actor_id=user.id,
        target="oidc", ip=client_ip(request),
    )
    from src.api.workspace_provision import provision_personal_workspace
    provision_personal_workspace(user.id, user.email, user.name)
    # The IdP marked the address verified, so the invites addressed to it are
    # this person's: redeem them now, through the same path as clicking the
    # link (src/api/routers/invites.py). An address that only the operator's
    # domain list vouches for, an unverified one (possible for an identity
    # already bound by subject) or a stand-in redeems nothing; that person
    # opens the link like a password account does.
    from src.api.routers.invites import redeem_after_verified_sign_in
    redeem_by_domain = (
        not idp_verified and not stand_in and first_sign_in
        and not user.is_admin and not user.has_password
        and oidc.domain_vouches(email, claims, config))
    # Not on the sign-in that took the account over from a password: its
    # holder's access tokens are refused from the link on, and this stays as a
    # second wall in case one is not.
    redeemed = redeem_after_verified_sign_in(
        user, users, email=email,
        email_verified=(idp_verified or redeem_by_domain) and not linked_over_password,
        ip=client_ip(request),
    )
    if redeem_by_domain and redeemed:
        record_action(
            action="sso.linked_by_trusted_domain", actor=user.email, actor_id=user.id,
            target="oidc", ip=client_ip(request),
            detail={"flow": "invite", "invites": len(redeemed),
                    "domain": email.rpartition("@")[2].lower()},
        )
    from src.api.routers.auth import session_response

    return session_response(user, token, exp)


def _replace_stand_in(users: UserStore, user: User, email: str, name: str,
                      request: Request) -> User:
    """``user`` with the trusted ``email`` in place of its stand-in.

    Only an address no other account holds: a sign-in never merges two
    accounts, so with the address taken the stand-in stays and the operator
    decides. A name that was the stand-in's local part goes with it.
    """
    holder = users.get_by_email(email)
    if holder is not None and holder.id != user.id:
        logger.warning("oidc_stand_in_kept id=%s reason=address-held", user.id)
        return user
    stand_in = user.email
    renamed = name or email.split("@", 1)[0]
    updated = dataclasses.replace(
        user, email=email,
        name=renamed if user.name == stand_in.split("@", 1)[0] else user.name,
    )
    try:
        users.update(updated)
    except UserExistsError:
        logger.warning("oidc_stand_in_kept id=%s reason=address-held", user.id)
        return user
    logger.info("oidc_stand_in_replaced id=%s", user.id)
    record_action(
        action="auth.oidc_address_set", actor=email[:200], actor_id=user.id,
        target="oidc", ip=client_ip(request), detail={"replaced": "stand-in"},
    )
    return updated
