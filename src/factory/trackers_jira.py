"""Jira Cloud and Jira Data Center as tracker adapters (design §8, §15.3, §16).

Two adapters, one shape (:class:`src.factory.trackers.TrackerAdapter`):

  ==================  ===============================  ==============================
                      Jira Cloud                       Jira Data Center
  ==================  ===============================  ==============================
  REST                ``/rest/api/3``                  ``/rest/api/2`` (Jira 8.14+)
  credential          bot's classic API token, Basic   bot's personal access token,
                      auth against the site host       ``Authorization: Bearer``
  text                ADF, turned into plain text      wiki markup, kept as text
  person id           ``accountId``                    user ``key`` (``name`` too)
  search              ``/search/jql`` (cursor)         ``/search`` (offset)
  ==================  ===============================  ==============================

Nothing here is mounted: no route, no database write. The pipeline builds an
adapter from the workspace's stored bot credential and calls it.

Webhooks
--------
A webhook is a signal and nothing more (the issue is read again before
anything is decided), but it is still authenticated, because it names an
actor and a trigger. Two ways, chosen when the adapter is built and never
negotiated by the request (a missing signature is a rejection, not a reason
to try something weaker):

* :attr:`WebhookAuth.HMAC` (default). Jira signs the raw body with the secret
  the admin typed when registering the webhook: header ``X-Hub-Signature:
  sha256=<hex HMAC-SHA256 of the body>``. Documented for Jira Cloud admin
  webhooks (https://developer.atlassian.com/cloud/jira/platform/webhooks/,
  "Secure admin webhooks") and for Jira Data Center
  (https://confluence.atlassian.com/adminjiraserver/managing-webhooks-938846912.html,
  11.x pages). Only ``sha256`` is accepted; Atlassian says the method "might"
  change, and an unknown method is rejected rather than guessed at.
* :attr:`WebhookAuth.URL_TOKEN`, for a Data Center version whose webhook form
  has no secret: the admin puts a random token in the webhook URL's query and
  the route that receives the request copies it into the
  :data:`URL_TOKEN_HEADER` pseudo-header (the route must drop any incoming
  header of that name first). Compared in constant time. Weaker than a
  signature (the token travels in the URL and in Jira's webhook settings) and
  said so in the admin's setup text.

Dedup key: ``X-Atlassian-Webhook-Identifier``, which Atlassian documents as
the same across retries (Cloud retries up to five times). Data Center's
documentation names no such header; without it the key is the SHA-256 of the
body, which a redelivery of the same event repeats.

Trust
-----
The adapter is handed the workspace's explicit link table (``members``: a set
of account ids, or a callable) and never looks at ``emailAddress``: Jira Cloud
hides it for most accounts, and an address is a hint, not an identity
(design §15.3). Per fragment:

* a comment is MEMBER only if the person who wrote it AND the person who last
  edited it are both linked members; otherwise it carries the trust and the id
  of the one who is not;
* the description is MEMBER only if everybody who ever wrote it is a linked
  member: whoever created the issue (``creator``; ``reporter`` only when the
  creator is absent, because the reporter is an editable field, not a writer)
  and every editor of the description in the changelog. Its ``author_id`` is
  the last editor (design §15.3) when all of them are members, else the most
  recent one who is not. This is stricter than "last editor" alone on
  purpose: a member fixing a typo in a customer's text must not turn the
  customer's text into the member's. When the changelog could not be read to
  the end, the description cannot be MEMBER;
* a Jira Service Management customer account (``accountType: customer``) is
  EXTERNAL whatever the link table says; no author id at all is UNKNOWN;
* the bot's own comments are dropped (unless somebody else has edited one
  since: then it is that person's text).

Errors
------
The errors every tracker adapter raises (:mod:`src.factory.trackers`), each
with a ``kind`` and a sentence that names the host and the status code, never
the token or the body: 401/403 on a read is ``TrackerAuthError``, and while
writing back (a comment, a remote link) ``WriteBackRejected``, which the
pipeline turns into a notice on the task and an alert to the admin without
stopping the run (design §15.3); 404 is ``TrackerIssueGone``, 429
``TrackerRateLimited`` with ``retry_after``; a timeout, an unreachable or
blocked host is ``TrackerAPIError`` with ``status`` None. ``JiraAdapterError``
is the old name of ``TrackerAPIError`` and still catches all of them.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from src.factory.trackers import (
    Delivery,
    Fragment,
    TrackerAPIError,
    TrackerAuthError,
    TrackerIssue,
    TrackerIssueGone,
    TrackerRateLimited,
    TrackerSource,
    TriggerKind,
    Trust,
    WebhookRejected,
    WriteBackRejected,
)
from src.review.task_context.adf import adf_to_text, clean_text
from src.sync.jira_instance import JiraInstance, UnsafeJiraURL, is_cloud_host

#: Where the receiving route puts the ``?token=`` of a URL-token webhook.
URL_TOKEN_HEADER: Final[str] = "x-celmis-webhook-token"

#: The label that hands an issue to the bot unless the workspace picks another.
DEFAULT_TRIGGER_LABEL: Final[str] = "celmis"

#: A webhook body larger than this is refused before it is parsed.
MAX_WEBHOOK_BYTES: Final[int] = 2 * 1024 * 1024

_ISSUE_ID = re.compile(r"^\d{1,18}$")
_LABEL = re.compile(r"^[A-Za-z0-9_.\-]{1,255}$")
_ACCOUNT = re.compile(r"^[A-Za-z0-9:_.@\-]{1,128}$")
#: Wiki-markup mention: ``[~accountid:557058:abc]`` (Cloud) or ``[~jdoe]`` (DC).
_WIKI_MENTION = re.compile(r"\[~(?:accountid:)?([^\]\s|]{1,128})\]")
#: Wiki-markup characters a status comment escapes on Data Center, so text the
#: bot posts cannot mention anybody, embed an image, open a macro or a table.
_WIKI_SPECIAL = re.compile(r"([\\\[\]{}!|])")

_PAGE = 100
_MAX_PAGES = 10
#: JQL compares dates in the searching user's time zone; when that zone is
#: unknown the window opens this much earlier (the widest UTC offset), so an
#: issue is returned twice rather than missed.
_UNKNOWN_ZONE_MARGIN = timedelta(hours=14)

_ISSUE_FIELDS = (
    "summary", "description", "status", "labels", "assignee", "creator",
    "reporter", "updated", "project", "issuetype",
)


class WebhookAuth(StrEnum):
    HMAC = "hmac"
    URL_TOKEN = "url_token"


#: The name this module used before every adapter shared one set of errors.
#: The same class: ``except JiraAdapterError`` catches every tracker error.
JiraAdapterError = TrackerAPIError


MemberLookup = Callable[[str], bool] | Collection[str]


def _member_check(members: MemberLookup) -> Callable[[str], bool]:
    if callable(members):
        return members
    linked = frozenset(str(m) for m in members)
    return linked.__contains__


def _worst(trusts: Iterable[Trust]) -> Trust:
    seen = set(trusts)
    if Trust.EXTERNAL in seen:
        return Trust.EXTERNAL
    if Trust.UNKNOWN in seen:
        return Trust.UNKNOWN
    return Trust.MEMBER


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


class _JiraAdapter:
    """What Cloud and Data Center share. Not an adapter on its own."""

    source: TrackerSource
    bot_account_id: str
    _api_root: str
    _ua: str = "celmis-factory/1"

    def __init__(
        self,
        instance: JiraInstance,
        *,
        bot_account_id: str,
        webhook_secret: str,
        members: MemberLookup,
        trigger_label: str = DEFAULT_TRIGGER_LABEL,
        webhook_auth: WebhookAuth = WebhookAuth.HMAC,
        timeout: float = 8.0,
        max_text_chars: int = 50_000,
        client: httpx.Client | None = None,
    ) -> None:
        if not _ACCOUNT.match(str(bot_account_id or "")):
            raise ValueError("the bot's Jira account id is missing or malformed")
        if not webhook_secret:
            raise ValueError("a Jira webhook needs a secret: an unauthenticated one is refused")
        if not _LABEL.match(str(trigger_label or "")):
            raise ValueError("the trigger label must be one Jira label (letters, digits, _.-)")
        self.instance = instance
        self.bot_account_id = str(bot_account_id)
        self.trigger_label = str(trigger_label)
        self.webhook_auth = WebhookAuth(webhook_auth)
        self.timeout = timeout
        self.max_text_chars = max_text_chars
        self._secret = str(webhook_secret).encode("utf-8")
        self._is_member = _member_check(members)
        # Built on the first API call, never in verify_webhook: building one
        # resolves and pins the host (src/sync/jira_instance.py).
        self._client = client
        self._owns_client = client is None
        self._zone: ZoneInfo | None = None
        self._zone_known = False

    def __repr__(self) -> str:      # never a token, never a secret
        return f"{type(self).__name__}(host={self.instance.host!r})"

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    # ── per flavour ────────────────────────────────────────────

    @property
    def _bot_ids(self) -> frozenset[str]:
        return frozenset({self.bot_account_id})

    @property
    def _bot_jql_name(self) -> str:
        return self.bot_account_id

    def _user_id(self, user: Any) -> str:
        raise NotImplementedError

    def _auth_headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _text(self, value: Any) -> str:
        raise NotImplementedError

    def _comment_body(self, text: str) -> Any:
        raise NotImplementedError

    def _search(self, jql: str) -> list[str]:
        raise NotImplementedError

    def _more_changelog(self, external_id: str, changelog: dict[str, Any]) -> tuple[list, bool]:
        """Histories beyond what ``expand=changelog`` returned, and whether the
        whole changelog is now known."""
        histories = changelog.get("histories") or []
        total = changelog.get("total")
        complete = not isinstance(total, int) or total <= len(histories)
        return [], complete

    # ── webhook ────────────────────────────────────────────────

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> Delivery | None:
        lowered = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        if len(body) > MAX_WEBHOOK_BYTES:
            raise WebhookRejected("the webhook body is too large")
        self._authenticate(lowered, body)
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise WebhookRejected("the webhook body is not JSON") from None
        if not isinstance(payload, dict):
            raise WebhookRejected("the webhook body is not a JSON object")

        event = str(payload.get("webhookEvent") or "")
        trigger = self._classify(event, payload)
        if trigger is None:
            return None
        issue = payload.get("issue")
        external_id = str(issue.get("id") or "") if isinstance(issue, dict) else ""
        if not _ISSUE_ID.match(external_id):
            raise WebhookRejected("the webhook names no issue id")
        actor = self._actor(payload)
        delivery_id = lowered.get("x-atlassian-webhook-identifier", "").strip()
        if not delivery_id or len(delivery_id) > 200:
            delivery_id = "sha256:" + hashlib.sha256(body).hexdigest()
        return Delivery(
            source=self.source, site=self.instance.host, delivery_id=delivery_id,
            external_id=external_id, trigger=trigger, actor_id=actor,
            is_bot_itself=bool(actor) and actor in self._bot_ids,
        )

    def _authenticate(self, headers: dict[str, str], body: bytes) -> None:
        if self.webhook_auth is WebhookAuth.URL_TOKEN:
            token = headers.get(URL_TOKEN_HEADER, "").encode("utf-8")
            if not token or not hmac.compare_digest(token, self._secret):
                raise WebhookRejected("the webhook token does not match")
            return
        signature = headers.get("x-hub-signature", "").strip()
        method, _, digest = signature.partition("=")
        if not signature:
            raise WebhookRejected("the webhook is not signed")
        if method.lower() != "sha256":
            raise WebhookRejected("the webhook is signed with a method Celmis does not accept")
        expected = hmac.new(self._secret, body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(digest.strip().lower().encode(), expected.encode()):
            raise WebhookRejected("the webhook signature does not match")

    def _classify(self, event: str, payload: dict[str, Any]) -> TriggerKind | None:
        if event == "jira:issue_deleted":
            return TriggerKind.REMOVED
        issue = payload.get("issue") if isinstance(payload.get("issue"), dict) else {}
        fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
        if event == "jira:issue_created":
            if self._user_id(fields.get("assignee")) in self._bot_ids:
                return TriggerKind.ASSIGNED_TO_BOT
            if self.trigger_label in (fields.get("labels") or []):
                return TriggerKind.LABELLED
            return None
        if event == "jira:issue_updated":
            items = (payload.get("changelog") or {}).get("items") or []
            for item in items:
                if (isinstance(item, dict) and _field(item) == "assignee"
                        and str(item.get("to") or "") in self._bot_ids):
                    return TriggerKind.ASSIGNED_TO_BOT
            for item in items:
                if isinstance(item, dict) and _field(item) == "labels":
                    before = set(str(item.get("fromString") or "").split())
                    after = set(str(item.get("toString") or "").split())
                    if self.trigger_label in after - before:
                        return TriggerKind.LABELLED
            if self._mentions_bot(payload.get("comment")):
                return TriggerKind.MENTIONED
            return TriggerKind.UPDATED
        if event in ("comment_created", "comment_updated"):
            if self._mentions_bot(payload.get("comment")):
                return TriggerKind.MENTIONED
            return TriggerKind.UPDATED
        if event == "comment_deleted":
            return TriggerKind.UPDATED
        return None

    def _mentions_bot(self, comment: Any) -> bool:
        if not isinstance(comment, dict):
            return False
        return bool(_mentioned_ids(comment.get("body")) & self._bot_ids)

    def _actor(self, payload: dict[str, Any]) -> str:
        actor = self._user_id(payload.get("user"))
        if actor:
            return actor
        comment = payload.get("comment")
        if isinstance(comment, dict):
            return (self._user_id(comment.get("updateAuthor"))
                    or self._user_id(comment.get("author")))
        return ""

    # ── reads ──────────────────────────────────────────────────

    def fetch(self, external_id: str) -> TrackerIssue:
        _check_id(external_id)
        data = self._call("GET", f"/issue/{external_id}",
                          params={"fields": ",".join(_ISSUE_FIELDS), "expand": "changelog"})
        fields = data.get("fields") if isinstance(data, dict) else None
        if not isinstance(fields, dict) or str(data.get("id") or "") != str(external_id):
            raise TrackerAPIError(f"Jira at {self.instance.host}", 200, sentence=(
                f"Jira at {self.instance.host} returned something unexpected "
                f"for issue {external_id}"))
        key = str(data.get("key") or "")
        fragments: list[Fragment] = []
        description = self._description(external_id, data, fields)
        if description is not None:
            fragments.append(description)
        comments, comments_complete = self._comments(external_id)
        fragments.extend(comments)
        extra = {
            "project": str((fields.get("project") or {}).get("key") or ""),
            "issuetype": str((fields.get("issuetype") or {}).get("name") or ""),
            # "new", "indeterminate" or "done", whatever the workflow names it.
            "status_category": str(((fields.get("status") or {}).get("statusCategory")
                                    or {}).get("key") or ""),
        }
        if not comments_complete:
            extra["comments_truncated"] = "true"
        return TrackerIssue(
            source=self.source, site=self.instance.host, external_id=str(external_id),
            key=key, url=self.instance.browse_url(key) if key else self.instance.base_url,
            title=clean_text(str(fields.get("summary") or "")).strip(),
            status=str((fields.get("status") or {}).get("name") or ""),
            labels=tuple(str(x) for x in fields.get("labels") or []),
            assignee_id=self._user_id(fields.get("assignee")),
            fragments=tuple(fragments),
            updated_at=_parse_time(fields.get("updated")),
            extra=extra,
        )

    def _trust(self, user: Any) -> Trust:
        uid = self._user_id(user)
        if not uid:
            return Trust.UNKNOWN
        if isinstance(user, dict) and str(user.get("accountType") or "") == "customer":
            return Trust.EXTERNAL
        return Trust.MEMBER if self._is_member(uid) else Trust.EXTERNAL

    def _description(
        self, external_id: str, data: dict[str, Any], fields: dict[str, Any],
    ) -> Fragment | None:
        text = self._text(fields.get("description"))
        if not text:
            return None
        changelog = data.get("changelog") if isinstance(data.get("changelog"), dict) else {}
        more, complete = self._more_changelog(external_id, changelog)
        histories = [h for h in [*(changelog.get("histories") or []), *more]
                     if isinstance(h, dict)]
        seen: set[str] = set()
        edits: list[tuple[datetime, Any]] = []
        for h in histories:
            hid = str(h.get("id") or "")
            if hid and hid in seen:
                continue
            seen.add(hid)
            if any(isinstance(i, dict) and _field(i) == "description"
                   for i in h.get("items") or []):
                when = _parse_time(h.get("created")) or datetime.min.replace(tzinfo=UTC)
                edits.append((when, h.get("author")))
        edits.sort(key=lambda e: e[0])
        creator = fields.get("creator") or fields.get("reporter")
        # Oldest first: whoever created the issue, then each editor.
        writers = [creator, *(author for _, author in edits)]
        trusts = [self._trust(w) for w in writers]
        trust = _worst(trusts)
        if trust is Trust.MEMBER:
            author = self._user_id(writers[-1])
            if not complete:      # an editor we could not see may be anybody
                trust = Trust.UNKNOWN
        else:
            author = next(self._user_id(w) for w, t in reversed(list(zip(writers, trusts,
                                                                          strict=True)))
                          if t is trust)
        when = edits[-1][0] if edits else _parse_time(fields.get("created"))
        return Fragment("description", author, trust, text, created_at=when)

    def _comments(self, external_id: str) -> tuple[list[Fragment], bool]:
        out: list[Fragment] = []
        start = 0
        for _ in range(_MAX_PAGES):
            data = self._call("GET", f"/issue/{external_id}/comment",
                              params={"startAt": start, "maxResults": _PAGE,
                                      "orderBy": "created"})
            page = [c for c in (data.get("comments") or []) if isinstance(c, dict)]
            for c in page:
                fragment = self._comment(c)
                if fragment is not None:
                    out.append(fragment)
            start += len(page)
            total = data.get("total")
            if not page or not isinstance(total, int) or start >= total:
                return out, True
        return out, False

    def _comment(self, c: dict[str, Any]) -> Fragment | None:
        author, editor = c.get("author"), c.get("updateAuthor") or c.get("author")
        author_id, editor_id = self._user_id(author), self._user_id(editor)
        if author_id in self._bot_ids and editor_id in self._bot_ids:
            return None
        trusts = [(self._trust(author), author_id), (self._trust(editor), editor_id)]
        trust = _worst(t for t, _ in trusts)
        who = editor_id if trust is Trust.MEMBER else next(
            uid for t, uid in reversed(trusts) if t is trust)
        return Fragment(
            "comment", who, trust, self._text(c.get("body")),
            created_at=_parse_time(c.get("created")), fragment_id=str(c.get("id") or ""),
        )

    def poll(self, since: datetime | None) -> list[str]:
        clause = f'(assignee = "{self._bot_jql_name}" OR labels = "{self.trigger_label}")'
        if since is not None:
            clause += f' AND updated >= "{self._jql_time(since)}"'
        ids = self._search(clause + " ORDER BY updated ASC")
        return list(dict.fromkeys(i for i in ids if _ISSUE_ID.match(i)))

    def _jql_time(self, since: datetime) -> str:
        """JQL reads a date in the searching user's zone, to the minute."""
        moment = since if since.tzinfo else since.replace(tzinfo=UTC)
        zone = self._bot_zone()
        if zone is None:
            local = (moment - _UNKNOWN_ZONE_MARGIN).astimezone(UTC)
        else:
            local = moment.astimezone(zone)
        return local.strftime("%Y/%m/%d %H:%M")

    def _bot_zone(self) -> ZoneInfo | None:
        if not self._zone_known:
            me = self._call("GET", "/myself")
            name = str(me.get("timeZone") or "") if isinstance(me, dict) else ""
            try:
                self._zone = ZoneInfo(name) if name else None
            except (ZoneInfoNotFoundError, ValueError):
                self._zone = None
            self._zone_known = True
        return self._zone

    # ── writes ─────────────────────────────────────────────────

    def comment(self, external_id: str, text: str) -> str:
        _check_id(external_id)
        data = self._call("POST", f"/issue/{external_id}/comment",
                          json={"body": self._comment_body(clean_text(text))}, write=True)
        cid = str(data.get("id") or "") if isinstance(data, dict) else ""
        if not cid:
            raise TrackerAPIError(f"Jira at {self.instance.host}", 200, sentence=(
                f"Jira at {self.instance.host} did not return the comment's id"))
        return cid

    def link(self, external_id: str, url: str, title: str) -> None:
        _check_id(external_id)
        if not re.match(r"^https?://[^\s]+$", str(url)) or len(url) > 2000:
            raise ValueError("a remote link must be one http(s) URL")
        self._call("POST", f"/issue/{external_id}/remotelink", write=True, json={
            # The same task always gets the same globalId, so linking twice
            # updates the link instead of adding a second one.
            "globalId": "celmis:" + hashlib.sha256(url.encode()).hexdigest(),
            "object": {"url": url, "title": clean_text(title).strip()[:255] or "Celmis"},
        })

    # ── transport ──────────────────────────────────────────────

    def _http(self) -> httpx.Client:
        if self._client is None:
            from src.http import build_client

            try:
                self._client = build_client(
                    timeout=self.timeout,
                    headers={"Accept": "application/json", "User-Agent": self._ua},
                    **self.instance.http_kwargs(),
                )
            except UnsafeJiraURL as exc:
                raise TrackerAPIError("Jira", kind="blocked", sentence=f"Jira: {exc}") from None
        return self._client

    def _call(
        self, method: str, path: str, *, params: dict[str, Any] | None = None,
        json: Any = None, write: bool = False,
    ) -> Any:
        from src.security.egress import EgressBlockedError

        host = self.instance.host
        what = f"Jira at {host}"
        client = self._http()
        headers = {"Accept": "application/json", **self._auth_headers()}
        try:
            resp = client.request(method, f"{self._api_root}{path}", params=params,
                                  json=json, headers=headers)
        except EgressBlockedError:
            raise TrackerAPIError(what, kind="blocked", sentence=(
                f"Jira at {host}: outbound connections to this host are "
                "blocked by the server's egress policy")) from None
        except httpx.TimeoutException:
            raise TrackerAPIError(what, kind="timeout", sentence=(
                f"Jira at {host} did not answer within {self.timeout:g} seconds")) from None
        except httpx.HTTPError as exc:
            raise TrackerAPIError(what, kind="unreachable", sentence=(
                f"Jira at {host}: could not connect ({type(exc).__name__})")) from None
        status = resp.status_code
        if 300 <= status < 400:
            raise TrackerAPIError(what, status, sentence=(
                f"Jira at {host} answered a redirect ({status}); redirects are "
                "not followed, check the site URL"))
        if status in (401, 403):
            kind = "auth" if status == 401 else "forbidden"
            sentence = (f"Jira at {host} rejected the bot's token ({status}); it may have "
                        "expired or been revoked" if status == 401 else
                        f"Jira at {host} returned 403: the bot may not do that")
            refused = WriteBackRejected if write else TrackerAuthError
            raise refused(what, status, kind=kind, sentence=sentence)
        if status == 404:
            raise TrackerIssueGone(what, status, sentence=(
                f"Jira at {host} returned 404: the issue is gone, or the bot "
                "cannot see it"))
        if status == 429:
            raise TrackerRateLimited(
                what, status, sentence=f"Jira at {host} is rate limiting requests (429)",
                retry_after=_retry_after(resp.headers.get("Retry-After")))
        if status >= 400:
            raise TrackerAPIError(what, status, sentence=f"Jira at {host} returned {status}")
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            raise TrackerAPIError(what, status, sentence=(
                f"Jira at {host} did not answer like Jira, check the site URL")) from None


