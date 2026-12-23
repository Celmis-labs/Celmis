# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""`runner login` through the browser (design §18.3 c–d; release test plan
§4, local mode): the companion starts a device flow with no session, a
signed-in person with factory access confirms the user code, and one poll
answers the runner token, once. The person's runners are listed and revoked
from the Runners page.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_VERSION
from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_runner_support import BASE, add_run, claim, grant, runner_world

PROTO = {PROTOCOL_HEADER: str(PROTOCOL_VERSION)}


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


async def _start(w, repos=(A_REPO,)) -> dict:
    r = await w.client.post(f"{BASE}/device/start", headers=PROTO, json={
        "name": "laptop", "os": "darwin", "engines": [{"name": "claude-code"}],
        "repo_slugs": list(repos)})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


async def _confirm(w, who: str, code: str):
    return await w.client.post(f"{BASE}/device/confirm", headers=w.h(who, "ws-a"),
                               json={"user_code": code})


async def _poll(w, device_code: str):
    return await w.client.post(f"{BASE}/device/token", headers=PROTO,
                               json={"device_code": device_code})


def _rows(w):
    from src.db.models import FactoryDeviceCode

    with Session(w.engine) as s:
        return [dict(vars(r)) for r in s.scalars(sa.select(FactoryDeviceCode)).all()]


async def test_a_confirmed_code_gives_the_token_once_and_it_claims(fw) -> None:
    started = await _start(fw)
    assert started["verification_path"] == "/factory/device"
    assert started["verification_path_complete"] == f"/factory/device?code={started['user_code']}"
    assert (started["expires_in"], started["interval"]) == (600, 5)

    pending = await _poll(fw, started["device_code"])
    assert (pending.status_code, pending.json()) == (202, {"status": "pending"})

    # Typed in lower case and without the dash, as a person might.
    r = await _confirm(fw, "owner_a", started["user_code"].replace("-", "").lower())
    assert r.status_code == 200, r.text
    assert r.json() == {"name": "laptop", "os": "darwin", "repo_slugs": [A_REPO]}

    got = await _poll(fw, started["device_code"])
    assert got.status_code == 201, got.text
    assert got.headers["cache-control"] == "no-store"
    token = got.json()["token"]
    assert token.startswith("cfr_")
    assert (await _poll(fw, started["device_code"])).status_code == 410

    # The companion takes only runs its owner started: another person's waits.
    grant(fw, "editor_a")
    add_run(fw, accountable="editor_a")
    assert (await claim(fw, token)).status_code == 204
    from src.db.models import FactoryRun

    with Session(fw.engine) as s:
        s.execute(sa.update(FactoryRun).values(status="cancelled"))
        s.commit()
    run_id = add_run(fw, accountable="owner_a")
    taken = await claim(fw, token)
    assert taken.status_code == 200 and taken.json()["run_id"] == run_id

    # Only hashes are kept: neither code nor the token is in the row.
    kept = repr(_rows(fw))
    for secret in (started["device_code"], started["user_code"],
                   started["user_code"].replace("-", ""), token):
        assert secret not in kept
    actions = [a["action"] for a in fw.audit]
    assert "factory.runner_device_confirmed" in actions
    assert "factory.runner_registered" in actions
    assert token not in repr(fw.audit)


@pytest.mark.parametrize("who", ["member_a", "editor_a", "admin_a"])
async def test_a_person_without_factory_access_cannot_confirm(fw, who) -> None:
    started = await _start(fw)
    r = await _confirm(fw, who, started["user_code"])
    assert r.status_code == 403
    assert (await _poll(fw, started["device_code"])).status_code == 202


async def test_a_code_confirms_once(fw) -> None:
    grant(fw, "editor_a")
    started = await _start(fw)
    assert (await _confirm(fw, "owner_a", started["user_code"])).status_code == 200
    assert (await _confirm(fw, "editor_a", started["user_code"])).status_code == 404
    assert (await _confirm(fw, "owner_a", "BCDF-GHJK")).status_code == 404


