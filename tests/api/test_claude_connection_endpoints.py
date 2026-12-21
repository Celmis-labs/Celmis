"""The Claude connection endpoints tell the operator the truth.

    PUT  /api/claude/connection       — refuses what Anthropic refuses, and
                                        says so in Anthropic's words
    POST /api/claude/test-connection  — re-checks a saved token without a
                                        re-paste, and writes the answer back
    GET  /api/claude/connection       — presence and validity, separately

The route functions are called directly (no TestClient) so the dependency
values are explicit: these tests are about what the handlers decide, and the
auth wiring has its own suite.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException

from src.agent import connection as conn
from src.api.routers import claude_code as routes

TOKEN = "sk-ant-oat01-fake-token-for-tests-0000000000"
#: What a shared slot may hold: a Console key, whose usage bills to its
#: owner. A subscription token there would spend one person's plan on
#: everybody else, which `save_token` now refuses.
API_KEY = "sk-ant-api03-fake-key-for-tests-000000000000"
WS = "ws-1"
_ADMIN = SimpleNamespace(id="u-admin", email="admin@test", is_admin=True)
_MEMBER = SimpleNamespace(id="u-dev", email="dev@test", is_admin=False)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeClient:
    def __init__(self, responder):
        self._responder = responder
        self.calls: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, *, headers):
        # The API-key probe is a GET against the model list.
        self.calls.append({"url": url, "headers": headers, "method": "GET"})
        return self._responder()

    def post(self, url, *, headers, json):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self._responder()


class _FakeStore:
    def __init__(self):
        self.rows: dict[tuple[str, str, str], SimpleNamespace] = {}

    def save(self, *, provider, secret, metadata=None, user_id="", account_label="default"):
        self.rows[(provider, user_id, account_label)] = SimpleNamespace(
            secret=secret, metadata=dict(metadata or {}),
        )

    def load(self, *, provider, user_id="", account_label="default"):
        return self.rows.get((provider, user_id, account_label))

    def delete(self, *, provider, user_id="", account_label="default"):
        return self.rows.pop((provider, user_id, account_label), None) is not None


@pytest.fixture
def store():
    fake = _FakeStore()
    with patch("src.credentials.get_credential_store", return_value=fake):
        yield fake


def _transport(*responses):
    queue = list(responses)

    def responder():
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, BaseException):
            raise item
        return item

    client = _FakeClient(responder)
    return patch.object(conn, "_probe_client", lambda: client), client


def _accepted():
    return _FakeResponse(200, {"id": "msg_1", "content": []})


def _refused():
    return _FakeResponse(401, {"type": "error", "error": {
        "type": "authentication_error", "message": "OAuth token has been revoked"}})


def _save(user=_MEMBER, scope="personal", token=None, acknowledge=True):
    return routes.save_connection(
        routes.ConnectionIn(
            token=token or (API_KEY if scope == "workspace" else TOKEN),
            scope=scope,
            acknowledge_subscription_terms=acknowledge,
        ),
        user=user, workspace_id=WS)


def _test_connection(user=_MEMBER, scope="personal"):
    return routes.test_connection(
        routes.ConnectionTestIn(scope=scope), user=user, workspace_id=WS)


def _age_last_check(store, slot, *, seconds):
    meta = store.rows[(conn.PROVIDER, slot, "default")].metadata
    meta["verify_checked_at"] = (
        datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


# ─── PUT /api/claude/connection ──────────────────────────────────────


def test_saving_a_token_anthropic_refuses_is_a_400_in_anthropics_words(store):
    """Not a generic "could not save". The operator needs to know whether to
    re-mint the token or to go and pay a bill, and only the provider knows."""
    patcher, _ = _transport(_refused())
    with patcher, pytest.raises(HTTPException) as exc:
        _save()

    assert exc.value.status_code == 400
    assert "revoked" in exc.value.detail
    assert store.rows == {}


def test_saving_a_token_anthropic_accepts_returns_it_verified(store):
    patcher, _ = _transport(_accepted())
    with patcher:
        out = _save()

    assert out.personal is True
    assert out.personal_state == conn.STATE_VERIFIED
    assert out.personal_verified_at
    assert out.personal_reason is None


def test_a_save_that_could_not_be_checked_comes_back_labelled_unverified(store):
    """The response is not an error — the token is saved — but the page must
    not draw it the way it draws a checked one."""
    patcher, _ = _transport(httpx.ReadTimeout("timed out"))
    with patcher:
        out = _save()

    assert out.personal is True
    assert out.personal_state == conn.STATE_UNREACHABLE
    assert "could not reach Anthropic" in out.personal_reason


def test_a_bad_paste_is_still_refused_without_a_round_trip(store):
    patcher, client = _transport(_accepted())
    with patcher, pytest.raises(HTTPException) as exc:
        routes.save_connection(
            routes.ConnectionIn(token="not-a-claude-token-at-all"),
            user=_MEMBER, workspace_id=WS)

    assert exc.value.status_code == 400
    assert "setup-token" in exc.value.detail
    assert client.calls == []


# ─── POST /api/claude/test-connection ────────────────────────────────


def test_the_test_endpoint_rechecks_and_updates_the_stored_record(store):
    """The whole point of the button: the token was fine on Tuesday and the
    subscription was cancelled on Wednesday. Pressing it must move the row,
    not just report."""
    patcher, _ = _transport(_accepted())
    with patcher:
        _save()
    _age_last_check(store, _MEMBER.id, seconds=conn.VERIFY_CACHE_SECONDS + 60)

    patcher, _ = _transport(_refused())
    with patcher:
        out = _test_connection()

    assert out.ok is False
    assert "revoked" in out.detail
    assert out.cached is False
    after = routes.connection_status(user=_MEMBER, workspace_id=WS)
    assert after.personal_state == conn.STATE_FAILED
    assert "revoked" in after.personal_reason


def test_the_test_endpoint_is_rate_limited_by_the_stored_answer(store):
    """A page that polls it, or a person who clicks it six times, must not be
    six requests against somebody's subscription."""
    patcher, client = _transport(_accepted())
    with patcher:
        _save()
        outs = [_test_connection() for _ in range(4)]

    assert len(client.calls) == 1
    assert all(o.ok and o.cached for o in outs)


