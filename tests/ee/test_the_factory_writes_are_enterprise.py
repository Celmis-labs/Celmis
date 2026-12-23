# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Creating a factory task and giving access are licensed; reading is not.

The licence claim ``factory`` mounts ``POST /api/factory/tasks`` and the three
``/api/factory/access`` routes (src/ee/factory/router.py) and nothing else; the
reads stay mounted without it. The world is the HTTP one of
tests/factory/factory_world.py with the licence applied by ``mount_enterprise``.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import FactoryAccess, FactoryArtifact, FactoryTask
from src.ee import installation, runtime
from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_support import API, add_repo, licensed_factory, relicense
from tests.factory.factory_world import (
    A_TASK_NEW,
    JUNK_IDS,
    no_secrets,
    nul_refused_like_postgres,
)

NEW = {"title": "Add a retry", "description": "Retry the fetch twice.",
       "repo_slugs": [A_REPO]}


def post(w, body=None, who="owner_a", ws="ws-a"):
    return w.client.post(f"{API}/tasks", json=NEW if body is None else body,
                         headers=w.h(who, ws))


def tasks_in_db(w, workspace="wsid-a"):
    with Session(w.engine) as s:
        return list(s.scalars(select(FactoryTask).where(FactoryTask.workspace_id == workspace,
                                                        FactoryTask.source == "manual")))


def lapse(w, *, paid: bool = True, trial: bool = True) -> None:
    """Let keys run out while the process runs: the licence in force is the one
    applied at start-up, and each key's own expiry is asked on every request."""
    rt = runtime(w.app)
    past = datetime.now(UTC) - timedelta(days=1)
    keys = tuple(dataclasses.replace(k, expires_at=past) if (trial if k.trial else paid) else k
                 for k in rt.license.all_keys)
    changes: dict = {"all_keys": keys}
    if all(k.expires_at == past for k in keys):
        changes.update(expires_at=past,
                       feature_expiry=tuple((f, past) for f in rt.license.features))
    rt.license = dataclasses.replace(rt.license, **changes)


@pytest.fixture
async def paid(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch) as w:
        yield w


def no_tasks(w) -> None:
    """The seeded tasks name three repositories; a trial counts the repositories
    its tasks use, so the trial tests start from an installation with none."""
    from sqlalchemy import delete

    from src.db import models as m

    with Session(w.engine) as s:
        for model in (m.FactoryEvidence, m.FactoryRun, m.FactoryApproval, m.FactoryArtifact,
                      m.FactoryTask):
            s.execute(delete(model))
        s.commit()


@pytest.fixture
async def trial(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, (), trial=True) as w:
        no_tasks(w)
        yield w


@pytest.fixture
async def none(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, ()) as w:
        yield w


# ─── status: no licence, trial, paid ─────────────────────────────────


async def test_status_with_no_licence_offers_the_installation_id(none):
    body = (await none.client.get(f"{API}/status", headers=none.h("owner_a", "ws-a"))).json()
    assert body["licensed"] is False and body["trial"] is False
    assert body["expires_at"] is None and body["limits"] is None
    assert body["installation_id"] == installation.installation_id()


async def test_status_of_a_paid_licence(paid):
    body = (await paid.client.get(f"{API}/status", headers=paid.h("owner_a", "ws-a"))).json()
    assert body["licensed"] is True and body["trial"] is False
    assert body["limits"] is None and body["tasks_used"] == 0
    assert body["expires_at"].endswith("Z") and body["expires_at"] > "2026"
    assert body["installation_id"] == installation.installation_id()
    assert body["has_access"] is True and body["can_grant"] is True


async def test_status_of_a_trial_shows_its_limits_and_what_is_used(trial):
    url = f"{API}/status"
    body = (await trial.client.get(url, headers=trial.h("owner_a", "ws-a"))).json()
    assert body["licensed"] is True and body["trial"] is True
    assert body["limits"] == {"tasks": 2, "repos": 1} and body["tasks_used"] == 0
    assert (await post(trial)).status_code == 201
    body = (await trial.client.get(url, headers=trial.h("member_a", "ws-a"))).json()
    assert body["tasks_used"] == 1 and body["has_access"] is False


