"""The MCP token of one run (design §5.2, §17.4 item 6).

An agent reads the code index through MCP. It never gets the developer's
personal token (that one may carry write scopes and the whole workspace); it
gets a token made for its run, handed out with the claim:

    scopes        read:code, read:graph — nothing that writes
    repositories  run.repo_slugs, exactly (the row's list is authoritative,
                  like a token the superadmin issues, so it is the run's
                  repositories and no others, whatever else the person reads)
    shares        none: a run reads its own workspace's repositories
    holder        the person accountable for the task; the token dies with
                  their account or their membership, like every other grant
    lifetime      the run: at most the claim's deadline, never more than a
                  day, and revoked the moment the run finishes

The row is an ``mcp_tokens`` row of its own kind (:data:`RUN_KIND`), which no
token list shows and no route issues. The token value exists only in the
claim's answer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa

RUN_KIND = "factory_run"
RUN_SCOPES: tuple[str, ...] = ("read:code", "read:graph")
#: A run waiting on a person for longer than this is stopped and resumed with
#: new tokens rather than having its token renewed (design §17.7 item 6).
MAX_LIFETIME_SECONDS = 24 * 3600
MIN_LIFETIME_SECONDS = 60


def issuer(run_id: str) -> str:
    """``issued_by`` of a run's token rows: how the run finds them again."""
    return f"factory_run:{run_id}"


def mint_run_token(session, run, *, user_id: str, lifetime_seconds: int,
                   now: datetime | None = None) -> tuple[str, datetime]:
    """Add the grant row for ``run`` to ``session`` (the caller commits it
    with the claim) and sign its token. Returns ``(token, expires_at)``.

    Raises ``token_store.TokenError`` for a run with no valid repository,
    and ``JwtConfigError`` when MCP signing is not configured: the claim
    fails and the run stays pending."""
    from src.db.models import McpToken
    from src.mcp_server import token_store

    patterns = token_store.normalise_patterns(run.repo_slugs or [])
    now = now or datetime.now(UTC)
    seconds = max(MIN_LIFETIME_SECONDS, min(int(lifetime_seconds), MAX_LIFETIME_SECONDS))
    row = McpToken(
        id=str(uuid.uuid4()), kind=RUN_KIND, workspace_id=run.workspace_id,
        user_id=user_id, issued_by=issuer(run.id), label=f"factory run {run.id}"[:80],
        repo_patterns=patterns, allow_write=False, scopes=list(RUN_SCOPES),
        profile="full", created_at=now, expires_at=now + timedelta(seconds=seconds),
    )
    token = token_store.sign(row)
    session.add(row)
    return token, row.expires_at


def revoke_run_tokens(session, run_ids, *, by: str = "factory",
                      now: datetime | None = None) -> list[str]:
    """Revoke every live MCP token of these runs and return the token ids.
    The caller commits, then passes the ids to :func:`forget`: the cache of
    this process drops them at once, other processes catch up within its
    window (token_store.CACHE_TTL_SECONDS)."""
    from src.db.models import McpToken

    issuers = [issuer(r) for r in run_ids]
    if not issuers:
        return []
    now = now or datetime.now(UTC)
    ids = list(session.scalars(sa.select(McpToken.id).where(
        McpToken.kind == RUN_KIND, McpToken.issued_by.in_(issuers),
        McpToken.revoked_at.is_(None))))
    if ids:
        session.execute(sa.update(McpToken).where(McpToken.id.in_(ids))
                        .values(revoked_at=now, revoked_by=by)
                        .execution_options(synchronize_session=False))
    return ids


def forget(token_ids) -> None:
    """After the commit: this process stops trusting its cached rows."""
    from src.mcp_server import token_store

    for token_id in token_ids:
        token_store.invalidate(token_id)


__all__ = ["MAX_LIFETIME_SECONDS", "RUN_KIND", "RUN_SCOPES", "forget", "issuer",
           "mint_run_token", "revoke_run_tokens"]
