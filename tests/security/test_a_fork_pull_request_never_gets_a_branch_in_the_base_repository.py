"""Apply-fix never creates a branch in the base repository at a fork's commit.

Apply-fix created `celmis-fix/...` in the base repository at the pull
request's head sha. For a pull request from a fork that commit is the fork
author's, and it is reachable in the base repository through refs/pull/N/head,
so the new branch carried the fork's `.github/workflows` and ran them on push
with the base repository's secrets: the isolation GitHub keeps for a fork's
pull request, undone by one click. The file was also read by the head branch's
NAME, which for a fork's `main` is the base repository's `main`.

Now the pull request is read first: its head has to be a branch of the base
repository at the run's sha, or nothing is written. The file is read at the
head sha.
"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.api.routers import apply_fix

REPO = "acme/api"
SHA = "f" * 40
FILE = "app.py"
CONTENT = "def f():\n    print('debug')\n    return 1\n"


class _Resp:
    def __init__(self, status: int, body: dict | None = None) -> None:
        self.status_code = status
        self._body = body or {}
        self.text = str(self._body)
        self.headers: dict = {}

    def json(self):
        return self._body


class _GitHub:
    """The GitHub API as apply-fix sees it, recording every call."""

    def __init__(self, head_repo: str, head_sha: str = SHA) -> None:
        self.head_repo, self.head_sha = head_repo, head_sha
        self.calls: list[tuple[str, str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, headers=None, params=None):
        self.calls.append(("GET", url, dict(params or {})))
        if url.endswith(f"/repos/{REPO}"):
            return _Resp(200, {"permissions": {"push": True}})
        if url.endswith("/pulls/7"):
            return _Resp(200, {"head": {"sha": self.head_sha, "ref": "main",
                                        "repo": {"full_name": self.head_repo}}})
        if f"/contents/{FILE}" in url:
            return _Resp(200, {"sha": "blob1",
                               "content": base64.b64encode(CONTENT.encode()).decode()})
        return _Resp(404)

    def post(self, url, headers=None, json=None):
        self.calls.append(("POST", url, dict(json or {})))
        return _Resp(201, {})

    def put(self, url, headers=None, json=None):
        self.calls.append(("PUT", url, dict(json or {})))
        return _Resp(201, {"commit": {"sha": "c0ffee", "html_url": "https://x/c"}})


def _fix() -> apply_fix.ApplyFixIn:
    return apply_fix.ApplyFixIn(
        provider="github", repo=REPO, pr_number=7, head_ref="main", head_sha=SHA,
        file_path=FILE, line_start=2, line_end=2,
        replacement="    logger.info('debug')", finding_id="print-debug")


def _run(monkeypatch, gh: _GitHub):
    monkeypatch.setattr(apply_fix, "build_client", lambda **_kw: gh)
    return apply_fix._apply_fix_github(
        "run-1", _fix(), token="ghp_x", user=SimpleNamespace(email="r@acme.test"))


def _writes(gh: _GitHub) -> list:
    return [c for c in gh.calls if c[0] in ("POST", "PUT")]


def test_a_fork_pull_request_is_refused_before_anything_is_written(monkeypatch):
    gh = _GitHub(head_repo="attacker/api")
    with pytest.raises(HTTPException) as exc:
        _run(monkeypatch, gh)
    assert exc.value.status_code == 409
    assert _writes(gh) == []


def test_a_head_that_moved_since_the_review_is_refused(monkeypatch):
    gh = _GitHub(head_repo=REPO, head_sha="a" * 40)
    with pytest.raises(HTTPException) as exc:
        _run(monkeypatch, gh)
    assert exc.value.status_code == 409
    assert _writes(gh) == []


def test_a_same_repository_pull_request_is_fixed_from_its_head_commit(monkeypatch):
    gh = _GitHub(head_repo="ACME/api")
    out = _run(monkeypatch, gh)
    assert out.ok
    reads = [c for c in gh.calls if c[0] == "GET" and f"/contents/{FILE}" in c[1]]
    assert reads[0][2] == {"ref": SHA}, "the file is read by the head branch's name"
    ref = next(c for c in gh.calls if c[0] == "POST" and c[1].endswith("/git/refs"))
    assert ref[2]["sha"] == SHA