async def test_a_licence_for_something_else_is_not_a_factory_licence(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, ("sharing",)) as w:
        body = (await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))).json()
        assert body["licensed"] is False and body["expires_at"] is None


async def test_status_of_a_licence_that_lapsed_while_running(paid):
    lapse(paid)
    body = (await paid.client.get(f"{API}/status", headers=paid.h("owner_a", "ws-a"))).json()
    assert body["licensed"] is False


# ─── what the licence mounts ─────────────────────────────────────────


@pytest.mark.parametrize("features", [(), ("sharing",)])
async def test_without_the_factory_claim_the_licensed_routes_are_not_there(
        tmp_path, monkeypatch, features):
    async with licensed_factory(tmp_path, monkeypatch, features) as w:
        h = w.h("owner_a", "ws-a")
        # POST /tasks has a GET sibling, so the path exists and the method does not.
        assert (await post(w)).status_code == 405
        assert (await w.client.get(f"{API}/access", headers=h)).status_code == 404
        uid = w.uid("member_a")
        assert (await w.client.put(f"{API}/access/{uid}", headers=h)).status_code == 404
        assert (await w.client.delete(f"{API}/access/{uid}", headers=h)).status_code == 404
        # What exists stays readable.
        assert (await w.client.get(f"{API}/tasks/{A_TASK_NEW}", headers=h)).status_code == 200
        assert tasks_in_db(w) == []


async def test_removing_the_licence_unmounts_the_writes_and_keeps_the_reads(paid):
    assert (await post(paid)).status_code == 201
    relicense(paid, ())
    assert (await post(paid)).status_code == 405
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("owner_a", "ws-a"))
            ).status_code == 200


async def test_a_licence_that_lapses_while_the_process_runs_refuses_the_writes(paid):
    lapse(paid)
    r = await post(paid)
    assert r.status_code == 403 and "expired" in r.json()["detail"]
    uid = paid.uid("member_a")
    r = await paid.client.put(f"{API}/access/{uid}", headers=paid.h("owner_a", "ws-a"))
    assert r.status_code == 403
    assert tasks_in_db(paid) == []
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("owner_a", "ws-a"))
            ).status_code == 200


# ─── creating a task ─────────────────────────────────────────────────


async def test_a_task_typed_by_hand_is_stored_with_its_brief_and_audited(paid):
    r = await post(paid)
    assert r.status_code == 201
    body = r.json()
    assert body["source"] == "manual" and body["title"] == "Add a retry"
    assert body["status"] == "new" and body["attention"] == "queued"
    assert body["repo_slugs"] == [A_REPO] and body["latest_run"] is None
    assert body["accountable_user"] == {"id": paid.uid("owner_a"), "name": "owner_a"}
    no_secrets(r)

    [row] = tasks_in_db(paid)
    assert row.id == body["id"] and row.external_id != row.id
    with Session(paid.engine) as s:
        [brief] = s.scalars(select(FactoryArtifact).where(FactoryArtifact.task_id == row.id))
    assert (brief.kind, brief.version, brief.content) == ("brief", 1, "Retry the fetch twice.")
    assert brief.author == f"user:{paid.uid('owner_a')}"

    detail = (await paid.client.get(f"{API}/tasks/{row.id}", headers=paid.h("owner_a", "ws-a"))
              ).json()
    assert [a["kind"] for a in detail["artifacts"]] == ["brief"]
    [audit] = [a for a in paid.audit if a["action"] == "factory.task_created"]
    assert audit["actor_id"] == paid.uid("owner_a") and audit["workspace_id"] == "wsid-a"
    assert audit["target"] == f"task:{row.id}"
    assert "Retry the fetch" not in str(audit)


async def test_a_granted_member_may_create_a_task_and_an_ungranted_one_may_not(paid):
    assert (await post(paid, who="editor_a")).status_code == 201
    for who in ("member_a", "admin_a", "gadmin"):
        r = await post(paid, who=who)
        assert r.status_code == 403, who
    assert len(tasks_in_db(paid)) == 1


