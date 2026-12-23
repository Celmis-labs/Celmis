"""What the Software Factory page reads: status, the task list, one task, one run.

Over HTTP with the real routers (tests/factory/factory_world.py), no licence
applied: the reads are AGPL and work without one. The contract is
docs/handoff/factory-api-v1.md; the rules are design §16.7 (who has access) and
the tenant rule (another workspace's row is 404, never 403).
"""

from __future__ import annotations

import pytest

from tests.factory.factory_world import (
    A_REPO2,
    A_RUN_1,
    A_RUN_2,
    A_RUN_OLD,
    A_TASK_NEW,
    A_TASK_OLD,
    API,
    B_RUN,
    B_TASK,
    JUNK_IDS,
    factory_world,
    no_secrets,
    nul_refused_like_postgres,
)

READS = (f"{API}/tasks", f"{API}/tasks/{A_TASK_NEW}", f"{API}/runs/{A_RUN_2}")


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with factory_world(tmp_path, monkeypatch) as w:
        yield w


async def get(w, path, who="owner_a", ws="ws-a"):
    return await w.client.get(path, headers=w.h(who, ws))


# ─── status ──────────────────────────────────────────────────────────


async def test_status_without_a_licence_says_so_and_still_answers_everyone(fw):
    for who in ("owner_a", "member_a", "viewer_a"):
        r = await get(fw, f"{API}/status", who)
        assert r.status_code == 200
        body = r.json()
        assert body["licensed"] is False and body["trial"] is False
        assert body["expires_at"] is None and body["limits"] is None
        assert body["tasks_used"] == 0


async def test_status_says_who_may_use_it_and_who_to_ask(fw):
    owner = (await get(fw, f"{API}/status", "owner_a")).json()
    assert (owner["has_access"], owner["can_grant"], owner["grantors"]) == (True, True, [])

    granted = (await get(fw, f"{API}/status", "editor_a")).json()
    assert (granted["has_access"], granted["can_grant"]) == (True, False)

    plain = (await get(fw, f"{API}/status", "member_a")).json()
    assert (plain["has_access"], plain["can_grant"]) == (False, False)
    assert plain["grantors"] == [{"id": fw.uid("owner_a"), "name": "owner_a",
                                  "email": "owner-a@acme-corp.io"}]


async def test_an_admin_is_not_access_and_the_superadmin_is(fw):
    admin = (await get(fw, f"{API}/status", "admin_a")).json()
    assert (admin["has_access"], admin["can_grant"]) == (False, False)
    # A global admin who is not the master account is no more than that.
    gadmin = (await get(fw, f"{API}/status", "gadmin")).json()
    assert (gadmin["has_access"], gadmin["can_grant"]) == (False, False)
    su = (await get(fw, f"{API}/status", "su")).json()
    assert (su["has_access"], su["can_grant"]) == (True, True)


# ─── the list ────────────────────────────────────────────────────────


async def test_the_list_is_newest_change_first_with_the_latest_run(fw):
    r = await get(fw, f"{API}/tasks")
    assert r.status_code == 200
    body = r.json()
    assert [t["id"] for t in body["tasks"]] == [A_TASK_NEW, A_TASK_OLD]
    assert body["next_cursor"] is None
    new, old = body["tasks"]
    assert new["title"] == "New one" and new["status"] == "planning"
    assert new["repo_slugs"] == ["github_aco-app"] and new["source"] == "jira_cloud"
    assert new["accountable_user"] == {"id": fw.uid("editor_a"), "name": "editor_a"}
    assert new["latest_run"]["id"] == A_RUN_2 and new["latest_run"]["attempt"] == 2
    # A run waiting for an answer raises the task to "needs you".
    assert new["attention"] == "needs_you"
    assert old["latest_run"]["id"] == A_RUN_OLD and old["attention"] == "done"
    assert new["created_at"].endswith("Z") and new["updated_at"].endswith("Z")
    assert set(new["latest_run"]) == {
        "id", "task_id", "stage", "attempt", "status", "status_reason", "placement", "engine",
        "model_source", "branch", "pr_url", "agent_session_id", "budget_usd", "spent_usd",
        "tokens_in", "tokens_out", "created_at", "started_at", "finished_at", "heartbeat_at"}
    no_secrets(r)


