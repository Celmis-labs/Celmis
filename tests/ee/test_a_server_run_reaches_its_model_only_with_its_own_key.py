# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A server run reaches its model only with a key made for it (design §17.4
items 4, 5, 7).

The key is minted on LiteLLM (the in-memory fake of tests/llm/litellm_fake.py,
which answers as the pinned image did on a stand) when a server run on an
API key is claimed: one model, the run's budget, the claim's deadline, an
alias naming the run, the workspace's team, and behind it the WORKSPACE's own
provider key, never the operator's. It comes in the claim with the
forwarder's address and nowhere else, and it is deleted however the run
ends. A local run is exactly as it was.

How each would fail on the code before it: the Claim had no model fields
and the claim made no LiteLLM call (the first test); a server run was handed
out with no key at all whatever the workspace held (the refusals); nothing
deleted anything on LiteLLM (every ending).
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from src.factory import model_key
from src.factory.protocol import Claim
from src.llm import gateway
from src.llm.keys import workspace_slot
from tests.ee.factory_runner_support import (
    BASE,
    BUDGET,
    FORWARDER,
    WS_A,
    add_run,
    bearer,
    claim,
    event_batch,
    plan_result,
    register,
    run_row,
    runner_world,
    server_runner,
)
from tests.llm import litellm_fake

OWN_KEY = "sk-ant-api03-the-workspaces-own-key-0000"
OPERATOR_KEY = "sk-ant-api03-the-operators-shared-key-9999"


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


async def _claimed(fw, token: str, nonce: str | None = None) -> dict:
    r = await claim(fw, token, nonce=nonce)
    assert r.status_code == 200, r.text
    return r.json()


def _server_run(fw, **over) -> tuple[str, str]:
    _rid, token = server_runner(fw)
    return add_run(fw, placement="server", **over), token


# ─── minted on claim ─────────────────────────────────────────────────


async def test_a_server_claim_carries_a_key_for_its_one_model_budget_and_deadline(fw) -> None:
    run_id, token = _server_run(fw)
    body = await _claimed(fw, token)

    name = f"claude-sonnet-4-5--celmis-run-{run_id}"
    assert body["model_base_url"] == FORWARDER
    assert body["model"] == name
    key = body["model_key"]
    assert key.startswith("sk-celmis-run-") and len(key) == len("sk-celmis-run-") + 43

    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["model_name"] == name
    assert deployment.body["litellm_params"] == {"model": "anthropic/claude-sonnet-4-5",
                                                 "api_key": OWN_KEY}
    [generated] = fw.litellm.calls("/key/generate")
    minted_at = generated.body["metadata"].pop("celmis_minted_at")
    assert abs(datetime.fromisoformat(minted_at) - datetime.now(UTC)) < timedelta(minutes=1)
    assert generated.body == {
        "key": key, "models": [name], "max_budget": BUDGET, "duration": "3600s",
        "key_alias": f"celmis-run-{run_id}", "team_id": gateway.team_id(WS_A),
        "max_parallel_requests": 8, "rpm_limit": 240,
        "metadata": {"celmis_run_id": run_id, "celmis_task_id": run_row(fw, run_id).task_id,
                     "celmis_kind": "factory_run", "celmis_workspace_id": WS_A}}
    assert gateway.team_id(WS_A) in fw.litellm.teams
    assert all(s.headers["authorization"] == f"Bearer {litellm_fake.MASTER}"
               for s in fw.litellm.sent)
    # What the runner parses is the contract's own model, key and all.
    assert Claim.model_validate(body).model_key == key


async def test_the_budget_and_the_deadline_are_the_runs_own(fw) -> None:
    from tests.ee.factory_runner_support import spec

    run_id, token = _server_run(fw, budget_usd=0.75,
                                claim_spec=spec("server", deadline_seconds=900))
    await _claimed(fw, token)
    [generated] = fw.litellm.calls("/key/generate")
    assert (generated.body["max_budget"], generated.body["duration"]) == (0.75, "900s")


