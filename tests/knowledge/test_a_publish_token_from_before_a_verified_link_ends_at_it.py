"""A pack publish token made before its maker's sign-in cutoff opens nothing.

A link to Google or single sign-on, and a password reset, set the account's
cutoff (``UserStore.end_sessions_before``). The publish token re-reads its maker
on every use, so one made by a squatter who signed up with the owner's address
would otherwise keep publishing into the account's packs after the link. A
token made after the cutoff, by whoever holds the account now, works.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from src.db.models import KnowledgePackToken
from src.knowledge import store
from src.users.store import get_user_store
from tests.knowledge.pack_rig import A, upload


async def _token(world, pack_id, label):
    async with world.session() as s:
        view = await store.get_pack(s, world.principal("editor"), A, pack_id)
        row, raw = await store.create_token(s, view, label=label)
        return row.id, raw


async def _opens(world, raw) -> bool:
    async with world.session() as s:
        return await store.authenticate_token(s, raw) is not None


async def test_a_publish_token_from_before_the_cutoff_is_refused_and_a_later_one_works(world):
    async with world.session() as s:
        view = await store.create_pack(s, world.principal("editor"), A, slug="vault",
                                       title="Vault", audience="restricted")
        await store.add_version(s, view, upload(("notes/a.md", "# a\n")), "")
        pack_id = view.pack.id
    old_id, old = await _token(world, pack_id, "squatter")
    assert await _opens(world, old)

    # The token is an hour old and the account ended every sign-in half an hour
    # ago (explicit moments: SQLite keeps `created_at` to the whole second).
    now = datetime.now(UTC)
    async with world.session() as s:
        await s.execute(update(KnowledgePackToken).where(KnowledgePackToken.id == old_id)
                        .values(created_at=now - timedelta(hours=1)))
        await s.commit()
    get_user_store().end_sessions_before(world.uid("editor"), now - timedelta(minutes=30))

    assert not await _opens(world, old)
    _new_id, new = await _token(world, pack_id, "owner")
    assert await _opens(world, new)
