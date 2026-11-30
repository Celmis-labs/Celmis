"""A channel's webhook address and headers are encrypted in the database.

For Slack, Discord and Google Chat the address IS the credential, and a
generic channel often carries a third party's `Authorization` header. Both sat
in Postgres as plain text while LLM and git keys were encrypted. They are now
sealed with the credential master key; rows written before still read, the
migration seals them, and the API never returns the header values.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.fernet import Fernet

from src.credentials import field_cipher
from tests.api.rbac_world import world

pytestmark = pytest.mark.asyncio

URL = "https://hooks.slack.com/services/T0000/B0000/very-secret-token-value"
HEADERS = {"Authorization": "Bearer top-secret-bearer", "X-Team": "ops"}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _master_key(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_MASTER_KEY", Fernet.generate_key().decode())


def _routers():
    from src.api.routers import intel

    return (intel.notif_router,)


async def _add(w, *, row_id="chan-1", url=URL, config=None, ws="wsid-a", name="ops"):
    from src.db.models import NotificationChannel

    async with w.factory() as s:
        s.add(NotificationChannel(
            id=row_id, name=name, kind="webhook", webhook_url=url,
            config=HEADERS and {"headers": dict(HEADERS), "retries": 3} if config is None else config,
            workspace_id=ws, created_by="t"))
        await s.commit()


def _raw(tmp_path, row_id="chan-1"):
    with sqlite3.connect(tmp_path / "celmis.db") as db:
        return db.execute("SELECT webhook_url, config FROM notification_channels WHERE id = ?",
                          (row_id,)).fetchone()


async def test_the_address_and_headers_are_stored_encrypted(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_routers()) as w:
        await _add(w)
        url, config = _raw(tmp_path)
        assert url.startswith("enc:v1:")
        assert "hooks.slack.com" not in url and "very-secret" not in url
        stored = json.loads(config)
        assert "headers" not in stored
        assert stored["headers_sealed"].startswith("enc:v1:")
        assert stored["retries"] == 3  # the rest of the config is left as it was
        assert "top-secret-bearer" not in config


async def test_the_code_that_sends_still_reads_the_plain_values(tmp_path, monkeypatch):
    from src.db.models import NotificationChannel

    async with world(tmp_path, monkeypatch, extra_routers=_routers()) as w:
        await _add(w)
        row = await w.scalar(NotificationChannel, "chan-1")
        assert row.webhook_url == URL
        assert row.config["headers"] == HEADERS
        assert "headers_sealed" not in row.config


async def test_the_list_never_returns_the_address_or_the_header_values(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_routers()) as w:
        await _add(w)
        for who in ("admin_a", "viewer_a"):  # any member lists the channels
            r = await w.client.get("/api/notifications/channels", headers=w.h(who))
            assert r.status_code == 200, r.text
            assert URL not in r.text and "very-secret" not in r.text
            assert "top-secret-bearer" not in r.text and "enc:v1:" not in r.text
            body = r.json()[0]
            assert set(body["config"]["headers"]) == set(HEADERS)  # names only
            assert set(body["config"]["headers"].values()) == {"••••"}
            assert body["config"]["retries"] == 3


async def test_a_row_written_before_sealing_still_reads_and_is_sealed_when_its_address_changes(
        tmp_path, monkeypatch):
    from src.db.models import NotificationChannel

    async with world(tmp_path, monkeypatch, extra_routers=_routers()) as w:
        await _add(w, row_id="legacy", name="old")
        with sqlite3.connect(tmp_path / "celmis.db") as db:
            db.execute("UPDATE notification_channels SET webhook_url = ?, config = ? "
                       "WHERE id = 'legacy'", (URL, json.dumps({"headers": HEADERS})))
        row = await w.scalar(NotificationChannel, "legacy")
        assert row.webhook_url == URL and row.config["headers"] == HEADERS
        async with w.factory() as s:
            row = await s.get(NotificationChannel, "legacy")
            row.webhook_url = URL.replace("T0000", "T1111")  # a changed address is sealed
            await s.commit()
        assert _raw(tmp_path, "legacy")[0].startswith("enc:v1:")


async def test_a_value_the_key_cannot_open_reads_empty_and_the_list_still_loads(
        tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch, extra_routers=_routers()) as w:
        await _add(w)
        monkeypatch.setenv("CREDENTIAL_MASTER_KEY", Fernet.generate_key().decode())
        r = await w.client.get("/api/notifications/channels", headers=w.h("admin_a"))
        assert r.status_code == 200, r.text
        assert r.json()[0]["webhook_url"] == ""
        assert "headers" not in r.json()[0]["config"]


async def test_field_cipher_round_trip_and_legacy_passthrough():
    sealed = field_cipher.seal("secret")
    assert sealed.startswith("enc:v1:") and "secret" not in sealed
    assert field_cipher.seal(sealed) == sealed  # never sealed twice
    assert field_cipher.unseal(sealed) == "secret"
    assert field_cipher.unseal("plain text") == "plain text"


# ─── the migration ───────────────────────────────────────────────────


def _migration():
    path = ROOT / "alembic" / "versions" / "c4d9a7e1b3f6_seal_notification_channels.py"
    spec = importlib.util.spec_from_file_location("seal_channels", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _table(conn):
    conn.execute(sa.text("CREATE TABLE notification_channels "
                         "(id TEXT PRIMARY KEY, webhook_url TEXT NOT NULL, config TEXT NOT NULL)"))
    conn.execute(sa.text("INSERT INTO notification_channels VALUES ('a', :u, :c), ('b', :u2, '{}')"),
                 {"u": URL, "c": json.dumps({"headers": HEADERS, "retries": 3}),
                  "u2": "https://discord.com/api/webhooks/1/abc"})


def _run(conn, step):
    with Operations.context(MigrationContext.configure(conn)):
        getattr(_migration(), step)()


def test_the_migration_seals_existing_rows_and_the_downgrade_opens_them(tmp_path):
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with eng.begin() as conn:
        _table(conn)
        _run(conn, "upgrade")
        rows = {r["id"]: r for r in conn.execute(
            sa.text("SELECT * FROM notification_channels")).mappings()}
        assert rows["a"]["webhook_url"].startswith("enc:v1:") and URL not in rows["a"]["webhook_url"]
        cfg = json.loads(rows["a"]["config"])
        assert "headers" not in cfg and cfg["retries"] == 3
        assert "top-secret-bearer" not in rows["a"]["config"]
        assert rows["b"]["webhook_url"].startswith("enc:v1:") and rows["b"]["config"] == "{}"

        # Running it again changes nothing.
        before = rows["a"]["webhook_url"]
        _run(conn, "upgrade")
        assert conn.execute(sa.text("SELECT webhook_url FROM notification_channels "
                                    "WHERE id = 'a'")).scalar() == before

        # What the application reads is what was there.
        from src.db.sealed_types import SealedChannelConfig, SealedText

        assert SealedText().process_result_value(before, None) == URL
        assert SealedChannelConfig().process_result_value(cfg, None)["headers"] == HEADERS

        _run(conn, "downgrade")
        back = conn.execute(sa.text("SELECT webhook_url, config FROM notification_channels "
                                    "WHERE id = 'a'")).one()
        assert back[0] == URL
        assert json.loads(back[1]) == {"headers": HEADERS, "retries": 3}


def test_without_a_key_the_migration_leaves_rows_alone(tmp_path, monkeypatch):
    monkeypatch.delenv("CREDENTIAL_MASTER_KEY")
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "nowhere"))
    from src.config import get_settings

    get_settings.cache_clear()
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with eng.begin() as conn:
        _table(conn)
        _run(conn, "upgrade")
        assert conn.execute(sa.text("SELECT webhook_url FROM notification_channels "
                                    "WHERE id = 'a'")).scalar() == URL
    assert not (tmp_path / "nowhere" / "secrets" / ".master.key").exists()  # no key invented
    get_settings.cache_clear()
