"""Which Celmis member a tracker account is (design §15.3, §17.10 item 3).

A tracker names people by its own account ids: a Jira ``accountId``, a Linear
user id, a GitHub or GitLab user id. The factory matches them to Celmis users
by an explicit LINK only, never by e-mail: Jira Cloud hides most addresses, and
an address typed into a tracker proves nothing. A link is per workspace,
tracker and site, and both ways one-to-one: one person per account, one
account per person.

Two decisions read the links:

  * a tracker trigger (assignment to the bot, the trigger label, a mention)
    starts work only when the account that caused it is linked to a member who
    has factory access (src/ee/factory/triggers.py);
  * a description or comment reaches a prompt without a person's approval only
    when its author's account is linked to a member (:func:`linked_accounts`,
    the adapters' ``is_member``).

Only somebody who may grant factory access sets a link (design §17.10 item 3:
"or only the admin"; a person typing in somebody else's ``accountId`` for
themselves counts for nothing). The caller checks that; nothing here does.
A link whose person has left the workspace links nobody: every read below
asks for a current membership.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa


def link_account(session, *, workspace_id: str, source: str, site: str, account_id: str,  # noqa: ANN001
                 user_id: str, by: str, now: datetime | None = None) -> None:
    """Link ``account_id`` to ``user_id``, replacing whatever either was linked
    to on this tracker and site. Does not commit."""
    from src.db.models import TrackerAccountLink

    account_id, site = str(account_id).strip(), str(site).strip()
    if not account_id or not source or not user_id:
        raise ValueError("a link names a tracker, an account and a person")
    table = TrackerAccountLink
    session.execute(sa.delete(table).where(
        table.workspace_id == workspace_id, table.source == source, table.site == site,
        sa.or_(table.account_id == account_id, table.user_id == user_id)))
    session.add(TrackerAccountLink(workspace_id=workspace_id, source=source, site=site,
                                   account_id=account_id, user_id=user_id, linked_by=by,
                                   linked_at=now or datetime.now(UTC)))
    session.flush()


def unlink_account(session, *, workspace_id: str, source: str, site: str,  # noqa: ANN001
                   account_id: str) -> bool:
    """Remove the account's link; True if there was one. Does not commit."""
    from src.db.models import TrackerAccountLink as L

    gone = session.execute(sa.delete(L).where(
        L.workspace_id == workspace_id, L.source == source, L.site == site,
        L.account_id == str(account_id)))
    return bool(gone.rowcount)


def _linked_members(workspace_id: str, source: str, site: str) -> sa.Select:
    from src.db.models import TrackerAccountLink as L
    from src.db.models import WorkspaceMember as M

    return (sa.select(L.account_id, L.user_id)
            .join(M, sa.and_(M.workspace_id == L.workspace_id, M.user_id == L.user_id))
            .where(L.workspace_id == workspace_id, L.source == source, L.site == site))


def linked_user(session, workspace_id: str, source: str, site: str,  # noqa: ANN001
                account_id: str) -> str | None:
    """The Celmis user ``account_id`` is linked to, if they are still a member
    of the workspace; None for an unlinked account, or an empty one."""
    from src.db.models import TrackerAccountLink as L

    if not account_id:
        return None
    row = session.execute(_linked_members(workspace_id, source, site)
                          .where(L.account_id == str(account_id))).first()
    return row.user_id if row is not None else None


def linked_accounts(session, workspace_id: str, source: str, site: str) -> frozenset[str]:  # noqa: ANN001
    """Every account on this tracker and site linked to a current member: what
    an adapter's ``is_member`` is built from, so only their text is trusted."""
    return frozenset(row.account_id for row in
                     session.execute(_linked_members(workspace_id, source, site)))


__all__ = ["link_account", "linked_accounts", "linked_user", "unlink_account"]