@pytest.mark.parametrize("body", [
    {"title": "", "repo_slugs": [A_REPO]},
    {"title": "   ", "repo_slugs": [A_REPO]},
    {"title": "x" * 301, "repo_slugs": [A_REPO]},
    {"title": "x", "repo_slugs": []},
    {"title": "x", "description": "d" * 20001, "repo_slugs": [A_REPO]},
    {"title": "x", "repo_slugs": [A_REPO], "status": "merged"},
])
async def test_a_malformed_task_is_refused(paid, body):
    assert (await post(paid, body)).status_code == 422
    assert tasks_in_db(paid) == []


def post_raw(w, body: dict, who="owner_a", ws="ws-a"):
    """The body as JSON with ASCII escapes, so a lone surrogate travels as the
    client wrote it (``"\\ud800"``); httpx's own ``json=`` cannot encode one."""
    return w.client.post(f"{API}/tasks", content=json.dumps(body).encode(),
                         headers={**w.h(who, ws), "Content-Type": "application/json"})


@pytest.mark.parametrize(("field", "body"), [
    ("title", {"title": "Add a retry\x00secret", "description": "d"}),
    ("description", {"title": "Add a retry", "description": "\x00"}),
    ("title", {"title": "Add a \ud800 retry", "description": "d"}),
    ("description", {"title": "Add a retry", "description": "Retry \udc00 twice"}),
])
async def test_text_that_postgres_or_utf8_cannot_hold_is_a_422_that_writes_nothing(
        paid, field, body):
    # SQLite stores a NUL; PostgreSQL refused the INSERT, a bare 500. A lone
    # surrogate made the 422 handler itself raise while encoding the value.
    with nul_refused_like_postgres():
        r = await post_raw(paid, {**body, "repo_slugs": [A_REPO]})
    assert r.status_code == 422, r.text
    [err] = r.json()["detail"]
    assert err["type"] == "text_not_storable" and err["loc"] == ["body", field]
    assert "input" not in err
    for raw in (b"secret", b"twice", b"\\u0000", b"\\ud800", b"\\udc00"):
        assert raw not in r.content
    assert tasks_in_db(paid) == []
    with Session(paid.engine) as s:
        assert list(s.scalars(select(FactoryArtifact).where(FactoryArtifact.kind == "brief"))) == []
    assert not [a for a in paid.audit if a["action"] == "factory.task_created"]


async def test_a_repository_slug_with_a_nul_or_a_lone_surrogate_is_a_422(paid):
    for slug in ("github_aco\x00-app", "github_aco\ud800-app"):
        r = await post_raw(paid, {"title": "x", "repo_slugs": [A_REPO, slug]})
        assert r.status_code == 422
        assert r.json()["detail"][0]["type"] == "text_not_storable"
    assert tasks_in_db(paid) == []


async def test_a_refused_text_uses_no_trial_task(trial):
    with nul_refused_like_postgres():
        assert (await post_raw(trial, {"title": "x\x00", "repo_slugs": [A_REPO]})
                ).status_code == 422
    assert installation.tasks_used() == 0


async def test_a_repository_of_another_workspace_or_none_is_refused(paid):
    for slug in (B_REPO, "no-such-repo"):
        r = await post(paid, {"title": "x", "repo_slugs": [A_REPO, slug]})
        assert r.status_code == 422 and slug in r.json()["detail"]
    assert tasks_in_db(paid) == []


# ─── trial limits ────────────────────────────────────────────────────


async def test_a_trial_stops_at_its_task_limit_with_402(trial):
    assert (await post(trial)).status_code == 201
    assert (await post(trial)).status_code == 201
    r = await post(trial)
    assert r.status_code == 402
    assert r.json()["code"] == "trial_limit" and "2 tasks" in r.json()["detail"]
    assert len(tasks_in_db(trial)) == 2 and installation.tasks_used() == 2