async def test_a_local_run_is_handed_out_as_before_with_no_model_key(fw) -> None:
    r = await register(fw, "owner_a")
    token = r.json()["token"]
    add_run(fw, placement="local")
    body = await _claimed(fw, token)
    assert (body["model_base_url"], body["model_key"], body["model"]) == (None, None, None)
    assert fw.litellm.sent == []


async def test_a_lost_answer_delivered_again_carries_a_new_key_and_the_old_one_is_gone(fw):
    run_id, token = _server_run(fw)
    first = await _claimed(fw, token, nonce="n" * 20)
    again = await _claimed(fw, token, nonce="n" * 20)
    assert again["run_id"] == run_id and again["model_key"] != first["model_key"]
    alias = f"celmis-run-{run_id}"
    assert fw.litellm.keys[alias]["key"] == again["model_key"]
    assert [k for k in fw.litellm.keys.values() if k["key"] == first["model_key"]] == []
    assert fw.litellm.deployment_names() == [again["model"]]


# ─── refused, with the reason ────────────────────────────────────────


async def test_a_workspace_without_its_own_key_gets_no_run_key_not_the_operators(
        fw, monkeypatch) -> None:
    """The operator's environment key would make the call work: it is never
    used, the run is cancelled with a reason a person can act on."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", OPERATOR_KEY)
    fw.store.delete("anthropic", user_id=workspace_slot(WS_A))
    run_id, token = _server_run(fw)

    r = await claim(fw, token)
    assert r.status_code == 204, r.text
    row = run_row(fw, run_id)
    assert row.status == "cancelled"
    assert row.status_reason == model_key.NO_OWN_KEY.format(provider="anthropic")
    assert fw.litellm.calls("/key/generate") == [] and fw.litellm.calls("/model/new") == []
    assert OPERATOR_KEY not in fw.litellm.everything_sent()


@pytest.mark.parametrize("setup, reason", [
    (lambda fw, mp: mp.delenv("LITELLM_PROXY_URL"), model_key.NO_GATEWAY),
    (lambda fw, mp: mp.delenv("CELMIS_FACTORY_FORWARDER_URL"), model_key.NO_FORWARDER),
    (lambda fw, mp: litellm_fake.give_workspace_a_key(WS_A, provider="openai_compatible",
                                                      model="qwen3-coder", key="local-no-key"),
     model_key.NOT_VENDOR_KEY.format(provider="openai_compatible")),
    (lambda fw, mp: _profile(WS_A, "litellm", "team-coder"), model_key.NO_PROXY_ADDRESS),
], ids=["no-gateway", "no-forwarder", "a-self-hosted-server", "a-proxy-not-connected"])
async def test_a_server_run_that_can_get_no_key_is_cancelled_with_why(
        fw, monkeypatch, setup, reason) -> None:
    setup(fw, monkeypatch)
    run_id, token = _server_run(fw)
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("cancelled", reason)
    assert fw.litellm.calls("/key/generate") == []


async def test_a_run_without_a_budget_gets_no_key(fw) -> None:
    run_id, token = _server_run(fw, budget_usd=0.0)
    assert (await claim(fw, token)).status_code == 204
    assert run_row(fw, run_id).status_reason == model_key.NO_BUDGET


def _profile(workspace_id: str, provider: str, model: str) -> None:
    from src.llm.profiles import set_profile

    set_profile("agent", provider=provider, model=model, workspace_id=workspace_id)


@pytest.mark.parametrize("engine", ["claude-code", "opencode"])
@pytest.mark.parametrize("provider, model, qualified", [
    ("google", "gemini-3-flash-preview", "gemini/gemini-3-flash-preview"),
    ("openai", "gpt-5.2", "openai/gpt-5.2"),
    ("mistral", "devstral-medium", "mistral/devstral-medium"),
    ("groq", "kimi-k2-instruct", "groq/kimi-k2-instruct"),
    ("dashscope", "qwen3-coder-plus", "dashscope/qwen3-coder-plus"),
    ("moonshot", "kimi-k2.5", "moonshot/kimi-k2.5"),
], ids=["gemini", "openai", "mistral", "groq", "qwen", "kimi"])
async def test_both_server_engines_take_the_workspace_s_model_on_any_provider(
        fw, engine, provider, model, qualified) -> None:
    """Claude Code included: the forwarder passes its Anthropic Messages to
    LiteLLM, which serves that route for every provider it translates to."""
    own = f"sk-the-workspaces-{provider}-key-0000"
    litellm_fake.give_workspace_a_key(WS_A, provider=provider, model=model, key=own)
    run_id, token = _server_run(fw, engine=engine)
    r = await claim(fw, token, engines=(engine,))
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {"model": qualified, "api_key": own}
    assert r.json()["model"] == f"{model}--celmis-run-{run_id}"


async def test_a_workspace_s_own_litellm_proxy_stands_behind_the_run_s_key(
        fw, monkeypatch) -> None:
    """The deployment is the proxy's alias at the proxy's address (checked
    again when the key is minted), with the workspace's virtual key."""
    from src.llm import litellm_proxy

    checked: list[str] = []

    def check(api_base):  # noqa: ANN001, ANN202
        checked.append(api_base)
        return api_base

    monkeypatch.setattr(litellm_proxy, "require_api_base", check)
    proxy_key = "sk-the-workspaces-own-proxy-key-0000"
    litellm_proxy.save_endpoint(WS_A, litellm_proxy.Endpoint(
        base_url="https://llm.customer.example", api_key=proxy_key))
    _profile(WS_A, "litellm", "team-coder")
    run_id, token = _server_run(fw)
    r = await claim(fw, token)
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {
        "model": "litellm_proxy/team-coder", "api_key": proxy_key,
        "api_base": "https://llm.customer.example"}
    assert checked == ["https://llm.customer.example"]
    assert r.json()["model"] == f"team-coder--celmis-run-{run_id}"


