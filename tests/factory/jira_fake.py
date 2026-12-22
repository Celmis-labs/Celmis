"""A fake Jira, Cloud (REST v3) or Data Center (REST v2), behind httpx.MockTransport.

Synthetic accounts and issues only. It answers the calls the factory's Jira
adapters make (issue with ``expand=changelog``, paged comments and changelog,
search, myself, comment, remote link), records every request, and can be told
to answer one path with 401, 403, 404 or 429.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from src.sync.jira_instance import JiraInstance

CLOUD = JiraInstance("https://example-factory.atlassian.net")
DC = JiraInstance("https://jira.example.test")

BOT = "712020:0b0700000-0000-4000-8000-000000000001"
MEMBER = "712020:aaaaaaaa-0000-4000-8000-000000000002"
MEMBER_TWO = "712020:bbbbbbbb-0000-4000-8000-000000000004"
CUSTOMER = "qm:11111111-2222-4333-8444-555555555555:66666666-7777-4888-9999-000000000003"
OUTSIDER = "712020:cccccccc-0000-4000-8000-000000000005"

DC_BOT_KEY, DC_BOT_NAME = "JIRAUSER10500", "celmis-bot"
DC_MEMBER = "JIRAUSER10101"
DC_OUTSIDER = "JIRAUSER10900"

SECRET = "fixture-webhook-secret-not-real"
TOKEN = "cloud-token-not-real-7f3a"
PAT = "dc-pat-not-real-9c1e"


def cloud_user(aid: str, name: str = "Someone", kind: str = "atlassian",
               email: str | None = None) -> dict[str, Any]:
    # Jira Cloud hides most addresses: emailAddress is null, not absent.
    return {"accountId": aid, "displayName": name, "emailAddress": email,
            "accountType": kind, "active": True}


def dc_user(key: str, name: str) -> dict[str, Any]:
    return {"key": key, "name": name, "displayName": name, "emailAddress": None}


def adf(text: str) -> dict[str, Any]:
    return {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


@dataclass
class FakeIssue:
    id: str
    key: str
    summary: str = "Export of invoices times out"
    description: Any = None
    creator: Any = None
    assignee: Any = None
    labels: list[str] = field(default_factory=list)
    status: str = "To Do"
    #: Jira's status category key ("new", "indeterminate", "done"); "" leaves it out.
    status_category: str = ""
    histories: list[dict[str, Any]] = field(default_factory=list)
    comments: list[dict[str, Any]] = field(default_factory=list)
    #: How many histories `expand=changelog` returns (Cloud caps it).
    expand_cap: int = 100


class FakeJira:
    def __init__(self, version: str = "3", *, time_zone: str = "Europe/Kyiv") -> None:
        self.version = version
        self.root = "/rest/api/3" if version == "3" else "/rest/api/2"
        self.issues: dict[str, FakeIssue] = {}
        self.fail: dict[str, int] = {}          # path suffix → status
        self.requests: list[httpx.Request] = []
        self.search_pages: list[list[str]] = []
        self.time_zone = time_zone
        self.posted: list[tuple[str, Any]] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def add(self, issue: FakeIssue) -> FakeIssue:
        self.issues[issue.id] = issue
        return issue

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        path = url.path
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not path.startswith(self.root):
            return httpx.Response(404, json={"errorMessages": ["wrong API version"]})
        rest = path[len(self.root):]
        for suffix, status in self.fail.items():
            if rest.endswith(suffix):
                headers = {"Retry-After": "30"} if status == 429 else {}
                return httpx.Response(status, headers=headers,
                                      json={"errorMessages": ["synthetic failure"]})
        if rest == "/myself":
            return httpx.Response(200, json={"accountId": BOT, "timeZone": self.time_zone})
        if rest in ("/search/jql", "/search"):
            return self._search(rest, query)
        parts = rest.strip("/").split("/")
        if parts[0] != "issue" or len(parts) < 2 or parts[1] not in self.issues:
            return httpx.Response(404, json={"errorMessages": ["Issue does not exist"]})
        issue = self.issues[parts[1]]
        tail = parts[2] if len(parts) > 2 else ""
        if request.method == "POST":
            body = json.loads(request.content)
            self.posted.append((tail, body))
            if tail == "comment":
                return httpx.Response(201, json={"id": "99001"})
            if tail == "remotelink":
                return httpx.Response(201, json={"id": 7, "self": "x"})
        if tail == "":
            return httpx.Response(200, json=self._issue(issue, query))
        if tail == "comment":
            return self._paged(issue.comments, query, "comments")
        if tail == "changelog" and self.version == "3":
            return self._paged(issue.histories, query, "values")
        return httpx.Response(404)

    def _issue(self, issue: FakeIssue, query: dict[str, str]) -> dict[str, Any]:
        status: dict[str, Any] = {"name": issue.status}
        if issue.status_category:
            status["statusCategory"] = {"key": issue.status_category}
        data: dict[str, Any] = {"id": issue.id, "key": issue.key, "fields": {
            "summary": issue.summary, "description": issue.description,
            "status": status, "labels": issue.labels,
            "assignee": issue.assignee, "creator": issue.creator,
            "reporter": issue.creator, "updated": "2026-12-20T10:15:30.123+0000",
            "created": "2026-12-19T09:00:00.000+0000",
            "project": {"key": issue.key.split("-")[0]}, "issuetype": {"name": "Bug"},
        }}
        if "changelog" in query.get("expand", ""):
            shown = issue.histories[: issue.expand_cap]
            data["changelog"] = {"startAt": 0, "maxResults": issue.expand_cap,
                                 "total": len(issue.histories), "histories": shown}
        return data

    def _paged(self, items: list, query: dict[str, str], key: str) -> httpx.Response:
        start, size = int(query.get("startAt", 0)), int(query.get("maxResults", 50))
        page = items[start:start + size]
        return httpx.Response(200, json={
            "startAt": start, "maxResults": size, "total": len(items), key: page,
            "isLast": start + size >= len(items)})

    def _search(self, rest: str, query: dict[str, str]) -> httpx.Response:
        pages = self.search_pages or [[]]
        if rest == "/search/jql":
            n = int(query.get("nextPageToken", "p0")[1:])
            last = n + 1 >= len(pages)
            body: dict[str, Any] = {"issues": [{"id": i} for i in pages[n]], "isLast": last}
            if not last:
                body["nextPageToken"] = f"p{n + 1}"
            return httpx.Response(200, json=body)
        flat = [i for p in pages for i in p]
        start, size = int(query.get("startAt", 0)), 2   # tiny pages to prove paging
        return httpx.Response(200, json={
            "startAt": start, "maxResults": size, "total": len(flat),
            "issues": [{"id": i} for i in flat[start:start + size]]})


def history(hid: str, author: Any, field: str = "description",
            when: str = "2026-12-20T09:00:00.000+0000") -> dict[str, Any]:
    return {"id": hid, "author": author, "created": when,
            "items": [{"field": field, "fieldId": field, "fromString": "a", "toString": "b"}]}


def comment(cid: str, author: Any, body: Any, editor: Any = None) -> dict[str, Any]:
    return {"id": cid, "author": author, "updateAuthor": editor or author, "body": body,
            "created": "2026-12-20T09:30:00.000+0000"}