async def test_a_trial_task_slot_is_not_used_by_a_refused_request(trial):
    assert (await post(trial, {"title": "x", "repo_slugs": ["no-such-repo"]})
            ).status_code == 422
    assert (await post(trial, {"title": "", "repo_slugs": [A_REPO]})).status_code == 422
    assert (await post(trial, who="member_a")).status_code == 403
    assert installation.tasks_used() == 0


async def test_a_trial_covers_its_repository_limit(trial):
    second = add_repo(trial)
    assert (await post(trial)).status_code == 201
    r = await post(trial, {"title": "other repo", "repo_slugs": [second]})
    assert r.status_code == 402 and r.json()["code"] == "trial_limit"
    assert "repositor" in r.json()["detail"]
    r = await post(trial, {"title": "both", "repo_slugs": [A_REPO, second]})
    assert r.status_code == 402
    # The first repository again is within the limit; the refusals used no slot.
    assert (await post(trial)).status_code == 201
    assert installation.tasks_used() == 2


async def test_a_paid_key_beside_a_trial_lifts_its_limits(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, ("factory",), trial=True) as w:
        no_tasks(w)
        body = (await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))).json()
        assert body["trial"] is False and body["limits"] is None
        for _ in range(3):
            assert (await post(w)).status_code == 201


async def test_a_paid_licence_has_no_task_limit(paid):
    for _ in range(3):
        assert (await post(paid)).status_code == 201
    assert installation.tasks_used() == 0


# ─── who may give access ─────────────────────────────────────────────


async def test_the_owner_gives_and_takes_access_and_both_are_audited(paid):
    h = paid.h("owner_a", "ws-a")
    uid = paid.uid("member_a")
    reads = f"{API}/tasks"
    assert (await paid.client.get(reads, headers=paid.h("member_a", "ws-a"))).status_code == 403

    assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 204
    assert (await paid.client.get(reads, headers=paid.h("member_a", "ws-a"))).status_code == 200
    [granted] = [a for a in paid.audit if a["action"] == "factory.access_granted"]
    assert granted["actor_id"] == paid.uid("owner_a") and granted["target"] == f"user:{uid}"
    assert granted["workspace_id"] == "wsid-a"

    assert (await paid.client.delete(f"{API}/access/{uid}", headers=h)).status_code == 204
    assert (await paid.client.get(reads, headers=paid.h("member_a", "ws-a"))).status_code == 403
    [revoked] = [a for a in paid.audit if a["action"] == "factory.access_revoked"]
    assert revoked["actor_id"] == paid.uid("owner_a") and revoked["target"] == f"user:{uid}"


async def test_taking_away_what_was_never_given_changes_and_audits_nothing(paid):
    uid = paid.uid("viewer_a")
    r = await paid.client.delete(f"{API}/access/{uid}", headers=paid.h("owner_a", "ws-a"))
    assert r.status_code == 204
    assert not [a for a in paid.audit if a["action"].startswith("factory.access")]


@pytest.mark.parametrize("who", ["admin_a", "editor_a", "member_a", "gadmin"])
async def test_nobody_but_the_owner_and_the_superadmin_gives_access(paid, who):
    # admin_a administers the workspace; editor_a holds a grant; gadmin has
    # is_admin and is not the superadmin. None of them gives or takes access.
    uid = paid.uid("viewer_a")
    h = paid.h(who, "ws-a")
    assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 403
    assert (await paid.client.delete(f"{API}/access/{paid.uid('editor_a')}", headers=h)
            ).status_code == 403
    assert (await paid.client.get(f"{API}/access", headers=h)).status_code == 403
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("viewer_a", "ws-a"))
            ).status_code == 403
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("editor_a", "ws-a"))
            ).status_code == 200
    assert not [a for a in paid.audit if a["action"].startswith("factory.access")]


async def test_the_superadmin_gives_access_in_any_workspace(paid):
    uid = paid.uid("viewer_a")
    r = await paid.client.put(f"{API}/access/{uid}", headers=paid.h("su", "ws-a"))
    assert r.status_code == 204
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("viewer_a", "ws-a"))
            ).status_code == 200


