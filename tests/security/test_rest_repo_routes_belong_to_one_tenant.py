"""REST and MCP side doors onto per-repo data keyed by slug alone.

The companion of test_mcp_graph_belongs_to_one_tenant.py. Each of these read
something stored per slug — a clone, a snapshot, a review run, a deprecation
row — and checked something other than whose repository it was:

  * ``require_repo_permission`` consulted team grants (looked up across every
    workspace) and let a global admin through outright, so
    ``/api/intel/{ownership,architecture,reverse-index}/{repo_slug}`` answered
    for any tenant's repository;
  * ``GET /api/review-policies/{repo_slug:path}/branches`` ran ``git`` in
    ``repos_dir / repo_slug`` for any string — any tenant's clone, or any
    directory ``../`` could reach;
  * the deprecation consumer scan walked every tenant's graph and wrote the
    results onto one tenant's row;
  * MCP ``caller_access`` decided research rules without asking whether the
    repository was the caller's tenant's at all, and ``list_deprecations`` /
    ``get_review`` read across every tenant.

The last section is about a repository one workspace SHARES with another (a
``repo_shares`` row, put on an MCP token by the superadmin). A share is not a
registration: the receiving workspace's lists, groups, projects and teams are built
from its own registry and never take the shared repository, and the owner's side
shows nothing of the receiving workspace's.
"""

from __future__ import annotations

import subprocess

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles

from src.users import User

WS_A, WS_B = "ws-alpha", "ws-beta"


# Test-side shim: render JSONB as sqlite JSON (real DDL comes from Alembic).
@compiles(JSONB, "sqlite")
def _jsonb_as_json_on_sqlite(type_, compiler, **kw) -> str:  # pragma: no cover
    return "JSON"
SLUG_A, SLUG_B = "github_alpha-api", "github_beta-secret"


@pytest.fixture
def registry(tmp_path, monkeypatch):
    from src.api.auto_review import AutoReviewStore, RepoConfig
    from src.config import get_settings

    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    get_settings.cache_clear()
    store = AutoReviewStore(tmp_path / "secrets" / "auto_review.db")
    for ws, slug, full in ((WS_A, SLUG_A, "alpha/api"),
                           (WS_B, SLUG_B, "beta/secret")):
        store.upsert(RepoConfig(
            user_id=f"user-{ws}", repo_slug=slug, provider="github",
            full_name=full, url=f"https://github.com/{full}", workspace_id=ws,
        ))
    monkeypatch.setattr("src.api.auto_review._default_store", store)
    yield store
    get_settings.cache_clear()


@pytest.fixture
def multi_tenant(monkeypatch):
    from src.deployment import reset_mode_cache

    monkeypatch.setenv("CELMIS_DEPLOYMENT_MODE", "multi_tenant")
    reset_mode_cache()
    yield
    monkeypatch.delenv("CELMIS_DEPLOYMENT_MODE")
    reset_mode_cache()


@pytest.fixture
def single_tenant(monkeypatch):
    from src.deployment import reset_mode_cache

    monkeypatch.setenv("CELMIS_DEPLOYMENT_MODE", "single_tenant")
    reset_mode_cache()
    yield
    reset_mode_cache()


# ─── require_repo_permission: the tenant binding ─────────────────────


def _guarded_app(user: User, ws: str) -> TestClient:
    from src.api.deps import current_workspace_id, get_current_user, require_repo_permission

    app = FastAPI()

    @app.get("/r/{repo_slug:path}")
    async def _route(repo_slug: str,
                     _p: User = Depends(require_repo_permission("read"))):
        return {"ok": repo_slug}

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[current_workspace_id] = lambda: ws
    return TestClient(app)


def test_a_global_admin_cannot_reach_another_tenants_repo(registry, multi_tenant):
    client = _guarded_app(User(id="root", email="r@x", is_admin=True), WS_A)

    assert client.get(f"/r/{SLUG_B}").status_code == 404
    assert client.get(f"/r/{SLUG_A}").status_code == 200
    # either spelling of the caller's own repository
    assert client.get("/r/alpha/api").status_code == 200


