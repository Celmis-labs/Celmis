"""Auth routes — login, signup, Google OAuth callback, /me.

The company SSO (OIDC / Keycloak) callback, ``POST /api/auth/oidc``, is an
enterprise feature and lives in ``src/ee/sso/router.py``. It is always
mounted: without a licence it serves up to five people (the single sign-on
allowance, LICENSE_EE section 2) and a licence that grants ``sso`` lifts that.
What stays here is everything an SSO user's account needs from the AGPL side:
the store columns, the master-account guard it calls, the refusal to renew an
SSO-only session, and :func:`seat_limit_refusal`, the 403 a sign-in gets when
it would add a person beyond a seat limit (``src/users/seats.py``).
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.api.deps import client_ip, get_current_user, get_users
from src.api.jwt_auth import issue_token
from src.api.schemas import (
    ForgotPasswordRequest,
    GoogleCallbackRequest,
    LoginRequest,
    ResetPasswordRequest,
    SignupRequest,
    TokenResponse,
    UserOut,
)
from src.http import build_client
from src.security import login_lockout
from src.security.audit import record_action
from src.users import (
    User,
    UserAuthMethod,
    UserExistsError,
    UserStore,
    hash_password,
    seats,
    verify_password,
)
from src.users.roles import MASTER_ADMIN_ID, is_master_email, is_superadmin, master_email
from src.users.scopes import STANDARD_SCOPES, held_scopes

logger = logging.getLogger(__name__)


def password_login_enabled() -> bool:
    """AUTH_PASSWORD_LOGIN=false turns off email+password sign-in and signup.

    For installs where the company IdP (Keycloak/OIDC) is the only way in.
    The master-key login (`_master_login`) is NOT affected: it is the
    break-glass path for when the IdP itself is down or misconfigured, and
    an install that disabled it here would have no way back in.
    """
    raw = os.environ.get("AUTH_PASSWORD_LOGIN", "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _password_login_disabled() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Password sign-in is disabled on this server — use single sign-on",
    )


router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_to_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        is_admin=user.is_admin,
        is_superadmin=is_superadmin(user),
        auth_method=user.auth_method.value,
        has_password=user.has_password,
        has_google=user.has_google,
        has_oidc=user.has_oidc,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


_MASTER_ADMIN_ID = MASTER_ADMIN_ID


def _master_email() -> str:
    """No in-code default: the master identity exists ONLY when the operator
    explicitly sets CELMIS_MASTER_EMAIL in the env (alongside the key).
    The one copy lives in src/users/roles.py, beside `is_superadmin`."""
    return master_email()


def _is_master_email(email: str | None) -> bool:
    """True when ``email`` is the address CELMIS_MASTER_EMAIL names.

    Checked against the CLAIMED address of an external sign-in, not only
    against an account that already carries it: before the first master-key
    login no account holds the master email, and an IdP identity created
    under it would be adopted by `_master_login` (and so made global admin).
    """
    return is_master_email(email)


def _is_master_account(user: User) -> bool:
    """The break-glass identity: never linkable to an external sign-in."""
    return user.id == _MASTER_ADMIN_ID or _is_master_email(user.email)


def _master_login(req, users: UserStore,
                  request: Request | None = None) -> TokenResponse | None:
    """LiteLLM-style bootstrap superadmin: CELMIS_MASTER_KEY in env + the
    master email as login. This is the ONLY way to obtain global-admin
    rights — a recovery/ops account controlled by whoever runs the box.

    Returns a TokenResponse on success, None to fall through to the normal
    login path. Fail-closed: no env key → the path does not exist."""
    import hmac

    key = os.environ.get("CELMIS_MASTER_KEY", "").strip()
    if not key or len(key) < 12:
        # Refuse trivially short keys outright — a 4-char master password
        # would be a bigger hole than no master account at all.
        return None
    # Length was not enough. `.env.example` shipped
    # `CELMIS_MASTER_KEY=   # openssl rand -hex 24`, and a dotenv parser reads
    # everything after `=` as the value — so an install that copied the file
    # verbatim had a 22-character master password printed in this repository,
    # long enough to clear the check above. The same gate the JWT secret uses
    # refuses it, and refuses the whole class: a password with a space in it
    # is an instruction somebody forgot to replace.
    from src.api.jwt_auth import secret_problem

    problem = secret_problem(key, check_length=False)
    if problem:
        logger.error(
            "master_key_unusable — CELMIS_MASTER_KEY %s; the master login is "
            "disabled until it is set to a real secret", problem,
        )
        return None
    master_email = _master_email()
    if not master_email:
        return None  # email not set in env → the path is disabled
    if req.email.strip().lower() != master_email:
        return None
    if not hmac.compare_digest(req.password.encode(), key.encode()):
        # Somebody who knows the master email and guessed at the key. The
        # single highest-signal failure this product can record, and it was
        # indistinguishable from a mistyped password on an ordinary account.
        record_action(
            action="auth.master_login_failed", actor=master_email,
            target="master-key", ip=client_ip(request) if request else None,
            error="wrong master key",
        )
        return None

    # BY ID FIRST, and this ordering is a fix rather than a tidy-up.
    #
    # The id is fixed (`master-admin`); the email is an env var an operator can
    # change. Looking up only by email meant that after such a change the
    # lookup found nothing, `create` hit the unique id, and the master login
    # answered 500 — FOREVER, on every subsequent attempt. This is the account
    # documented four lines above as "the ONLY way to obtain global-admin
    # rights — a recovery/ops account". The recovery path destroyed itself the
    # first time somebody edited the address it answers to.
    #
    # Reproduced by pointing CELMIS_MASTER_EMAIL at a second address:
    #     UserExistsError: id 'master-admin' already exists
    user = users.get_by_id(_MASTER_ADMIN_ID)
    if user is None:
        user = users.get_by_email(master_email)
        if user is not None and (user.has_google or user.has_oidc):
            # An account bound to an external identity already holds the
            # master address. Adopting it would make that Google/IdP identity
            # global admin, and it would keep signing in through that identity
            # with the rights the master key granted. Refuse: the operator has
            # a collision to resolve, not a login to complete.
            logger.error(
                "master_admin_email_bound_to_external_identity id=%s email=%s "
                "— set CELMIS_MASTER_EMAIL to an address no SSO/Google "
                "account uses", user.id, master_email)
            return None
    if user is None:
        user = User(
            id=_MASTER_ADMIN_ID,
            email=master_email,
            name="Master Admin",
            auth_method=UserAuthMethod.PASSWORD,
            password_hash=None,  # login only via master key, not via the DB
            is_admin=True,
            scopes=list(STANDARD_SCOPES),
        )
        users.create(user)
    else:
        # Re-assert on every master login: the account cannot be demoted or
        # deactivated out of its recovery role, and it answers to whatever
        # address the env now names.
        changed = False
        if user.email != master_email:
            logger.warning("master_admin_email_changed id=%s", user.id)
            user.email = master_email
            changed = True
        if not user.is_admin or not user.is_active:
            user.is_admin = True
            user.is_active = True
            changed = True
        if changed:
            try:
                users.update(user)
            except Exception as exc:  # noqa: BLE001
                # Somebody else already holds the new address. Refuse rather
                # than 500: the operator has a name collision to resolve, and
                # a stack trace does not tell them that.
                logger.error(
                    "master_admin_email_taken email=%s err=%s — set "
                    "CELMIS_MASTER_EMAIL to an address no other account uses",
                    master_email, exc)
                return None
    users.update_last_login(user.id)
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user))
    logger.warning("master_admin_login")  # always visible in the logs
    # The most privileged act available anywhere in the product: it grants
    # global admin, re-asserts it over any demotion, and is the only path that
    # can. It had a log line and no audit row — so the one action an
    # investigation starts from was absent from the file an investigation
    # reads.
    record_action(
        action="auth.master_login", actor=user.email, actor_id=user.id,
        target="master-key",
        ip=client_ip(request) if request else None,
        detail={"granted": "global-admin"},
    )
    return session_response(user, token, exp)


def seat_limit_refusal(exc: seats.SeatLimitReached, request: Request | None,
                       *, flow: str, actor: str = "(new account)",
                       actor_id: str | None = None) -> HTTPException:
    """The 403 for a sign-in that would add a person beyond a seat limit
    (src/users/seats.py), after leaving a row for the operator.

    `{"code": "seat_limit_reached" | "sso_seat_limit_reached", "message": ...}`
    — the web shows the message from the code. The row carries the counts and
    the flow, never the address of the person turned away.
    """
    record_action(
        action="auth.seat_limit_refused", actor=actor, actor_id=actor_id, target=flow,
        ip=client_ip(request) if request else None,
        detail={"kind": exc.kind, "used": exc.used, "limit": exc.limit},
        error=exc.code,
    )
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.detail)


def _record_login_failure(email: str, request: Request | None, reason: str,
                          *, actor_id: str | None = None, target: str = "password") -> None:
    """A refused sign-in, in the file an auditor reads.

    Only successes were recorded. "Who logged in" without "who tried and
    failed" cannot answer the question the log exists for — a brute-force run
    leaves no trace at all until it succeeds, and then leaves exactly one row
    indistinguishable from an ordinary Tuesday.

    The attempted address goes in as the actor. It is attacker-controlled text
    and that is the point: it is the only identity a failed attempt has. The
    password never appears, not even its length.
    """
    record_action(
        action="auth.login_failed",
        actor=(email or "").strip()[:200] or "(no email)",
        actor_id=actor_id,
        target=target,
        ip=client_ip(request) if request else None,
        error=reason,
    )


@router.post("/signup", response_model=TokenResponse)
def signup(req: SignupRequest, request: Request,
           users: UserStore = Depends(get_users)) -> TokenResponse:
    if not password_login_enabled():
        raise _password_login_disabled()
    if _is_master_email(req.email):
        # The master address is the superadmin's. `_master_login` adopts an
        # existing password account that holds it, so a signup under it before
        # the operator's first master login would be adopted — with the
        # signer's own password still working — as global admin AND superadmin.
        # The SSO exchange already refuses this address; signup did not.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This address is reserved on this server",
        )
    existing = users.get_by_email(req.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already registered",
        )
    user = User(
        id=str(uuid.uuid4()),
        email=req.email,
        name=req.name or req.email.split("@", 1)[0],
        auth_method=UserAuthMethod.PASSWORD,
        password_hash=hash_password(req.password),
        # We do NOT hand out global admin on signup — the only way is the
        # master account with CELMIS_MASTER_KEY (see _master_login).
        is_admin=False,
        scopes=list(STANDARD_SCOPES),
    )
    try:
        seats.create_person(users, user)
    except seats.SeatLimitReached as exc:
        raise seat_limit_refusal(exc, request, flow="signup") from exc
    except UserExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    users.update_last_login(user.id)
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user))
    logger.info("user_signup id=%s admin=%s", user.id, user.is_admin)
    record_action(
        action="auth.signup", actor=user.email, actor_id=user.id,
        target="password", ip=client_ip(request),
        detail={"auth_method": "password"},
    )
    from src.api.workspace_provision import provision_personal_workspace
    provision_personal_workspace(user.id, user.email, user.name)
    # Deliberately NO invite redemption here (nor at /login): nobody verified
    # that this person owns the address they typed, so the invites addressed
    # to it stay theirs to accept through the link that reached the mailbox.
    # Google and SSO sign-ins, whose IdP vouches for the address, redeem them
    # automatically — see src/api/routers/invites.py.
    return session_response(user, token, exp)


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request,
          users: UserStore = Depends(get_users)) -> TokenResponse:
    """Password (and master-key) sign-in, with a lock per account.

    The per-address rate limit alone let one guesser try ten passwords a
    minute at any account, for ever, and behind the web server all callers
    shared that one allowance. Ten failures now lock the ACCOUNT for an hour,
    whoever sent them (``src/security/login_lockout.py``). The master
    account is locked like any other: it is the one worth guessing at.
    """
    key = login_lockout.key_for(req.email)
    wait = login_lockout.locked_for(key)
    if wait:
        # Refuses the right password too: see the module docstring.
        _record_login_failure(req.email, request, "account-locked")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-in attempts. Try again later.",
            headers={"Retry-After": str(wait)},
        )
    try:
        signed_in = _password_sign_in(req, request, users)
    except HTTPException as exc:
        if exc.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN) \
                and login_lockout.record_failure(key):
            record_action(
                action="auth.account_locked", actor=(req.email or "").strip()[:200],
                target="password", ip=client_ip(request),
                detail={"failures": login_lockout.max_failures(),
                        "seconds": login_lockout.lock_seconds()},
            )
        raise
    login_lockout.clear(key)
    return signed_in


def _password_sign_in(req: LoginRequest, request: Request,
                      users: UserStore) -> TokenResponse:
    master = _master_login(req, users, request)
    if master is not None:
        return master
    if not password_login_enabled():
        _record_login_failure(req.email, request, "password-login-disabled")
        raise _password_login_disabled()
    # Before the row is read: what the session made here is stamped with it, so
    # a link or reset that ends this account's sign-ins while the password is
    # being checked ends this one too (User.session_token_predates_cutoff).
    proven_at = datetime.now(UTC)
    user = users.get_by_email(req.email)
    if user is None or not user.is_active:
        # Recorded, and the two cases kept apart. The RESPONSE stays a single
        # "Invalid credentials" — telling a stranger which half was wrong is
        # an account-enumeration oracle — but the audit file is read by the
        # operator, who needs the difference: a run of `unknown-account`
        # against many addresses is credential stuffing, a run of
        # `wrong-password` against one is a targeted guess.
        _record_login_failure(
            req.email, request,
            "inactive-account" if user is not None else "unknown-account")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials",
        )
    if not user.has_password or user.password_hash is None:
        _record_login_failure(req.email, request, "password-login-not-enabled",
                              actor_id=user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=("Account uses Google sign-in only" if user.has_google
                    else "Account uses single sign-on only"),
        )
    if not verify_password(req.password, user.password_hash):
        _record_login_failure(req.email, request, "wrong-password",
                              actor_id=user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials",
        )
    users.update_last_login(user.id)
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user),
                             signed_in_at=proven_at)
    logger.info("user_login id=%s", user.id)
    # The one action every auditor asks about first, and the file had no row
    # for it. No password, no token, no session id — who, when, from where.
    # No workspace: login happens before one is chosen, and resolving it here
    # would put a Postgres round trip in the hot path of every sign-in. The
    # READER handles it instead — see `_Scope.allows`, which lets a caller see
    # their own actions whatever tenant the row carries.
    record_action(
        action="auth.login", actor=user.email, actor_id=user.id,
        target="password",
        ip=client_ip(request),
    )
    from src.api.workspace_provision import provision_personal_workspace
    provision_personal_workspace(user.id, user.email, user.name)
    return session_response(user, token, exp, signed_in_at=proven_at)


def end_unproven_sign_ins(users: UserStore, user: User, *, via: str,
                          request: Request | None) -> User:
    """An EXISTING account has just been linked to an external identity (Google,
    single sign-on) because that identity's provider verified the address.

    Nothing before this point proved the mailbox: password signup never checks
    the address, so whoever made the account may be somebody else, who signed up
    with a victim's email ahead of them. What they set up must not survive the
    link: the password goes (the owner sets a new one through the reset email,
    which does prove the mailbox), and so does every refresh credential and MCP
    token issued before it, and every session access token: the row is re-read
    on each call, so one left alive would carry whatever this sign-in grants
    (an identity-provider admin role) for the rest of its life. The token the
    caller issues to the owner after this returns is later than the cutoff.
    """
    from sqlalchemy import update as _update
    from sqlalchemy.orm import Session

    from src.api.memberships import record_token_revocations
    from src.db.models import OAuthAuthCode, OAuthRefreshToken
    from src.llm.budget import _engine
    from src.mcp_server import token_store

    had_password = user.has_password
    if had_password:
        user.password_hash = None
        user.auth_method = (UserAuthMethod.GOOGLE_OAUTH if user.has_google
                            else UserAuthMethod.OIDC)
        users.update(user)
    with Session(_engine()) as s:
        s.execute(
            _update(OAuthRefreshToken)
            .where(OAuthRefreshToken.user_id == user.id, OAuthRefreshToken.revoked.is_(False))
            .values(revoked=True)
        )
        # And an OAuth code consented to and not yet exchanged: it would become
        # a new connection the revocation above never saw.
        s.execute(
            _update(OAuthAuthCode)
            .where(OAuthAuthCode.user_id == user.id, OAuthAuthCode.consumed.is_(False))
            .values(consumed=True)
        )
        revoked_tokens = token_store.revoke_held(
            s, by=f"identity_linked:{user.id}", user_id=user.id)
        s.commit()
    # Last, after the password is gone and the refresh rows are revoked: a
    # password sign-in that read the row before that, or a renewal that read a
    # refresh row, stamps its token with that earlier moment, and so is refused.
    user.credentials_valid_after_ms = users.end_sessions_before(user.id)
    record_token_revocations(
        revoked_tokens, actor=user.email, actor_id=user.id, user_id=user.id,
        via="identity_linked", ip=client_ip(request) if request is not None else None)
    record_action(
        action="auth.identity_linked", actor=user.email, actor_id=user.id,
        target=via, ip=client_ip(request) if request is not None else None,
        detail={"password_removed": had_password},
    )
    return user


@router.post("/google", response_model=TokenResponse)
def google_callback(
    req: GoogleCallbackRequest, request: Request,
    users: UserStore = Depends(get_users),
) -> TokenResponse:
    """Verify Google ID token, create or link user, return JWT.

    Frontend (NextAuth) handles the OAuth dance and forwards the ID token.
    We verify it here against Google's tokeninfo endpoint (simple, no SDK).
    """
    expected_aud = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    if not expected_aud:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GOOGLE_OAUTH_CLIENT_ID not configured on server",
        )

    try:
        with build_client(timeout=10.0) as client:
            resp = client.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": req.id_token},
            )
        resp.raise_for_status()
        claims = resp.json()
    except httpx.HTTPError as exc:
        logger.warning("google_tokeninfo_failed err=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google ID token",
        ) from exc

    if claims.get("aud") != expected_aud:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token audience mismatch",
        )
    if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token issuer",
        )

    sub = claims.get("sub")
    email = claims.get("email")
    name = claims.get("name") or ""
    if not sub or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing required claims",
        )

    user = users.get_by_google_sub(sub)
    if _is_master_email(email) or (user is not None and _is_master_account(user)):
        # The master account signs in ONLY with CELMIS_MASTER_KEY. Refused on
        # the claimed address as well, so a Google identity cannot create the
        # master-email account before the first master login and have
        # `_master_login` adopt it.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account cannot use Google sign-in",
        )
    if user is None:
        # Linking by email hands the existing account to whoever controls this
        # Google identity, so the address must be one Google has verified.
        # tokeninfo sends the flag as the string "true".
        existing = users.get_by_email(email)
        if existing is not None and _is_master_account(existing):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account cannot use Google sign-in",
            )
        # A NEW account needs a verified address just as much: Celmis treats
        # the stored email as identity (an email invite adds an existing
        # account directly, a later Google/SSO sign-in links to it by email).
        if str(claims.get("email_verified", "")).lower() != "true":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Google has not verified this email address",
            )
        user = existing
    if user is not None and not user.is_active:
        # Deactivated (or erased): no token, no Google link, no personal
        # workspace, no invites redeemed. A session token for it would be
        # refused everywhere anyway (`get_current_user`), but every step this
        # route takes before that point would still happen.
        _record_login_failure(email, request, "inactive-account", actor_id=user.id,
                              target="google")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled",
        )
    linked_over_password = False
    if user is None:
        user = User(
            id=str(uuid.uuid4()),
            email=email,
            name=name,
            auth_method=UserAuthMethod.GOOGLE_OAUTH,
            google_sub=sub,
            is_admin=False,
            scopes=list(STANDARD_SCOPES),
        )
        try:
            seats.create_person(users, user)
        except seats.SeatLimitReached as exc:
            raise seat_limit_refusal(exc, request, flow="google") from exc
    elif not user.has_google:
        # Linked by the verified address: the password and the sessions made
        # before it proved nothing about the mailbox (end_unproven_sign_ins).
        user.google_sub = sub
        user.auth_method = (
            UserAuthMethod.BOTH if user.has_password else UserAuthMethod.GOOGLE_OAUTH
        )
        users.update(user)
        linked_over_password = user.has_password
        user = end_unproven_sign_ins(users, user, via="google", request=request)

    users.update_last_login(user.id)
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user))
    logger.info("user_google_login id=%s", user.id)
    # Same action as the password path, different `target`. Two actions would
    # mean every query for "who signed in" has to know there are two, and the
    # one that gets forgotten is the one an attacker uses.
    record_action(
        action="auth.login", actor=user.email, actor_id=user.id,
        target="google", ip=client_ip(request),
    )
    from src.api.workspace_provision import provision_personal_workspace
    provision_personal_workspace(user.id, user.email, user.name)
    # Google vouched for this address, so the invites addressed to it are this
    # person's: redeem them now (src/api/routers/invites.py). Only on Google's
    # own `email_verified`, and only for the account's own address — the
    # password routes above never do this. Not on the sign-in that took the
    # account over from a password either: the password holder's access
    # tokens are refused from the link on (end_unproven_sign_ins), and this
    # stays as a second wall in case one is not.
    from src.api.routers.invites import redeem_after_verified_sign_in
    redeem_after_verified_sign_in(
        user, users, email=str(email),
        email_verified=(str(claims.get("email_verified", "")).lower() == "true"
                        and not linked_over_password),
        ip=client_ip(request),
    )
    return session_response(user, token, exp)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_to_out(user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    request: Request,
    user: User = Depends(get_current_user),
    users: UserStore = Depends(get_users),
) -> None:
    """Permanently delete the caller's OWN account.

    Revokes refresh tokens, leaves every workspace by the same rules as a removal
    (their teams there, the invites made out to their address, their names,
    publish tokens and invite links on its packs, and their MCP tokens), deletes the user's personal
    workspace and its per-workspace credential rows, then removes the user
    record. Self-service — the caller can only delete themselves. Other
    workspaces the user happened to own are left intact (may be re-assigned).
    """
    from sqlalchemy import delete as _delete
    from sqlalchemy import select as _select
    from sqlalchemy import update as _update
    from sqlalchemy.orm import Session

    from src.api.memberships import (
        merge_revocations,
        release_account_sync,
        revoke_account_tokens_sync,
        revoke_workspace_tokens_sync,
    )
    from src.api.workspace_provision import personal_slug
    from src.db.models import OAuthRefreshToken, Workspace, WorkspaceMember
    from src.llm.budget import _engine

    with Session(_engine()) as s:
        s.execute(
            _update(OAuthRefreshToken)
            .where(OAuthRefreshToken.user_id == user.id, OAuthRefreshToken.revoked.is_(False))
            .values(revoked=True)
        )
        # BEFORE the membership rows go: the teams and invites to end are found through them.
        revoked_invites = release_account_sync(s, user_id=user.id, email=user.email)
        revoked_tokens = revoke_account_tokens_sync(s, user_id=user.id)
        from src.factory import access as factory_access

        factory_ended = factory_access.end_for_account(
            s, user_id=user.id, by=f"account_deleted:{user.id}")
        revoked_project_tokens: dict[str, list[str]] = {}
        ended_shares: list[str] = []
        share_owners: dict[str, str] = {}
        s.execute(_delete(WorkspaceMember).where(WorkspaceMember.user_id == user.id))
        ws = s.execute(
            _select(Workspace).where(Workspace.slug == personal_slug(user.id))
        ).scalar_one_or_none()
        personal_ws_id = ws.id if ws is not None else None
        from src.knowledge import store as pack_store

        # The packs named on this person go, and so do the ids that recorded who
        # made them; the personal workspace's own packs go with the workspace.
        pack_store.erase_user_sync(s, user.id)
        if ws is not None:
            pack_store.delete_workspace_packs_sync(s, ws.id)
            # The tokens of everybody else in that workspace (people added to it,
            # and its project tokens) would outlive it as live rows: the person's
            # own were revoked above, theirs are not. BEFORE the row goes.
            workspace_tokens, revoked_project_tokens = revoke_workspace_tokens_sync(
                s, by=f"workspace_deleted:{user.id}", workspace_ids=[ws.id])
            revoked_tokens = merge_revocations(revoked_tokens, workspace_tokens)
            # Shares the personal workspace gives or receives end with it.
            from src.access import shares as repo_shares

            ended_shares = repo_shares.revoke_for_workspace(
                s, ws.id, reason="workspace_deleted", by=user.id)
            share_owners = repo_shares.owner_workspaces(s, ended_shares)
            factory_access.delete_workspace_sync(s, ws.id)
            s.delete(ws)
        s.commit()

    for ws_id, invite_ids in revoked_invites.items():
        record_action(
            action="invite.revoked_on_removal", actor=user.email, actor_id=user.id,
            workspace_id=ws_id, target=user.id, ip=client_ip(request),
            detail={"invite_ids": invite_ids, "via": "account_deleted"},
        )
    from src.api.memberships import record_token_revocations

    record_token_revocations(
        revoked_tokens, actor=user.email, actor_id=user.id, user_id=user.id,
        via="account_deleted", ip=client_ip(request),
        project_revoked=revoked_project_tokens)
    factory_access.record_access_changes(
        factory_ended, actor=user.email, ip=client_ip(request), via="account_deleted")
    if ended_shares:
        from src.access import shares as repo_shares

        for share_id in ended_shares:
            repo_shares.audit_owner(
                "sharing.auto_revoked",
                owner_workspace_id=share_owners.get(share_id, personal_ws_id or ""),
                share_id=share_id, actor=user.email, actor_id=user.id,
                ip=client_ip(request), detail={"reason": "workspace_deleted"})

    # Best-effort: purge the personal workspace's encrypted credential rows.
    if personal_ws_id is not None:
        try:
            from src.credentials import get_credential_store
            from src.llm.keys import workspace_slot
            store = get_credential_store()
            slot = workspace_slot(personal_ws_id)
            for row in store.list(user_id=slot):
                store.delete(
                    provider=row["provider"], user_id=slot,
                    account_label=str(row.get("account_label", "default")),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("account_delete_cred_purge_failed user=%s err=%s", user.id, exc)

    # BEFORE the row is gone, because the row is where the id and the email
    # come from. An audit written after a delete has to reconstruct who it was
    # talking about, and the record of an account's destruction is exactly the
    # one that must not depend on the account.
    record_action(
        action="auth.account_deleted", actor=user.email, actor_id=user.id,
        workspace_id=personal_ws_id, target=user.email, ip=client_ip(request),
        detail={"personal_workspace": personal_ws_id or ""},
    )
    users.delete(user.id)
    logger.info("account_deleted id=%s", user.id)


def session_response(user: User, token: str, exp: datetime, *,
                     signed_in_at: datetime | None = None) -> TokenResponse:
    """The sign-in answer: a short access token plus the refresh credential.

    The credential (see ``src.api.web_session``) is what lets the access token
    live an hour instead of a month. A single-sign-on-only user gets one that
    does not slide, so the identity provider is asked again within a day.
    ``signed_in_at``: when the sign-in was proven, if earlier than now (see
    ``web_session.issue``).
    """
    from src.api import web_session

    refresh = web_session.issue(user.id, sliding=not _sso_only(user),
                                signed_in_at=signed_in_at)
    return TokenResponse(access_token=token, expires_at=exp, refresh_token=refresh)



def _sso_only(user: User) -> bool:
    """True when single sign-on is this user's only way in.

    Google is a separate identity the IdP does not control, and a password
    counts only while password login is on.
    """
    if not user.has_oidc or user.has_google:
        return False
    return not (user.has_password and password_login_enabled())


@router.post("/refresh", response_model=TokenResponse)
def refresh_with_bearer() -> TokenResponse:
    """Gone. A bearer token used to renew ITSELF here, for as long as it was
    still valid — which made a stolen token immortal, and made sign-out unable
    to end it. Renewal now needs the refresh credential that only the web
    server holds: ``POST /api/auth/session/refresh``."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Use POST /api/auth/session/refresh with the refresh_token",
    )