async def test_a_workspace_proxy_whose_address_turned_private_gets_no_key(fw, monkeypatch):
    from src.llm import litellm_proxy

    def refuse(_api_base):  # noqa: ANN001, ANN202
        raise litellm_proxy.UnsafeProxyURL("the LiteLLM proxy host 'llm.customer.example' "
                                           "resolves to a non-public address (10.0.0.5)")

    monkeypatch.setattr(litellm_proxy, "require_api_base", refuse)
    litellm_proxy.save_endpoint(WS_A, litellm_proxy.Endpoint(
        base_url="https://llm.customer.example", api_key="sk-the-workspaces-own-proxy-0000"))
    _profile(WS_A, "litellm", "team-coder")
    run_id, token = _server_run(fw)
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, run_id)
    assert row.status == "cancelled"
    assert row.status_reason.startswith("the workspace's LiteLLM proxy is not an address")
    assert fw.litellm.calls("/model/new") == []


async def test_another_engine_takes_the_workspaces_agent_model_on_any_vendor(fw) -> None:
    litellm_fake.give_workspace_a_key(WS_A, provider="openai", model="gpt-5.2",
                                      key="sk-proj-the-workspaces-openai-key")
    run_id, token = _server_run(fw, engine="opencode")
    r = await claim(fw, token, engines=("opencode",))
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {"model": "openai/gpt-5.2",
                                                 "api_key": "sk-proj-the-workspaces-openai-key"}
    assert r.json()["model"] == f"gpt-5.2--celmis-run-{run_id}"


async def test_a_proxy_that_cannot_be_reached_leaves_the_run_pending(fw) -> None:
    run_id, token = _server_run(fw)
    fw.litellm.down = True
    r = await claim(fw, token)
    assert r.status_code == 503, r.text
    row = run_row(fw, run_id)
    assert (row.status, row.runner_id, row.lease_hash) == ("pending", None, "")
    fw.litellm.down = False
    assert (await _claimed(fw, token))["run_id"] == run_id