def test_foreign_and_unknown_answer_alike(registry, multi_tenant):
    client = _guarded_app(User(id="root", email="r@x", is_admin=True), WS_A)
    foreign = client.get(f"/r/{SLUG_B}")
    missing = client.get("/r/github_nobody-nothing")

    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


def test_single_tenant_keeps_the_old_permission_rules(registry, single_tenant):
    client = _guarded_app(User(id="root", email="r@x", is_admin=True), WS_A)

    assert client.get(f"/r/{SLUG_B}").status_code == 200


# ─── branches route ─────────────────────────────────────────────────


def _git_clone_at(path, branch: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.email=t@t",
                    "-c", "user.name=t", "commit", "-q", "--allow-empty",
                    "-m", "init"], check=True)


async def test_branches_only_for_the_callers_own_repo(registry, tmp_path):
    from src.api.routers.review_policies import list_branches
    from src.config import get_settings

    _git_clone_at(get_settings().repo_path(SLUG_A), "alpha-main")
    _git_clone_at(get_settings().repo_path(SLUG_B), "beta-secret-branch")
    user = User(id="user-a", email="a@x")

    own = await list_branches(SLUG_A, user=user, ws_id=WS_A)
    with pytest.raises(HTTPException) as foreign:
        await list_branches(SLUG_B, user=user, ws_id=WS_A)

    assert "alpha-main" in own.branches
    assert foreign.value.status_code == 404


@pytest.mark.parametrize("slug", [f"../repos/{SLUG_B}", f"x/../../repos/{SLUG_B}",
                                  "..", "/etc"])
async def test_branches_refuses_traversal(registry, slug):
    from src.api.routers.review_policies import list_branches

    with pytest.raises(HTTPException) as refused:
        await list_branches(slug, user=User(id="user-a", email="a@x"), ws_id=WS_A)
    assert refused.value.status_code == 404


# ─── an invalid slug anywhere in the API is a 404 ───────────────────


def test_an_invalid_slug_deep_in_a_handler_answers_404():
    from src.api.main import _install_validation_redaction
    from src.config import get_settings

    app = FastAPI()
    _install_validation_redaction(app)

    @app.get("/v/{slug:path}")
    def _route(slug: str):
        return {"p": str(get_settings().repo_vault_path(slug))}

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/v/../../etc").status_code in (404,)
    assert client.get("/v/a%2F..%2F..%2Fetc").status_code == 404
    assert client.get("/v/github_ok-repo").status_code == 200


# ─── deprecation scan ───────────────────────────────────────────────


def test_deprecation_scan_reads_only_the_rows_workspace(registry, multi_tenant,
                                                        monkeypatch):
    from src.api.routers import intel
    from src.mcp_server import tools

    monkeypatch.setattr(tools, "list_repos", lambda *a, **k: [
        tools.RepoSummary(slug=s, full_path=s, indexed=True, graph_path=None,
                          symbol_count=1) for s in (SLUG_A, SLUG_B)])
    scanned: list[str] = []

    def fake_callers(symbol_id, repo_slug, **_k):
        scanned.append(repo_slug)
        return {"callers": [{"name": "c", "file": "f.py", "start_line": 1}]}

    monkeypatch.setattr(tools, "find_callers", fake_callers)
    out = intel._scan_consumers("sym", workspace_id=WS_A)

    assert scanned == [SLUG_A]
    assert {c["repo_slug"] for c in out} == {SLUG_A}


# ─── MCP caller_access ──────────────────────────────────────────────


@pytest.fixture
def mcp_caller(monkeypatch):
    from src.access import RepoAccessDecision
    from src.mcp_server.identity import McpCaller

    state = {"caller": McpCaller("user-a", False, WS_A, (), authenticated=True)}
    monkeypatch.setattr("src.mcp_server.identity.resolve_caller",
                        lambda: state["caller"])
    monkeypatch.setattr(
        "src.access.resolve_access",
        lambda *, user_id, is_admin, workspace_id, repos:  # noqa: ARG005
            {r: RepoAccessDecision.full(r) for r in repos},
    )
    # The MCP decision is src.access.effective's; the rules need Postgres, so
    # every repo the tenant binding lets through is fully readable here.
    monkeypatch.setattr(
        "src.access.effective.effective_access",
        lambda principal, workspace_id, repos=None:  # noqa: ARG005
            {r: RepoAccessDecision.full(r) for r in (repos or [])},
    )
    return state