async def test_access_goes_to_a_member_of_this_workspace_only(paid):
    h = paid.h("owner_a", "ws-a")
    for uid in (paid.uid("admin_b"), "no-such-user"):
        assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 404
    assert not [a for a in paid.audit if a["action"].startswith("factory.access")]


async def test_taking_access_from_somebody_who_is_not_a_member_is_404_as_giving_it_is(paid):
    h = paid.h("owner_a", "ws-a")
    for uid in (paid.uid("admin_b"), "no-such-user", "00000000-0000-0000-0000-000000000000"):
        for method in (paid.client.put, paid.client.delete):
            r = await method(f"{API}/access/{uid}", headers=h)
            assert (r.status_code, r.json()) == (
                404, {"detail": "No such member of this workspace"}), (method, uid)
    assert not [a for a in paid.audit if a["action"].startswith("factory.access")]


@pytest.mark.parametrize("junk", JUNK_IDS[:2] + ("a" * 65, "owner%20a", "-dash-first"))
async def test_a_user_id_that_is_not_an_id_is_not_found_and_never_queried(paid, junk):
    h = paid.h("owner_a", "ws-a")
    with nul_refused_like_postgres():
        for method in (paid.client.put, paid.client.delete):
            r = await method(f"{API}/access/{junk}", headers=h)
            assert r.status_code == 404, (method, junk)
            assert r.json() == {"detail": "No such member of this workspace"}


def _grant_rows(w, workspace="wsid-a"):
    with Session(w.engine) as s:
        return {g.user_id: (g.granted_by, g.granted_at, g.revoked_at)
                for g in s.scalars(select(FactoryAccess).where(
                    FactoryAccess.workspace_id == workspace))}


async def test_giving_access_to_somebody_who_has_it_writes_and_audits_nothing(paid):
    """The owner and the superadmin have access by who they are; a granted
    member has it by the grant, and a second grant must not rewrite who gave it."""
    from src.db.models import WorkspaceMember

    with Session(paid.engine) as s:
        s.add(WorkspaceMember(workspace_id="wsid-a", user_id=paid.uid("su"), role="admin"))
        s.commit()
    before = _grant_rows(paid)
    assert set(before) == {paid.uid("editor_a")}
    for who in ("owner_a", "su"):
        for target in ("owner_a", "su", "editor_a"):
            r = await paid.client.put(f"{API}/access/{paid.uid(target)}",
                                      headers=paid.h(who, "ws-a"))
            assert r.status_code == 204, (who, target)
    assert _grant_rows(paid) == before
    assert not [a for a in paid.audit if a["action"].startswith("factory.access")]
    people = {p["id"]: p for p in (await paid.client.get(
        f"{API}/access", headers=paid.h("owner_a", "ws-a"))).json()["people"]}
    assert people[paid.uid("editor_a")]["granted_by"] == {"id": paid.uid("owner_a"),
                                                          "name": "owner_a"}
    assert people[paid.uid("su")]["has_access"] is True
    assert people[paid.uid("su")]["granted_by"] is None


async def test_a_second_grant_after_a_revoke_is_a_real_change_and_audited(paid):
    h = paid.h("owner_a", "ws-a")
    uid = paid.uid("member_a")
    assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 204
    assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 204
    assert (await paid.client.delete(f"{API}/access/{uid}", headers=h)).status_code == 204
    assert (await paid.client.put(f"{API}/access/{uid}", headers=h)).status_code == 204
    actions = [a["action"] for a in paid.audit if a["action"].startswith("factory.access")]
    assert actions == ["factory.access_granted", "factory.access_revoked",
                       "factory.access_granted"]


