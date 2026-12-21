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
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import FactoryArtifact, FactoryTask
from src.ee import installation, runtime
from tests.api.rbac_world import A_REPO, B_REPO
from tests.ee.factory_support import API, add_repo, licensed_factory, relicense
from tests.factory.factory_world import A_TASK_NEW, no_secrets

NEW = {"title": "Add a retry", "description": "Retry the fetch twice.",
       "repo_slugs": [A_REPO]}


def post(w, body=None, who="owner_a", ws="ws-a"):
    return w.client.post(f"{API}/tasks", json=NEW if body is None else body,
                         headers=w.h(who, ws))


def tasks_in_db(w, workspace="wsid-a"):
    with Session(w.engine) as s:
        return list(s.scalars(select(FactoryTask).where(FactoryTask.workspace_id == workspace,
                                                        FactoryTask.source == "manual")))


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
        assert body["licensed"] is False and body["expires_at"] is not None


async def test_status_of_a_licence_that_lapsed_while_running(paid):
    rt = runtime(paid.app)
    past = datetime.now(UTC) - timedelta(days=1)
    rt.license = dataclasses.replace(
        rt.license, expires_at=past,
        feature_expiry=tuple((f, past) for f in rt.license.features))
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
    rt = runtime(paid.app)
    past = datetime.now(UTC) - timedelta(days=1)
    rt.license = dataclasses.replace(
        rt.license, expires_at=past,
        feature_expiry=tuple((f, past) for f in rt.license.features))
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
    assert body["status"] == "new" and body["attention"] == "running"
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
    assert both["trial"] is False and both["limits"] is None
    assert both["feature_expires"]["factory"] < both["feature_expires"]["sharing"]
    assert lic.combine([paid_key]).summary()["limits"] is None
