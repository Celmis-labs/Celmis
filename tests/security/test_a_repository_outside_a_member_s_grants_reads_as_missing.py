"""A repository a member's teams are not granted reads as one that does not exist.

Found live: a workspace member whose team grants did not include a repository
still read its review policy — `GET /api/review-policies/{slug}` and
`/{slug}/branches` answered 200 with the prompt template, folder rules and
per-agent settings — and `GET /api/repos/{slug}/branches` (200
`no_credential`) and `/webhook` (400 "archive") told a registered repository
from an unknown slug (404). `/api/repos/{slug}/pulls` already answered 404:
every route keyed by a repository now asks the same gate
(`require_repo_permission`).

The cast (tests/api/rbac_world.py, workspace A, multi_tenant):

  * HIDDEN is registered in A and granted to a team with nobody of the cast in
    it, so it is ruled, and nobody below admin may read it;
  * `member_a` holds a `read` grant on A_REPO through a team of its own;
  * `editor_a` holds `review` on A_REPO (alpha-team) and nothing on HIDDEN;
  * `admin_a` / `owner_a` read every repository of A by role, whatever the
    teams say.
"""

from __future__ import annotations

import pytest

from tests.api.rbac_world import A_REPO, world

HIDDEN = "github_aco-hidden"
HIDDEN_FULL = "aco/hidden"
HIDDEN_PROMPT = "HIDDEN_POLICY_PROMPT"
HIDDEN_RULE = "HIDDEN_REPO_RULE"
MISSING = "github_aco-nowhere"


async def _seed(w) -> None:
    from src.api.auto_review import RepoConfig, get_auto_review_store
    from src.db.models import (
        RepoReviewPolicy,
        RepoTeamAccess,
        ReviewRule,
        ReviewRuleJob,
        Team,
        TeamMember,
    )

    a = w.ws["ws-a"]
    async with w.factory() as s:
        s.add(Team(id="team-nobody", name="nobody", description="", workspace_id=a))
        s.add(RepoTeamAccess(repo_slug=HIDDEN, team_id="team-nobody", permission="admin"))
        s.add(Team(id="team-readers", name="readers", description="", workspace_id=a))
        s.add(TeamMember(team_id="team-readers", user_id=w.uid("member_a"), role="member"))
        s.add(RepoTeamAccess(repo_slug=A_REPO, team_id="team-readers", permission="read"))
        s.add(RepoReviewPolicy(repo_slug=HIDDEN, workspace_id=a,
                               prompt_template=f"{HIDDEN_PROMPT} rules",
                               target_branches=[], folder_rules=[
                                   {"pattern": "src/**", "prompt": f"{HIDDEN_PROMPT} folder"}],
                               agent_prompt_overrides={"security": f"{HIDDEN_PROMPT} sec"}))
        s.add(RepoReviewPolicy(repo_slug=A_REPO, workspace_id=a,
                               prompt_template="visible rules",
                               target_branches=[], folder_rules=[]))
        s.add(ReviewRule(id=701, workspace_id=a, repo_slug=HIDDEN,
                         title=f"{HIDDEN_RULE} title", instructions=f"{HIDDEN_RULE} do",
                         status="active", origin="manual", agents=[]))
        s.add(ReviewRuleJob(id="rjob-hidden", workspace_id=a, repo_slug=HIDDEN,
                            kind="generate", status="completed",
                            progress=f"{HIDDEN_RULE} done", result={}))
        await s.commit()
    get_auto_review_store().upsert(RepoConfig(
        user_id=w.uid("admin_a"), repo_slug=HIDDEN, provider="github",
        full_name=HIDDEN_FULL, url=f"https://github.com/{HIDDEN_FULL}",
        workspace_id=a, enabled=True))


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """No provider is reached: no public URL (the webhook status answers from
    what it knows), and the index / freshness work is a stub."""
    from types import SimpleNamespace

    from src.config import get_settings

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    get_settings.cache_clear()
    import src.repos.freshness as freshness
    import src.repos.indexing as indexing

    monkeypatch.setattr(indexing, "index_repo_sync",
                        lambda slug, **_kw: SimpleNamespace(symbols=1))
    monkeypatch.setattr(freshness, "check_repo", lambda slug, **_kw: SimpleNamespace(
        repo_slug=slug, state="up_to_date", remote_sha=None, indexed_sha=None,
        reindex_job_id=None, detail=None))


