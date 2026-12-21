"""What the issue-tracker adapters share: API errors, header lookup, trust.

The contract lives in :mod:`src.factory.trackers`; this module holds the few
pieces every adapter (Linear, GitHub issues, GitLab issues) needs and that are
not part of the contract itself:

  * **API errors** split by what the caller does next: a token that stopped
    working (tell an admin), an issue that is gone (cancel the task), a rate
    limit (wait ``retry_after`` seconds). None of them carries the response
    body: a tracker's error text can quote the request, and the request can
    carry issue text from somebody outside the workspace.
  * **Header lookup** that ignores case, because a webhook's headers reach
    ``verify_webhook`` as a plain dict and HTTP header names are not
    case-sensitive.
  * **The member link**: who counts as a member is an explicit link between a
    Celmis user and a tracker account id, passed in by the caller. Never an
    e-mail address: trackers hide it, and an outsider can set any display e-mail
    they like (design §15.3).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from src.factory.trackers import Trust, WebhookRejected

#: How the caller tells an adapter who is a linked member: a predicate over the
#: tracker's account id, or a plain collection of linked ids.
MemberLink = Callable[[str], bool] | Iterable[str]


class TrackerAPIError(RuntimeError):
    """The tracker's API refused or failed. Never carries the response body."""

    def __init__(self, what: str, status: int, *, retry_after: float | None = None) -> None:
        super().__init__(f"{what}: HTTP {status}")
        self.status = status
        self.retry_after = retry_after


class TrackerAuthError(TrackerAPIError):
    """401/403: the bot's token is wrong, revoked, or lacks a scope.

    Design §15.3: a write-back that fails this way marks the task and notifies
    an admin; it does not stop a run that is already going.
    """


class TrackerIssueGone(TrackerAPIError):
    """404/410, or moved away: the issue as keyed no longer exists here."""


class TrackerRateLimited(TrackerAPIError):
    """429 (or GitHub's 403 with the quota at zero). ``retry_after`` is seconds."""


def as_member_check(link: MemberLink) -> Callable[[str], bool]:
    if callable(link):
        return link
    linked = frozenset(str(x) for x in link)
    return linked.__contains__


def member_trust(is_member: Callable[[str], bool], account_id: str) -> Trust:
    """MEMBER for a linked account, EXTERNAL for any other known one, UNKNOWN
    when the tracker did not say who."""
    if not account_id:
        return Trust.UNKNOWN
    return Trust.MEMBER if is_member(account_id) else Trust.EXTERNAL


_ORDER = {Trust.UNKNOWN: 0, Trust.EXTERNAL: 1, Trust.MEMBER: 2}


def weakest(trusts: Iterable[Trust]) -> Trust:
    """The least trusted of several authors of one fragment (UNKNOWN for none)."""
    found = list(trusts)
    return min(found, key=_ORDER.__getitem__) if found else Trust.UNKNOWN


def header(headers: Mapping[str, str], name: str) -> str:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return str(value)
    return ""


def json_object(body: bytes) -> dict:
    """The webhook body as a JSON object, or WebhookRejected (never echoing it)."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise WebhookRejected("body is not JSON") from None
    if not isinstance(payload, dict):
        raise WebhookRejected("body is not a JSON object")
    return payload


def as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def id_str(value: object) -> str:
    """A tracker id as text: '' for None/missing, no '12.0' for a JSON float."""
    if value is None or value == "":
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def mentions(text: object, handle: str) -> bool:
    """Does ``text`` mention ``@handle`` as a whole word (case-insensitive)?

    Not inside an e-mail address (``x@handle.com``) or a longer handle
    (``@handle-two``), and never for an empty handle.
    """
    if not handle or not isinstance(text, str):
        return False
    pattern = rf"(?<![\w@./-])@{re.escape(handle.lstrip('@'))}(?![\w-])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def markdown_link(title: str, url: str) -> str:
    """``[title](url)`` with the title unable to close the bracket early."""
    safe = title.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    return f"[{safe}]({url})"


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after", "")
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
            except (TypeError, ValueError):
                return None
    reset = resp.headers.get("x-ratelimit-reset", "")
    if reset.isdigit():
        return max(0.0, int(reset) - time.time())
    return None


def raise_for(resp: httpx.Response, what: str) -> None:
    """Map a failed response to the error the caller acts on; return on 2xx."""
    status = resp.status_code
    if 200 <= status < 300:
        return
    if status == 429 or (status == 403 and resp.headers.get("x-ratelimit-remaining") == "0"):
        raise TrackerRateLimited(what, status, retry_after=_retry_after(resp))
    if status in (401, 403):
        raise TrackerAuthError(what, status)
    # 301: GitHub's answer for an issue transferred to another repository. The
    # clients never follow redirects (src/http.py), so it arrives here.
    if status in (301, 404, 410):
        raise TrackerIssueGone(what, status)
    raise TrackerAPIError(what, status, retry_after=_retry_after(resp))


__all__ = [
    "MemberLink",
    "TrackerAPIError",
    "TrackerAuthError",
    "TrackerIssueGone",
    "TrackerRateLimited",
    "as_member_check",
    "header",
    "json_object",
    "markdown_link",
    "member_trust",
    "mentions",
    "parse_time",
    "raise_for",
    "weakest",
]