class JiraCloudAdapter(_JiraAdapter):
    """Jira Cloud, REST v3, the bot's classic API token over Basic auth."""

    source = TrackerSource.JIRA_CLOUD

    def __init__(self, instance: JiraInstance, *, email: str, api_token: str,
                 **kwargs: Any) -> None:
        if not is_cloud_host(instance.host):
            raise ValueError("Jira Cloud is an *.atlassian.net or *.jira.com site; "
                             "a self-hosted Jira is JiraDCAdapter")
        if not email or not api_token:
            raise ValueError("Jira Cloud needs the bot's e-mail and API token")
        super().__init__(instance, **kwargs)
        self._basic = base64.b64encode(f"{email}:{api_token}".encode()).decode("ascii")
        self._api_root = instance.api_base

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Basic {self._basic}"}

    def _user_id(self, user: Any) -> str:
        return str(user.get("accountId") or "") if isinstance(user, dict) else ""

    def _text(self, value: Any) -> str:
        return adf_to_text(value, max_chars=self.max_text_chars)

    def _comment_body(self, text: str) -> Any:
        paragraphs = [p for p in re.split(r"\n{2,}", text.strip()) if p.strip()] or [""]
        content = []
        for paragraph in paragraphs:
            nodes: list[dict[str, Any]] = []
            for n, line in enumerate(paragraph.split("\n")):
                if n:
                    nodes.append({"type": "hardBreak"})
                if line:
                    nodes.append({"type": "text", "text": line})
            content.append({"type": "paragraph", "content": nodes})
        return {"type": "doc", "version": 1, "content": content}

    def _more_changelog(self, external_id: str, changelog: dict[str, Any]) -> tuple[list, bool]:
        histories = changelog.get("histories") or []
        total = changelog.get("total")
        if not isinstance(total, int) or total <= len(histories):
            return [], True
        more: list = []
        start = 0
        for _ in range(_MAX_PAGES):
            data = self._call("GET", f"/issue/{external_id}/changelog",
                              params={"startAt": start, "maxResults": _PAGE})
            page = [h for h in (data.get("values") or []) if isinstance(h, dict)]
            more.extend(page)
            start += len(page)
            if not page or data.get("isLast", True) or start >= int(data.get("total") or 0):
                return more, True
        return more, False

    def _search(self, jql: str) -> list[str]:
        ids: list[str] = []
        token: str | None = None
        used: set[str] = set()
        for _ in range(_MAX_PAGES):
            params: dict[str, Any] = {"jql": jql, "fields": "id", "maxResults": _PAGE}
            if token:
                params["nextPageToken"] = token
            data = self._call("GET", "/search/jql", params=params)
            ids.extend(str(i.get("id") or "") for i in data.get("issues") or []
                       if isinstance(i, dict))
            token = data.get("nextPageToken")
            # A token seen before would loop on the first page for ever.
            if data.get("isLast", True) or not token or token in used:
                break
            used.add(token)
        return ids