# Every read keyed by a repository, `{slug}` filled in per case.
READS = [
    "/api/review-policies/{slug}",
    "/api/review-policies/{slug}/branches",
    "/api/review-policies/{slug}/prompt-preview",
    "/api/repos/{slug}/branches",
    "/api/repos/{slug}/webhook?live=false",
    "/api/review-rules?repo={slug}",
    "/api/review-rules/library?repo={slug}",
    "/api/review-rules/jobs?repo={slug}",
]

# Every write keyed by a repository that a non-admin may reach.
WRITES = [
    ("PUT", "/api/review-policies/{slug}", {"prompt_template": "x"}),
    ("DELETE", "/api/review-policies/{slug}", None),
    ("POST", "/api/repos/{slug}/index", None),
    ("POST", "/api/repos/{slug}/check-freshness?reindex=false", None),
    ("POST", "/api/repos/{slug}/generate-vault", None),
    ("PATCH", "/api/repos/{slug}/auto-review", {"enabled": False}),
    ("PATCH", "/api/repos/{slug}/branch", {"branch": "main"}),
]


@pytest.mark.parametrize("path", READS)
async def test_a_read_of_a_repository_not_granted_is_the_404_of_one_that_does_not_exist(
        tmp_path, monkeypatch, path):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        h = w.h("member_a", "ws-a")
        hidden = await w.client.get(path.format(slug=HIDDEN), headers=h)
        missing = await w.client.get(path.format(slug=MISSING), headers=h)
        assert hidden.status_code == 404, hidden.text
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())
        assert HIDDEN_PROMPT not in hidden.text and HIDDEN_RULE not in hidden.text


@pytest.mark.parametrize("method, path, body", WRITES)
async def test_a_write_to_a_repository_not_granted_is_the_404_of_one_that_does_not_exist(
        tmp_path, monkeypatch, method, path, body):
    # editor_a may edit prompts and holds `review` on A_REPO, nothing on HIDDEN.
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        h = w.h("editor_a", "ws-a")
        hidden = await w.client.request(method, path.format(slug=HIDDEN), headers=h, json=body)
        missing = await w.client.request(method, path.format(slug=MISSING), headers=h, json=body)
        assert hidden.status_code == 404, hidden.text
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())

        from src.api.auto_review import get_auto_review_store
        from src.db.models import RepoReviewPolicy

        cfg = get_auto_review_store().get_in_workspace(w.ws["ws-a"], HIDDEN)
        assert cfg.enabled is True and cfg.branch is None
        row = await w.scalar(RepoReviewPolicy, RepoReviewPolicy.key(w.ws["ws-a"], HIDDEN))
        assert row is not None and row.prompt_template.startswith(HIDDEN_PROMPT)


@pytest.mark.parametrize("path", READS)
async def test_a_member_granted_the_repository_reads_it(tmp_path, monkeypatch, path):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        r = await w.client.get(path.format(slug=A_REPO), headers=w.h("member_a", "ws-a"))
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("who", ["admin_a", "owner_a"])
@pytest.mark.parametrize("path", READS)
async def test_an_owner_or_admin_reads_a_repository_no_team_of_theirs_is_granted(
        tmp_path, monkeypatch, who, path):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        r = await w.client.get(path.format(slug=HIDDEN), headers=w.h(who, "ws-a"))
        assert r.status_code == 200, r.text


