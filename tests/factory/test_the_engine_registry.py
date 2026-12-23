"""The engine registry refuses what the vendor terms table refuses, keeps Claude
Code off ACP on a developer's machine (and on its ACP adapter on the server),
and gives an engine its model only through the proxy on the server, with an
environment built from an allowlist."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from src.factory.acp_engine import AcpEngine
from src.factory.engine_registry import (
    ModelEndpoint,
    NotAnAcpEngine,
    engine_env,
    engine_for,
    model_setup,
    write_setup_files,
)
from src.factory.engines import ENGINES, EngineNotAllowed, Launch, ModelSource
from src.factory.protocol import Placement

ACP_ENGINES = sorted(n for n, s in ENGINES.items() if Launch.ACP in s.launch.values())
PROXY = ModelEndpoint(base_url="https://llm-proxy:4000", key="sk-run-virtual", model="m-1")


@pytest.mark.parametrize("name", sorted(ENGINES))
def test_a_subscription_on_the_server_is_refused(name: str) -> None:
    with pytest.raises(EngineNotAllowed):
        engine_for(name, Placement.SERVER, ModelSource.SUBSCRIPTION)
    with pytest.raises(EngineNotAllowed):
        model_setup(name, Placement.SERVER, ModelSource.SUBSCRIPTION, None, Path("/h"))


@pytest.mark.parametrize("name", ["codex", "gemini-cli"])
def test_codex_and_gemini_cli_refuse_a_subscription_locally_with_the_terms_note(
        name: str) -> None:
    with pytest.raises(EngineNotAllowed) as exc:
        engine_for(name, Placement.LOCAL, ModelSource.SUBSCRIPTION)
    assert ENGINES[name].terms_note in str(exc.value)


def test_claude_code_is_routed_through_acp_on_the_server_only() -> None:
    from src.factory.engine_image import CLAUDE_CODE_ACP_COMMAND

    with pytest.raises(NotAnAcpEngine):
        engine_for("claude-code", Placement.LOCAL, ModelSource.API_KEY)
    engine = engine_for("claude-code", Placement.SERVER, ModelSource.API_KEY)
    assert engine.spec.acp_command == CLAUDE_CODE_ACP_COMMAND


@pytest.mark.parametrize("name", ACP_ENGINES)
def test_every_acp_engine_is_offered_on_an_api_key(name: str) -> None:
    engine = engine_for(name, Placement.SERVER, ModelSource.API_KEY)
    assert isinstance(engine, AcpEngine)
    assert engine.name == name and engine.spec.acp_command == ENGINES[name].acp_command


def test_an_unknown_engine_is_refused() -> None:
    with pytest.raises(EngineNotAllowed):
        engine_for("something-new", Placement.LOCAL, ModelSource.API_KEY)


# ─── model source ────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ACP_ENGINES)
def test_on_the_server_an_engine_reaches_its_model_only_through_the_proxy(name: str) -> None:
    with pytest.raises(EngineNotAllowed):
        model_setup(name, Placement.SERVER, ModelSource.API_KEY, None, Path("/h"))
    setup = model_setup(name, Placement.SERVER, ModelSource.API_KEY, PROXY, Path("/h"))
    # The virtual key is handed over, and nothing the vendor would read as a
    # real key of the runner's own.
    assert any(PROXY.key in value for value in setup.env.values())


def test_a_subscription_on_the_developers_machine_gets_nothing_from_celmis() -> None:
    setup = model_setup("grok-build", Placement.LOCAL, ModelSource.SUBSCRIPTION, PROXY, Path("/h"))
    assert setup.env == {} and setup.files == {}


def _opencode_config(setup) -> dict:  # noqa: ANN001
    import json

    return json.loads(setup.env["OPENCODE_CONFIG_CONTENT"])


@pytest.mark.parametrize("source", [ModelSource.API_KEY, ModelSource.LOCAL_MODEL])
def test_opencode_gets_a_provider_of_its_own_on_the_forwarder_s_openai_route(source) -> None:
    from src.factory.engine_registry import OPENCODE_PROVIDER

    setup = model_setup("opencode", Placement.SERVER, source, PROXY, Path("/h"))
    assert setup.files == {}
    assert set(setup.env) == {"OPENCODE_CONFIG_CONTENT"}
    config = _opencode_config(setup)
    provider = config["provider"][OPENCODE_PROVIDER]
    assert provider["npm"] == "@ai-sdk/openai-compatible"
    assert provider["options"] == {"baseURL": "https://llm-proxy:4000/v1", "apiKey": PROXY.key}
    assert list(provider["models"]) == ["m-1"]
    assert config["model"] == config["small_model"] == f"{OPENCODE_PROVIDER}/m-1"
    assert config["enabled_providers"] == [OPENCODE_PROVIDER]
    assert config["autoupdate"] is False and config["share"] == "disabled"
    assert config["permission"] == {"bash": "deny", "webfetch": "deny"}


def test_claude_code_gets_the_forwarder_s_anthropic_route_and_one_model_everywhere() -> None:
    from src.factory.engine_registry import CLAUDE_CODE_MODEL_VARS

    forwarder = ModelEndpoint("http://factory-forwarder:4100", "sk-celmis-run-k",
                              "gpt-5.2--celmis-run-r")
    setup = model_setup("claude-code", Placement.SERVER, ModelSource.API_KEY, forwarder,
                        Path("/h"))
    assert setup.files == {}
    env = setup.env
    assert env["ANTHROPIC_BASE_URL"] == "http://factory-forwarder:4100"   # no /v1
    assert env["ANTHROPIC_API_KEY"] == "sk-celmis-run-k"
    assert {env[name] for name in CLAUDE_CODE_MODEL_VARS} == {"gpt-5.2--celmis-run-r"}
    assert "ANTHROPIC_MODEL" in CLAUDE_CODE_MODEL_VARS
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    # The key is in one variable, and in nothing written anywhere.
    assert [k for k, v in env.items() if "sk-celmis-run-k" in v] == ["ANTHROPIC_API_KEY"]


@pytest.mark.parametrize("name", ["claude-code", "opencode"])
def test_a_server_engine_through_the_forwarder_needs_the_run_s_model(name) -> None:
    nameless = ModelEndpoint("http://factory-forwarder:4100", "sk-run")
    with pytest.raises(EngineNotAllowed, match="model"):
        model_setup(name, Placement.SERVER, ModelSource.API_KEY, nameless, Path("/h"))


def test_claude_code_on_the_developer_s_machine_keeps_its_own_path() -> None:
    with pytest.raises(NotAnAcpEngine):
        model_setup("claude-code", Placement.LOCAL, ModelSource.API_KEY, PROXY, Path("/h"))


def test_codex_gets_its_endpoint_from_a_config_file(tmp_path: Path) -> None:
    setup = model_setup("codex", Placement.SERVER, ModelSource.API_KEY, PROXY, tmp_path)
    write_setup_files(tmp_path, setup)
    config = tomllib.loads((tmp_path / ".codex" / "config.toml").read_text())
    provider = config["model_providers"]["litellm"]
    assert config["model_provider"] == "litellm" and config["model"] == "m-1"
    assert provider["base_url"] == "https://llm-proxy:4000/v1"
    assert provider["wire_api"] == "responses"
    assert setup.env[provider["env_key"]] == PROXY.key
    assert setup.env["CODEX_HOME"] == str(tmp_path / ".codex")
    # The key is in the environment, never in the file.
    assert PROXY.key not in (tmp_path / ".codex" / "config.toml").read_text()
    assert (tmp_path / ".codex" / "config.toml").stat().st_mode & 0o077 == 0


def test_gemini_cli_refuses_a_plain_http_proxy_it_would_refuse_itself() -> None:
    plain = ModelEndpoint(base_url="http://llm-proxy:4000", key="sk-run")
    with pytest.raises(EngineNotAllowed):
        model_setup("gemini-cli", Placement.SERVER, ModelSource.API_KEY, plain, Path("/h"))
    local = ModelEndpoint(base_url="http://127.0.0.1:4000", key="sk-run")
    setup = model_setup("gemini-cli", Placement.LOCAL, ModelSource.API_KEY, local, Path("/h"))
    assert setup.env["GOOGLE_GEMINI_BASE_URL"] == "http://127.0.0.1:4000"


def test_the_engine_environment_is_an_allowlist(tmp_path: Path) -> None:
    runner = {"PATH": "/usr/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
              "DATABASE_URL": "postgres://secret", "OPENAI_API_KEY": "sk-real",
              "CELMIS_JWT_SECRET": "x", "HOME": "/root"}
    setup = model_setup("opencode", Placement.SERVER, ModelSource.API_KEY, PROXY, tmp_path)
    env = engine_env(tmp_path, setup, source=runner)
    assert env == {"PATH": "/usr/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                   "HOME": str(tmp_path), **setup.env}


def test_setup_files_stay_under_home(tmp_path: Path) -> None:
    from src.factory.engine_registry import EngineSetup

    with pytest.raises(ValueError):
        write_setup_files(tmp_path, EngineSetup(files={"../escape": "x"}))
    with pytest.raises(ValueError):
        write_setup_files(tmp_path, EngineSetup(files={"/etc/escape": "x"}))