@pytest.mark.parametrize("path", ["/model/new", "/key/generate"])
async def test_a_proxy_that_refuses_the_key_ends_the_run_and_leaves_nothing_behind(
        fw, caplog, path) -> None:
    """LiteLLM's error bodies echo the request (the provider key, the run
    key): what is logged of them is scrubbed."""
    import re

    caplog.set_level(logging.DEBUG)
    run_id, token = _server_run(fw)
    fw.litellm.status_for[path] = 400
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, run_id)
    assert row.status == "cancelled"
    assert row.status_reason.startswith("the run's model key: LiteLLM refused the job's")
    assert fw.litellm.deployment_names() == [] and fw.litellm.live_aliases() == set()
    assert OWN_KEY not in caplog.text
    assert not re.search(r"sk-celmis-run-[A-Za-z0-9_-]{8}", caplog.text)


# ─── deleted however the run ends ────────────────────────────────────


def _gone(fw, run_id: str) -> bool:
    return (f"celmis-run-{run_id}" not in fw.litellm.keys
            and not any(n.endswith(f"--celmis-run-{run_id}")
                        for n in fw.litellm.deployment_names()))


@pytest.mark.parametrize("outcome", ["complete", "error", "cancelled"])
async def test_a_result_deletes_the_key(fw, outcome) -> None:
    run_id, token = _server_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    assert not _gone(fw, run_id)
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", headers=bearer(token),
                             json=plan_result(lease, "server", outcome=outcome))
    assert r.status_code == 200, r.text
    assert _gone(fw, run_id)


async def test_the_lease_sweeper_deletes_the_key_of_a_silent_run(fw) -> None:
    from src.factory.sweeper import sweep_stale_runs

    run_id, token = _server_run(fw)
    await _claimed(fw, token)
    with Session(fw.engine) as s:
        assert sweep_stale_runs(s, now=datetime.now(UTC) + timedelta(hours=1)) == [run_id]
    assert _gone(fw, run_id)


async def test_revoking_the_runner_deletes_the_key(fw) -> None:
    rid, token = server_runner(fw)
    run_id = add_run(fw, placement="server")
    await _claimed(fw, token)
    r = await fw.client.post(f"{BASE}/runners/{rid}/revoke", headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 204, r.text
    assert run_row(fw, run_id).status == "cancelled"
    assert _gone(fw, run_id)


async def test_a_run_whose_person_lost_access_ends_and_its_key_with_it(fw) -> None:
    """Reported on after the accountable person's access ended: the run is
    cancelled where the report is refused, and the key goes."""
    from tests.ee.factory_runner_support import grant

    grant(fw, "editor_a")
    run_id, token = _server_run(fw, accountable="editor_a")
    lease = (await _claimed(fw, token))["lease"]
    from src.db.models import FactoryAccess

    with Session(fw.engine) as s:
        s.query(FactoryAccess).delete()
        s.commit()
    r = await fw.client.post(f"{BASE}/runs/{run_id}/heartbeat", json={"lease": lease},
                             headers=bearer(token))
    assert r.status_code == 409, r.text
    assert _gone(fw, run_id)


async def test_an_access_change_that_cancels_a_run_deletes_its_key(fw) -> None:
    from src.factory import access
    from tests.ee.factory_runner_support import grant

    grant(fw, "editor_a")
    run_id, token = _server_run(fw, accountable="editor_a")
    await _claimed(fw, token)
    with Session(fw.engine) as s:
        changes = access.end_on_removal(s, user_id=fw.uid("editor_a"), workspace_ids=[WS_A],
                                        by="test")
        s.commit()
    # Held by the server runner: asked to stop and hand its work back, and
    # its key deleted at once all the same.
    assert [(c.run_ids, c.stopping_run_ids) for c in changes] == [((), (run_id,))]
    access.record_access_changes(changes)
    for t in threading.enumerate():
        if t.name == "factory-model-key-forget":
            t.join(timeout=10)
    assert _gone(fw, run_id)


async def test_a_key_that_cannot_be_deleted_does_not_undo_the_runs_end(fw) -> None:
    run_id, token = _server_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    fw.litellm.down = True
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", headers=bearer(token),
                             json=plan_result(lease, "server"))
    assert r.status_code == 200, r.text
    assert run_row(fw, run_id).status == "complete"