class JiraDCAdapter(_JiraAdapter):
    """Jira Data Center, REST v2, the bot's personal access token as Bearer.

    ``bot_account_id`` is the bot user's ``key``; ``bot_username`` its login
    ``name``, which wiki mentions (``[~name]``), changelogs and JQL use. They
    are the same for users created before Jira 8.
    """

    source = TrackerSource.JIRA_DC
    _ua = "celmis-factory/1 (data-center)"

    def __init__(self, instance: JiraInstance, *, pat: str, bot_username: str = "",
                 **kwargs: Any) -> None:
        if not pat:
            raise ValueError("Jira Data Center needs the bot's personal access token")
        super().__init__(instance, **kwargs)
        name = str(bot_username or self.bot_account_id)
        if not _ACCOUNT.match(name):
            raise ValueError("the bot's Jira username is malformed")
        self.bot_username = name
        self._pat = pat
        self._api_root = f"{instance.base_url}/rest/api/2"

    @property
    def _bot_ids(self) -> frozenset[str]:
        return frozenset({self.bot_account_id, self.bot_username})

    @property
    def _bot_jql_name(self) -> str:
        return self.bot_username

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._pat}"}

    def _user_id(self, user: Any) -> str:
        if not isinstance(user, dict):
            return ""
        return str(user.get("key") or user.get("name") or "")

    def _text(self, value: Any) -> str:
        if value is None:
            return ""
        text = clean_text(value if isinstance(value, str) else str(value)).strip()
        if len(text) > self.max_text_chars:
            text = text[: self.max_text_chars].rstrip() + "\n[… cut]"
        return text

    def _comment_body(self, text: str) -> Any:
        return _WIKI_SPECIAL.sub(r"\\\1", text)

    def _search(self, jql: str) -> list[str]:
        ids: list[str] = []
        start = 0
        for _ in range(_MAX_PAGES):
            data = self._call("GET", "/search", params={
                "jql": jql, "fields": "id", "startAt": start, "maxResults": _PAGE})
            page = [i for i in data.get("issues") or [] if isinstance(i, dict)]
            ids.extend(str(i.get("id") or "") for i in page)
            start += len(page)
            total = data.get("total")
            if not page or not isinstance(total, int) or start >= total:
                break
        return ids


