"""What a tracker adapter provides (design §8, §15.3, §15.4).

One adapter per source: Jira Cloud, Jira Data Center, Linear, GitHub issues,
GitLab issues. The pipeline never talks to a tracker any other way, so the
rules below hold for all of them:

  * A webhook is a SIGNAL, never the source of truth: the adapter reads the
    issue again through the API before anything is decided, because trackers
    redeliver and reorder.
  * Issues are keyed by their IMMUTABLE id plus the site; `PROJ-123` changes
    when an issue moves between projects and is for display and branch names.
  * Trust is PER FRAGMENT. The description and each comment carry their own
    author; text from anybody who is not a linked member of the workspace is
    marked and does not reach a prompt until a person approves it.
  * The bot's own comments and links are recognised by its account id and
    ignored as input.
  * Every adapter raises the SAME errors, defined here, so the pipeline has one
    set of classes to catch whatever the tracker:

      - :class:`WriteBackRejected` – a 401/403 inside ``comment()`` or
        ``link()``: a notice on the task and an alert to the admin; the run
        goes on (design §15.3);
      - :class:`TrackerAuthError` – a 401/403 on a read: tell the admin;
      - :class:`TrackerIssueGone` – 404/410, or moved away: cancel the task;
      - :class:`TrackerRateLimited` – 429: wait ``retry_after`` seconds;
      - :class:`TrackerAPIError` – anything else, the base of all of them;
        ``status`` is None when no answer came (timeout, unreachable, blocked).

    ``WriteBackRejected`` is a ``TrackerAuthError`` and all of them are
    ``TrackerAPIError``s, so catch the narrowest first. No error carries the
    response body or the token. A webhook that does not check out is
    :class:`WebhookRejected`, which is not an API error: no call was made.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, runtime_checkable


class TrackerSource(StrEnum):
    JIRA_CLOUD = "jira_cloud"
    JIRA_DC = "jira_dc"
    LINEAR = "linear"
    GITHUB_ISSUE = "github_issue"
    GITLAB_ISSUE = "gitlab_issue"
    #: Created by hand in Celmis, or from an alert.
    MANUAL = "manual"
    ALERT = "alert"


class Trust(StrEnum):
    #: Written by a person linked to a member of the workspace.
    MEMBER = "member"
    #: Written by somebody the tracker knows but the workspace does not
    #: (a customer on a service desk, a collaborator from outside).
    EXTERNAL = "external"
    #: The tracker did not say who (hidden e-mail, deleted account).
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Fragment:
    kind: str                 # "description" | "comment"
    author_id: str            # the tracker's account id; "" when unknown
    trust: Trust
    text: str
    created_at: datetime | None = None
    #: The tracker's id for a comment; "" for the description.
    fragment_id: str = ""

    def content_hash(self) -> str:
        """What an approval of this fragment pins: its kind, id, author and
        text. An edit after the approval changes it, and the edited text is
        held back again until a person looks at it."""
        raw = json.dumps([self.kind, self.fragment_id, self.author_id, self.text],
                         ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


#: fragment id → content hash at the approval.
Approved = Mapping[str, str]
_NONE: Approved = MappingProxyType({})


@dataclass(frozen=True)
class TrackerIssue:
    source: TrackerSource
    site: str                 # host, or the GitHub/GitLab project path
    external_id: str          # immutable
    key: str                  # display: PROJ-123, ENG-42, #17
    url: str
    title: str
    status: str
    labels: tuple[str, ...] = ()
    assignee_id: str = ""
    fragments: tuple[Fragment, ...] = ()
    updated_at: datetime | None = None
    extra: dict[str, str] = field(default_factory=dict)

    def snapshot_hash(self) -> str:
        """What a plan approval pins (design §15.3): the title and every
        fragment's author and text. If any of them changes after the plan was
        approved, the plan goes back for approval before anything is built."""
        payload = {
            "title": self.title,
            "fragments": [
                {"kind": f.kind, "id": f.fragment_id, "author": f.author_id, "text": f.text}
                for f in self.fragments
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def prompt_fragments(self, approved: Approved = _NONE) -> tuple[Fragment, ...]:
        """The fragments an agent may read: members' own, plus any other a
        person approved, AS IT WAS when they approved it. ``approved`` maps a
        fragment id ("" for the description) to its :meth:`Fragment.content_hash`
        at the approval (FactoryTask.approved_fragments)."""
        return tuple(f for f in self.fragments if _readable(f, approved))

    def held_back(self, approved: Approved = _NONE) -> tuple[Fragment, ...]:
        """The fragments a person has to look at before the agent may."""
        return tuple(f for f in self.fragments if not _readable(f, approved))


def _readable(fragment: Fragment, approved: Approved) -> bool:
    if fragment.trust is Trust.MEMBER:
        return True
    pinned = approved.get(fragment.fragment_id)
    return pinned is not None and pinned == fragment.content_hash()


class TriggerKind(StrEnum):
    ASSIGNED_TO_BOT = "assigned_to_bot"
    LABELLED = "labelled"
    MENTIONED = "mentioned"
    #: Linear's agent session (design §15.4).
    AGENT_SESSION = "agent_session"
    UPDATED = "updated"
    REMOVED = "removed"


@dataclass(frozen=True)
class Delivery:
    """A verified webhook, reduced to what it signals. Never acted on as is."""

    source: TrackerSource
    site: str
    delivery_id: str          # dedup key, stored in tracker_deliveries
    external_id: str
    trigger: TriggerKind
    #: Who caused the event, as the tracker names them. A run starts only when
    #: this is a linked member with the role to start runs (design §15.3).
    actor_id: str = ""
    is_bot_itself: bool = False


class WebhookRejected(ValueError):
    """Signature, timestamp or shape did not check out. The body is never echoed."""


# ─── API errors: the same classes from every adapter ───────────────────
#
# Split by what the pipeline does next, never by tracker. None of them carries
# the response body or the token: a tracker's error text can quote the request,
# and the request can carry issue text from somebody outside the workspace.


class TrackerAPIError(RuntimeError):
    """The tracker could not be read or written.

    ``status`` is the HTTP status, or None when no answer came (timeout,
    unreachable, blocked by the egress policy). ``kind`` says it in a word
    (``auth``, ``forbidden``, ``not_found``, ``rate_limited``, ``timeout``,
    ``unreachable``, ``blocked``, ``error``). ``str()`` is a sentence safe to
    show an admin: what was called, the host and the status at most.
    """

    default_kind = "error"

    def __init__(self, what: str, status: int | None = None, *,
                 retry_after: float | None = None, kind: str = "", sentence: str = "") -> None:
        self.what = what
        self.status = status
        #: Seconds the tracker asked to wait, when it said.
        self.retry_after = retry_after
        self.kind = kind or self.default_kind
        self.sentence = sentence or (what if status is None else f"{what}: HTTP {status}")
        super().__init__(self.sentence)

    def __str__(self) -> str:
        return self.sentence


class TrackerAuthError(TrackerAPIError):
    """401/403 on a read: the bot's token is wrong, revoked, or lacks a scope.
    Tell an admin; the task cannot go on until the token is fixed."""

    default_kind = "auth"


class WriteBackRejected(TrackerAuthError):
    """401/403 while writing back (:meth:`TrackerAdapter.comment`,
    :meth:`TrackerAdapter.link`). Design §15.3: the task gets a "write-back
    failed" notice and the admin an alert; a run that is going goes on."""