async def test_the_policy_an_admin_reads_is_the_repository_s_own(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        r = await w.client.get(f"/api/review-policies/{HIDDEN}", headers=w.h("admin_a", "ws-a"))
        assert r.status_code == 200 and HIDDEN_PROMPT in r.text


@pytest.mark.parametrize("method, path, body", [
    ("POST", "/api/repos/{slug}/index", None),
    ("POST", "/api/repos/{slug}/check-freshness?reindex=false", None),
    ("PATCH", "/api/repos/{slug}/auto-review", {"enabled": False}),
    ("PATCH", "/api/repos/{slug}/branch", {"branch": "main"}),
    ("DELETE", "/api/review-policies/{slug}", None),
])
async def test_an_admin_still_writes_a_repository_no_team_of_theirs_is_granted(
        tmp_path, monkeypatch, method, path, body):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        r = await w.client.request(method, path.format(slug=HIDDEN),
                                   headers=w.h("admin_a", "ws-a"), json=body)
        assert r.status_code in (200, 204), r.text


async def test_a_granted_member_gets_past_the_gate_of_every_repository_write(
        tmp_path, monkeypatch):
    """A `read` grant is what the gate asks; what each write asks beyond it
    (the prompt-editor role, an LLM key) is unchanged."""
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        h = w.h("member_a", "ws-a")
        for method, path, body in WRITES:
            r = await w.client.request(method, path.format(slug=A_REPO), headers=h, json=body)
            assert r.status_code != 404, (method, path, r.text)


async def test_the_lists_do_not_name_a_repository_not_granted(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        for who, sees_hidden in (("member_a", False), ("editor_a", False),
                                 ("admin_a", True), ("owner_a", True)):
            h = w.h(who, "ws-a")
            for path in ("/api/review-policies", "/api/review-rules",
                         "/api/review-rules?scope=repo", "/api/review-rules/jobs"):
                r = await w.client.get(path, headers=h)
                assert r.status_code == 200, (who, path, r.text)
                named = HIDDEN in r.text or HIDDEN_RULE in r.text
                assert named is sees_hidden, (who, path, r.text)
        policies = await w.client.get("/api/review-policies", headers=w.h("member_a", "ws-a"))
        assert [p["repo_slug"] for p in policies.json()] == [A_REPO]


async def test_a_rule_job_of_a_repository_not_granted_is_no_job(tmp_path, monkeypatch):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        hidden = await w.client.get("/api/review-rules/jobs/rjob-hidden",
                                    headers=w.h("member_a", "ws-a"))
        missing = await w.client.get("/api/review-rules/jobs/rjob-nowhere",
                                     headers=w.h("member_a", "ws-a"))
        assert hidden.status_code == 404
        assert hidden.json() == missing.json()
        admin = await w.client.get("/api/review-rules/jobs/rjob-hidden",
                                   headers=w.h("admin_a", "ws-a"))
        assert admin.status_code == 200


# ─── the doors that take the repository in the body, or act on all of them ───

# A repository named in the body: the editor's refusal for HIDDEN must be the
# one for a slug that does not exist.
BODY_WRITES = [
    ("POST", "/api/review-rules", {"repo_slug": "{slug}", "title": "t", "instructions": "do x"}),
    ("POST", "/api/review-rules/generate", {"repo_slug": "{slug}"}),
    ("POST", "/api/review-rules/import", {"repo_slug": "{slug}"}),
]


def _fill(body: dict, slug: str) -> dict:
    return {k: (v.format(slug=slug) if isinstance(v, str) else v) for k, v in body.items()}


@pytest.mark.parametrize("method, path, body", BODY_WRITES)
async def test_a_repository_named_in_the_body_and_not_granted_is_the_404_of_a_missing_one(
        tmp_path, monkeypatch, method, path, body):
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        h = w.h("editor_a", "ws-a")
        hidden = await w.client.request(method, path, headers=h, json=_fill(body, HIDDEN))
        missing = await w.client.request(method, path, headers=h, json=_fill(body, MISSING))
        assert hidden.status_code == 404, hidden.text
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", "/api/review-rules/{rid}", {"status": "rejected"}),
    ("DELETE", "/api/review-rules/{rid}", None),
    ("POST", "/api/review-rules/bulk-status", {"ids": ["{rid}"], "status": "rejected"}),
    ("POST", "/api/review-rules/bulk-delete", {"ids": ["{rid}"]}),
])
async def test_a_rule_of_a_repository_not_granted_is_no_rule(
        tmp_path, monkeypatch, method, path, body):
    def fill(rid: int):
        if body is None:
            return None
        return {k: ([rid] if v == ["{rid}"] else v) for k, v in body.items()}

    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        h = w.h("editor_a", "ws-a")
        hidden = await w.client.request(method, path.format(rid=701), headers=h, json=fill(701))
        missing = await w.client.request(method, path.format(rid=99999), headers=h,
                                         json=fill(99999))
        assert hidden.status_code == 404, hidden.text
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