class SessionRefreshIn(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=256)


class LogoutIn(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=256)


@router.post("/session/refresh", response_model=TokenResponse)
def refresh_session(
    payload: SessionRefreshIn, users: UserStore = Depends(get_users),
) -> TokenResponse:
    """Swap a live refresh credential for a new short access token.

    Called by the web server's NextAuth ``jwt`` callback, never by page
    scripts: the credential stays in the encrypted session cookie. Unknown,
    expired and revoked credentials all answer the same 401, so the answer
    does not say which of them a guess was. The user is re-read every time, so
    a disabled account stops here at once.
    """
    from src.api import web_session

    found = web_session.redeem_session(payload.refresh_token)
    user = users.get_by_id(found[0]) if found else None
    # A credential from a sign-in made before the account ended every sign-in
    # (an identity link, a password reset): revoked by it, unless it was read
    # here a moment before the revocation. Its tokens carry that sign-in time.
    signed_in_at = found[2] if found else None
    if user is not None and user.proven_before_cutoff(signed_in_at):
        user = None
    # A credential that slides belonged to someone who could sign in with a
    # password. If that is no longer so (password login switched off for a
    # linked SSO account), it must not keep rolling: the IdP is asked again.
    if user is not None and found[1] and _sso_only(user):
        user = None
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Session ended, sign in again",
        )
    token, exp = issue_token(user_id=user.id, email=user.email, scopes=held_scopes(user),
                             signed_in_at=signed_in_at)
    logger.info("session_token_refreshed id=%s", user.id)
    # The credential is not echoed: the caller already holds it.
    return TokenResponse(access_token=token, expires_at=exp)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: LogoutIn) -> None:
    """End a session: revoke its refresh credential.

    Possession of the credential is the authority, so this takes no bearer —
    sign-out must work even when the access token has already expired. The
    access token that was issued last stays valid until its own (short)
    expiry; it can no longer be renewed. Always 204: whether the credential
    existed is not for the caller to learn.
    """
    from src.api import web_session

    if web_session.revoke(payload.refresh_token):
        logger.info("session_logout")


