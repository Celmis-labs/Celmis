"""`get_review` judges access on the run's repository, named exactly.

The run stores `pr_provider` and `pr_repo` (`github`, `corp/api`); the index
keys repositories as `github_corp-api`. The resolver between them ended in a
punctuation-insensitive suffix match over every indexed slug, first hit wins:
`corp/api` resolved to `github_bigcorp-api`, which sorts first, and a GitLab
run to a GitHub repository. Access was then asked about the WRONG repository,
and a caller who could read `bigcorp-api` was shown the findings of `corp/api`.
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

INDEXED = ["github_bigcorp-api", "github_corp-api", "github_corp-api2", "gitlab_corp-api"]


@pytest.fixture
def runs(tmp_path, monkeypatch):
    from src.mcp_server import http_app, tenancy
    from src.mcp_server import identity
    from src.mcp_server import tools as legacy

    db = tmp_path / "runs.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE review_runs (id TEXT, pr_ref TEXT, pr_provider TEXT, pr_repo TEXT, "
            "status TEXT, verdict TEXT, tokens_input INT, tokens_output INT, cost_usd REAL, "
            "started_at TEXT, findings_json TEXT, workspace_id TEXT)")

    def add(run_id, ref, provider, repo):
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO review_runs VALUES (?, ?, ?, ?, 'done', 'fail', 1, 1, 0, "
                "'2026-12-01', ?, 'default')",
                (run_id, ref, provider, repo,
                 json.dumps([{"file": "billing.py", "title": f"finding of {run_id}"}])))

    readable: set[str] = set()

    def caller_access(slugs):
        return None, {s: SimpleNamespace(researchable=s in readable,
                                         path_visible=lambda _p: True) for s in slugs}

    monkeypatch.setattr("src.api.review_runs.get_review_run_store",
                        lambda: SimpleNamespace(db_path=db))
    monkeypatch.setattr(legacy, "list_repo_slugs", lambda: list(INDEXED))
    monkeypatch.setattr(identity, "caller_access", caller_access)
    monkeypatch.setattr(tenancy, "enforced", lambda: False)
    monkeypatch.setattr(http_app, "_caller_sees_review_cost", lambda: False)
    return SimpleNamespace(add=add, readable=readable, get=http_app._get_review_impl)


def test_a_run_is_not_shown_through_a_repository_whose_name_ends_the_same(runs) -> None:
    runs.add("r1", "github:corp/api#12", "github", "corp/api")
    runs.readable.add("github_bigcorp-api")
    assert "findings" not in runs.get("corp/api#")


def test_a_gitlab_run_is_not_judged_by_a_github_repository(runs) -> None:
    runs.add("r2", "gitlab:corp/api#3", "gitlab", "corp/api")
    runs.readable.update({"github_bigcorp-api", "github_corp-api"})
    assert "findings" not in runs.get("gitlab:corp/api#3")


def test_a_merge_request_url_names_its_own_provider(runs) -> None:
    runs.add("r3", "https://gitlab.com/corp/api/-/merge_requests/3", None, None)
    runs.readable.add("github_corp-api")
    assert "findings" not in runs.get("merge_requests/3")
    runs.readable.add("gitlab_corp-api")
    assert runs.get("merge_requests/3")["findings_total"] == 1


def test_the_repository_itself_still_shows_its_run(runs) -> None:
    runs.add("r4", "github:corp/api#12", "github", "corp/api")
    runs.readable.add("github_corp-api")
    out = runs.get("github:corp/api#12")
    assert out["findings"][0]["title"] == "finding of r4"


def test_an_unindexed_repository_is_no_review(runs) -> None:
    runs.add("r5", "github:corp/ap#1", "github", "corp/ap")
    runs.readable.update(INDEXED)
    assert "findings" not in runs.get("corp/ap#1")


def test_the_resolver_has_no_near_match() -> None:
    from src.mcp_server import http_app
    from src.mcp_server import tools as legacy

    mp = pytest.MonkeyPatch()
    mp.setattr(legacy, "list_repo_slugs", lambda: list(INDEXED))
    try:
        assert http_app._to_indexed_slug("github:corp/api") == "github_corp-api"
        assert http_app._to_indexed_slug("corpapi") is None
        assert http_app._to_indexed_slug("github:acorp/api") is None
    finally:
        mp.undo()
