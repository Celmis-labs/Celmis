# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""OpenCode on a local model, and any OpenAI-compatible server, on the server
(design §5.4, §17.5; D17).

The workspace's agent profile names an OpenAI-compatible server by its base
URL. A server run's key stands for ``openai/<model>`` at that address, minted
on the instance's LiteLLM. The address is resolved when the key is minted: a
public https one is taken; one that resolves to a private address, or plain
http, only when the operator lists its host in CELMIS_FACTORY_MODEL_HOSTS, and
never a link-local one. The workspace's owner picks the engine of its server
runs (Claude Code or OpenCode on the API key, or OpenCode on a local model).

How each would fail on the code before it: every openai_compatible profile
was refused on the server, and a local_model run got no key at all.
"""

from __future__ import annotations

import pytest

from src.factory import model_key
from src.factory.protocol import Claim
from src.llm import litellm_proxy
from tests.ee.factory_runner_support import (
    WS_A,
    add_run,
    claim,
    run_row,
    runner_world,
    server_runner,
)
from tests.llm import litellm_fake

LAN = "http://ollama.lan:11434/v1"


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        yield w


def _resolves_to(monkeypatch, *addresses: str) -> list[str]:
    asked: list[str] = []

    def resolve(host, port):  # noqa: ANN001, ANN202
        asked.append(f"{host}:{port}")
        return list(addresses)

    monkeypatch.setattr(litellm_proxy, "_resolve", resolve)
    return asked


def _server_profile(base_url: str | None, model: str = "qwen3-coder") -> None:
    from src.api.routers.llm import (
        _load_workspace_config,
        _save_workspace_config,
        workspace_config_lock,
    )

    with workspace_config_lock(WS_A):
        blob = _load_workspace_config(WS_A)
        entry = {"provider": "openai_compatible", "model": model}
        if base_url:
            entry["base_url"] = base_url
        blob["profiles"] = {**(blob.get("profiles") or {}), "agent": entry}
        _save_workspace_config(blob, updated_by="test", workspace_id=WS_A)


def _run(fw, *, engine="opencode", source="local_model") -> tuple[str, str]:
    _rid, token = server_runner(fw)
    return add_run(fw, placement="server", engine=engine, model_source=source), token


async def test_an_opencode_local_model_run_gets_a_key_to_an_allowlisted_endpoint_only(
        fw, monkeypatch) -> None:
    monkeypatch.setenv(model_key.ENV_MODEL_HOSTS, "ollama.lan")
    asked = _resolves_to(monkeypatch, "10.0.0.7")
    _server_profile(LAN)
    run_id, token = _run(fw)
    r = await claim(fw, token, engines=("opencode",))
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {
        "model": "openai/qwen3-coder", "api_key": "local-no-key", "api_base": LAN}
    assert asked == ["ollama.lan:11434"]
    body = r.json()
    assert body["model"] == f"qwen3-coder--celmis-run-{run_id}"
    parsed = Claim.model_validate(body)
    assert (parsed.model_source.value, parsed.model_key) == ("local_model", body["model_key"])


async def test_an_unlisted_private_endpoint_is_refused(fw, monkeypatch) -> None:
    monkeypatch.setenv(model_key.ENV_MODEL_HOSTS, "other.lan")
    _resolves_to(monkeypatch, "10.0.0.7")
    _server_profile("https://ollama.lan/v1")
    run_id, token = _run(fw)
    assert (await claim(fw, token, engines=("opencode",))).status_code == 204
    row = run_row(fw, run_id)
    assert row.status == "cancelled"
    assert row.status_reason.startswith("the agent profile's server ollama.lan is not one")
    assert "10.0.0.7" in row.status_reason and model_key.ENV_MODEL_HOSTS in row.status_reason
    assert fw.litellm.calls("/model/new") == []


@pytest.mark.parametrize("base_url, addresses, why", [
    ("http://models.example.com/v1", ("93.184.216.34",), "plain http"),
    ("http://ollama.lan:11434/v1", ("169.254.169.254",), "169.254.169.254"),
], ids=["public-plain-http", "listed-but-link-local"])
async def test_an_address_a_run_may_not_reach_is_a_reason(fw, monkeypatch, base_url,
                                                          addresses, why) -> None:
    monkeypatch.setenv(model_key.ENV_MODEL_HOSTS, "ollama.lan")
    _resolves_to(monkeypatch, *addresses)
    _server_profile(base_url)
    run_id, token = _run(fw)
    assert (await claim(fw, token, engines=("opencode",))).status_code == 204
    reason = run_row(fw, run_id).status_reason
    assert reason.startswith("the agent profile's server") and why in reason
    assert fw.litellm.calls("/model/new") == []


@pytest.mark.parametrize("engine", ["claude-code", "opencode"])
async def test_a_public_openai_compatible_server_takes_the_workspace_s_own_key(
        fw, monkeypatch, engine) -> None:
    """A served model's name with a slash of its own is still sent to the
    server, not read as a LiteLLM provider."""
    from src.llm.profiles import set_provider_key

    _resolves_to(monkeypatch, "93.184.216.34")
    _server_profile("https://api.together.example/v1", model="Qwen/Qwen3-Coder-480B")
    set_provider_key("openai_compatible", "sk-the-workspaces-together-key", WS_A)
    _rid, token = server_runner(fw)
    add_run(fw, placement="server", engine=engine, model_source="api_key")
    r = await claim(fw, token, engines=(engine,))
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {
        "model": "openai/Qwen/Qwen3-Coder-480B", "api_key": "sk-the-workspaces-together-key",
        "api_base": "https://api.together.example/v1"}


async def test_a_local_model_run_on_a_vendor_profile_says_what_to_change(fw) -> None:
    run_id, token = _run(fw)
    assert (await claim(fw, token, engines=("opencode",))).status_code == 204
    row = run_row(fw, run_id)
    assert (row.status, row.status_reason) == (
        "cancelled", model_key.NOT_LOCAL.format(provider="anthropic"))
    assert fw.litellm.sent == []


async def test_a_server_without_its_base_url_is_a_reason(fw) -> None:
    _server_profile(None)
    run_id, token = _run(fw)
    assert (await claim(fw, token, engines=("opencode",))).status_code == 204
    assert run_row(fw, run_id).status_reason == model_key.NO_BASE_URL


async def test_claude_code_does_not_run_on_a_local_model(fw, monkeypatch) -> None:
    monkeypatch.setenv(model_key.ENV_MODEL_HOSTS, "ollama.lan")
    _resolves_to(monkeypatch, "10.0.0.7")
    _server_profile(LAN)
    run_id, token = _run(fw, engine="claude-code")
    assert (await claim(fw, token, engines=("claude-code",))).status_code == 204
    reason = run_row(fw, run_id).status_reason
    assert "does not run on a local model; these do: OpenCode" in reason
    assert fw.litellm.sent == []


@pytest.mark.parametrize("provider, model, qualified", [
    ("deepseek", "deepseek-chat", "deepseek/deepseek-chat"),
    ("xai", "grok-code-fast-1", "xai/grok-code-fast-1"),
    ("openrouter", "openrouter/qwen/qwen3-coder", "openrouter/qwen/qwen3-coder"),
], ids=["deepseek", "xai", "openrouter"])
async def test_deepseek_xai_and_openrouter_keys_stand_behind_a_run_too(
        fw, provider, model, qualified) -> None:
    own = f"sk-the-workspaces-{provider}-key-0000"
    litellm_fake.give_workspace_a_key(WS_A, provider=provider, model=model, key=own)
    _rid, token = server_runner(fw)
    add_run(fw, placement="server", engine="opencode")
    r = await claim(fw, token, engines=("opencode",))
    assert r.status_code == 200, r.text
    [deployment] = fw.litellm.calls("/model/new")
    assert deployment.body["litellm_params"] == {"model": qualified, "api_key": own}


# ─── the workspace's choice ──────────────────────────────────────────


async def test_the_owner_picks_the_engine_and_the_pipeline_takes_it(fw) -> None:
    from sqlalchemy.orm import Session

    from src.ee.factory import policy

    h = fw.h("owner_a", "ws-a")
    r = await fw.client.get("/api/factory/engine", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["engine"], r.json()["model_source"]) == ("claude-code", "api_key")
    assert r.json()["choices"] == [
        {"engine": "claude-code", "model_source": "api_key", "title": "Claude Code"},
        {"engine": "opencode", "model_source": "api_key", "title": "OpenCode"},
        {"engine": "opencode", "model_source": "local_model", "title": "OpenCode"}]

    r = await fw.client.put("/api/factory/engine", headers=h,
                            json={"engine": "opencode", "model_source": "local_model"})
    assert r.status_code == 200, r.text
    with Session(fw.engine) as s:
        pol = policy.for_workspace(s, WS_A)
    assert (pol.engine, pol.model_source) == ("opencode", "local_model")


@pytest.mark.parametrize("body", [
    {"engine": "claude-code", "model_source": "local_model"},
    {"engine": "codex", "model_source": "api_key"},
    {"engine": "claude-code", "model_source": "subscription"},
])
async def test_a_pair_the_server_does_not_run_is_refused(fw, body) -> None:
    r = await fw.client.put("/api/factory/engine", headers=fw.h("owner_a", "ws-a"), json=body)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("who", ["admin_a", "editor_a"])
async def test_only_the_people_who_give_access_pick_it(fw, who) -> None:
    from tests.ee.factory_runner_support import grant

    grant(fw, who)
    for method in ("get", "put"):
        kwargs = ({"json": {"engine": "opencode", "model_source": "api_key"}}
                  if method == "put" else {})
        r = await getattr(fw.client, method)("/api/factory/engine", headers=fw.h(who, "ws-a"),
                                             **kwargs)
        assert r.status_code == 403, r.text