async def test_the_owner_sees_the_people_and_what_each_may_do(paid):
    r = await paid.client.get(f"{API}/access", headers=paid.h("owner_a", "ws-a"))
    assert r.status_code == 200
    people = {p["id"]: p for p in r.json()["people"]}
    assert set(people) >= {paid.uid(n) for n in
                           ("owner_a", "admin_a", "editor_a", "member_a", "viewer_a")}
    assert paid.uid("admin_b") not in people
    owner, editor, member = (people[paid.uid(n)] for n in ("owner_a", "editor_a", "member_a"))
    assert (owner["role"], owner["has_access"], owner["granted_by"]) == ("owner", True, None)
    assert (editor["has_access"], editor["granted_by"]) == (
        True, {"id": paid.uid("owner_a"), "name": "owner_a"})
    assert editor["granted_at"] and editor["email"] == "editor-a@acme-corp.io"
    assert (member["has_access"], member["granted_by"], member["granted_at"]) == (
        False, None, None)
    assert set(owner) == {"id", "name", "email", "role", "has_access", "granted_by",
                          "granted_at"}
    no_secrets(r)


async def test_a_grant_in_another_workspace_is_not_the_ones_here(paid):
    # `both` is a member of A and B; the owner of A grants A only.
    uid = paid.uid("both")
    assert (await paid.client.put(f"{API}/access/{uid}", headers=paid.h("owner_a", "ws-a"))
            ).status_code == 204
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("both", "ws-a"))
            ).status_code == 200
    assert (await paid.client.get(f"{API}/tasks", headers=paid.h("both", "ws-b"))
            ).status_code == 403


# ─── what the licence summary now says ───────────────────────────────


def test_the_summary_carries_the_trial_flag_the_limits_and_each_features_end(monkeypatch):
    from src.ee import license as lic
    from tests.ee.licensing import (
        mint_test_license,
        mint_test_trial,
        trust_test_key,
        trust_test_trial_key,
    )

    trust_test_key(monkeypatch)
    trust_test_trial_key(monkeypatch)
    trial_key = lic.verify(mint_test_trial("inst-1", features=["factory"]),
                           installation_id="inst-1")
    paid_key = lic.verify(mint_test_license(["sharing"], days=90))

    only_trial = lic.combine([trial_key]).summary()
    assert only_trial["trial"] is True and only_trial["limits"] == {"tasks": 2, "repos": 1}
    assert set(only_trial["feature_expires"]) == {"factory"}

    both = lic.combine([trial_key, paid_key]).summary()
    # A paid key for another module lifts nothing from the factory trial.
    assert both["trial"] is True and both["limits"] == {"tasks": 2, "repos": 1}
    assert both["feature_expires"]["factory"] < both["feature_expires"]["sharing"]
    assert lic.combine([paid_key]).summary()["limits"] is None
    paid_factory = lic.verify(mint_test_license(["factory"], days=90, jti="paid-f"))
    lifted = lic.combine([trial_key, paid_factory]).summary()
    assert lifted["trial"] is False and lifted["limits"] is None


# ─── which keys lift the trial's limits ──────────────────────────────


@pytest.mark.parametrize("module", ["sharing", "sso", "analytics"])
async def test_a_paid_key_for_another_module_leaves_the_factory_trial_limited(
        tmp_path, monkeypatch, module):
    async with licensed_factory(tmp_path, monkeypatch, (module,), trial=True) as w:
        no_tasks(w)
        status = (await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))).json()
        assert status["trial"] is True and status["limits"] == {"tasks": 2, "repos": 1}
        assert (await post(w)).status_code == 201
        assert (await post(w)).status_code == 201
        r = await post(w)
        assert r.status_code == 402 and r.json()["code"] == "trial_limit"


async def test_a_paid_factory_key_that_lapses_brings_the_trial_limits_back(tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, ("factory",), trial=True) as w:
        no_tasks(w)
        for _ in range(3):
            assert (await post(w)).status_code == 201
        h = w.h("owner_a", "ws-a")
        assert (await w.client.get(f"{API}/status", headers=h)).json()["limits"] is None

        lapse(w, trial=False)          # the paid key ends; the trial is still running
        status = (await w.client.get(f"{API}/status", headers=h)).json()
        assert status["licensed"] is True and status["trial"] is True
        assert status["limits"] == {"tasks": 2, "repos": 1}
        # Tasks made while the paid key ran were not trial tasks and are not counted:
        # the trial's two are still there, and then the limit holds again.
        assert (await post(w)).status_code == 201
        assert (await post(w)).status_code == 201
        r = await post(w)
        assert r.status_code == 402 and r.json()["code"] == "trial_limit"