def _field(item: dict[str, Any]) -> str:
    return str(item.get("fieldId") or item.get("field") or "").lower()


def _mentioned_ids(body: Any) -> set[str]:
    """Account ids mentioned in a comment body: wiki markup (webhooks, Data
    Center) or an ADF tree (Cloud REST v3)."""
    if isinstance(body, str):
        return set(_WIKI_MENTION.findall(body))
    found: set[str] = set()
    stack, budget = [body], 5000
    while stack and budget:
        budget -= 1
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("type") == "mention":
                attrs = node.get("attrs") if isinstance(node.get("attrs"), dict) else {}
                if attrs.get("id"):
                    found.add(str(attrs["id"]))
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _check_id(external_id: str) -> None:
    if not _ISSUE_ID.match(str(external_id)):
        raise TrackerIssueGone("Jira", sentence="that is not a Jira issue id")


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        when = _parse_http_date(value)
        return None if when is None else max(0.0, when - time.time())


def _parse_http_date(value: str) -> float | None:
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return None


__all__ = [
    "DEFAULT_TRIGGER_LABEL",
    "URL_TOKEN_HEADER",
    "JiraAdapterError",
    "JiraCloudAdapter",
    "JiraDCAdapter",
    "WebhookAuth",
    "WriteBackRejected",
]