def test_caller_access_denies_another_tenants_repo(registry, multi_tenant, mcp_caller):
    from src.mcp_server.identity import McpCaller, caller_access

    for caller in (McpCaller("user-a", False, WS_A, (), authenticated=True),
                   McpCaller("root", True, WS_A, (), authenticated=True)):
        mcp_caller["caller"] = caller
        _c, access = caller_access([SLUG_A, SLUG_B, "../" + SLUG_B])
        assert access[SLUG_A].researchable
        assert not access[SLUG_B].researchable
        assert not access["../" + SLUG_B].researchable


def test_caller_access_single_tenant_is_unchanged(registry, single_tenant, mcp_caller):
    from src.mcp_server.identity import caller_access

    _c, access = caller_access([SLUG_A, SLUG_B])
    assert access[SLUG_A].researchable and access[SLUG_B].researchable


def test_mcp_list_deprecations_is_one_tenants(registry, multi_tenant, mcp_caller,
                                              tmp_path, monkeypatch):
    from mcp.server.fastmcp import FastMCP
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from src.db.models import Base, DeprecatedSymbol
    from src.mcp_server import http_app, tools

    engine = create_engine(f"sqlite:///{tmp_path/'d.db'}")
    Base.metadata.create_all(engine, tables=[DeprecatedSymbol.__table__])
    with Session(engine) as s:
        for i, (ws, slug) in enumerate(((WS_A, SLUG_A), (WS_B, SLUG_B))):
            s.add(DeprecatedSymbol(id=str(i), workspace_id=ws, repo_slug=slug,
                                   symbol=f"sym{i}", reason="", consumers=[]))
        s.commit()
    monkeypatch.setattr(http_app, "_sync_engine", lambda: engine)

    m = FastMCP("t")
    http_app._register_tools(m, tools)
    fn = m._tool_manager._tools["list_deprecations"].fn

    assert {d["repo_slug"] for d in fn()["deprecations"]} == {SLUG_A}
    assert fn(repo_slug=SLUG_B)["deprecations"] == []


def test_mcp_get_review_searches_only_the_callers_runs(registry, multi_tenant,
                                                       mcp_caller, tmp_path,
                                                       monkeypatch):
    import sqlite3

    from src.mcp_server import http_app

    db = tmp_path / "runs.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE review_runs (id TEXT, pr_ref TEXT, pr_repo TEXT, "
            "status TEXT, verdict TEXT, tokens_input INT, tokens_output INT, "
            "cost_usd REAL, started_at TEXT, findings_json TEXT, "
            "workspace_id TEXT)")
        conn.execute(
            "INSERT INTO review_runs VALUES ('b1', 'github:beta/secret#7', "
            f"'{SLUG_B}', 'done', 'fail', 1, 1, 0, '2026-10-02', "
            "'[{\"file\": \"keys.py\", \"title\": \"leak\"}]', ?)", (WS_B,))

    class _Store:
        db_path = db

    monkeypatch.setattr("src.api.review_runs.get_review_run_store", lambda: _Store())
    out = http_app._get_review_impl("beta/secret#7")

    assert "findings" not in out
    assert out == {"error": "no review found for 'beta/secret#7'"}


def test_http_errors_are_not_raised_for_an_unbound_caller(registry, multi_tenant,
                                                          mcp_caller):
    """A token with no resolvable workspace owns nothing — denied, not 500."""
    from src.mcp_server.identity import McpCaller, caller_access

    mcp_caller["caller"] = McpCaller("client:x", False, "default", (),
                                     authenticated=True, workspace_resolved=False)
    try:
        _c, access = caller_access([SLUG_A])
    except HTTPException:  # pragma: no cover
        pytest.fail("caller_access raised")
    assert not access[SLUG_A].researchable


# ─── branches: the user-keyed fallback is not a membership ──────────


