"""User data model."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum


class UserAuthMethod(StrEnum):
    """How the user authenticated to the App."""

    PASSWORD = "password"          # email + scrypt hash
    GOOGLE_OAUTH = "google_oauth"  # Google subject (no password stored)
    BOTH = "both"                  # password set + Google linked
    # Generic OIDC / Keycloak subject. ONE-WAY: a build older than this value
    # raises ValueError on UserAuthMethod("oidc"), so once an SSO-only user
    # exists, rolling back breaks every listing that reads that row (admin
    # users page, UserStore.list). Before a rollback, rewrite such rows, e.g.
    # UPDATE users SET auth_method='google_oauth' WHERE auth_method='oidc'
    # (with no google_sub the row has no usable sign-in on the old build).
    OIDC = "oidc"


@dataclass
class User:
    """Application user.

    Identity options:
        email + password (Argon2/scrypt hash)
        Google OAuth (sub claim — stable Google user ID)
        Or both (linked account)
        OIDC / Keycloak (iss + sub — stable per issuer); may be linked to
        any of the above, `auth_method` keeps describing the first one

    Permissions:
        is_admin — can manage other users + system-wide settings
        scopes   — default scopes for issued JWT tokens
    """

    id: str  # UUID or 'default' for single-user mode
    email: str
    auth_method: UserAuthMethod = UserAuthMethod.PASSWORD
    password_hash: bytes | None = None  # None for google-only
    google_sub: str | None = None  # OAuth subject ID — stable
    is_admin: bool = False
    is_active: bool = True
    scopes: list[str] = field(
        default_factory=lambda: ["read:graph", "read:groups"])
    created_at: str = ""  # ISO timestamp
    last_login_at: str | None = None
    name: str = ""  # display name
    oidc_iss: str | None = None  # OIDC issuer URL
    oidc_sub: str | None = None  # OIDC subject — stable per issuer
    #: Session access tokens issued before this moment (epoch milliseconds) are
    #: refused; see :meth:`session_token_predates_cutoff`. Written only through
    #: ``UserStore.end_sessions_before``, never by ``UserStore.update``.
    credentials_valid_after_ms: int | None = None

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = datetime.now(UTC).isoformat()

    @property
    def has_password(self) -> bool:
        return self.password_hash is not None

    @property
    def has_google(self) -> bool:
        return bool(self.google_sub)

    @property
    def has_oidc(self) -> bool:
        return bool(self.oidc_sub)

    def session_token_predates_cutoff(self, claims: dict) -> bool:
        """Does this session access token come from a sign-in made before the
        account last ended every sign-in (an identity link, a password reset)?

        A token minted by this build carries ``auth_ms``: when the credential
        it comes from was proven, to the millisecond (``jwt_auth.issue_token``).
        So the token issued to the owner in the very request that set the
        cutoff passes, while one finished a moment after the cutoff from a
        password checked, or a refresh credential read, before it does not. A
        token without it (issued by an older build, at most one access lifetime
        ago) is judged by whole seconds of ``iat``: refused only when issued a
        second before the cutoff's second, erring towards letting through a
        token from the same second rather than refusing the owner's.
        """
        cutoff = self.credentials_valid_after_ms
        if not cutoff:
            return False
        precise = claims.get("auth_ms")
        if isinstance(precise, int) and not isinstance(precise, bool):
            return precise < cutoff
        issued = claims.get("iat")
        if not isinstance(issued, int) or isinstance(issued, bool):
            return True  # no issue time: it cannot show it came after
        return issued < cutoff // 1000

    def proven_before_cutoff(self, moment: datetime | None) -> bool:
        """Was a credential proven at ``moment`` (a refresh credential's sign-in,
        an OAuth code's consent) proven before the account last ended every
        sign-in? Unknown counts as before, once there is a cutoff."""
        cutoff = self.credentials_valid_after_ms
        if not cutoff:
            return False
        if moment is None:
            return True
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)  # a SQLite row's UTC
        return epoch_ms(moment) < cutoff


def epoch_ms(moment: datetime) -> int:
    """Whole milliseconds since the epoch, in integer arithmetic (no float
    rounding), so a cutoff and a token stamped from the same clock compare
    exactly."""
    return (moment - _EPOCH) // timedelta(milliseconds=1)


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
