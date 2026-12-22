"""Every tracker adapter raises the same errors (src/factory/trackers.py), so the
pipeline catches one set of classes whatever the tracker: a rejected write-back
(a notice, the run goes on), a refused token on a read (tell the admin), a gone
issue (cancel), a rate limit (wait ``retry_after``), no answer (``status`` None).
And no error quotes the token or the tracker's answer."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from src.factory import tracker_api, trackers_jira
from src.factory.issues_github import GitHubIssueAdapter
from src.factory.issues_gitlab import GitLabIssueAdapter
from src.factory.linear import LinearAdapter
from src.factory.trackers import (
    TrackerAPIError,
    TrackerAuthError,
    TrackerIssueGone,
    TrackerRateLimited,
    WriteBackRejected,
)
from src.factory.trackers_jira import JiraCloudAdapter, JiraDCAdapter
from tests.factory.jira_fake import BOT, CLOUD, DC, DC_BOT_KEY, DC_BOT_NAME, PAT, SECRET
from tests.factory.jira_fake import TOKEN as JIRA_TOKEN

TOKEN = "tracker-token-not-real-5d2b"
#: What every failing answer says; none of it may reach an error's text.
BODY_MARKER = "body-text-the-error-must-not-quote"

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler, token: str) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler),
                        headers={"Authorization": f"Bearer {token}"})


def _jira_cloud(handler: Handler) -> JiraCloudAdapter:
    return JiraCloudAdapter(CLOUD, email="bot@example.test", api_token=JIRA_TOKEN,
                            bot_account_id=BOT, webhook_secret=SECRET, members=(),
                            client=httpx.Client(transport=httpx.MockTransport(handler)))


def _jira_dc(handler: Handler) -> JiraDCAdapter:
    return JiraDCAdapter(DC, pat=PAT, bot_account_id=DC_BOT_KEY, bot_username=DC_BOT_NAME,
                         webhook_secret=SECRET, members=(),
                         client=httpx.Client(transport=httpx.MockTransport(handler)))


def _linear(handler: Handler) -> LinearAdapter:
    return LinearAdapter(http=_client(handler, TOKEN), webhook_secret="s",
                         bot_account_id="b0700000-0000-4000-8000-000000000001",
                         organization_id="0a6a0000-0000-4000-8000-000000000000")


def _github(handler: Handler) -> GitHubIssueAdapter:
    return GitHubIssueAdapter(http=_client(handler, TOKEN), webhook_secret="s",
                              bot_account_id="9000001", bot_login="celmis-bot")


def _gitlab(handler: Handler) -> GitLabIssueAdapter:
    return GitLabIssueAdapter(http=_client(handler, TOKEN), webhook_secret="s",
                              bot_account_id="4001", bot_username="celmis-bot",
                              api_base="https://gitlab.example.com/api/v4")


#: name → (build the adapter around a transport, an issue id it accepts, its token).
ADAPTERS = {
    "jira_cloud": (_jira_cloud, "10042", JIRA_TOKEN),
    "jira_dc": (_jira_dc, "10042", PAT),
    "linear": (_linear, "1ee70000-0000-4000-8000-000000000042", TOKEN),
    "github": (_github, "700001#17", TOKEN),
    "gitlab": (_gitlab, "55#3", TOKEN),
}

LINK = ("https://celmis.example.test/factory/t/1", "Celmis task")


def _answering(status: int, headers: dict[str, str] | None = None) -> Handler:
    """Every request answered with ``status``, the body quoting the token."""

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers=headers or {}, json={
            "message": f"{BODY_MARKER} {request.headers.get('authorization', '')}",
            "errors": [{"message": BODY_MARKER}], "errorMessages": [BODY_MARKER]})

    return handle


def _timing_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout(f"timed out {BODY_MARKER}", request=request)


def _refusing_connections(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"refused {BODY_MARKER}", request=request)


def _call(adapter, op: str, external_id: str) -> None:
    if op == "fetch":
        adapter.fetch(external_id)
    elif op == "comment":
        adapter.comment(external_id, "Celmis: plan ready")
    else:
        adapter.link(external_id, *LINK)


def _raised(name: str, handler: Handler, op: str) -> TrackerAPIError:
    build, external_id, token = ADAPTERS[name]
    with pytest.raises(TrackerAPIError) as info:
        _call(build(handler), op, external_id)
    error = info.value
    text = f"{error} {error.sentence} {error.what} {error!r} {error.args}"
    assert token not in text and TOKEN not in text and JIRA_TOKEN not in text
    assert BODY_MARKER not in text
    assert len(str(error)) < 200
    return error


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_a_refused_token_on_a_read_is_an_auth_error_not_a_write_back(name, status) -> None:
    error = _raised(name, _answering(status), "fetch")
    assert isinstance(error, TrackerAuthError)
    assert not isinstance(error, WriteBackRejected)
    assert error.status == status
    assert error.kind == ("auth" if status == 401 else "forbidden")


@pytest.mark.parametrize(("op", "status"), [
    ("comment", 401), ("comment", 403), ("link", 401), ("link", 403),
])
@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_a_refused_write_back_is_write_back_rejected(name, op, status) -> None:
    error = _raised(name, _answering(status), op)
    assert isinstance(error, WriteBackRejected)
    assert isinstance(error, TrackerAuthError)  # caught by an admin alert too
    assert error.status == status


@pytest.mark.parametrize("op", ["fetch", "comment"])
@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_a_gone_issue_is_issue_gone(name, op) -> None:
    error = _raised(name, _answering(404), op)
    assert isinstance(error, TrackerIssueGone)
    assert error.status == 404 and error.kind == "not_found"


@pytest.mark.parametrize("op", ["fetch", "comment", "link"])
@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_a_rate_limit_says_how_long_to_wait(name, op) -> None:
    error = _raised(name, _answering(429, {"Retry-After": "30"}), op)
    assert isinstance(error, TrackerRateLimited)
    assert not isinstance(error, TrackerAuthError)
    assert error.retry_after == 30.0 and error.status == 429


@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_any_other_failed_answer_is_an_api_error_with_its_status(name) -> None:
    error = _raised(name, _answering(500), "fetch")
    assert type(error) is TrackerAPIError
    assert error.status == 500 and error.kind == "error"


@pytest.mark.parametrize(("handler", "kind"), [
    (_timing_out, "timeout"), (_refusing_connections, "unreachable"),
])
@pytest.mark.parametrize("op", ["fetch", "comment"])
@pytest.mark.parametrize("name", sorted(ADAPTERS))
def test_no_answer_at_all_is_an_api_error_without_a_status(name, op, handler, kind) -> None:
    error = _raised(name, handler, op)
    assert type(error) is TrackerAPIError
    assert error.status is None and error.kind == kind
    assert error.retry_after is None


def test_linear_refusing_a_write_inside_a_200_is_write_back_rejected() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": None, "errors": [
            {"message": BODY_MARKER, "extensions": {"code": "FORBIDDEN"}}]})

    error = _raised("linear", handle, "comment")
    assert isinstance(error, WriteBackRejected) and error.kind == "forbidden"
    read = _raised("linear", handle, "fetch")
    assert isinstance(read, TrackerAuthError) and not isinstance(read, WriteBackRejected)


def test_one_hierarchy_under_every_name() -> None:
    assert issubclass(WriteBackRejected, TrackerAuthError)
    for cls in (TrackerAuthError, TrackerIssueGone, TrackerRateLimited):
        assert issubclass(cls, TrackerAPIError)
    assert issubclass(TrackerAPIError, RuntimeError)
    # The names the adapters were written against are the same classes.
    assert trackers_jira.WriteBackRejected is WriteBackRejected
    assert trackers_jira.JiraAdapterError is TrackerAPIError
    assert tracker_api.TrackerAPIError is TrackerAPIError
    assert tracker_api.TrackerAuthError is TrackerAuthError
    assert tracker_api.WriteBackRejected is WriteBackRejected


def test_the_old_constructor_still_reads_well() -> None:
    error = TrackerAuthError("github comment", 401)
    assert str(error) == "github comment: HTTP 401"
    assert error.kind == "auth" and error.status == 401 and error.retry_after is None
    assert str(TrackerAPIError("jira", kind="timeout", sentence="Jira did not answer")) \
        == "Jira did not answer"
