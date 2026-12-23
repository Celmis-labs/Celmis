"""Linear as a tracker for the factory (design §8.2 stage 2, §15.3, §15.4).

The customer registers their own OAuth application in Linear and installs it
with ``actor=app`` and the scopes ``app:assignable`` (the app can be delegated
an issue) and ``app:mentionable`` (the app can be @-mentioned). The app then
has a user of its own in the workspace; its id (``query { viewer { id } }``
with the app's token) is :attr:`LinearAdapter.bot_account_id`. Every call goes
to the GraphQL API with that token, which lives in the API process only and
never in a runner or a sandbox (design §8.1).

Two ways in, both supported here:

  * **Webhooks** (``Issue``, ``Comment`` and ``AgentSessionEvent``). The native
    agent experience in Linear needs a PUBLIC HTTPS receiver: Linear fails a
    delivery that is not answered within 5 seconds, and once an agent session
    is created it expects a first activity (a ``thought``) or an external URL
    within 10 seconds, or it shows the session as unresponsive (checked against
    linear.app/developers/webhooks and /agent-interaction, 21.12.2026). So the
    receiver records the delivery and answers; the first activity is the
    pipeline's job and has to be sent without waiting for anything slow.
  * **Polling** (:meth:`LinearAdapter.poll`), for an instance Linear cannot
    reach. Then there is no agent session UX in Linear, only comments and the
    attachment linking back to Celmis.

Identity: Linear's ``issue.id`` (a UUID) is the key. ``ENG-42`` changes when
the issue moves to another team and is for display and branch names only, so
:meth:`LinearAdapter.fetch` refuses anything that is not a UUID.

Trust (design §9.1, §15.3), per fragment:

  * a comment is MEMBER only when its author's Linear user id is linked to a
    workspace member by the caller; a comment synced from outside (an external
    user from Slack or a support tool) or posted by an integration is EXTERNAL;
  * the description is MEMBER only when the issue's creator AND everybody who
    edited the description (issue history) are linked members. That is
    stricter than §15.3's "the last editor": a member fixing a typo in an
    outsider's text does not make the outsider's text the member's;
  * the app's own comments (status, agent activities) are dropped.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from src.factory.tracker_api import (
    MemberLink,
    TrackerAPIError,
    TrackerAuthError,
    TrackerIssueGone,
    TrackerRateLimited,
    as_dict,
    as_list,
    as_member_check,
    header,
    id_str,
    json_object,
    member_trust,
    mentions,
    parse_time,
    retry_after_of,
    send,
    weakest,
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

LINEAR_API_URL = "https://api.linear.app/graphql"
LINEAR_API_HOST = "api.linear.app"

#: Linear's advice: reject a delivery whose ``webhookTimestamp`` is more than a
#: minute away from now (linear.app/developers/webhooks). It bounds replay of a
#: captured, correctly signed body.
TIMESTAMP_TOLERANCE_S = 60.0

#: Pages of comments / history / polled issues read before giving up. A
#: description whose history runs past the cap is not trusted (see fetch).
MAX_PAGES = 10
PAGE_SIZE = 100

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

_ISSUE_QUERY = """
query FactoryIssue($id: String!) {
  issue(id: $id) {
    id identifier title description url updatedAt archivedAt trashed
    state { name type }
    team { key }
    labels(first: 100) { nodes { id name } }
    assignee { id }
    delegate { id }
    creator { id }
    externalUserCreator { id }
    botActor { id }
  }
}
"""

_COMMENTS_QUERY = """
query FactoryIssueComments($id: String!, $after: String) {
  issue(id: $id) {
    comments(first: 100, after: $after) {
      nodes { id body createdAt user { id } externalUser { id } botActor { id } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""

_HISTORY_QUERY = """
query FactoryIssueHistory($id: String!, $after: String) {
  issue(id: $id) {
    history(first: 100, after: $after) {
      nodes { createdAt updatedDescription actor { id } botActor { id } descriptionUpdatedBy { id } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""

_POLL_QUERY = """
query FactoryPoll($filter: IssueFilter!, $after: String) {
  issues(first: 100, after: $after, filter: $filter) {
    nodes { id updatedAt }
    pageInfo { hasNextPage endCursor }
  }
}
"""

_COMMENT_MUTATION = """
mutation FactoryComment($input: CommentCreateInput!) {
  commentCreate(input: $input) { success comment { id } }
}
"""

_ATTACH_MUTATION = """
mutation FactoryLink($input: AttachmentCreateInput!) {
  attachmentCreate(input: $input) { success }
}
"""


class LinearAdapter:
    """:class:`~src.factory.trackers.TrackerAdapter` for one Linear workspace.

    ``organization_id`` is the workspace's Linear organization id; it is the
    adapter's ``site`` and a webhook from another organization is refused.
    ``trigger_label`` is a label name (or id) that hands an issue to the app;
    ``mention_handle`` is the app's @-handle for plain comment mentions (a
    mention through ``app:mentionable`` arrives as an agent session anyway).
    ``clock`` returns seconds since the epoch; tests pin it.
    """

    source = TrackerSource.LINEAR

    def __init__(
        self,
        *,
        http: httpx.Client,
        webhook_secret: str,
        bot_account_id: str,
        organization_id: str,
        is_member: MemberLink = (),
        trigger_label: str = "celmis",
        mention_handle: str = "",
        oauth_client_id: str = "",
        api_url: str = LINEAR_API_URL,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._http = http
        self._secret = webhook_secret
        self.bot_account_id = bot_account_id
        self.site = organization_id
        self._is_member = as_member_check(is_member)
        self._label = trigger_label
        self._handle = mention_handle
        #: Linear may attribute the app's own actions to its OAuth client
        #: rather than its app user; both mean "us".
        self._self_ids = frozenset(x for x in (bot_account_id, oauth_client_id) if x)
        self._api_url = api_url
        self._clock = clock

    @classmethod
    def from_token(cls, access_token: str, **kwargs: Any) -> LinearAdapter:
        """With a guarded client (src/http.py) for the app's OAuth token."""
        from src.http import build_client

        http = build_client(
            timeout=30.0,
            headers={"Authorization": f"Bearer {access_token}",
                     "Content-Type": "application/json",
                     "User-Agent": "celmis-factory"},
            extra_allowed_hosts=(LINEAR_API_HOST,),
        )
        return cls(http=http, **kwargs)

    # ─── Webhook ────────────────────────────────────────────────────

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> Delivery | None:
        """Signature, freshness, organization, then what it signals. No I/O."""
        signature = header(headers, "Linear-Signature").strip().lower()
        if not self._secret or not signature:
            raise WebhookRejected("missing signature")
        expected = hmac.new(self._secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode("ascii"),
                                   signature.encode("ascii", "replace")):
            raise WebhookRejected("bad signature")

        payload = json_object(body)
        stamp = payload.get("webhookTimestamp")
        if isinstance(stamp, bool) or not isinstance(stamp, int | float):
            raise WebhookRejected("no webhookTimestamp")
        if abs(self._clock() * 1000.0 - float(stamp)) > TIMESTAMP_TOLERANCE_S * 1000.0:
            raise WebhookRejected("stale webhookTimestamp")

        delivery_id = header(headers, "Linear-Delivery").strip()
        if not delivery_id:
            raise WebhookRejected("no Linear-Delivery")
        org = id_str(payload.get("organizationId"))
        if self.site and org and org != self.site:
            raise WebhookRejected("another organization")

        kind = str(payload.get("type") or header(headers, "Linear-Event"))
        if kind == "AgentSessionEvent":
            return self._agent_session(payload, delivery_id)
        if kind == "Issue":
            return self._issue_event(payload, delivery_id)
        if kind == "Comment":
            return self._comment_event(payload, delivery_id)
        return None

    def _delivery(self, delivery_id: str, external_id: str, trigger: TriggerKind,
                  actor_id: str, *, also_self: bool = False) -> Delivery:
        return Delivery(
            source=self.source, site=self.site, delivery_id=delivery_id,
            external_id=external_id, trigger=trigger, actor_id=actor_id,
            is_bot_itself=also_self or actor_id in self._self_ids,
        )

    def _agent_session(self, payload: dict, delivery_id: str) -> Delivery | None:
        app_user = id_str(payload.get("appUserId"))
        if app_user and app_user != self.bot_account_id:
            return None  # a session for some other app in the workspace
        session = as_dict(payload.get("agentSession"))
        issue_id = id_str(session.get("issueId")) or id_str(as_dict(session.get("issue")).get("id"))
        if not issue_id:
            return None  # a session on a document or project, not an issue
        if payload.get("action") == "prompted":
            activity = as_dict(payload.get("agentActivity"))
            actor = id_str(activity.get("userId")) or id_str(as_dict(activity.get("user")).get("id"))
        else:
            actor = id_str(session.get("creatorId")) or id_str(as_dict(session.get("creator")).get("id"))
        return self._delivery(delivery_id, issue_id, TriggerKind.AGENT_SESSION, actor)

    def _issue_event(self, payload: dict, delivery_id: str) -> Delivery | None:
        data = as_dict(payload.get("data"))
        issue_id = id_str(data.get("id"))
        if not issue_id:
            raise WebhookRejected("issue event without an id")
        actor = id_str(as_dict(payload.get("actor")).get("id"))
        action = payload.get("action")

        if action == "remove" or data.get("trashed") is True or data.get("archivedAt"):
            return self._delivery(delivery_id, issue_id, TriggerKind.REMOVED, actor)

        before = as_dict(payload.get("updatedFrom"))
        handed_now = self.bot_account_id in (id_str(data.get("delegateId")),
                                             id_str(data.get("assigneeId")))
        if action == "create":
            if handed_now:
                return self._delivery(delivery_id, issue_id, TriggerKind.ASSIGNED_TO_BOT, actor)
            if self._label_ids(data):
                return self._delivery(delivery_id, issue_id, TriggerKind.LABELLED, actor)
            if mentions(data.get("description"), self._handle):
                return self._delivery(delivery_id, issue_id, TriggerKind.MENTIONED, actor)
            return None  # an issue nobody handed to us yet
        if action != "update":
            return None

        handed_before = self.bot_account_id in (
            id_str(before.get("delegateId", data.get("delegateId"))),
            id_str(before.get("assigneeId", data.get("assigneeId"))),
        )
        if handed_now and not handed_before:
            return self._delivery(delivery_id, issue_id, TriggerKind.ASSIGNED_TO_BOT, actor)
        if "labelIds" in before:
            previous = {id_str(x) for x in as_list(before.get("labelIds"))}
            if self._label_ids(data) - previous:
                return self._delivery(delivery_id, issue_id, TriggerKind.LABELLED, actor)
        # Anything else (title, description, state, team move that changes the
        # ENG-42 key, unassignment, unlabelling) is a signal to read it again.
        return self._delivery(delivery_id, issue_id, TriggerKind.UPDATED, actor)

    def _label_ids(self, data: dict) -> set[str]:
        """Ids of the trigger label among the issue's labels (empty: not there)."""
        wanted = self._label.casefold()
        found = {id_str(lab.get("id")) for lab in map(as_dict, as_list(data.get("labels")))
                 if str(lab.get("name") or "").casefold() == wanted}
        if self._label in {id_str(x) for x in as_list(data.get("labelIds"))}:
            found.add(self._label)
        return found - {""}

    def _comment_event(self, payload: dict, delivery_id: str) -> Delivery | None:
        data = as_dict(payload.get("data"))
        issue_id = id_str(data.get("issueId")) or id_str(as_dict(data.get("issue")).get("id"))
        if not issue_id:
            return None  # a comment on a project update or a document
        author = id_str(data.get("userId")) or id_str(as_dict(data.get("user")).get("id"))
        actor = id_str(as_dict(payload.get("actor")).get("id")) or author
        own = author in self._self_ids
        if payload.get("action") == "create" and not own and mentions(data.get("body"), self._handle):
            return self._delivery(delivery_id, issue_id, TriggerKind.MENTIONED, actor)
        return self._delivery(delivery_id, issue_id, TriggerKind.UPDATED, actor, also_self=own)

    # ─── API ────────────────────────────────────────────────────────

    def _graphql(self, query: str, variables: dict[str, Any], what: str) -> dict:
        resp = send(self._http, "POST", self._api_url, what,
                    json={"query": query, "variables": variables})
        try:
            body = resp.json()
        except ValueError:
            raise TrackerAPIError(what, resp.status_code) from None
        errors = as_list(as_dict(body).get("errors"))
        data = as_dict(as_dict(body).get("data"))
        if errors:
            codes = {str(as_dict(as_dict(e).get("extensions")).get("code") or "").upper()
                     for e in errors}
            if "RATELIMITED" in codes:
                raise TrackerRateLimited(what, resp.status_code, retry_after=retry_after_of(resp))
            if codes & {"AUTHENTICATION_ERROR", "FORBIDDEN"}:
                raise TrackerAuthError(what, resp.status_code,
                                       kind="forbidden" if "FORBIDDEN" in codes else "auth")
            if not data:
                # Linear answers "Entity not found" with errors and no data.
                raise TrackerIssueGone(what, resp.status_code)
        return data

    def _pages(self, query: str, issue_id: str, field: str, what: str) -> tuple[list[dict], bool]:
        """Every node of ``issue.<field>``; the flag says the cap cut it short."""
        nodes: list[dict] = []
        after: str | None = None
        for _ in range(MAX_PAGES):
            data = self._graphql(query, {"id": issue_id, "after": after}, what)
            issue = data.get("issue")
            if not isinstance(issue, dict):
                raise TrackerIssueGone(what, 200)
            conn = as_dict(issue.get(field))
            nodes.extend(map(as_dict, as_list(conn.get("nodes"))))
            info = as_dict(conn.get("pageInfo"))
            if not info.get("hasNextPage"):
                return nodes, False
            after = info.get("endCursor")
        return nodes, True

    def fetch(self, external_id: str) -> TrackerIssue:
        if not _UUID.match(external_id):
            raise ValueError("a Linear issue is keyed by its id (UUID), not by ENG-42")
        data = self._graphql(_ISSUE_QUERY, {"id": external_id}, "linear issue")
        issue = data.get("issue")
        if not isinstance(issue, dict):
            raise TrackerIssueGone("linear issue", 200)
        comments, _ = self._pages(_COMMENTS_QUERY, external_id, "comments", "linear comments")
        history, cut = self._pages(_HISTORY_QUERY, external_id, "history", "linear history")

        fragments = [self._description(issue, history, history_cut=cut)]
        for c in sorted(comments, key=lambda c: str(c.get("createdAt") or "")):
            user = id_str(as_dict(c.get("user")).get("id"))
            if user and user in self._self_ids:
                continue  # our own status comments and agent activities
            if c.get("externalUser") or c.get("botActor"):
                author = id_str(as_dict(c.get("externalUser")).get("id")) or user
                trust = Trust.EXTERNAL
            else:
                author, trust = user, member_trust(self._is_member, user)
            fragments.append(Fragment(
                kind="comment", author_id=author, trust=trust, text=str(c.get("body") or ""),
                created_at=parse_time(c.get("createdAt")), fragment_id=id_str(c.get("id")),
            ))

        delegate = id_str(as_dict(issue.get("delegate")).get("id"))
        assignee = id_str(as_dict(issue.get("assignee")).get("id"))
        return TrackerIssue(
            source=self.source, site=self.site,
            external_id=id_str(issue.get("id")) or external_id,
            key=str(issue.get("identifier") or ""), url=str(issue.get("url") or ""),
            title=str(issue.get("title") or ""),
            status=str(as_dict(issue.get("state")).get("name") or ""),
            labels=tuple(str(as_dict(n).get("name") or "")
                         for n in as_list(as_dict(issue.get("labels")).get("nodes"))),
            # Who the work is handed to: an agent is the DELEGATE (a person stays
            # the assignee), so the delegate wins when there is one.
            assignee_id=delegate or assignee,
            fragments=tuple(fragments),
            updated_at=parse_time(issue.get("updatedAt")),
            extra={"delegate_id": delegate, "assignee_id": assignee,
                   "team": str(as_dict(issue.get("team")).get("key") or ""),
                   # "completed" or "canceled" when the issue is closed.
                   "state_type": str(as_dict(issue.get("state")).get("type") or ""),
                   "removed": "true" if (issue.get("trashed") is True
                                         or issue.get("archivedAt")) else ""},
        )

    def _description(self, issue: dict, history: list[dict], *, history_cut: bool) -> Fragment:
        authors: list[tuple[str, Trust]] = []
        if issue.get("externalUserCreator") or issue.get("botActor"):
            authors.append((id_str(as_dict(issue.get("externalUserCreator")).get("id")),
                            Trust.EXTERNAL))
        creator = id_str(as_dict(issue.get("creator")).get("id"))
        if creator or not authors:
            authors.append((creator, member_trust(self._is_member, creator)))
        edits = sorted((h for h in history if h.get("updatedDescription")),
                       key=lambda h: str(h.get("createdAt") or ""))
        for h in edits:
            editors = [id_str(as_dict(u).get("id")) for u in as_list(h.get("descriptionUpdatedBy"))]
            editors = [e for e in editors if e] or [id_str(as_dict(h.get("actor")).get("id"))]
            if h.get("botActor"):
                authors.append(("", Trust.EXTERNAL))
            authors.extend((e, member_trust(self._is_member, e)) for e in editors
                           if e not in self._self_ids)
        trust = weakest(t for _, t in authors)
        if history_cut:
            trust = Trust.UNKNOWN  # some edits were not read: cannot vouch for it
        author = next((a for a, _ in reversed(authors) if a), "")
        return Fragment(kind="description", author_id=author, trust=trust,
                        text=str(issue.get("description") or ""))

    def poll(self, since: datetime | None) -> list[str]:
        """Issues delegated or assigned to the app, or carrying the trigger
        label, updated since ``since`` (all of them for None)."""
        handed: list[dict[str, Any]] = [
            {"delegate": {"id": {"eq": self.bot_account_id}}},
            {"assignee": {"id": {"eq": self.bot_account_id}}},
        ]
        if self._label:
            handed.append({"labels": {"some": {"name": {"eqIgnoreCase": self._label}}}})
        flt: dict[str, Any] = {"or": handed}
        if since is not None:
            flt = {"and": [flt, {"updatedAt": {"gte": since.isoformat()}}]}
        ids: list[str] = []
        after: str | None = None
        for _ in range(MAX_PAGES):
            data = self._graphql(_POLL_QUERY, {"filter": flt, "after": after}, "linear poll")
            conn = as_dict(data.get("issues"))
            ids.extend(id_str(as_dict(n).get("id")) for n in as_list(conn.get("nodes")))
            info = as_dict(conn.get("pageInfo"))
            if not info.get("hasNextPage"):
                break
            after = info.get("endCursor")
        return list(dict.fromkeys(i for i in ids if i))

    def comment(self, external_id: str, text: str) -> str:
        with writing_back():
            data = self._graphql(_COMMENT_MUTATION, {"input": {"issueId": external_id,
                                                               "body": text}}, "linear comment")
        result = as_dict(data.get("commentCreate"))
        comment_id = id_str(as_dict(result.get("comment")).get("id"))
        if not result.get("success") or not comment_id:
            raise TrackerAPIError("linear comment", 200)
        return comment_id

    def link(self, external_id: str, url: str, title: str) -> None:
        """An attachment on the issue. Linear keeps one attachment per URL on an
        issue, so linking the same task twice updates it instead of adding one."""
        with writing_back():
            data = self._graphql(_ATTACH_MUTATION,
                                 {"input": {"issueId": external_id, "url": url, "title": title}},
                                 "linear attachment")
        if not as_dict(data.get("attachmentCreate")).get("success"):
            raise TrackerAPIError("linear attachment", 200)


__all__ = ["LINEAR_API_URL", "TIMESTAMP_TOLERANCE_S", "LinearAdapter"]

