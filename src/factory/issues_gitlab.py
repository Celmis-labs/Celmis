"""GitLab issues as a tracker for the factory (design §8.2 stage 0, §15.3).

Reuses what review already has: the token check of the review receiver
(:func:`src.review.webhook._verify_gitlab_token`, ``X-Gitlab-Token`` in plain
text, because GitLab does not sign the body unless a signing token is set) and
the review provider's guarded client, which is already pinned to the
workspace's own GitLab instance (:meth:`GitLabIssueAdapter.for_provider`).

Identity: ``external_id`` is ``"<project id>#<issue iid>"``. The numeric project
id survives a rename or a transfer to another group; ``group/project#23`` is
the display key only. Moving an issue to another project closes it here with
``moved_to_id`` set and creates a new issue there: the webhook says REMOVED.
GitLab sends no webhook when an issue is deleted; the next read answers 404
(:class:`~src.factory.tracker_api.TrackerIssueGone`), so polling notices it.

Dedup key: ``Idempotency-Key`` (GitLab 17.4+, the same on every retry of an
event), else ``X-Gitlab-Event-UUID``, else a hash of the body, so a delivery
from an older GitLab that is resent byte for byte still deduplicates.

Triggers: assigned to the bot user, labelled with ``trigger_label``,
``@bot_username`` in a new comment (or in the description of a new issue).
System notes ("added label …") are GitLab's own record of an Issue Hook event
and are skipped, both as triggers and as fragments.

Trust: MEMBER only for a GitLab user id the caller linked to a workspace
member; anybody else is EXTERNAL, which includes the Service Desk's support bot
(the author of every issue a customer e-mails in). The description is
attributed to the issue's author; GitLab's issue API does not say who edited
it since.

Webhook wiring is not part of this module: today the installed review hook
does not subscribe to issue events (src/review/webhook_install.py) and the
receiver answers "ignored" to an Issue Hook (src/review/webhook.py).
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.factory.tracker_api import (
    MemberLink,
    TrackerAPIError,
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
from src.review.webhook import _verify_gitlab_token

GITLAB_API_BASE = "https://gitlab.com/api/v4"
MAX_PAGES = 30
_ID = re.compile(r"^(\d+)#(\d+)$")
_ISSUE_EVENTS = frozenset({"Issue Hook", "Confidential Issue Hook"})
_NOTE_EVENTS = frozenset({"Note Hook", "Confidential Note Hook"})
_GHOST = "ghost"


def split_external_id(external_id: str) -> tuple[str, int]:
    found = _ID.match(external_id)
    if not found:
        raise ValueError("a GitLab issue is keyed '<project id>#<iid>'")
    return found.group(1), int(found.group(2))


class GitLabIssueAdapter:
    """:class:`~src.factory.trackers.TrackerAdapter` for one GitLab instance.

    ``site`` is the instance's host; an event whose project lives on another
    host is refused. ``bot_account_id`` is the bot's numeric GitLab user id,
    ``bot_username`` its @-handle. ``project_ids`` are what :meth:`poll` reads.
    """

    source = TrackerSource.GITLAB_ISSUE

    def __init__(
        self,
        *,
        http: httpx.Client,
        webhook_secret: str,
        bot_account_id: str,
        bot_username: str,
        is_member: MemberLink = (),
        trigger_label: str = "celmis",
        project_ids: tuple[str, ...] = (),
        api_base: str = GITLAB_API_BASE,
        site: str = "",
    ) -> None:
        self._http = http
        self._secret = webhook_secret
        self.bot_account_id = bot_account_id
        self._username = bot_username
        self._is_member = as_member_check(is_member)
        self._label = trigger_label
        self._projects = tuple(project_ids)
        self._api = api_base.rstrip("/")
        self.site = site or (urlsplit(self._api).hostname or "")

    @classmethod
    def for_provider(cls, provider: Any, **kwargs: Any) -> GitLabIssueAdapter:
        """Share a :class:`src.review.providers.gitlab.GitLabPRProvider`'s client
        and instance: the same token, host pinning and egress guard."""
        kwargs.setdefault("api_base", provider.api_base)
        return cls(http=provider._http, **kwargs)

    # ─── Webhook ────────────────────────────────────────────────────

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> Delivery | None:
        if not self._secret or not _verify_gitlab_token(
                header(headers, "X-Gitlab-Token") or None, self._secret):
            raise WebhookRejected("bad token")
        event = header(headers, "X-Gitlab-Event")
        if event not in _ISSUE_EVENTS | _NOTE_EVENTS:
            return None
        payload = json_object(body)

        project = as_dict(payload.get("project"))
        web_url = project.get("web_url")
        host = (urlsplit(web_url).hostname or "") if isinstance(web_url, str) else ""
        if host and self.site and host.lower() != self.site.lower():
            raise WebhookRejected("event from another GitLab instance")

        delivery_id = (header(headers, "Idempotency-Key") or header(headers, "webhook-id")
                       or header(headers, "X-Gitlab-Event-UUID")).strip()
        if not delivery_id:
            delivery_id = "sha256:" + hashlib.sha256(body).hexdigest()
        actor = id_str(as_dict(payload.get("user")).get("id"))
        attrs = as_dict(payload.get("object_attributes"))

        if event in _NOTE_EVENTS:
            if attrs.get("noteable_type") != "Issue" or attrs.get("system") is True:
                return None
            issue = as_dict(payload.get("issue"))
            project_id = id_str(project.get("id")) or id_str(issue.get("project_id"))
            iid = id_str(issue.get("iid"))
        else:
            issue = attrs
            project_id = id_str(project.get("id")) or id_str(attrs.get("project_id"))
            iid = id_str(attrs.get("iid"))
        if not project_id or not iid:
            raise WebhookRejected("event without a project id or issue iid")
        external_id = f"{project_id}#{iid}"

        def delivery(trigger: TriggerKind, *, own: bool = False) -> Delivery:
            return Delivery(source=self.source, site=self.site, delivery_id=delivery_id,
                            external_id=external_id, trigger=trigger, actor_id=actor,
                            is_bot_itself=own or actor == self.bot_account_id)

        if event in _NOTE_EVENTS:
            own = id_str(attrs.get("author_id")) == self.bot_account_id
            if attrs.get("action") in (None, "create") and not own \
                    and mentions(attrs.get("note"), self._username):
                return delivery(TriggerKind.MENTIONED)
            return delivery(TriggerKind.UPDATED, own=own)

        action = attrs.get("action")
        if attrs.get("moved_to_id"):
            return delivery(TriggerKind.REMOVED)
        changes = as_dict(payload.get("changes"))
        if action == "open":
            if self.bot_account_id in {id_str(x) for x in as_list(attrs.get("assignee_ids"))}:
                return delivery(TriggerKind.ASSIGNED_TO_BOT)
            if self._has_label(as_list(payload.get("labels")) or as_list(attrs.get("labels"))):
                return delivery(TriggerKind.LABELLED)
            if mentions(attrs.get("description"), self._username):
                return delivery(TriggerKind.MENTIONED)
            return None
        if action == "update":
            assignees = as_dict(changes.get("assignees"))
            if assignees:
                before = {id_str(as_dict(u).get("id")) for u in as_list(assignees.get("previous"))}
                now = {id_str(as_dict(u).get("id")) for u in as_list(assignees.get("current"))}
                if self.bot_account_id in now - before:
                    return delivery(TriggerKind.ASSIGNED_TO_BOT)
            labels = as_dict(changes.get("labels"))
            if labels and self._has_label(as_list(labels.get("current"))) \
                    and not self._has_label(as_list(labels.get("previous"))):
                return delivery(TriggerKind.LABELLED)
        return delivery(TriggerKind.UPDATED)

    def _has_label(self, labels: list) -> bool:
        if not self._label:
            return False
        wanted = self._label.casefold()
        for lab in labels:
            name = lab if isinstance(lab, str) else as_dict(lab).get("title") or as_dict(lab).get("name")
            if str(name or "").casefold() == wanted:
                return True
        return False

    # ─── API ────────────────────────────────────────────────────────

    def _get(self, url: str, what: str, **params: Any) -> httpx.Response:
        return send(self._http, "GET", url, what, params=params or None)

    def _issue_url(self, external_id: str) -> str:
        project_id, iid = split_external_id(external_id)
        return f"{self._api}/projects/{project_id}/issues/{iid}"

    def _trust(self, user: dict) -> tuple[str, Trust]:
        account = id_str(user.get("id"))
        if not account or str(user.get("username") or "") == _GHOST:
            return "", Trust.UNKNOWN
        return account, member_trust(self._is_member, account)

    def _notes(self, issue_url: str) -> list[dict]:
        found: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            resp = self._get(f"{issue_url}/notes", "gitlab notes", per_page=100, page=page,
                             sort="asc", order_by="created_at")
            found.extend(map(as_dict, as_list(resp.json())))
            if not resp.headers.get("x-next-page"):
                break
        return found

    def fetch(self, external_id: str) -> TrackerIssue:
        issue_url = self._issue_url(external_id)
        issue = as_dict(self._get(issue_url, "gitlab issue").json())
        author, trust = self._trust(as_dict(issue.get("author")))
        fragments = [Fragment(kind="description", author_id=author, trust=trust,
                              text=str(issue.get("description") or ""),
                              created_at=parse_time(issue.get("created_at")))]
        for note in self._notes(issue_url):
            if note.get("system") is True:
                continue
            user = as_dict(note.get("author"))
            if id_str(user.get("id")) == self.bot_account_id:
                continue
            who, trust = self._trust(user)
            fragments.append(Fragment(kind="comment", author_id=who, trust=trust,
                                      text=str(note.get("body") or ""),
                                      created_at=parse_time(note.get("created_at")),
                                      fragment_id=id_str(note.get("id"))))

        assignees = [id_str(as_dict(a).get("id")) for a in as_list(issue.get("assignees"))]
        project_id, iid = split_external_id(external_id)
        refs = as_dict(issue.get("references"))
        return TrackerIssue(
            source=self.source, site=self.site, external_id=external_id,
            key=str(refs.get("full") or f"#{iid}"), url=str(issue.get("web_url") or ""),
            title=str(issue.get("title") or ""), status=str(issue.get("state") or ""),
            labels=tuple(str(x) if isinstance(x, str) else str(as_dict(x).get("name") or "")
                         for x in as_list(issue.get("labels"))),
            assignee_id=self.bot_account_id if self.bot_account_id in assignees
            else (assignees[0] if assignees else ""),
            fragments=tuple(fragments),
            updated_at=parse_time(issue.get("updated_at")),
            extra={"project_id": project_id, "iid": str(iid)},
        )

    def poll(self, since: datetime | None) -> list[str]:
        """Issues in ``project_ids`` assigned to the bot or carrying the
        trigger label, updated since ``since``."""
        out: list[str] = []
        for project_id in self._projects:
            filters: list[dict[str, Any]] = [{"assignee_id": self.bot_account_id}]
            if self._label:
                filters.append({"labels": self._label})
            for flt in filters:
                params: dict[str, Any] = {"scope": "all", "per_page": 100, **flt}
                if since is not None:
                    params["updated_after"] = since.isoformat()
                for page in range(1, MAX_PAGES + 1):
                    resp = self._get(f"{self._api}/projects/{project_id}/issues", "gitlab poll",
                                     page=page, **params)
                    out.extend(f"{project_id}#{id_str(as_dict(i).get('iid'))}"
                               for i in as_list(resp.json()))
                    if not resp.headers.get("x-next-page"):
                        break
        return list(dict.fromkeys(out))

    def comment(self, external_id: str, text: str) -> str:
        with writing_back():
            resp = send(self._http, "POST", f"{self._issue_url(external_id)}/notes",
                        "gitlab comment", json={"body": text})
        note_id = id_str(as_dict(resp.json()).get("id"))
        if not note_id:
            raise TrackerAPIError("gitlab comment", resp.status_code)
        return note_id

    def link(self, external_id: str, url: str, title: str) -> None:
        """A note with the link; none when the bot already posted that URL."""
        issue_url = self._issue_url(external_id)
        with writing_back():
            for note in self._notes(issue_url):
                if (id_str(as_dict(note.get("author")).get("id")) == self.bot_account_id
                        and url in str(note.get("body") or "")):
                    return
            send(self._http, "POST", f"{issue_url}/notes", "gitlab link",
                 json={"body": markdown_link(title, url)})


__all__ = ["GITLAB_API_BASE", "GitLabIssueAdapter", "split_external_id"]

