# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A workspace's tracker connections for the factory (design §8.1–8.3, §9.2, §15.3–15.4).

One connection per workspace and tracker: Jira Cloud, Jira Data Center,
Linear, GitHub issues, GitLab issues. It says which account is the bot, which
label hands an issue over, where the tracker's tasks are built (for Jira and
Linear; an issue on GitHub or GitLab is built in its own repository), and
whether the tracker is polled.

Where the secrets live (design §8.1, §9.2): in the API process only, in the
existing encrypted credential store (src/credentials), in the workspace's own
slot, as the read-only Jira integration keeps its token (docs/JIRA.md). Never
in a runner, a sandbox or a response. Nothing here returns a secret except
:func:`secrets_of`, which the adapters' construction alone calls.

GitHub and GitLab issues use what the workspace already has: its git token
(the factory's write-back on GitHub/GitLab is a comment by that account) and
the existing webhook receiver's secret (src/review/webhook.py). Their
connection holds no secret of its own.

A tracker's site and its token change together: saving another site needs the
token again, so a stored token is never re-pointed at another host.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.factory.trackers import TrackerSource

#: The credential store's provider name of a connection: never one of the
#: Connections page's providers, so neither lists nor resolves the other's.
PROVIDER_PREFIX = "factory_tracker:"
LABEL = "default"

SOURCES: tuple[str, ...] = (
    TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value, TrackerSource.LINEAR.value,
    TrackerSource.GITHUB_ISSUE.value, TrackerSource.GITLAB_ISSUE.value,
)
#: The trackers whose secrets the connection holds (the others use the
#: workspace's git token and the review webhook's secret).
OWN_SECRETS = frozenset({TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value,
                         TrackerSource.LINEAR.value})

_LABEL = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_ACCOUNT = re.compile(r"^[A-Za-z0-9:_.@\-]{1,128}$")
_NAME = re.compile(r"^[A-Za-z0-9_.\-]{0,64}$")

MIN_POLL_MINUTES, MAX_POLL_MINUTES = 1, 1440


class ConnectionError_(ValueError):  # noqa: N801 — not the builtin ConnectionError
    """A connection that cannot be saved as given: the sentence says why."""


@dataclass(frozen=True)
class Connection:
    workspace_id: str
    source: str
    #: The tracker's site as deliveries name it: the Jira host, the Linear
    #: organization id, ``github.com``, the GitLab host.
    site: str
    #: The Jira site's root URL; empty for the others.
    base_url: str
    bot_account_id: str
    #: GitHub login, GitLab or Jira DC username, Linear @-handle.
    bot_name: str
    #: The Jira Cloud bot's e-mail, for its API token.
    email: str
    trigger_label: str
    #: Where a Jira or Linear task is built. Ignored for GitHub and GitLab.
    repo_slugs: tuple[str, ...]
    poll_minutes: int
    has_token: bool
    has_webhook_secret: bool
    updated_by: str
    updated_at: str

    def public(self) -> dict[str, Any]:
        """What a response may carry: no secret, only whether there is one."""
        return {
            "source": self.source, "site": self.site, "base_url": self.base_url,
            "bot_account_id": self.bot_account_id, "bot_name": self.bot_name,
            "email": self.email, "trigger_label": self.trigger_label,
            "repo_slugs": list(self.repo_slugs), "poll_minutes": self.poll_minutes,
            "has_token": self.has_token, "has_webhook_secret": self.has_webhook_secret,
            "updated_by": self.updated_by, "updated_at": self.updated_at,
            "webhook_path": webhook_path(self.source, self.workspace_id),
        }


def webhook_path(source: str, workspace_id: str) -> str:
    """Where the tracker delivers. GitHub and GitLab use the review receiver."""
    if source == TrackerSource.GITHUB_ISSUE.value:
        return f"/webhook/github/{workspace_id}"
    if source == TrackerSource.GITLAB_ISSUE.value:
        return f"/webhook/gitlab/{workspace_id}"
    return f"/webhook/factory/{source}/{workspace_id}"


def _store():  # noqa: ANN202
    from src.credentials import get_credential_store

    return get_credential_store()


def _slot(workspace_id: str) -> str:
    from src.credentials import git_workspace_slot

    return git_workspace_slot(workspace_id)


def _provider(source: str) -> str:
    return PROVIDER_PREFIX + source


def _from_row(workspace_id: str, source: str, meta: dict[str, Any], updated_at: str) -> Connection:
    return Connection(
        workspace_id=workspace_id, source=source, site=str(meta.get("site") or ""),
        base_url=str(meta.get("base_url") or ""),
        bot_account_id=str(meta.get("bot_account_id") or ""),
        bot_name=str(meta.get("bot_name") or ""), email=str(meta.get("email") or ""),
        trigger_label=str(meta.get("trigger_label") or "celmis"),
        repo_slugs=tuple(str(s) for s in meta.get("repo_slugs") or ()),
        poll_minutes=int(meta.get("poll_minutes") or 0),
        has_token=bool(meta.get("has_token")),
        has_webhook_secret=bool(meta.get("has_webhook_secret")),
        updated_by=str(meta.get("updated_by") or ""), updated_at=str(updated_at or ""),
    )


def load(workspace_id: str, source: str) -> Connection | None:
    if source not in SOURCES:
        return None
    for row in _store().list(user_id=_slot(workspace_id), provider=_provider(source)):
        if row.get("account_label") == LABEL:
            return _from_row(workspace_id, source, dict(row.get("metadata") or {}),
                             str(row.get("updated_at") or ""))
    return None


def list_for(workspace_id: str) -> list[Connection]:
    return [c for c in (load(workspace_id, s) for s in SOURCES) if c is not None]


def every_polled() -> list[Connection]:
    """Every workspace's connection that asks to be polled."""
    out: list[Connection] = []
    prefix = _slot("")
    for source in SOURCES:
        for slot in _store().slots_with(provider=_provider(source), account_label=LABEL):
            if not slot.startswith(prefix):
                continue
            found = load(slot[len(prefix):], source)
            if found is not None and found.poll_minutes > 0:
                out.append(found)
    return out


def secrets_of(connection: Connection) -> dict[str, str]:
    """``{"token": …, "webhook_secret": …}`` for building the adapter. Never
    for a response or a log."""
    row = _store().load(_provider(connection.source), user_id=_slot(connection.workspace_id),
                        account_label=LABEL, update_last_used=False)
    if row is None:
        return {}
    try:
        data = json.loads(row.secret or "{}")
    except ValueError:
        return {}
    return {k: str(v) for k, v in data.items() if isinstance(v, str)} \
        if isinstance(data, dict) else {}


def _clean(value: object, pattern: re.Pattern, what: str, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ConnectionError_(f"{what} is needed")
    if text and not pattern.match(text):
        raise ConnectionError_(f"{what} is not valid")
    return text


def _site_of(workspace_id: str, source: str, given: dict[str, Any]) -> tuple[str, str]:
    """(site, base_url) as deliveries will name them."""
    if source in (TrackerSource.JIRA_CLOUD.value, TrackerSource.JIRA_DC.value):
        from src.sync.jira_instance import is_cloud_host, validate_base_url

        try:
            instance = validate_base_url(given.get("base_url"))
        except Exception as exc:  # noqa: BLE001 — the reason is the module's sentence
            raise ConnectionError_(f"the Jira site is not accepted: {exc}") from None
        if (source == TrackerSource.JIRA_CLOUD.value) != is_cloud_host(instance.host):
            raise ConnectionError_("Jira Cloud is an *.atlassian.net site; a self-hosted "
                                   "Jira is Jira Data Center")
        return instance.host, instance.base_url
    if source == TrackerSource.LINEAR.value:
        org = _clean(given.get("site"), _ACCOUNT, "the Linear organization id", required=True)
        return org, ""
    if source == TrackerSource.GITHUB_ISSUE.value:
        return "github.com", ""
    from src.credentials import resolve_git_credential
    from src.sync.gitlab_instance import instance_for_credential

    credential = resolve_git_credential("gitlab", workspace_id=workspace_id)
    if credential is None:
        raise ConnectionError_("the workspace has no GitLab connection to read issues with")
    return instance_for_credential(credential).host, ""


def save(workspace_id: str, source: str, given: dict[str, Any], *, by: str) -> Connection:
    """Create or replace the workspace's connection to ``source``.

    ``given`` carries the settings, and ``token`` / ``webhook_secret`` when
    they are set or changed; left out, the stored ones are kept, unless the
    site changes, which needs the token again."""
    if source not in SOURCES:
        raise ConnectionError_("no such tracker")
    site, base_url = _site_of(workspace_id, source, given)
    previous = load(workspace_id, source)
    kept = secrets_of(previous) if previous is not None else {}
    token = str(given.get("token") or "").strip()
    webhook_secret = str(given.get("webhook_secret") or "").strip()
    if source in OWN_SECRETS:
        if previous is not None and previous.site != site and not token:
            raise ConnectionError_("another site needs its token again")
        token = token or kept.get("token", "")
        webhook_secret = webhook_secret or kept.get("webhook_secret", "")
        if not token:
            raise ConnectionError_("the bot's token is needed")
    else:
        token, webhook_secret = "", ""
    email = ""
    if source == TrackerSource.JIRA_CLOUD.value:
        email = str(given.get("email") or "").strip()
        if not email or "@" not in email or len(email) > 254:
            raise ConnectionError_("Jira Cloud needs the bot's e-mail")
    try:
        poll = int(given.get("poll_minutes") or 0)
    except (TypeError, ValueError):
        raise ConnectionError_("the polling interval is not a number") from None
    if poll and not MIN_POLL_MINUTES <= poll <= MAX_POLL_MINUTES:
        raise ConnectionError_(f"poll every {MIN_POLL_MINUTES} to {MAX_POLL_MINUTES} minutes, "
                               f"or 0 for never")
    slugs = sorted({str(s).strip() for s in given.get("repo_slugs") or () if str(s).strip()})
    if source in (TrackerSource.GITHUB_ISSUE.value, TrackerSource.GITLAB_ISSUE.value):
        slugs = []
    meta = {
        "site": site, "base_url": base_url,
        "bot_account_id": _clean(given.get("bot_account_id"), _ACCOUNT,
                                 "the bot's account id", required=True),
        "bot_name": _clean(given.get("bot_name"), _NAME, "the bot's name"),
        "email": email,
        "trigger_label": _clean(given.get("trigger_label") or "celmis", _LABEL,
                                "the trigger label"),
        "repo_slugs": slugs, "poll_minutes": poll,
        "has_token": bool(token), "has_webhook_secret": bool(webhook_secret),
        "updated_by": by, "updated_at": datetime.now(UTC).isoformat(),
    }
    secret = json.dumps({"token": token, "webhook_secret": webhook_secret})
    _store().save(_provider(source), secret, metadata=meta, user_id=_slot(workspace_id),
                  account_label=LABEL)
    found = load(workspace_id, source)
    assert found is not None
    return found


def delete(workspace_id: str, source: str) -> bool:
    if source not in SOURCES:
        return False
    return bool(_store().delete(_provider(source), user_id=_slot(workspace_id),
                                account_label=LABEL))


# ─── the adapter for a connection ────────────────────────────────────


def adapter_for(connection: Connection, session, *, webhook_secret: str = "",  # noqa: ANN001
                http: Any = None) -> Any:
    """The tracker adapter for ``connection``: its bot, its label, the
    workspace's linked members as the trusted authors, and its token.
    ``webhook_secret`` is the review receiver's for GitHub and GitLab.
    ``http`` replaces the client (tests)."""
    from src.factory import tracker_links

    members = tracker_links.linked_accounts(session, connection.workspace_id,
                                            connection.source, connection.site)
    source = connection.source
    if source in (TrackerSource.GITHUB_ISSUE.value, TrackerSource.GITLAB_ISSUE.value):
        from src.factory.issues_github import GitHubIssueAdapter
        from src.factory.issues_gitlab import GitLabIssueAdapter

        if source == TrackerSource.GITHUB_ISSUE.value:
            kwargs = dict(webhook_secret=webhook_secret, bot_account_id=connection.bot_account_id,
                          bot_login=connection.bot_name, is_member=members,
                          trigger_label=connection.trigger_label)
            if http is not None:
                return GitHubIssueAdapter(http=http, **kwargs)
            from src.review.providers.base import get_provider_for

            provider = get_provider_for("github", workspace_id=connection.workspace_id)
            return GitHubIssueAdapter.for_provider(provider, **kwargs)
        kwargs = dict(webhook_secret=webhook_secret, bot_account_id=connection.bot_account_id,
                      bot_username=connection.bot_name, is_member=members,
                      trigger_label=connection.trigger_label, site=connection.site)
        if http is not None:
            return GitLabIssueAdapter(http=http, api_base=f"https://{connection.site}/api/v4",
                                      **kwargs)
        from src.review.providers.base import get_provider_for

        provider = get_provider_for("gitlab", workspace_id=connection.workspace_id)
        return GitLabIssueAdapter.for_provider(provider, **kwargs)

    secrets = secrets_of(connection)
    if source == TrackerSource.LINEAR.value:
        from src.factory.linear import LinearAdapter

        kwargs = dict(webhook_secret=secrets.get("webhook_secret", ""),
                      bot_account_id=connection.bot_account_id,
                      organization_id=connection.site, is_member=members,
                      trigger_label=connection.trigger_label,
                      mention_handle=connection.bot_name)
        if http is not None:
            return LinearAdapter(http=http, **kwargs)
        return LinearAdapter.from_token(secrets.get("token", ""), **kwargs)

    from src.factory.trackers_jira import JiraCloudAdapter, JiraDCAdapter
    from src.sync.jira_instance import instance_of

    instance = instance_of(connection.base_url)
    common = dict(bot_account_id=connection.bot_account_id,
                  webhook_secret=secrets.get("webhook_secret", ""), members=members,
                  trigger_label=connection.trigger_label, client=http)
    if source == TrackerSource.JIRA_CLOUD.value:
        return JiraCloudAdapter(instance, email=connection.email,
                                api_token=secrets.get("token", ""), **common)
    return JiraDCAdapter(instance, pat=secrets.get("token", ""),
                         bot_username=connection.bot_name, **common)


__all__ = ["OWN_SECRETS", "SOURCES", "Connection", "ConnectionError_", "adapter_for",
           "delete", "every_polled", "list_for", "load", "save", "secrets_of",
           "webhook_path"]