# ─── never anywhere but the claim's answer ───────────────────────────


async def test_the_key_is_in_no_log_no_event_no_row_and_no_repr(fw, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    run_id, token = _server_run(fw)
    body = await _claimed(fw, token)
    key = body["model_key"]
    lease = body["lease"]
    r = await fw.client.post(f"{BASE}/runs/{run_id}/events", headers=bearer(token),
                             json=event_batch(lease, n=3))
    assert r.status_code == 200, r.text
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", headers=bearer(token),
                             json=plan_result(lease, "server"))
    assert r.status_code == 200, r.text

    assert key not in caplog.text and OWN_KEY not in caplog.text
    row = run_row(fw, run_id)
    stored = json.dumps({c.name: getattr(row, c.name) for c in row.__table__.columns},
                        default=str)
    assert key not in stored and OWN_KEY not in stored
    with Session(fw.engine) as s:
        from src.db.models import AgentSessionEvent

        events = json.dumps([e.data for e in s.query(AgentSessionEvent).all()], default=str)
    assert key not in events
    parsed = Claim.model_validate(body)
    assert key not in repr(parsed) and key not in str(parsed)
    assert OWN_KEY not in json.dumps(body)


# ─── refused before anything is minted ───────────────────────────────


@pytest.mark.parametrize("engine", ["codex", "gemini-cli", "antigravity"])
async def test_an_engine_the_forwarder_does_not_serve_gets_no_key(fw, engine) -> None:
    """Its API (OpenAI Responses, Gemini's own) is not one the forwarder
    passes: the run would mint a copy of the provider key and then fail on
    every call, late, using up an attempt."""
    run_id, token = _server_run(fw, engine=engine)
    assert (await claim(fw, token, engines=(engine,))).status_code == 204
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == (
        "cancelled", model_key.ENGINE_NOT_SERVED.format(engine=engine))
    assert fw.litellm.sent == []


def _litellm_url(user: str, password: str) -> str:
    return f"postgresql://{user}:{password}@postgres:5432/litellm"


@pytest.mark.parametrize("setup", [
    lambda mp: mp.delenv("LITELLM_DATABASE_URL"),
    lambda mp: mp.setenv("LITELLM_DATABASE_URL", ""),
    lambda mp: mp.setenv("LITELLM_DATABASE_URL", "postgresql://postgres:5432/litellm"),
    lambda mp: (mp.setenv("POSTGRES_USER", "analyzer"),
                mp.setenv("LITELLM_DATABASE_URL", _litellm_url("analyzer", "l" * 48))),
    lambda mp: mp.setenv("LITELLM_DATABASE_URL", _litellm_url("postgres", "l" * 48)),
    lambda mp: mp.setenv("LITELLM_DATABASE_URL", _litellm_url("litellm", "short")),
    lambda mp: mp.setenv("LITELLM_DATABASE_URL", _litellm_url("litellm", "p" * 48)),
    lambda mp: (mp.delenv("POSTGRES_PASSWORD"),
                mp.setenv("DATABASE_URL", "postgresql+asyncpg://main_role:" + "m" * 32
                          + "@postgres/db"),
                mp.setenv("LITELLM_DATABASE_URL", _litellm_url("main_role", "l" * 48))),
    lambda mp: (mp.delenv("POSTGRES_PASSWORD"),
                mp.setenv("DATABASE_URL", "postgresql+asyncpg://main_role:" + "m" * 32
                          + "@postgres/db"),
                mp.setenv("LITELLM_DATABASE_URL", _litellm_url("litellm", "m" * 32))),
], ids=["no-url", "empty", "no-user", "the-main-role", "the-superuser", "too-short",
        "the-main-password", "the-main-role-by-url", "the-main-password-by-url"])
