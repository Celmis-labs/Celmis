"""GitHub issues as a tracker for the factory (design §8.2 stage 0, §15.3).

Reuses what review already has: the signature check of the review receiver
(:func:`src.review.webhook._verify_github_signature`, ``X-Hub-Signature-256``)
and the review provider's guarded, authenticated client
(:meth:`GitHubIssueAdapter.for_provider`).

Identity: ``external_id`` is ``"<repository id>#<issue number>"``. Both are
numbers GitHub never changes for the issue's life in that repository, so a
repository rename or an owner change keeps the key; ``owner/name#17`` is the
display key only. The repository's current path is looked up by its id
(``GET /repositories/{id}``) before each call, then the documented
``/repos/{owner}/{repo}/…`` routes are used. A transferred issue is a different
issue in another repository: the webhook says REMOVED and the API answers 301,
which :func:`src.factory.tracker_api.raise_for` turns into
:class:`~src.factory.tracker_api.TrackerIssueGone`.

Triggers: assigned to the bot account, labelled with ``trigger_label``,
``@bot_login`` in a new comment (or in the body of a new issue). Pull requests
are issues to GitHub's API and are left to review: every PR event is ignored.

Trust: an author is MEMBER when the caller linked their GitHub user id to a
workspace member. ``collaborators_are_members`` (off by default) also counts
the repository's owners, organisation members and collaborators as members by
GitHub's ``author_association``; that is a decision about the repository, not
the workspace, so it is the caller's to make. The ``ghost`` placeholder of a
deleted account is UNKNOWN. The description is attributed to the issue's
author: GitHub's REST API does not say who edited it since, and only somebody
with write access to the repository can edit another person's issue.

Webhook wiring is not part of this module: today the installed review hook
does not subscribe to ``issues`` (src/review/webhook_install.py) and the
receiver answers ``issue_comment`` on an issue as "not a pull request comment".
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from src.factory.tracker_api import (
    MemberLink,
    TrackerAPIError,
    TrackerIssueGone,
    as_dict,
    as_list,
    as_member_check,
    header,
    id_str,
    json_object,
    markdown_link,
    member_trust,
    mentions,
    parse_time,
    send,
    writing_back,
)
from src.factory.trackers import (
    Delivery,
    Fragment,
    TrackerIssue,
    TrackerSource,
    TriggerKind,
    Trust,
    WebhookRejected,
)
from src.review.providers.github import GITHUB_API_BASE
from src.review.webhook import _verify_github_signature

#: Comments read per issue before giving up (100 a page).
MAX_PAGES = 30
_ID = re.compile(r"^(\d+)#(\d+)$")
_COLLABORATOR = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
_GHOST = "ghost"


def split_external_id(external_id: str) -> tuple[str, int]:
    found = _ID.match(external_id)
    if not found:
        raise ValueError("a GitHub issue is keyed '<repository id>#<number>'")
    return found.group(1), int(found.group(2))


class GitHubIssueAdapter:
    """:class:`~src.factory.trackers.TrackerAdapter` for issues on github.com.

    ``bot_account_id`` is the bot's numeric GitHub user id (it survives a
    login rename), ``bot_login`` its @-handle for mentions and assignment.
    ``repository_ids`` are the repositories :meth:`poll` looks at.
    """

    source = TrackerSource.GITHUB_ISSUE

    def __init__(
        self,
        *,
        http: httpx.Client,
        webhook_secret: str,
        bot_account_id: str,
        bot_login: str,
        is_member: MemberLink = (),
        trigger_label: str = "celmis",
        repository_ids: tuple[str, ...] = (),
        collaborators_are_members: bool = False,
        site: str = "github.com",
        api_base: str = GITHUB_API_BASE,
    ) -> None:
        self._http = http
        self._secret = webhook_secret
        self.bot_account_id = bot_account_id
        self._login = bot_login
        self._is_member = as_member_check(is_member)
        self._label = trigger_label
        self._repos = tuple(repository_ids)
        self._collaborators = collaborators_are_members
        self.site = site
        self._api = api_base.rstrip("/")

    @classmethod
    def for_provider(cls, provider: Any, **kwargs: Any) -> GitHubIssueAdapter:
        """Share a :class:`src.review.providers.github.GitHubPRProvider`'s client:
        the same token, headers and egress guard review already uses."""
        return cls(http=provider._http, **kwargs)

    # ─── Webhook ────────────────────────────────────────────────────

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> Delivery | None:
        if not self._secret or not _verify_github_signature(
                body, header(headers, "X-Hub-Signature-256") or None, self._secret):
            raise WebhookRejected("bad signature")
        delivery_id = header(headers, "X-GitHub-Delivery").strip()
        if not delivery_id:
            raise WebhookRejected("no X-GitHub-Delivery")
        event = header(headers, "X-GitHub-Event")
        if event not in ("issues", "issue_comment"):
            return None  # ping, pull_request, push, repository renamed …
        payload = json_object(body)

        issue = as_dict(payload.get("issue"))
        if "pull_request" in issue:
            return None  # a pull request: review's, not the factory's
        repo_id = id_str(as_dict(payload.get("repository")).get("id"))
        number = id_str(issue.get("number"))
        if not repo_id or not number:
            raise WebhookRejected("event without a repository id or issue number")
        external_id = f"{repo_id}#{number}"
        actor = id_str(as_dict(payload.get("sender")).get("id"))
        action = payload.get("action")

        def delivery(trigger: TriggerKind, *, own: bool = False) -> Delivery:
            return Delivery(source=self.source, site=self.site, delivery_id=delivery_id,
                            external_id=external_id, trigger=trigger, actor_id=actor,
                            is_bot_itself=own or actor == self.bot_account_id)

        if event == "issue_comment":
            comment = as_dict(payload.get("comment"))
            own = id_str(as_dict(comment.get("user")).get("id")) == self.bot_account_id
            if action == "created" and not own and mentions(comment.get("body"), self._login):
                return delivery(TriggerKind.MENTIONED)
            return delivery(TriggerKind.UPDATED, own=own)

        if action in ("deleted", "transferred"):
            return delivery(TriggerKind.REMOVED)
        if action == "assigned":
            assignee = id_str(as_dict(payload.get("assignee")).get("id"))
            return delivery(TriggerKind.ASSIGNED_TO_BOT if assignee == self.bot_account_id
                            else TriggerKind.UPDATED)
        if action == "labeled":
            name = str(as_dict(payload.get("label")).get("name") or "")
            return delivery(TriggerKind.LABELLED if self._is_trigger_label(name)
                            else TriggerKind.UPDATED)
        if action == "opened":
            if self.bot_account_id in {id_str(as_dict(a).get("id"))
                                       for a in as_list(issue.get("assignees"))}:
                return delivery(TriggerKind.ASSIGNED_TO_BOT)
            if any(self._is_trigger_label(str(as_dict(lab).get("name") or ""))
                   for lab in as_list(issue.get("labels"))):
                return delivery(TriggerKind.LABELLED)
            if mentions(issue.get("body"), self._login):
                return delivery(TriggerKind.MENTIONED)
            return None
        return delivery(TriggerKind.UPDATED)

    def _is_trigger_label(self, name: str) -> bool:
        return bool(self._label) and name.casefold() == self._label.casefold()

    # ─── API ────────────────────────────────────────────────────────

    def _get(self, url: str, what: str, **params: Any) -> httpx.Response:
        return send(self._http, "GET", url, what, params=params or None)

    def _repo_url(self, repo_id: str) -> tuple[str, str]:
        """(API url, ``owner/name``) of the repository as it is named NOW."""
        repo = as_dict(self._get(f"{self._api}/repositories/{repo_id}", "github repository").json())
        full_name = str(repo.get("full_name") or "")
        if "/" not in full_name:
            raise TrackerIssueGone("github repository", 404)
        owner, name = full_name.split("/", 1)
        return f"{self._api}/repos/{quote(owner, safe='')}/{quote(name, safe='')}", full_name

    def _issue_url(self, external_id: str) -> tuple[str, str, int]:
        repo_id, number = split_external_id(external_id)
        repo_url, full_name = self._repo_url(repo_id)
        return f"{repo_url}/issues/{number}", full_name, number

    def _trust(self, user: dict, association: object) -> tuple[str, Trust]:
        account = id_str(user.get("id"))
        if not account or str(user.get("login") or "") == _GHOST:
            return "", Trust.UNKNOWN
        trust = member_trust(self._is_member, account)
        if trust is Trust.EXTERNAL and self._collaborators and association in _COLLABORATOR:
            trust = Trust.MEMBER
        return account, trust

    def _comments(self, issue_url: str) -> list[dict]:
        found: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            batch = as_list(self._get(f"{issue_url}/comments", "github comments",
                                      per_page=100, page=page).json())
            found.extend(map(as_dict, batch))
            if len(batch) < 100:
                break
        return found

    def fetch(self, external_id: str) -> TrackerIssue:
        issue_url, full_name, number = self._issue_url(external_id)
        issue = as_dict(self._get(issue_url, "github issue").json())
        if "pull_request" in issue:
            raise TrackerIssueGone("github issue is a pull request", 404)

        author, trust = self._trust(as_dict(issue.get("user")), issue.get("author_association"))
        fragments = [Fragment(kind="description", author_id=author, trust=trust,
                              text=str(issue.get("body") or ""),
                              created_at=parse_time(issue.get("created_at")))]
        for c in self._comments(issue_url):
            user = as_dict(c.get("user"))
            if id_str(user.get("id")) == self.bot_account_id:
                continue
            who, trust = self._trust(user, c.get("author_association"))
            fragments.append(Fragment(kind="comment", author_id=who, trust=trust,
                                      text=str(c.get("body") or ""),
                                      created_at=parse_time(c.get("created_at")),
                                      fragment_id=id_str(c.get("id"))))

        assignees = [id_str(as_dict(a).get("id")) for a in as_list(issue.get("assignees"))]
        repo_id, _ = split_external_id(external_id)
        return TrackerIssue(
            source=self.source, site=self.site, external_id=external_id,
            key=f"{full_name}#{number}", url=str(issue.get("html_url") or ""),
            title=str(issue.get("title") or ""), status=str(issue.get("state") or ""),
            labels=tuple(str(as_dict(lab).get("name") or "") for lab in as_list(issue.get("labels"))),
            assignee_id=self.bot_account_id if self.bot_account_id in assignees
            else (assignees[0] if assignees else ""),
            fragments=tuple(fragments),
            updated_at=parse_time(issue.get("updated_at")),
            extra={"repository_id": repo_id, "repository": full_name, "number": str(number)},
        )

    def poll(self, since: datetime | None) -> list[str]:
        """Issues in ``repository_ids`` assigned to the bot or carrying the
        trigger label, updated since ``since``."""
        out: list[str] = []
        for repo_id in self._repos:
            repo_url, _ = self._repo_url(repo_id)
            filters: list[dict[str, Any]] = [{"assignee": self._login}]
            if self._label:
                filters.append({"labels": self._label})
            for flt in filters:
                params: dict[str, Any] = {"state": "all", "per_page": 100, **flt}
                if since is not None:
                    params["since"] = since.isoformat()
                for page in range(1, MAX_PAGES + 1):
                    batch = as_list(self._get(f"{repo_url}/issues", "github poll",
                                              page=page, **params).json())
                    out.extend(f"{repo_id}#{id_str(as_dict(i).get('number'))}"
                               for i in batch if "pull_request" not in as_dict(i))
                    if len(batch) < 100:
                        break
        return list(dict.fromkeys(out))

    def comment(self, external_id: str, text: str) -> str:
        with writing_back():
            issue_url, _, _ = self._issue_url(external_id)
            resp = send(self._http, "POST", f"{issue_url}/comments", "github comment",
                        json={"body": text})
        comment_id = id_str(as_dict(resp.json()).get("id"))
        if not comment_id:
            raise TrackerAPIError("github comment", resp.status_code)
        return comment_id

    def link(self, external_id: str, url: str, title: str) -> None:
        """A comment with the link; none when the bot already posted that URL."""
        with writing_back():
            issue_url, _, _ = self._issue_url(external_id)
            for c in self._comments(issue_url):
                if (id_str(as_dict(c.get("user")).get("id")) == self.bot_account_id
                        and url in str(c.get("body") or "")):
                    return
            send(self._http, "POST", f"{issue_url}/comments", "github link",
                 json={"body": markdown_link(title, url)})


__all__ = ["GitHubIssueAdapter", "split_external_id"]