# ─── what status says about a licence that ended ─────────────────────


async def test_a_licence_for_another_module_is_not_a_factory_licence_that_ended(
        tmp_path, monkeypatch):
    async with licensed_factory(tmp_path, monkeypatch, ("sso",)) as w:
        body = (await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))).json()
        assert body["licensed"] is False and body["expires_at"] is None
        assert body["ended"] is False


async def test_a_factory_key_that_ran_out_is_ended_with_its_date(paid):
    h = paid.h("owner_a", "ws-a")
    live = (await paid.client.get(f"{API}/status", headers=h)).json()
    assert live["ended"] is False and live["expires_at"]
    lapse(paid)
    body = (await paid.client.get(f"{API}/status", headers=h)).json()
    assert body["licensed"] is False and body["ended"] is True
    assert body["expires_at"] < datetime.now(UTC).isoformat()


async def test_a_factory_key_that_was_already_expired_at_start_is_ended_too(
        tmp_path, monkeypatch):
    from tests.ee.licensing import mint_test_license, trust_test_key

    trust_test_key(monkeypatch)
    old = mint_test_license(["factory"], days=1, now=datetime.now(UTC) - timedelta(days=3))
    async with licensed_factory(tmp_path, monkeypatch, ()) as w:
        from src.ee import license as lic
        from src.ee import mount_enterprise

        mount_enterprise(w.app, env={lic.ENV_KEY: old})
        body = (await w.client.get(f"{API}/status", headers=w.h("owner_a", "ws-a"))).json()
        assert body["licensed"] is False and body["ended"] is True and body["expires_at"]


async def test_removing_the_factory_key_is_not_an_ended_licence(paid):
    relicense(paid, ())
    body = (await paid.client.get(f"{API}/status", headers=paid.h("owner_a", "ws-a"))).json()
    assert (body["licensed"], body["ended"], body["expires_at"]) == (False, False, None)


async def test_a_paid_key_without_factory_after_the_trial_ran_out_offers_the_module(trial):
    """Release test plan §4: the page offers to buy the module (``trial_used``), not a
    second trial; the paid key's seats are its own."""
    from src.ee import license as lic
    from src.ee import mount_enterprise
    from src.users import seats
    from tests.ee.licensing import mint_test_license, mint_test_trial

    h = trial.h("owner_a", "ws-a")
    assert (await trial.client.get(f"{API}/status", headers=h)).json()["trial_used"] is True
    paid = mint_test_license(["sso"], seats=12)
    ran_out = mint_test_trial(installation.installation_id(), days=14,
                              now=int((datetime.now(UTC) - timedelta(days=15)).timestamp()))
    mount_enterprise(trial.app, env={lic.ENV_KEY: paid + " " + ran_out})
    body = (await trial.client.get(f"{API}/status", headers=h)).json()
    assert (body["licensed"], body["ended"], body["trial_used"]) == (False, True, True)
    assert seats.current_limits().seats == 12
    mount_enterprise(trial.app, env={lic.ENV_KEY: paid})
    body = (await trial.client.get(f"{API}/status", headers=h)).json()
    assert (body["licensed"], body["ended"], body["trial_used"]) == (False, False, True)
    assert seats.current_limits().seats == 12


async def test_an_installation_that_never_took_a_trial_is_offered_one(none):
    body = (await none.client.get(f"{API}/status", headers=none.h("owner_a", "ws-a"))).json()
    assert body["trial_used"] is False


# ─── the trial's repository cap, as the form needs it ────────────────


def _task_on(w, ws: str, repos: list[str], id_: str) -> None:
    with Session(w.engine) as s:
        s.add(FactoryTask(id=id_, workspace_id=ws, source="manual", site="", external_id=id_,
                          title="t", status="new", repo_slugs=repos))
        s.commit()