# ─── Password reset (Stage 23) ───────────────────────────────────────
#
# Deliberately does NOT reveal whether an address is registered: /forgot
# always answers 200 with the same body. Only the SHA-256 hash of the token is
# stored, and the raw token never leaves the server through this unauthenticated
# endpoint — see the delivery note in `forgot_password`.

_RESET_TTL_MINUTES = 15


def _hash_token(raw: str) -> str:
    import hashlib
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_reset_token(user_id: str) -> tuple[str, datetime]:
    """Mint a single-use reset token. Returns (raw token, expiry). Only the
    SHA-256 hash is stored, so a database dump does not yield usable links."""
    import secrets
    import uuid as _uuid
    from datetime import timedelta

    from sqlalchemy.orm import Session

    from src.db.models import PasswordResetToken
    from src.llm.budget import _engine  # reuse the sync engine helper

    raw = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(minutes=_RESET_TTL_MINUTES)
    with Session(_engine()) as s:
        s.add(PasswordResetToken(
            id=str(_uuid.uuid4()),
            token_hash=_hash_token(raw),
            user_id=user_id,
            expires_at=expires_at,
        ))
        s.commit()
    return raw, expires_at


@router.post("/forgot-password")
async def forgot_password(
    req: ForgotPasswordRequest,
    users: UserStore = Depends(get_users),
) -> dict:
    if not password_login_enabled():
        raise _password_login_disabled()
    user = users.get_by_email(str(req.email))
    out: dict = {"ok": True, "detail": "If that address exists, a reset link was created."}
    if user is None or not user.is_active:
        return out
    if _is_master_account(user):
        # The master account authenticates ONLY via CELMIS_MASTER_KEY. A
        # reset link would let whoever controls the (fictional) mail domain
        # set a DB password on it — closing that path keeps the env key the
        # single way in.
        return out

    try:
        raw, _ = issue_reset_token(user.id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("reset_token_create_failed err=%s", exc)
        return out

    logger.info("password_reset_requested user=%s", user.id)
    # The token is NEVER returned here. This endpoint is unauthenticated, so
    # returning it would mean "email address == account takeover" (CWE-640).
    # Preferred channel: email, when SMTP is configured (best-effort, in the
    # background so response timing doesn't leak whether the account exists).
    try:
        from src.notifications.mailer import absolute_url, mailer_configured, send_email_background
        if mailer_configured():
            send_email_background(
                user.email,
                "Celmis password reset",
                "Someone requested a password reset for this account.\n\n"
                f"Reset link (valid 15 minutes):\n{absolute_url(_reset_url(raw))}\n\n"
                "If this wasn't you, ignore this email.",
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("reset_email_failed err=%s", exc)
    # With no mailer configured there are two out-of-band channels instead:
    # an admin issues the link (POST /api/users/{id}/reset-link), or the
    # operator reads it from the server log after opting in explicitly.
    if os.environ.get("AUTH_RESET_LINK_TO_LOG", "").strip().lower() in ("1", "true", "yes"):
        logger.warning(
            "password_reset_link user=%s url=%s  ← this link grants access to "
            "the account; treat it as a password",
            user.email, _reset_url(raw),
        )
    return out


def _reset_url(raw: str) -> str:
    """Relative link, same idiom as workspace invites (`/invite/{raw}`) — the
    web app resolves it against its own origin, so no base URL to misconfigure."""
    return f"/reset-password?token={raw}"


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    req: ResetPasswordRequest,
    users: UserStore = Depends(get_users),
) -> None:
    """Set a new password from a reset link.

    Deliberately does *not* return a session. Whoever holds the link proves
    they can set the password, not that they are the account owner — making
    them log in afterwards means a leaked link is worth one password change
    instead of an immediate authenticated session. Existing refresh tokens
    and session access tokens are ended for the same reason: a reset must
    evict an intruder who is already signed in, not run alongside them.
    """
    from sqlalchemy import select as _select
    from sqlalchemy import update as _update
    from sqlalchemy.orm import Session

    from src.db.models import PasswordResetToken
    from src.llm.budget import _engine

    now = datetime.now(UTC)
    with Session(_engine()) as s:
        row = s.execute(
            _select(PasswordResetToken).where(
                PasswordResetToken.token_hash == _hash_token(req.token)
            )
        ).scalar_one_or_none()
        if row is None or row.used_at is not None or row.expires_at <= now:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")
        user = users.get_by_id(row.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        user.password_hash = hash_password(req.password)
        if user.auth_method == UserAuthMethod.GOOGLE_OAUTH:
            user.auth_method = UserAuthMethod.BOTH
        elif user.auth_method != UserAuthMethod.BOTH:
            user.auth_method = UserAuthMethod.PASSWORD
        users.update(user)

        row.used_at = now

        from src.db.models import OAuthRefreshToken
        revoked = s.execute(
            _update(OAuthRefreshToken)
            .where(OAuthRefreshToken.user_id == user.id, OAuthRefreshToken.revoked.is_(False))
            .values(revoked=True)
        ).rowcount
        s.commit()
    # And the access tokens already out: an intruder's must end with the reset,
    # not an hour later.
    users.end_sessions_before(user.id)

    logger.info(
        "password_reset_completed user=%s refresh_tokens_revoked=%s", user.email, revoked,
    )