def test_testing_an_empty_slot_answers_instead_of_erroring(store):
    patcher, client = _transport(_accepted())
    with patcher:
        out = _test_connection()

    assert out.ok is False
    assert "No token saved" in out.detail
    assert client.calls == []


def test_a_member_may_not_test_the_shared_workspace_token(store):
    """Same gate as saving and disconnecting it: the shared slot is the
    admin's, and a probe spends the admin's quota."""
    gate = patch.object(routes, "_require_workspace_admin",
                        side_effect=HTTPException(status_code=403, detail="nope"))
    with gate, pytest.raises(HTTPException) as exc:
        _test_connection(user=_MEMBER, scope="workspace")
    assert exc.value.status_code == 403


def test_an_admin_tests_the_shared_slot_and_gets_its_own_answer(store):
    patcher, _ = _transport(_accepted())
    with patcher:
        _save(user=_ADMIN, scope="workspace")
    _age_last_check(store, conn._ws_slot(WS), seconds=conn.VERIFY_CACHE_SECONDS + 60)

    patcher, _ = _transport(_refused())
    with patcher:
        out = _test_connection(user=_ADMIN, scope="workspace")

    assert (out.ok, out.scope) == (False, "workspace")
    after = routes.connection_status(user=_ADMIN, workspace_id=WS)
    assert after.workspace_state == conn.STATE_FAILED
    assert after.personal_state == conn.STATE_ABSENT


# ─── GET /api/claude/connection ──────────────────────────────────────


def test_the_status_route_never_carries_the_token(store):
    patcher, _ = _transport(_accepted())
    with patcher:
        _save()
    assert TOKEN not in routes.connection_status(
        user=_MEMBER, workspace_id=WS).model_dump_json()


def test_the_api_refuses_to_share_a_subscription_with_a_workspace(store):
    """The rule at the surface a person actually touches.

    Anthropic's terms: "Customers may not pay for, resell, or intermediate
    Claude usage on their end users' behalf. Each end user must authenticate
    with their own... credentials." Sharing one subscription across a
    workspace is that, exactly. An API key in the same slot is fine and is
    what the endpoint asks for instead.
    """
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as caught:
        _save(user=_ADMIN, scope="workspace", token=TOKEN)
    assert caught.value.status_code == 400
    assert "one person" in str(caught.value.detail)
    assert not store.rows, "refused and stored anyway"


