"""An id whose hex reads as a number comes back from the test database unchanged.

The suite runs the Postgres models on SQLite, and SQLite used to read the `UUID` column
type as NUMERIC. A uuid4 is written as 32 hex characters. When those are only digits,
or digits with one `e` (about 1.4 in a million uuid4s), SQLite stored the text as a
number, a REAL or an INTEGER. Reading the row failed with "'float' object has no
attribute 'replace'" (or 'int'), inside
`rank_current`'s keyset page in the run that showed it. tests/conftest.py now creates
UUID columns as CHAR(32), which SQLite keeps as text. Here every id the store makes has
that shape, so if the type mapping goes, this test fails every time and not one run in
thousands.
"""

from __future__ import annotations

import itertools
import uuid

from sqlalchemy import text

from src.knowledge import store
from tests.knowledge.pack_rig import A, upload


def _numeric_uuids():
    count = itertools.count(1)

    def make() -> uuid.UUID:
        n = next(count)
        # SQLite stored "1234e000...n" as the integer 1234 * 10**n, and "9000...n" (too long
        # for an integer) as a real.
        return uuid.UUID(hex=f"1234e{n:027d}" if n % 2 else f"9{n:031d}")

    return make


async def test_ids_made_of_digits_survive_a_write_a_scan_and_a_ranking(world, monkeypatch):
    monkeypatch.setattr(uuid, "uuid4", _numeric_uuids())
    async with world.session() as s:
        view = await store.create_pack(s, world.principal("editor"), A, slug="digits",
                                       title="Digits", audience="workspace")
        await store.add_version(s, view, upload(
            ("notes/a.md", "# invoice\n\ninvoice refund ledger\n"),
            ("notes/b.md", "# refund\n\nrefund audit\n")), "")

    with world.sync_engine.connect() as conn:
        kept = conn.execute(text("SELECT id, typeof(id), typeof(pack_id), typeof(version_id) "
                                 "FROM knowledge_items")).all()
    assert kept and {row[1:] for row in kept} == {("text", "text", "text")}

    async with world.session() as s:
        scanned = await store.visible_current_items(s, world.principal("editor"), A)
        ranking = await store.rank_current(s, world.principal("editor"), A, "invoice refund",
                                           limit=5)
    stored = {str(uuid.UUID(hex=row[0])) for row in kept}
    assert {item.id for _ref, _number, item in scanned} == stored
    assert {hit.item.id for hit in ranking.hits} <= stored and ranking.hits
