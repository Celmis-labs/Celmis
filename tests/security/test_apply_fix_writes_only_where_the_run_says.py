"""Apply-fix writes code with the WORKSPACE's git token, so who may call it and
where it writes are decided on the server, not by the request body.

It used to check that the caller belonged to the workspace and nothing else:
the repository, the pull request and the head sha all came from the body, so a
viewer could put a file into any repository the token reached — a workflow file
on a branch where CI runs — whether or not Celmis had ever shown them it.

Now the run id names a stored review run; the repository and PR are read from
that run; and the caller needs `review` on that repository themselves.

Repo A (`aco/app`) is granted to team A at `review`: admin_a, editor_a and
owner_a are in it. member_a and viewer_a are in the workspace and in no team.
"""

from __future__ import annotations

import pytest

from tests.api.rbac_world import A_REPO, A_REPO_FULL, B_REPO_FULL, world

RUN_ID = "run-fix-1"
RUN_B = "run-fix-b"
HEAD_SHA = "a" * 40
HEAD_REF = "feature/fix-me"

BODY = {"file_path": "src/app.py", "line_start": 3, "line_end": 3,
        "replacement": "x = 1"}


def _router():
    from src.api.routers import apply_fix

    return apply_fix.router


@pytest.fixture
def writes(monkeypatch):
    """What reached the provider-writing function, and whether a token was
    ever loaded. The real one calls api.github.com."""
    from src.api.routers import apply_fix

    calls: list[dict] = []
    tokens: list[str] = []

    def fake(run_id, p, *, token, user):
        calls.append({"run_id": run_id, "repo": p.repo, "pr": p.pr_number,
                      "head_sha": p.head_sha, "head_ref": p.head_ref,
                      "file": p.file_path, "token": token})
        return apply_fix.ApplyFixOut(ok=True, detail="fixed", branch="celmis-fix/x")

    def fake_token(provider, user_id, workspace_id="default"):
        tokens.append(provider)
        return "ghp_not_a_real_token"

    monkeypatch.setattr(apply_fix, "_apply_fix_github", fake)
    monkeypatch.setattr(apply_fix, "_load_provider_token", fake_token)
    return type("Writes", (), {"calls": calls, "tokens": tokens})


def _seed(w, run_id=RUN_ID, *, workspace="ws-a", repo=A_REPO_FULL, number=7,
          provider="github", sha=HEAD_SHA, ref=HEAD_REF, author="editor_a"):
    from datetime import UTC, datetime

    from src.api.review_runs import ReviewRun, get_review_run_store

    store = get_review_run_store()
    store.insert(ReviewRun(
        id=run_id, user_id=w.uid(author), pr_ref=f"github:{repo}#{number}",
        status="complete", verdict="approve", findings_count=1,
        started_at=datetime.now(UTC).isoformat(), workspace_id=w.ws[workspace],
        pr_provider=provider, pr_repo=repo, pr_number=number))
    if sha:
        store.update(run_id, pr_head_sha=sha, pr_head_ref=ref)


async def _post(w, who, run_id=RUN_ID, ws="ws-a", **extra):
    return await w.client.post(f"/api/reviews/{run_id}/apply-fix",
                               json={**BODY, **extra}, headers=w.h(who, ws))


@pytest.mark.parametrize("who", ["editor_a", "admin_a", "owner_a", "gadmin"])
async def test_a_person_who_may_review_the_repository_applies_the_fix_where_the_run_says(
        tmp_path, monkeypatch, writes, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w)
        r = await _post(w, who)
        assert r.status_code == 200, r.text
        assert writes.calls == [{
            "run_id": RUN_ID, "repo": A_REPO_FULL, "pr": 7, "head_sha": HEAD_SHA,
            "head_ref": HEAD_REF, "file": "src/app.py", "token": "ghp_not_a_real_token"}]


async def test_a_client_that_repeats_the_runs_own_coordinates_still_works(
        tmp_path, monkeypatch, writes):
    """The web UI sends them back; they are accepted when they are the run's."""
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w)
        r = await _post(w, "editor_a", provider="github", repo=A_REPO_FULL.upper(),
                        pr_number=7, head_ref=HEAD_REF, head_sha=HEAD_SHA)
        assert r.status_code == 200, r.text
        assert writes.calls and writes.calls[0]["repo"] == A_REPO_FULL


@pytest.mark.parametrize("claim", [
    {"repo": "victim/secrets"},
    {"pr_number": 99},
    {"head_sha": "b" * 40},
    {"head_ref": "main"},
    {"provider": "gitlab"},
])
async def test_a_body_that_names_another_target_is_refused_and_writes_nothing(
        tmp_path, monkeypatch, writes, claim):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w)
        r = await _post(w, "editor_a", **claim)
        assert r.status_code == 400, r.text
        assert writes.calls == [] and writes.tokens == []


@pytest.mark.parametrize("who", ["member_a", "viewer_a"])
async def test_a_member_with_no_right_on_the_repository_cannot_use_the_workspace_token(
        tmp_path, monkeypatch, writes, who):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w)
        r = await _post(w, who)
        # Answered like a repository that is not there.
        assert r.status_code == 404, r.text
        assert writes.calls == [] and writes.tokens == []


async def test_reading_the_repository_is_not_enough_to_write_to_it(
        tmp_path, monkeypatch, writes):
    from sqlalchemy import update

    from src.db.models import RepoTeamAccess

    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w)
        async with w.factory() as s:
            await s.execute(update(RepoTeamAccess).where(
                RepoTeamAccess.repo_slug == A_REPO).values(permission="read"))
            await s.commit()
        r = await _post(w, "editor_a")
        assert r.status_code == 403, r.text
        assert writes.calls == [] and writes.tokens == []


async def test_a_run_of_another_workspace_is_not_found_even_for_a_global_admin(
        tmp_path, monkeypatch, writes):
    """The permission check passes for a global admin anywhere, so only the
    workspace of the RUN keeps another tenant's pull request out of reach."""
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w, RUN_B, workspace="ws-b", repo=B_REPO_FULL, author="admin_b")
        r = await _post(w, "gadmin", run_id=RUN_B, ws="ws-a")
        assert r.status_code == 404, r.text
        assert writes.calls == [] and writes.tokens == []


@pytest.mark.parametrize("run_id", ["manual", "no-such-run"])
async def test_there_is_no_apply_fix_without_a_stored_run(
        tmp_path, monkeypatch, writes, run_id):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        r = await _post(w, "editor_a", run_id=run_id, repo=A_REPO_FULL, pr_number=7,
                        head_ref=HEAD_REF, head_sha=HEAD_SHA, provider="github")
        assert r.status_code == 404, r.text
        assert writes.calls == [] and writes.tokens == []


async def test_a_run_that_recorded_no_pull_request_cannot_be_applied(
        tmp_path, monkeypatch, writes):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w, sha="")  # coordinates but no head sha: nothing to branch from
        r = await _post(w, "editor_a")
        assert r.status_code == 409, r.text
        assert writes.calls == []


async def test_a_run_on_another_provider_is_still_not_implemented(
        tmp_path, monkeypatch, writes):
    async with world(tmp_path, monkeypatch, (_router(),)) as w:
        _seed(w, provider="gitlab")
        r = await _post(w, "editor_a")
        assert r.status_code == 501, r.text
        assert writes.calls == []
