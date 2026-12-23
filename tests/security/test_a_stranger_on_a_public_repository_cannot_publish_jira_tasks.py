"""A stranger on a public repository cannot make the bot publish Jira tasks.

On a public repository anyone may open a pull request, and its author is a
participant, whom `repo_access` lets command the bot. `@celmis -v
business-logic SEC-42` then read any issue of any project of the connected
Jira site (the project list is empty by default and "limits nothing") and
posted its summary, status and acceptance criteria as a public reply. A pull
request whose title named the key did the same through the automatic review.

Now, without an admin's list of projects (`task_project_keys`), a task is read
for a command only when the commenter can read the repository itself (a
private repository, an owner, member or collaborator, write access), and never
for a pull request of a repository the provider calls public.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.review.commands import gate
from src.review.commands.events import CommentEvent
from src.review.models import Hunk, PullRequest
from src.review.task_context import on_demand, service
from tests.review import jira_fakes
from tests.review.jira_fakes import FakeJira, issue


def _pr(*, title: str = "tidy the export", private: bool | None = None) -> PullRequest:
    return PullRequest(
        provider="github", repo="acme/shop", number=31, title=title, description="",
        author="stranger", base_ref="main", base_sha="x", head_ref="main",
        head_sha="abcdef1234567890", state="open", repo_private=private,
        hunks=[Hunk(file_path="a.py", old_file_path="a.py", old_start=1, old_count=1,
                    new_start=1, new_count=1, content="@@ -1 +1 @@\n+x = 1\n")],
        raw_diff="diff --git a/a.py b/a.py\n@@ -1 +1 @@\n+x = 1\n")


@pytest.fixture
def site(monkeypatch, tmp_path):
    fake = FakeJira()
    fake.issues["SEC-42"] = issue("SEC-42", summary="Unpatched RCE in billing")
    jira_fakes.install(monkeypatch, tmp_path, fake)
    return fake


class _Provider:
    def __init__(self, level: str) -> None:
        self.level = level

    def actor_permission(self, repo, *, actor_id="", actor_name=""):
        return self.level

    def pr_participants(self, repo, number):
        return frozenset({"stranger"})


def _comment(*, private: bool | None = False, assoc: str = "CONTRIBUTOR") -> CommentEvent:
    return CommentEvent(provider="github", repo="acme/shop", pr_number=31, comment_id="1",
                        body="@celmis -v business-logic SEC-42", actor_id="stranger",
                        actor_name="stranger", actor_assoc=assoc, repo_private=private)


def test_the_pull_requests_author_may_command_but_has_no_repository_access():
    ev, provider = _comment(), _Provider("read")
    assert gate.authorize(ev, provider, gate.REPO_ACCESS).allowed
    assert not gate.has_repository_access(ev, provider)


@pytest.mark.parametrize("ev, level", [
    (_comment(private=True), "read"),
    (_comment(assoc="MEMBER"), "read"),
    (_comment(), "write"),
])
def test_people_who_can_read_the_repository_have_access(ev, level):
    assert gate.has_repository_access(ev, _Provider(level))


def test_a_command_from_a_stranger_reads_no_task(site):
    out = on_demand.run_business_logic_check(
        _pr(), "SEC-42", workspace_id="ws-a", policy={"enabled": True},
        orchestrator=SimpleNamespace(), language="en", commenter_has_access=False)
    assert site.count("/issue/") == 0
    assert "Unpatched" not in out.markdown and "task_project_keys" in out.markdown


def test_the_command_handler_asks_about_the_commenter_not_the_participants(monkeypatch):
    from src.review.task_context import command

    seen: dict = {}
    monkeypatch.setattr(on_demand, "run_business_logic_check",
                        lambda pr, spec, **kw: seen.update(kw) or SimpleNamespace(markdown="x"))
    monkeypatch.setattr("src.review.orchestrator.ReviewOrchestrator.policy_for",
                        lambda self, pr, ws: {"enabled": True})

    class _Gh(_Provider):
        def fetch_pull_request(self, repo, number):
            return _pr()

    ctx = SimpleNamespace(
        ev=_comment(), command=SimpleNamespace(args="SEC-42"), provider=_Gh("read"),
        workspace_id="ws-a", user_id="u-1", language="en", ack_comment_id=None,
        handle="@celmis", acknowledge=lambda key: None, reply=lambda text: None)
    command.business_logic_command(ctx)
    assert seen["commenter_has_access"] is False


def test_a_public_repositorys_pull_request_text_reads_no_task(site):
    task = service.resolve_task_context(
        _pr(title="SEC-42 tidy", private=False), workspace_id="ws-a", user_id="u",
        policy={"enabled": True})
    assert task.status == "disabled"
    assert site.count("/issue/") == 0


def test_an_admins_project_list_still_lets_a_public_repository_read_its_tasks(site):
    task = service.resolve_task_context(
        _pr(title="SEC-42 tidy", private=False), workspace_id="ws-a", user_id="u",
        policy={"enabled": True, "task_project_keys": ["SEC"]})
    assert task.status != "disabled"
    assert site.count("/issue/SEC-42") >= 1


def test_the_github_provider_says_whether_the_repository_is_public():
    from src.review.providers.github import _private_of

    assert _private_of({"private": False}) is False
    assert _private_of({"private": True}) is True
    assert _private_of({}) is None