def test_our_own_refusal_is_not_blamed_on_anthropic(store):
    """Who said no is part of the answer.

    Every TokenRejected used to reach the caller as "Anthropic rejected that
    token: …". For a rule of ours — a shared slot may not hold a subscription —
    that is a claim about the operator's Anthropic account, and it sends them
    to look for a problem that is not there.
    """
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as ours:
        _save(user=_ADMIN, scope="workspace", token=TOKEN)
    assert "Anthropic rejected" not in str(ours.value.detail)

    patcher, _ = _transport(_refused())
    with patcher, pytest.raises(HTTPException) as theirs:
        _save(user=_MEMBER, scope="personal")
    assert "Anthropic rejected" in str(theirs.value.detail), (
        "a real provider refusal must still say so — it is the operator's cue "
        "to go and look at their account"
    )




# ─── a subscription token is saved only past a named risk ────────────


def test_a_subscription_token_is_refused_until_the_terms_risk_is_acknowledged(store):
    """Anthropic's terms do not let a product store subscription tokens. The
    personal slot stays (owner's decision), but not silently: without the
    acknowledgement nothing is probed and nothing is stored."""
    patcher, client = _transport(_accepted())
    with patcher, pytest.raises(HTTPException) as exc:
        _save(acknowledge=False)

    assert exc.value.status_code == 422
    # Structured: the page shows the checkbox on this code, not on its own
    # guess at the token's kind.
    assert exc.value.detail["code"] == routes.SUBSCRIPTION_TERMS_CODE
    assert "Anthropic's terms" in exc.value.detail["message"]
    assert "API key" in exc.value.detail["message"]
    assert store.rows == {}
    assert client.calls == [], "the token was sent to Anthropic before the refusal"


def test_an_api_key_in_the_personal_slot_needs_no_acknowledgement(store):
    patcher, _ = _transport(_accepted())
    with patcher:
        out = _save(token=API_KEY, acknowledge=False)
    assert out.personal is True
    assert out.personal_kind == conn.KIND_API_KEY


def test_the_status_says_which_kind_the_personal_slot_holds(store):
    """So the page can keep the warning beside a stored subscription token."""
    patcher, _ = _transport(_accepted())
    with patcher:
        out = _save()
    assert out.personal_kind == conn.KIND_OAUTH
    assert TOKEN not in out.model_dump_json()


def test_acknowledging_the_terms_is_audited_without_the_token(store):
    """Who accepted the risk and when: the list of people to tell first when
    stored subscription tokens stop being used. The token never goes in."""
    patcher, _ = _transport(_accepted())
    with patcher, patch("src.security.audit.record_action") as record:
        _save()
    (call,) = record.call_args_list
    assert call.kwargs["action"] == "claude.subscription_terms_acknowledged"
    assert call.kwargs["actor_id"] == _MEMBER.id
    assert TOKEN not in repr(call)


def test_an_api_key_save_writes_no_acknowledgement(store):
    patcher, _ = _transport(_accepted())
    with patcher, patch("src.security.audit.record_action") as record:
        _save(token=API_KEY, acknowledge=False)
    assert record.call_args_list == []


# ─── an unattended review never spends a person's subscription ───────


def test_a_review_skips_a_personal_subscription_token(store):
    """A review runs as the review config's owner, mostly from a webhook: it
    must not spend that person's plan on every pull request."""
    from src.review import claude_engine

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    store.save(provider=conn.PROVIDER, secret=API_KEY,
               user_id=conn._ws_slot(WS), metadata={})
    auth = claude_engine.resolve_auth(_MEMBER.id, WS, surface="review")
    assert auth is not None and auth.source == "workspace"
    assert auth.env == {"ANTHROPIC_API_KEY": API_KEY}


def test_a_review_with_only_a_subscription_token_has_no_credential(store):
    from src.review import claude_engine

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    with patch("src.llm.keys.resolve_api_key", side_effect=RuntimeError("no key")):
        assert claude_engine.resolve_auth(_MEMBER.id, WS, surface="review") is None
    assert "subscription token" in claude_engine.NO_AUTH_MESSAGE