async def test_the_list_filters_by_status_and_repository_and_pages(fw):
    only = (await get(fw, f"{API}/tasks?status=merged")).json()["tasks"]
    assert [t["id"] for t in only] == [A_TASK_OLD]
    by_repo = (await get(fw, f"{API}/tasks?repo=github_aco-app")).json()["tasks"]
    assert [t["id"] for t in by_repo] == [A_TASK_NEW]
    by_second = (await get(fw, f"{API}/tasks?repo={A_REPO2}")).json()["tasks"]
    assert [t["id"] for t in by_second] == [A_TASK_OLD]

    first = (await get(fw, f"{API}/tasks?limit=1")).json()
    assert [t["id"] for t in first["tasks"]] == [A_TASK_NEW] and first["next_cursor"]
    second = (await get(fw, f"{API}/tasks?limit=1&cursor={first['next_cursor']}")).json()
    assert [t["id"] for t in second["tasks"]] == [A_TASK_OLD] and second["next_cursor"] is None


async def test_a_bad_filter_or_cursor_is_refused(fw):
    assert (await get(fw, f"{API}/tasks?status=nonsense")).status_code == 422
    assert (await get(fw, f"{API}/tasks?cursor=!!!")).status_code == 422
    assert (await get(fw, f"{API}/tasks?limit=0")).status_code == 422


# ─── one task, one run ───────────────────────────────────────────────


async def test_a_task_comes_with_its_versions_decisions_and_runs(fw):
    r = await get(fw, f"{API}/tasks/{A_TASK_NEW}")
    assert r.status_code == 200
    body = r.json()
    assert [(a["version"], a["content"]) for a in body["artifacts"]] == [
        (1, "first plan"), (2, "second plan")]
    assert body["artifacts"][1]["author"] == f"user:{fw.uid('owner_a')}"
    assert set(body["artifacts"][0]) == {"id", "kind", "version", "author", "sha256",
                                         "created_at", "content", "allowed_paths",
                                         "verify_commands", "decompose", "steps", "docs_step"}
    assert (body["artifacts"][0]["decompose"], body["artifacts"][0]["steps"],
            body["artifacts"][0]["docs_step"]) == (False, [], None)
    [approval] = body["approvals"]
    assert (approval["gate"], approval["decision"]) == ("plan", "changes_requested")
    assert approval["artifact_id"] == "art-1" and approval["comments"] == [{"text": "tighter"}]
    assert approval["decided_by"] == {"id": fw.uid("owner_a"), "name": "owner_a"}
    assert [x["id"] for x in body["runs"]] == [A_RUN_1, A_RUN_2]
    assert body["latest_run"]["id"] == A_RUN_2
    assert body["can_review"] is True  # the owner may decide at its gates
    no_secrets(r)


async def test_a_run_comes_with_its_evidence_and_who_vouched(fw):
    r = await get(fw, f"{API}/runs/{A_RUN_2}")
    assert r.status_code == 200
    body = r.json()
    assert [(e["id"], e["source"], e["outcome"]) for e in body["evidence"]] == [
        ("ev-0", "agent_claim", "not_run"), ("ev-1", "harness", "passed")]
    assert body["evidence"][1]["detail"] == {"passed": 12}
    assert body["status"] == "awaiting_input" and body["budget_usd"] == 2.5
    no_secrets(r)


# ─── another workspace ───────────────────────────────────────────────


async def test_another_workspaces_task_and_run_are_not_found_not_forbidden(fw):
    for path in (f"{API}/tasks/{B_TASK}", f"{API}/runs/{B_RUN}", f"{API}/tasks/nope",
                 f"{API}/runs/nope"):
        r = await get(fw, path)
        assert r.status_code == 404, path
        no_secrets(r)
    # Not even the superadmin, who has access everywhere, reads B's rows through A.
    assert (await get(fw, f"{API}/tasks/{B_TASK}", "su", "ws-a")).status_code == 404
    # And the list holds none of B's.
    no_secrets(await get(fw, f"{API}/tasks"), await get(fw, f"{API}/tasks", "su", "ws-a"))


async def test_the_list_follows_the_active_workspace(fw):
    r = await get(fw, f"{API}/tasks", "su", "ws-b")
    assert [t["id"] for t in r.json()["tasks"]] == [B_TASK]
    assert (await get(fw, f"{API}/runs/{B_RUN}", "su", "ws-b")).status_code == 200
    assert (await get(fw, f"{API}/tasks/{A_TASK_NEW}", "su", "ws-b")).status_code == 404


# ─── who may read ────────────────────────────────────────────────────