async def test_branches_ignore_a_row_left_in_a_workspace_the_user_left(
        registry, multi_tenant):
    """user-b registered SLUG_B in WS_B, then was moved to WS_A (removing a
    member deletes the membership, not their registration rows)."""
    from src.api.routers.review_policies import list_branches
    from src.config import get_settings

    _git_clone_at(get_settings().repo_path(SLUG_B), "beta-secret-branch")
    former = User(id=f"user-{WS_B}", email="b@x")

    with pytest.raises(HTTPException) as refused:
        await list_branches(SLUG_B, user=former, ws_id=WS_A)
    assert refused.value.status_code == 404


async def test_branches_single_tenant_keeps_the_user_fallback(registry,
                                                              single_tenant):
    from src.api.routers.review_policies import list_branches
    from src.config import get_settings

    _git_clone_at(get_settings().repo_path(SLUG_B), "beta-main")
    out = await list_branches(SLUG_B, user=User(id=f"user-{WS_B}", email="b@x"),
                              ws_id=WS_A)
    assert "beta-main" in out.branches


# ─── a slug that is not one path segment is never stored ────────────


BAD_REPO_URLS = ["github:acme/foo..bar", "https://github.com/acme/foo%20bar",
                 "gitlab:acme/a+b"]


@pytest.mark.parametrize("url", BAD_REPO_URLS)
def test_registering_an_unaddressable_slug_is_refused_before_storing(
        registry, url):
    from src.api.routers.repos import add_repo
    from src.api.schemas import RepoAddRequest

    before = {c.repo_slug for c in registry.list_for_workspace(WS_A)}
    with pytest.raises(HTTPException) as exc:
        add_repo(None, RepoAddRequest(url=url, index=False),
                 user=User(id="user-a", email="a@x"), workspace_id=WS_A)
    assert exc.value.status_code == 422
    assert {c.repo_slug for c in registry.list_for_workspace(WS_A)} == before


@pytest.mark.parametrize("url", BAD_REPO_URLS)
def test_automation_refuses_an_unaddressable_slug_before_storing(registry, url):
    from src.automation.actions import ActionError, Actor, register_repo

    before = {c.repo_slug for c in registry.list_for_workspace(WS_A)}
    with pytest.raises(ActionError):
        register_repo(Actor("user-a", "a@x", WS_A), url, index=False)
    assert {c.repo_slug for c in registry.list_for_workspace(WS_A)} == before


@pytest.fixture
def legacy_bad_row(registry):
    """A row stored before slugs were validated."""
    from src.api.auto_review import RepoConfig

    registry.upsert(RepoConfig(
        user_id="user-a", repo_slug="github_alpha-foo..bar", provider="github",
        full_name="alpha/foo..bar", url="https://github.com/alpha/foo..bar",
        workspace_id=WS_A,
    ))
    return "github_alpha-foo..bar"


@pytest.fixture
def everyone_reads(monkeypatch):
    """These two tests are about a bad stored slug, not about grants."""
    import src.api.deps as deps

    async def _all(_user, _ws, slugs):
        return set(slugs)

    monkeypatch.setattr(deps, "readable_repo_slugs", _all)
    import src.automation.actions as actions

    monkeypatch.setattr(actions, "_user_for", lambda actor: User(id=actor.user_id, email="a@x"))


async def test_one_bad_stored_slug_does_not_take_down_the_repo_list(legacy_bad_row, everyone_reads):
    from src.api.routers.repos import list_repos

    out = await list_repos(user=User(id="user-a", email="a@x"), workspace_id=WS_A)
    by_slug = {r.slug: r for r in out}
    assert SLUG_A in by_slug
    assert by_slug[legacy_bad_row].indexed is False


async def test_one_bad_stored_slug_does_not_break_automation_listing(legacy_bad_row, everyone_reads):
    from src.automation.actions import Actor, list_repos

    out = await list_repos(Actor("user-a", "a@x", WS_A))
    assert {r["repo"] for r in out["repos"]} >= {SLUG_A, legacy_bad_row}


# ─── MCP project tools: a foreign project reads like a missing one ──