def test_a_person_started_run_still_finds_their_subscription_token(store):
    """Skipped for reviews only: the same person's own sessions and reports
    still find the slot; deleting it is a later, announced step."""
    from src.review import claude_engine

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    assert conn.resolve_connection(_MEMBER.id, WS).kind == conn.KIND_OAUTH
    auth = claude_engine.resolve_auth(_MEMBER.id, WS, surface="report")
    assert auth is not None and auth.source == "personal"


def test_a_token_anthropic_refuses_writes_no_acknowledgement(store):
    """The audit says who stored a subscription token, so a refused one, which
    stored nothing, must not appear in it."""
    patcher, _ = _transport(_refused())
    with patcher, patch("src.security.audit.record_action") as record, \
            pytest.raises(HTTPException):
        _save()
    assert record.call_args_list == []
    assert store.rows == {}


def test_an_api_key_in_the_personal_slot_is_billed_per_token(store):
    from src.review import claude_engine

    store.save(provider=conn.PROVIDER, secret=API_KEY, user_id=_MEMBER.id, metadata={})
    auth = claude_engine.resolve_auth(_MEMBER.id, WS, surface="review")
    assert auth.source == "personal" and auth.api_key_auth
    assert auth.ledger_cost_source == claude_engine.LEDGER_COST_SOURCE_API_KEY


# ─── a review that loses its subscription falls back, it does not stop ─


class _Stages:
    def __init__(self):
        self.added: list[tuple] = []

    def add(self, key, name, status, reason="", **_):
        self.added.append((key, status, reason))


def _no_anthropic_key():
    return patch("src.llm.keys.resolve_api_key", side_effect=RuntimeError("no key"))


def test_a_review_on_a_subscription_alone_runs_the_standard_pipeline(store):
    """It used to run on that token; failing it now would stop every automatic
    review on the update. It moves to the standard pipeline and says why."""
    from src.review import claude_engine, orchestrator

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    stages = _Stages()
    with _no_anthropic_key():
        engine = orchestrator._engine_for_run(
            "claude_code", user_id=_MEMBER.id, workspace_id=WS, stages=stages)
    assert engine == "api"
    assert stages.added == [("agent:claude_code", "skipped", claude_engine.SUBSCRIPTION_SKIPPED)]


def test_a_review_with_a_workspace_key_stays_on_claude_code(store):
    from src.review import orchestrator

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    store.save(provider=conn.PROVIDER, secret=API_KEY, user_id=conn._ws_slot(WS), metadata={})
    stages = _Stages()
    engine = orchestrator._engine_for_run(
        "claude_code", user_id=_MEMBER.id, workspace_id=WS, stages=stages)
    assert engine == "claude_code" and stages.added == []


def test_a_review_with_an_anthropic_key_stays_on_claude_code(store):
    from src.review import orchestrator

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    stages = _Stages()
    with patch("src.llm.keys.resolve_api_key", return_value="not-a-real-key"):
        engine = orchestrator._engine_for_run(
            "claude_code", user_id=_MEMBER.id, workspace_id=WS, stages=stages)
    assert engine == "claude_code" and stages.added == []


def test_with_no_claude_credential_at_all_the_engine_still_refuses(store):
    """The fallback is for the case refusing subscriptions created, not a new
    way to hide a misconfigured engine."""
    from src.review import orchestrator

    stages = _Stages()
    with _no_anthropic_key():
        engine = orchestrator._engine_for_run(
            "claude_code", user_id=_MEMBER.id, workspace_id=WS, stages=stages)
    assert engine == "claude_code" and stages.added == []


def test_the_api_engine_is_left_alone(store):
    from src.review import orchestrator

    stages = _Stages()
    assert orchestrator._engine_for_run(
        "api", user_id=_MEMBER.id, workspace_id=WS, stages=stages) == "api"


def test_documentation_never_runs_on_a_subscription_token(store):
    """A vault build is a background job; without a key it uses the api engine."""
    from src.generation import claude_docs

    store.save(provider=conn.PROVIDER, secret=TOKEN, user_id=_MEMBER.id, metadata={})
    with _no_anthropic_key():
        assert claude_docs._auth_env(WS, _MEMBER.id) is None