async def test_a_litellm_without_a_postgres_role_of_its_own_gets_no_run_keys(
        fw, monkeypatch, setup) -> None:
    setup(monkeypatch)
    run_id, token = _server_run(fw)
    assert (await claim(fw, token)).status_code == 204
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("cancelled", model_key.NO_LITELLM_ROLE)
    assert fw.litellm.sent == []


@pytest.mark.parametrize("url", [
    "factory-forwarder:4100", "http://factory-forwarder:4100/v1",
    "http://factory-forwarder:4100/v1/messages", "http://u:p@factory-forwarder:4100",
    "http://factory-forwarder:4100?x=1", "ftp://factory-forwarder", "http://:4100",
    "http://factory-forwarder:99999",
])
async def test_a_forwarder_address_an_engine_cannot_use_is_a_reason_not_a_500(
        fw, monkeypatch, url) -> None:
    monkeypatch.setenv("CELMIS_FACTORY_FORWARDER_URL", url)
    run_id, token = _server_run(fw)
    r = await claim(fw, token)
    assert r.status_code == 204, r.text
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == ("cancelled", model_key.BAD_FORWARDER)
    assert fw.litellm.live_aliases() == set() and fw.litellm.deployment_names() == []


async def test_a_claim_that_breaks_the_contract_is_checked_before_the_commit(
        fw, monkeypatch) -> None:
    """Whatever slips past the instance's own checks, the contract refuses
    BEFORE the run is committed active: no 500, no run held with a live key."""
    monkeypatch.setattr(model_key, "forwarder_problem", lambda url: None)
    monkeypatch.setenv("CELMIS_FACTORY_FORWARDER_URL", "http://factory-forwarder:4100/v1")
    run_id, token = _server_run(fw)
    r = await claim(fw, token)
    assert r.status_code == 204, r.text
    row = run_row(fw, run_id)
    assert row.status == "cancelled" and row.runner_id is None
    assert row.status_reason.startswith("the run's model endpoint breaks the claim contract")
    assert fw.litellm.live_aliases() == set() and fw.litellm.deployment_names() == []


@pytest.mark.parametrize("status", [401, 403, 408, 409, 429])
async def test_a_proxy_answer_about_itself_leaves_the_run_pending(fw, status) -> None:
    """A rotated master key (401) is the operator's to fix: it does not cancel
    every server run one claim at a time."""
    run_id, token = _server_run(fw)
    fw.litellm.status_for["/key/delete"] = status
    r = await claim(fw, token)
    assert r.status_code == 503, r.text
    row = run_row(fw, run_id)
    assert (row.status, row.runner_id) == ("pending", None)
    fw.litellm.status_for.clear()
    assert (await _claimed(fw, token))["run_id"] == run_id


async def test_a_slow_proxy_holds_the_claim_for_a_bounded_time(fw) -> None:
    from src.llm import run_keys

    run_id, token = _server_run(fw)
    fw.litellm.slow = 4.0
    r = await claim(fw, token)
    assert r.status_code == 503, r.text
    spent = len(fw.litellm.sent) * fw.litellm.slow
    assert spent <= run_keys.MINT_SECONDS + run_keys.CLEANUP_SECONDS + 2 * fw.litellm.slow
    assert run_row(fw, run_id).status == "pending"


# ─── what an ending missed, the sweep finds ──────────────────────────


async def test_a_key_made_before_the_forwarder_was_unset_is_still_deleted(
        fw, monkeypatch) -> None:
    run_id, token = _server_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    monkeypatch.delenv("CELMIS_FACTORY_FORWARDER_URL")
    r = await fw.client.post(f"{BASE}/runs/{run_id}/result", headers=bearer(token),
                             json=plan_result(lease, "server"))
    assert r.status_code == 200, r.text
    assert _gone(fw, run_id)