async def test_an_expired_code_neither_confirms_nor_polls(fw) -> None:
    from src.db.models import FactoryDeviceCode

    started = await _start(fw)
    with Session(fw.engine) as s:
        s.execute(sa.update(FactoryDeviceCode).values(
            expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        s.commit()
    assert (await _confirm(fw, "owner_a", started["user_code"])).status_code == 404
    assert (await _poll(fw, started["device_code"])).status_code == 410
    assert (await _poll(fw, "cfd_never-issued")).status_code == 410


async def test_access_lost_before_the_poll_spends_the_code_and_registers_nothing(fw) -> None:
    from src.db.models import FactoryAccess, FactoryRunner

    grant(fw, "editor_a")
    started = await _start(fw)
    assert (await _confirm(fw, "editor_a", started["user_code"])).status_code == 200
    with Session(fw.engine) as s:
        s.get(FactoryAccess, ("wsid-a", fw.uid("editor_a"))).revoked_at = datetime.now(UTC)
        s.commit()
    assert (await _poll(fw, started["device_code"])).status_code == 403
    assert (await _poll(fw, started["device_code"])).status_code == 410
    with Session(fw.engine) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(FactoryRunner)) == 0


async def test_the_runner_gets_only_the_repositories_the_person_may_read(fw) -> None:
    started = await _start(fw, repos=(A_REPO, B_REPO))
    r = await _confirm(fw, "owner_a", started["user_code"])
    assert r.json()["repo_slugs"] == [A_REPO]
    only_b = await _start(fw, repos=(B_REPO,))
    assert (await _confirm(fw, "owner_a", only_b["user_code"])).status_code == 422
    every = await _start(fw, repos=())
    assert (await _confirm(fw, "owner_a", every["user_code"])).json()["repo_slugs"] == [A_REPO]


async def test_my_runners_lists_only_mine_and_revoke_takes_it_off(fw) -> None:
    grant(fw, "editor_a")
    for who in ("owner_a", "editor_a"):
        started = await _start(fw)
        assert (await _confirm(fw, who, started["user_code"])).status_code == 200
        assert (await _poll(fw, started["device_code"])).status_code == 201
    mine = await fw.client.get(f"{BASE}/runners", headers=fw.h("editor_a", "ws-a"))
    assert mine.status_code == 200, mine.text
    [runner] = mine.json()["runners"]
    assert (runner["name"], runner["os"], runner["engines"], runner["repo_slugs"]) == (
        "laptop", "darwin", ["claude-code"], [A_REPO])
    r = await fw.client.post(f"{BASE}/runners/{runner['id']}/revoke",
                             headers=fw.h("editor_a", "ws-a"))
    assert r.status_code == 204
    after = await fw.client.get(f"{BASE}/runners", headers=fw.h("editor_a", "ws-a"))
    assert after.json()["runners"] == []
    owners = await fw.client.get(f"{BASE}/runners", headers=fw.h("owner_a", "ws-a"))
    assert len(owners.json()["runners"]) == 1
    assert (await fw.client.get(f"{BASE}/runners", headers=fw.h("member_a", "ws-a"))
            ).status_code == 403


async def test_start_and_poll_need_the_protocol_header(fw) -> None:
    r = await fw.client.post(f"{BASE}/device/start", json={"name": "laptop"})
    assert r.status_code == 426
    r = await fw.client.post(f"{BASE}/device/token", json={"device_code": "x"})
    assert r.status_code == 426


async def test_a_person_disabled_before_the_poll_gets_no_runner(fw) -> None:
    import src.users.store as users_mod
    from src.db.models import FactoryRunner

    grant(fw, "editor_a")
    started = await _start(fw)
    assert (await _confirm(fw, "editor_a", started["user_code"])).status_code == 200
    users_mod._default_store.set_active(fw.uid("editor_a"), False)
    assert (await _poll(fw, started["device_code"])).status_code == 403
    assert (await _poll(fw, started["device_code"])).status_code == 410
    with Session(fw.engine) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(FactoryRunner)) == 0


def test_start_and_confirm_draw_from_the_strict_bucket_and_the_poll_does_not() -> None:
    from src.api.middleware import _classify

    assert _classify(f"{BASE}/device/start", "POST") == "auth"
    assert _classify(f"{BASE}/device/confirm", "POST") == "auth"
    assert _classify(f"{BASE}/device/token", "POST") == "factory_runner"


async def test_a_runner_revokes_itself_with_its_own_token(fw) -> None:
    """`celmis runner logout` revokes the runner on the instance before it
    forgets the token: 204 once, then 401 like every route for a revoked token."""
    grant(fw, "editor_a")
    started = await _start(fw)
    assert (await _confirm(fw, "editor_a", started["user_code"])).status_code == 200
    token = (await _poll(fw, started["device_code"])).json()["token"]
    own = {**PROTO, "Authorization": f"Bearer {token}"}
    assert (await fw.client.post(f"{BASE}/revoke", headers=own)).status_code == 204
    assert (await fw.client.post(f"{BASE}/revoke", headers=own)).status_code == 401
    assert (await fw.client.post(f"{BASE}/heartbeat", headers=own)).status_code == 401
    mine = await fw.client.get(f"{BASE}/runners", headers=fw.h("editor_a", "ws-a"))
    assert mine.json()["runners"] == []
    # A person's session is no runner token.
    assert (await fw.client.post(f"{BASE}/revoke", headers={
        **PROTO, **fw.h("editor_a", "ws-a")})).status_code == 401