@pytest.fixture
def projects(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from src.db.models import Base, Project, ProjectRepo
    from src.mcp_server import http_app

    engine = create_engine(f"sqlite:///{tmp_path/'p.db'}")
    Base.metadata.create_all(engine, tables=[Project.__table__,
                                             ProjectRepo.__table__])
    ids = {}
    with Session(engine) as s:
        for ws, slug in ((WS_A, SLUG_A), (WS_B, SLUG_B)):
            p = Project(workspace_id=ws, name=ws, description="")
            s.add(p)
            s.flush()
            s.add(ProjectRepo(project_id=p.id, repo_slug=slug))
            ids[ws] = str(p.id)
        s.commit()
    monkeypatch.setattr(http_app, "_sync_engine", lambda: engine)
    return ids


MISSING_PROJECT = "00000000-0000-0000-0000-000000000000"


def test_project_tools_answer_a_foreign_project_like_a_missing_one(
        registry, multi_tenant, mcp_caller, projects):
    from src.mcp_server import http_app

    assert http_app._project_repo_slugs(projects[WS_A]) == [SLUG_A]
    assert http_app._project_repo_slugs(projects[WS_B]) == []

    for impl, kw in ((http_app._search_symbols_impl,
                      dict(query="x", kind=None, limit=5)),
                     (http_app._find_consumers_impl, dict(symbol="x"))):
        foreign = impl(projects[WS_B], **kw)
        missing = impl(MISSING_PROJECT, **kw)
        assert SLUG_B not in str(foreign), "another tenant's repo was named"
        assert foreign.keys() == missing.keys()
        assert "blocked_repos" not in foreign


def test_project_tools_single_tenant_unchanged(registry, single_tenant,
                                               mcp_caller, projects):
    from src.mcp_server import http_app

    assert http_app._project_repo_slugs(projects[WS_B]) == [SLUG_B]


# ─── MCP bootstrap_client: ownership only for a researchable target ──


@pytest.fixture
def snapshots(monkeypatch):
    seen: list[str] = []

    def fake_load(slug):
        seen.append(slug)
        return {"stats": {"top_owners": [{"identity": f"dev@{slug}",
                                          "commits": 9}]}}

    monkeypatch.setattr("src.ownership.builder.load_snapshot", fake_load)
    return seen


def _bootstrap(project_id: str, target: str) -> dict:
    from src.mcp_server import http_app

    return http_app._bootstrap_client_impl(
        project_id=project_id, target_repo_slug=target,
        target_endpoint=None, language="python")


def test_bootstrap_client_does_not_hand_out_another_tenants_owners(
        registry, multi_tenant, mcp_caller, projects, snapshots):
    foreign = _bootstrap(MISSING_PROJECT, SLUG_B)
    missing = _bootstrap(MISSING_PROJECT, "github_nobody-nothing")

    from src.access.effective import NOT_ACCESSIBLE

    # Denied and nonexistent are the same bytes: no owners, no stub, no hint.
    assert foreign == missing == {"error": NOT_ACCESSIBLE}
    assert SLUG_B not in snapshots, "the foreign snapshot was read at all"
    # the caller's own target still gets its owners
    assert _bootstrap(projects[WS_A], SLUG_A)["top_owners"] == [
        {"identity": f"dev@{SLUG_A}", "commits": 9}]


def test_bootstrap_client_respects_a_research_denial(registry, multi_tenant,
                                                     mcp_caller, projects,
                                                     snapshots, monkeypatch):
    from src.access import RepoAccessDecision

    monkeypatch.setattr(
        "src.access.resolve_access",
        lambda *, user_id, is_admin, workspace_id, repos:  # noqa: ARG005
            {r: RepoAccessDecision.denied(r) for r in repos},
    )
    monkeypatch.setattr(
        "src.access.effective.effective_access",
        lambda principal, workspace_id, repos=None:  # noqa: ARG005
            {r: RepoAccessDecision.denied(r) for r in (repos or [])},
    )
    from src.access.effective import NOT_ACCESSIBLE

    assert _bootstrap(projects[WS_A], SLUG_A) == {"error": NOT_ACCESSIBLE}
    assert snapshots == []


def test_bootstrap_client_single_tenant_unchanged(registry, single_tenant,
                                                  mcp_caller, projects,
                                                  snapshots):
    assert _bootstrap(projects[WS_B], SLUG_B)["top_owners"] != []


# ─── what a workspace SHARES is not in its registry ──────────────────


async def _get(w, who: str, ws: str, url: str):
    return await w.client.get(url, headers=w.h(who, ws))


@pytest.mark.parametrize("who", ["admin_a", "member_a", "su", "gadmin"])
async def test_the_receivers_repository_list_does_not_hold_a_shared_repository(sw, who):
    from tests.api.rbac_world import A_REPO, B_REPO, B_REPO_FULL
    from tests.api.sharing_world import add_share

    add_share(sw)
    r = await _get(sw, who, "ws-a", "/api/repos")
    assert r.status_code == 200, r.text
    slugs = {row["slug"] for row in r.json()}
    if who != "member_a":              # a plain member sees only what a team gives
        assert A_REPO in slugs
    assert B_REPO not in slugs
    assert B_REPO not in r.text and B_REPO_FULL not in r.text


async def test_the_owners_lists_show_nothing_of_the_receiving_workspace(sw):
    """Sharing goes one way. B sees that it gave (the sharing routes) and nothing of
    what A holds: A's repositories, people and teams stay out of B's lists."""
    from tests.api.rbac_world import A_REPO, A_REPO_FULL
    from tests.api.sharing_world import add_share

    add_share(sw)
    repos = await _get(sw, "admin_b", "ws-b", "/api/repos")
    members = await _get(sw, "admin_b", "ws-b", "/api/workspaces/wsid-b/members")
    teams = await _get(sw, "admin_b", "ws-b", "/api/teams")
    for r in (repos, members, teams):
        assert r.status_code == 200, r.text
        for needle in (A_REPO, A_REPO_FULL, "acme-corp.io/a", "alpha-team", "member-a@"):
            assert needle not in r.text, needle


async def test_a_team_grant_of_the_receiver_on_a_shared_repository_opens_nothing(sw):
    """A team grant is keyed by the slug and the route does not check the registry
    (it never did: a grant on a repository that is registered nowhere is accepted
    too). It is inert because every repository route checks the registry of the
    active workspace BEFORE it looks at grants: a grant of A's team on B's repository
    changes what nobody can do, in A or in B."""
    from src.api.deps import _effective_repo_permission
    from tests.api.rbac_world import B_REPO
    from tests.api.sharing_world import WS_B, add_share, share_row

    share_id = add_share(sw)
    in_b = ("member_b", "admin_b")
    before = {who: await _effective_repo_permission(B_REPO, sw.users[who], WS_B) for who in in_b}
    r = await sw.client.put(f"/api/teams/{sw.ids['team_a']}/repos/{B_REPO}",
                            json={"permission": "admin"}, headers=sw.h("admin_a", "ws-a"))
    assert r.status_code in (200, 403, 404, 422), r.text
    assert {who: await _effective_repo_permission(B_REPO, sw.users[who], WS_B)
            for who in in_b} == before, "B's own permissions did not move"
    for who in ("admin_a", "member_a"):
        for method, url in (("GET", f"/api/repos/{B_REPO}/branches"),
                            ("GET", f"/api/repos/{B_REPO}/pulls"),
                            ("POST", f"/api/repos/{B_REPO}/index"),
                            ("DELETE", f"/api/repos/{B_REPO}")):
            got = await sw.client.request(method, url, headers=sw.h(who, "ws-a"))
            assert got.status_code in (403, 404), (who, method, url, got.status_code)
    # A refused removal by the receiver is not the owner removing the repository:
    # the share is the owner's and stays in force.
    assert share_row(sw, share_id).revoked_at is None
    assert not [a for a in sw.audit if a["action"].startswith("sharing.")]


async def test_a_project_of_the_receiver_cannot_name_a_shared_repository(sw):
    from tests.api.rbac_world import A_REPO, B_REPO
    from tests.api.sharing_world import WS_A, add_share

    add_share(sw)
    from src.api.routers.projects import _require_registered

    await _require_registered([A_REPO], WS_A, sw.users["admin_a"])
    with pytest.raises(HTTPException) as refused:
        await _require_registered([B_REPO], WS_A, sw.users["admin_a"])
    assert refused.value.status_code == 404
    with pytest.raises(HTTPException) as missing:
        await _require_registered(["github_nobody-nothing"], WS_A, sw.users["admin_a"])
    assert (missing.value.status_code, missing.value.detail.replace("github_nobody-nothing", "")
            ) == (404, refused.value.detail.replace(B_REPO, ""))


async def test_a_group_of_the_receiver_cannot_name_a_shared_repository(sw):
    from tests.api.rbac_world import A_REPO, B_REPO, B_REPO_FULL
    from tests.api.sharing_world import WS_A, add_share

    add_share(sw)
    from src.api.routers.groups import _resolve_in_workspace

    assert _resolve_in_workspace([A_REPO], WS_A, sw.users["admin_a"]), "its own is accepted"
    for ident in (B_REPO, B_REPO_FULL, f"https://github.com/{B_REPO_FULL}"):
        with pytest.raises(HTTPException) as refused:
            _resolve_in_workspace([ident], WS_A, sw.users["admin_a"])
        assert refused.value.status_code == 422, ident


async def test_the_registry_of_the_receiver_is_what_it_was_with_a_share_in_force(sw):
    """The one fact all of the above stands on: `get_in_workspace` is the registry's,
    and a share does not add to it."""
    from src.api.auto_review import get_auto_review_store
    from tests.api.rbac_world import A_REPO, B_REPO
    from tests.api.sharing_world import WS_A, WS_B, add_share

    store = get_auto_review_store()
    before = sorted(c.repo_slug for c in store.list_for_workspace(WS_A))
    add_share(sw)
    assert sorted(c.repo_slug for c in store.list_for_workspace(WS_A)) == before
    assert store.get_in_workspace(WS_A, B_REPO) is None
    assert store.get_in_workspace(WS_A, A_REPO) is not None
    assert store.get_in_workspace(WS_B, B_REPO) is not None


async def test_the_automation_verbs_of_a_token_holder_never_resolve_the_shared_repository(
        sw, monkeypatch):
    """Automation, review and the packs resolve repositories from the workspace's own
    registry. A token that carries a share (`token_shares`) adds nothing to it: the
    repository list and the lookup by slug do not hold the repository, and the
    resolver refuses it. A holder is told why in plain words (the repository is in
    their `repos`, so nothing is disclosed); anybody else gets the answer for a slug
    nobody registered. Only `ask` and the code-reading tools read the share (pinned
    apart: tests/security/test_ask_on_a_shared_repo.py)."""
    from src.automation.actions import (
        ActionError,
        Actor,
        list_repos,
        resolve_repo,
        workspace_configs,
    )
    from tests.api.rbac_world import A_REPO, B_REPO
    from tests.api.sharing_world import WS_A, add_share

    share_id = add_share(sw)
    admin = sw.users["admin_a"]
    for token_filter in (None, ("**",)):
        actor = Actor(user_id=admin.id, email=admin.email, workspace_id=WS_A, label="agent",
                      token_filter=token_filter, token_shares=(share_id,))
        assert B_REPO not in {c.repo_slug for c in workspace_configs(actor)}
        listing = await list_repos(actor)
        assert B_REPO not in str(listing)
        with pytest.raises(ActionError) as shared:
            resolve_repo(actor, B_REPO)
        assert "read-only" in str(shared.value)
        with pytest.raises(ActionError) as ghost:
            resolve_repo(actor, "github_nobody-nothing")
        assert str(ghost.value) == "Not registered in this workspace: github_nobody-nothing"
        bare = Actor(user_id=admin.id, email=admin.email, workspace_id=WS_A, label="agent",
                     token_filter=token_filter)
        with pytest.raises(ActionError) as unread:
            resolve_repo(bare, B_REPO)
        assert str(unread.value).replace(B_REPO, "<slug>") == (
            str(ghost.value).replace("github_nobody-nothing", "<slug>"))
    assert resolve_repo(Actor(user_id=admin.id, email=admin.email, workspace_id=WS_A,
                              label="agent"), A_REPO) == A_REPO