async def test_status_names_the_counted_repositories_the_caller_may_see(trial):
    from tests.factory.factory_world import A_REPO2

    h = trial.h("owner_a", "ws-a")
    start = (await trial.client.get(f"{API}/status", headers=h)).json()
    assert start["repos_used"] == 0 and start["trial_repos"] == []
    _task_on(trial, "wsid-a", [A_REPO], "t-a")
    _task_on(trial, "wsid-a", [A_REPO2], "t-a2")
    _task_on(trial, "wsid-b", [B_REPO], "t-b")

    owner = (await trial.client.get(f"{API}/status", headers=h)).json()
    assert owner["repos_used"] == 3
    # Another workspace's repository counts, and is never named.
    assert owner["trial_repos"] == sorted([A_REPO, A_REPO2])
    assert B_REPO not in str(owner)
    # A person who cannot read the second repository is not told of it.
    editor = (await trial.client.get(f"{API}/status", headers=trial.h("editor_a", "ws-a"))).json()
    assert editor["repos_used"] == 3 and editor["trial_repos"] == [A_REPO]
    # Nobody without access learns slugs.
    plain = (await trial.client.get(f"{API}/status", headers=trial.h("member_a", "ws-a"))).json()
    assert plain["repos_used"] == 3 and plain["trial_repos"] == []


async def test_status_has_no_repository_count_without_trial_limits(paid):
    body = (await paid.client.get(f"{API}/status", headers=paid.h("owner_a", "ws-a"))).json()
    assert body["repos_used"] is None and body["trial_repos"] == []


# ─── two requests at the trial's limits ──────────────────────────────


async def test_two_parallel_requests_on_different_repositories_cannot_both_pass_a_one_repo_trial(
        trial, monkeypatch):
    import asyncio
    import time

    from src.ee.factory import router as factory_router

    second = add_repo(trial)
    real = factory_router.installation_repos

    def slow(session):
        found = real(session)
        time.sleep(0.4)        # the window in which the other request would also look
        return found

    monkeypatch.setattr(factory_router, "installation_repos", slow)
    first, other = await asyncio.gather(
        post(trial, {"title": "one", "repo_slugs": [A_REPO]}),
        post(trial, {"title": "two", "repo_slugs": [second]}))
    assert sorted([first.status_code, other.status_code]) == [201, 402]
    assert len(tasks_in_db(trial)) == 1 and installation.tasks_used() == 1


async def test_two_parallel_requests_at_the_last_task_slot_create_one_task(trial, monkeypatch):
    import asyncio
    import time

    from src.ee.factory import router as factory_router

    assert (await post(trial)).status_code == 201
    real = factory_router.installation_repos
    monkeypatch.setattr(factory_router, "installation_repos",
                        lambda s: (time.sleep(0.4), real(s))[1])
    a, b = await asyncio.gather(post(trial), post(trial))
    assert sorted([a.status_code, b.status_code]) == [201, 402]
    assert installation.tasks_used() == 2 and len(tasks_in_db(trial)) == 2


# ─── a failure after the task was made ───────────────────────────────


async def test_a_failure_before_the_commit_leaves_no_task_and_no_count(trial, monkeypatch):
    def boom(self):
        raise RuntimeError("ledger broke")

    monkeypatch.setattr(installation.TrialLedger, "count_one", boom)
    assert (await post(trial)).status_code == 500
    assert tasks_in_db(trial) == [] and installation.tasks_used() == 0
    assert not [a for a in trial.audit if a["action"] == "factory.task_created"]


async def test_a_failure_after_the_commit_keeps_the_count_and_audits(trial, monkeypatch):
    from src.ee.factory import router as factory_router

    def boom(*a, **kw):
        raise RuntimeError("serialisation broke")

    monkeypatch.setattr(factory_router, "task_out", boom)
    assert (await post(trial)).status_code == 500
    [row] = tasks_in_db(trial)
    assert installation.tasks_used() == 1
    [audit] = [a for a in trial.audit if a["action"] == "factory.task_created"]
    assert audit["target"] == f"task:{row.id}"