@pytest.mark.parametrize("who", ["member_a", "viewer_a", "admin_a", "gadmin"])
@pytest.mark.parametrize("path", READS)
async def test_without_a_grant_every_read_is_forbidden(fw, who, path):
    # admin_a is the workspace's admin and gadmin a global admin (is_admin):
    # neither is access. gadmin names ws-a by header, as a global admin may.
    r = await get(fw, path, who)
    assert r.status_code == 403
    assert "Ask an owner" in r.json()["detail"]
    no_secrets(r)


@pytest.mark.parametrize("path", READS)
async def test_a_grant_the_owner_and_the_superadmin_read(fw, path):
    for who in ("editor_a", "owner_a", "su"):
        assert (await get(fw, path, who)).status_code == 200, who


async def test_a_revoked_grant_is_no_access(fw):
    from sqlalchemy.orm import Session

    from src.db.models import FactoryAccess

    assert (await get(fw, f"{API}/tasks", "editor_a")).status_code == 200
    with Session(fw.engine) as s:
        row = s.get(FactoryAccess, ("wsid-a", fw.uid("editor_a")))
        from datetime import UTC, datetime
        row.revoked_at, row.revoked_by = datetime.now(UTC), fw.uid("owner_a")
        s.commit()
    assert (await get(fw, f"{API}/tasks", "editor_a")).status_code == 403
    assert (await get(fw, f"{API}/status", "editor_a")).json()["has_access"] is False


async def test_a_grant_in_one_workspace_is_not_access_in_another(fw):
    from datetime import UTC, datetime

    from sqlalchemy.orm import Session

    from src.db.models import FactoryAccess

    # `both` is a member of A and of B; the grant is A's only.
    with Session(fw.engine) as s:
        s.add(FactoryAccess(workspace_id="wsid-a", user_id=fw.uid("both"),
                            granted_by=fw.uid("owner_a"), granted_at=datetime.now(UTC)))
        s.commit()
    assert (await get(fw, f"{API}/tasks", "both", "ws-a")).status_code == 200
    assert (await get(fw, f"{API}/tasks", "both", "ws-b")).status_code == 403


# ─── repositories the caller may not read ────────────────────────────


async def test_a_grant_does_not_show_tasks_on_a_repository_the_person_cannot_read(fw):
    # editor_a has factory access and a team grant on A's app, none on the second repo.
    seen = (await get(fw, f"{API}/tasks", "editor_a")).json()["tasks"]
    assert [t["id"] for t in seen] == [A_TASK_NEW]
    owner = (await get(fw, f"{API}/tasks", "owner_a")).json()["tasks"]
    assert [t["id"] for t in owner] == [A_TASK_NEW, A_TASK_OLD]
    su = (await get(fw, f"{API}/tasks", "su", "ws-a")).json()["tasks"]
    assert [t["id"] for t in su] == [A_TASK_NEW, A_TASK_OLD]


async def test_filtering_by_a_hidden_repository_answers_as_for_an_unknown_one(fw):
    hidden = await get(fw, f"{API}/tasks?repo={A_REPO2}", "editor_a")
    unknown = await get(fw, f"{API}/tasks?repo=no-such-repo", "editor_a")
    assert hidden.status_code == unknown.status_code == 200
    assert hidden.json() == unknown.json() == {"tasks": [], "next_cursor": None}


async def test_a_repository_filter_with_a_nul_is_a_422_that_does_not_echo_it(fw):
    with nul_refused_like_postgres():
        r = await get(fw, f"{API}/tasks?repo=x%00secret")
    assert r.status_code == 422
    [err] = r.json()["detail"]
    assert err["type"] == "text_not_storable" and err["loc"] == ["query", "repo"]
    assert "input" not in err and "secret" not in r.text


async def test_a_task_or_run_on_a_hidden_repository_is_not_found(fw):
    assert (await get(fw, f"{API}/tasks/{A_TASK_OLD}", "editor_a")).status_code == 404
    assert (await get(fw, f"{API}/runs/{A_RUN_OLD}", "editor_a")).status_code == 404
    assert (await get(fw, f"{API}/tasks/{A_TASK_OLD}", "owner_a")).status_code == 200
    assert (await get(fw, f"{API}/runs/{A_RUN_OLD}", "owner_a")).status_code == 200