class TrackerIssueGone(TrackerAPIError):
    """404/410, or moved away: the issue as keyed no longer exists here. Cancel."""

    default_kind = "not_found"


class TrackerRateLimited(TrackerAPIError):
    """429 (or GitHub's 403 with the quota at zero). Wait ``retry_after``
    seconds (None: the tracker did not say) and try again."""

    default_kind = "rate_limited"


@runtime_checkable
class TrackerAdapter(Protocol):
    source: TrackerSource
    #: The bot's own account id on this tracker, for ignoring its own events.
    bot_account_id: str

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> Delivery | None:
        """A verified delivery, None for an event the factory does not use, or
        WebhookRejected. Must not call the tracker: it answers within seconds."""
        ...

    def fetch(self, external_id: str) -> TrackerIssue:
        """The issue as it is NOW, with fragments and their trust."""
        ...

    def poll(self, since: datetime | None) -> list[str]:
        """External ids of issues handed to the bot since ``since``: the path
        for an instance with no public webhook address, and the main path of
        the demo stand."""
        ...

    def comment(self, external_id: str, text: str) -> str:
        """Post a status comment as the bot; returns the comment id."""
        ...

    def link(self, external_id: str, url: str, title: str) -> None:
        """Attach a link back to the task in Celmis (Jira remote link, Linear attachment)."""
        ...


__all__ = [
    "Approved",
    "Delivery",
    "Fragment",
    "TrackerAPIError",
    "TrackerAdapter",
    "TrackerAuthError",
    "TrackerIssue",
    "TrackerIssueGone",
    "TrackerRateLimited",
    "TrackerSource",
    "TriggerKind",
    "Trust",
    "WebhookRejected",
    "WriteBackRejected",
]