async def test_index_all_neither_names_nor_indexes_a_repository_not_granted(
        tmp_path, monkeypatch):
    import src.sync.queue as queue

    queued: list[str] = []
    monkeypatch.setattr(queue, "enqueue",
                        lambda **kw: queued.append(kw["payload"]["repo_slug"]) or "job")
    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        r = await w.client.post("/api/repos/index-all?force=true",
                                headers=w.h("member_a", "ws-a"))
        assert r.status_code == 202, r.text
        assert HIDDEN not in r.text and HIDDEN not in queued
        assert A_REPO in queued
        queued.clear()
        r = await w.client.post("/api/repos/index-all?force=true",
                                headers=w.h("admin_a", "ws-a"))
        assert r.status_code == 202 and HIDDEN in queued


@pytest.mark.parametrize("verb, args", [
    ("set_auto_review", {"repo_slugs": ["{slug}"], "enabled": False}),
    ("set_auto_review", {"repo_slugs": ["{slug}"], "branch": "evil"}),
    ("generate_docs", {"repo_slugs": ["{slug}"]}),
    ("start_dep_audit", {"repo_slugs": ["{slug}"]}),
])
async def test_the_agent_refuses_a_repository_not_granted_as_it_refuses_a_missing_one(
        tmp_path, monkeypatch, verb, args):
    """The agent (and MCP, and POST /api/docs/generate) reach the same
    per-repository writes through `src.automation.actions`: the refusal for a
    repository not granted is the one for a slug that does not exist."""
    from src.api.auto_review import get_auto_review_store
    from src.automation.actions import ActionError, Actor
    from src.automation.chat import Plan, Step, execute

    def fill(slug: str) -> dict:
        return {k: ([slug] if v == ["{slug}"] else v) for k, v in args.items()}

    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        actor = Actor(user_id=w.uid("member_a"), email="member_a@x", workspace_id=w.ws["ws-a"],
                      label="test")
        said = {}
        for slug in (HIDDEN, MISSING):
            async with w.factory() as session:
                with pytest.raises(ActionError) as exc:
                    await execute(Plan(steps=[Step(action=verb, arguments=fill(slug))]),
                                  actor, session)
            said[slug] = str(exc.value).replace(slug, "<slug>")
        assert said[HIDDEN] == said[MISSING]
        cfg = get_auto_review_store().get_in_workspace(w.ws["ws-a"], HIDDEN)
        assert cfg.enabled is True and cfg.branch is None


async def test_all_of_them_is_every_repository_the_asker_may_read(tmp_path, monkeypatch):
    """"Turn review off everywhere": the card's list and the press reach the
    asker's repositories only; an admin's reach every one."""
    from src.api.auto_review import get_auto_review_store
    from src.automation.actions import Actor
    from src.automation.chat import Plan, Step, execute, plan_readable_slugs, resolve_scope

    async with world(tmp_path, monkeypatch) as w:
        await _seed(w)
        ws = w.ws["ws-a"]
        for who, sees in (("member_a", False), ("admin_a", True)):
            step = Step(action="set_auto_review", arguments={"enabled": True})
            plan = resolve_scope(Plan(steps=[step]), workspace_id=ws,
                                 readable=await plan_readable_slugs(w.uid(who), ws))
            assert (HIDDEN in plan.steps[0].resolved_repos) is sees, who
            assert A_REPO in plan.steps[0].resolved_repos
        actor = Actor(user_id=w.uid("member_a"), email="m@x", workspace_id=ws, label="test")
        async with w.factory() as session:
            out = await execute(Plan(steps=[Step(action="set_auto_review",
                                                 arguments={"enabled": False})]),
                                actor, session)
        assert HIDDEN not in repr(out)
        assert get_auto_review_store().get_in_workspace(ws, HIDDEN).enabled is True
        assert get_auto_review_store().get_in_workspace(ws, A_REPO).enabled is False