async def test_a_task_is_shown_only_when_every_one_of_its_repositories_is_readable(fw):
    from sqlalchemy.orm import Session

    from src.db.models import FactoryTask

    with Session(fw.engine) as s:
        s.get(FactoryTask, A_TASK_NEW).repo_slugs = ["github_aco-app", A_REPO2]
        s.commit()
    assert (await get(fw, f"{API}/tasks/{A_TASK_NEW}", "editor_a")).status_code == 404
    assert (await get(fw, f"{API}/tasks", "editor_a")).json()["tasks"] == []
    assert (await get(fw, f"{API}/tasks/{A_TASK_NEW}", "owner_a")).status_code == 200


# ─── ids that are not ids ────────────────────────────────────────────


@pytest.mark.parametrize("junk", JUNK_IDS)
async def test_a_path_id_that_is_not_a_uuid_is_not_found_and_never_queried(fw, junk):
    """A NUL byte in /tasks/{id} or /runs/{id} reached PostgreSQL, which refused
    the statement: a bare 500. A malformed id is answered like an unknown one."""
    with nul_refused_like_postgres():
        for path, detail in ((f"{API}/tasks/{junk}", "No such task"),
                             (f"{API}/runs/{junk}", "No such run")):
            r = await get(fw, path)
            assert r.status_code == 404, path
            assert r.json() == {"detail": detail}


async def test_a_uuid_in_capitals_names_the_same_task(fw):
    assert (await get(fw, f"{API}/tasks/{A_TASK_NEW.upper()}")).json()["id"] == A_TASK_NEW
    assert (await get(fw, f"{API}/runs/{A_RUN_2.upper()}")).json()["id"] == A_RUN_2


# ─── queued is not running ───────────────────────────────────────────


def test_a_task_is_running_only_while_a_runner_holds_its_run() -> None:
    from src.api.routers.factory import attention_word

    # A task typed in a moment ago has no run: nothing works on it yet.
    assert attention_word("new", None) == "queued"
    assert attention_word("new", "pending") == "queued"
    # Started again after an attempt that ended: queued until a runner claims it.
    assert attention_word("new", "complete") == "queued"
    assert attention_word("new", "active") == "running"
    assert attention_word("planning", "pending") == "queued"
    assert attention_word("planning", "active") == "running"
    # The other groups are what the state machine says, whatever the run.
    assert attention_word("new", "awaiting_input") == "needs_you"
    assert attention_word("new", "stale") == "failed"
    assert attention_word("pr_open", "pending") == "waiting"
    assert attention_word("merged", "pending") == "done"


async def test_a_cursor_whose_id_is_not_a_uuid_is_refused_before_a_query(fw):
    import base64

    bad = base64.urlsafe_b64encode(b"2026-12-01T09:00:00+00:00|x\x00y").decode()
    with nul_refused_like_postgres():
        r = await get(fw, f"{API}/tasks?cursor={bad}")
    assert (r.status_code, r.json()) == (422, {"detail": "Invalid cursor"})


async def test_a_new_task_whose_run_no_runner_claimed_reads_as_queued(fw):
    [task] = (await get(fw, f"{API}/tasks", "su", "ws-b")).json()["tasks"]
    assert (task["status"], task["latest_run"]["status"]) == ("new", "pending")
    assert task["attention"] == "queued"


# ─── whom to ask ─────────────────────────────────────────────────────


async def _set_role(fw, who: str, ws_slug: str, role: str | None) -> None:
    from src.db.models import WorkspaceMember

    async with fw.factory() as s:
        m = await s.get(WorkspaceMember, (fw.ws[ws_slug], fw.uid(who)))
        if role is None:
            await s.delete(m)
        elif m is None:
            s.add(WorkspaceMember(workspace_id=fw.ws[ws_slug], user_id=fw.uid(who), role=role))
        else:
            m.role = role
        await s.commit()


async def test_the_superadmin_is_not_named_beside_the_workspaces_owners(fw):
    await _set_role(fw, "su", "ws-a", "owner")
    plain = (await get(fw, f"{API}/status", "member_a")).json()
    assert [g["id"] for g in plain["grantors"]] == [fw.uid("owner_a")]


async def test_without_an_owner_the_superadmin_is_whom_to_ask(fw):
    # B has an admin and members and no owner.
    plain = (await get(fw, f"{API}/status", "member_b", "ws-b")).json()
    assert plain["has_access"] is False
    assert plain["grantors"] == [{"id": "master-admin", "name": "su",
                                  "email": fw.users["su"].email}]
    # The superadmin as the only owner is named too.
    await _set_role(fw, "su", "ws-b", "owner")
    plain = (await get(fw, f"{API}/status", "member_b", "ws-b")).json()
    assert [g["id"] for g in plain["grantors"]] == ["master-admin"]