async def test_the_sweep_deletes_what_a_failed_deletion_and_a_deleted_task_left(fw) -> None:
    from src.db.models import FactoryRun, FactoryTask

    ended, token = _server_run(fw)
    lease = (await _claimed(fw, token))["lease"]
    fw.litellm.down = True
    r = await fw.client.post(f"{BASE}/runs/{ended}/result", headers=bearer(token),
                             json=plan_result(lease, "server"))
    assert r.status_code == 200
    fw.litellm.down = False
    assert not _gone(fw, ended), "the proxy was down: the key is still there"

    deleted, token2 = _server_run(fw)
    await _claimed(fw, token2)
    live, token3 = _server_run(fw)
    await _claimed(fw, token3)
    with Session(fw.engine) as s:
        task_id = s.get(FactoryRun, deleted).task_id
        s.query(FactoryRun).filter(FactoryRun.task_id == task_id).delete()
        s.query(FactoryTask).filter(FactoryTask.id == task_id).delete()
        s.commit()

    with Session(fw.engine) as s:
        assert sorted(model_key.sweep_orphans(s)) == sorted([ended, deleted])
    assert _gone(fw, ended) and _gone(fw, deleted)
    assert not _gone(fw, live), "a held run keeps its key"


async def test_the_sweep_leaves_a_fresh_mint_of_a_pending_run_and_takes_an_old_one(fw) -> None:
    from src.llm import run_keys

    run_id = add_run(fw, placement="server")
    alias = model_key.alias(run_id)
    minted_at = datetime(2026, 12, 22, 3, 0, tzinfo=UTC)
    run_keys.mint(workspace_id=WS_A, name=model_key.deployment(run_id, "anthropic/claude-x"),
                  alias=alias, model="anthropic/claude-x", upstream_key=OWN_KEY,
                  max_budget=1.0, seconds=600, metadata={"celmis_run_id": run_id},
                  now=minted_at)
    with Session(fw.engine) as s:
        assert model_key.sweep_orphans(s, now=minted_at + timedelta(minutes=2)) == []
    assert not _gone(fw, run_id)
    with Session(fw.engine) as s:
        assert model_key.sweep_orphans(s, now=minted_at + timedelta(minutes=11)) == [run_id]
    assert _gone(fw, run_id)


async def test_the_sweep_is_nothing_without_a_gateway(fw, monkeypatch) -> None:
    monkeypatch.delenv("LITELLM_PROXY_URL")
    with Session(fw.engine) as s:
        assert model_key.sweep_orphans(s) == []
    assert fw.litellm.sent == []


def test_the_lease_sweeper_runs_the_orphan_sweep_now_and_then(monkeypatch) -> None:
    from src.factory import sweeper

    calls = []
    monkeypatch.setattr(sweeper, "_sweeps", 0)
    monkeypatch.setattr(sweeper, "sweep_stale_runs", lambda s: [])
    monkeypatch.setattr(model_key, "sweep_orphans", lambda s: calls.append(1) or [])
    monkeypatch.setattr("src.access.resolver._sync_engine", lambda: None)

    class _Session:
        def __init__(self, _engine) -> None: ...
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr("sqlalchemy.orm.Session", _Session)
    for _ in range(2 * sweeper.ORPHAN_SWEEP_EVERY):
        sweeper._sweep_once()
    assert len(calls) == 2


@pytest.mark.parametrize("url, ok", [
    ("http://factory-forwarder:4100", True), ("http://factory-forwarder:4100/", True),
    ("http://factory-forwarder:4100/v1", False), ("https://f/x", False),
])
async def test_the_contract_takes_the_forwarders_root_and_no_path(fw, url, ok) -> None:
    run_id, token = _server_run(fw)
    body = await _claimed(fw, token)
    body["model_base_url"] = url
    if ok:
        assert Claim.model_validate(body).model_base_url == url
    else:
        with pytest.raises(ValueError, match="root, no path"):
            Claim.model_validate(body)
