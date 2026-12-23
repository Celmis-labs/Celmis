"""Where the model forwarder stands in docker-compose.yml (design §5.3, §17.4).

One network of its own in compose and nothing else: LiteLLM's, internal, no
published port, no secret, off unless the ``factory`` profile runs. LiteLLM is
the only other service on it. The engines reach it on networks engine-host
makes for each run and joins it to, under the alias ``factory-forwarder``; no
network is shared between runs. A compose file is code nothing else tests
before a deploy, so these read it.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
NETWORKS = COMPOSE["networks"]


def _networks(service: str) -> set[str]:
    nets = SERVICES[service].get("networks") or ["default"]
    return set(nets)


def test_the_forwarder_is_off_unless_the_factory_profile_runs() -> None:
    assert SERVICES["factory-forwarder"]["profiles"] == ["factory"]


def test_nothing_new_starts_without_a_profile() -> None:
    """Every service without a profile is one that was there before the factory."""
    unprofiled = {name for name, svc in SERVICES.items() if not svc.get("profiles")}
    assert "factory-forwarder" not in unprofiled
    for name in unprofiled:
        assert not _networks(name) & {"factory_llm_net"}, name


def test_the_forwarder_is_on_litellm_s_network_and_nothing_else() -> None:
    fwd = SERVICES["factory-forwarder"]
    assert fwd["networks"] == ["factory_llm_net"]
    assert NETWORKS["factory_llm_net"]["internal"] is True
    assert "ports" not in fwd and "volumes" not in fwd


def test_no_network_is_shared_by_the_engines_of_two_runs() -> None:
    """engine-host makes each run's network (src/engine_host/spec.py); compose
    declares none for engines."""
    assert "factory_engine_net" not in NETWORKS
    for name, svc in SERVICES.items():
        assert "factory_engine_net" not in _networks(name), name
        assert "CELMIS_FACTORY_ENGINE_NETWORK" not in str(svc), name
    assert "CELMIS_FACTORY_ENGINE_NETWORK" not in (ROOT / ".env.example").read_text()


def test_engine_host_joins_this_forwarder_to_each_run_under_the_name_engines_use() -> None:
    from urllib.parse import urlsplit

    from src.engine_host.config import EngineHostConfig
    from src.engine_host.spec import forwarder_connect_spec

    env = SERVICES["engine-host"]["environment"]
    container = SERVICES["factory-forwarder"]["container_name"]
    assert env["CELMIS_ENGINE_FORWARDER_CONTAINER"] == (
        "${CELMIS_ENGINE_FORWARDER_CONTAINER:-" + container + "}")
    assert env["CELMIS_ENGINE_FORWARDER_ALIAS"] == "factory-forwarder"
    cfg = EngineHostConfig(image="celmis-engine:local")
    assert forwarder_connect_spec(cfg) == {
        "Container": container, "EndpointConfig": {"Aliases": ["factory-forwarder"]}}
    # The address the api hands each engine names that alias.
    documented = "http://factory-forwarder:4100"
    assert urlsplit(documented).hostname == cfg.forwarder_alias
    assert f"CELMIS_FACTORY_FORWARDER_URL={documented}" in (ROOT / ".env.example").read_text()
    assert SERVICES["factory-forwarder"]["environment"]["FACTORY_FORWARDER_PORT"] == "4100"
    # engine-host starts after it: it cannot join a forwarder that is not running.
    assert SERVICES["engine-host"]["depends_on"]["factory-forwarder"] == {
        "condition": "service_started"}


def test_litellm_is_the_forwarders_only_neighbour_on_its_network() -> None:
    on_llm_net = {name for name in SERVICES if "factory_llm_net" in _networks(name)}
    assert on_llm_net == {"factory-forwarder", "litellm"}
    # LiteLLM keeps `default`: postgres, the api, and the provider's internet.
    assert _networks("litellm") == {"default", "factory_llm_net"}


def test_the_forwarder_holds_no_secret_and_runs_locked_down() -> None:
    fwd = SERVICES["factory-forwarder"]
    env = fwd["environment"]
    assert set(env) == {"FACTORY_FORWARDER_UPSTREAM", "FACTORY_FORWARDER_PORT",
                        "FACTORY_FORWARDER_MAX_BODY_BYTES", "FACTORY_FORWARDER_READ_TIMEOUT"}
    assert env["FACTORY_FORWARDER_UPSTREAM"] == "http://litellm:4000"
    assert fwd["command"] == ["python", "-m", "src.factory_forwarder"]
    assert fwd["read_only"] is True and fwd["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in fwd["security_opt"]


def test_the_api_is_told_where_the_forwarder_is_and_nothing_more() -> None:
    env = SERVICES["api"]["environment"]
    assert env["CELMIS_FACTORY_FORWARDER_URL"] == "${CELMIS_FACTORY_FORWARDER_URL:-}"
    assert "factory_llm_net" not in _networks("api")


def test_the_api_is_told_the_url_litellm_itself_signs_in_with() -> None:
    """The api refuses server runs unless LiteLLM signs in to Postgres as a
    role of its own (src/factory/model_key.py). It reads that from the very
    URL the proxy is given, not from a variable that could be set while the
    proxy still signs in as the main role."""
    api = SERVICES["api"]["environment"]
    assert api["LITELLM_DATABASE_URL"] == SERVICES["litellm"]["environment"]["DATABASE_URL"]
    text = (ROOT / "docker-compose.yml").read_text()
    assert "DATABASE_URL: &litellm_database_url " in text
    assert "LITELLM_DATABASE_URL: *litellm_database_url" in text
    assert "LITELLM_DB_PASSWORD" not in api and "LITELLM_DB_USER" not in api


def test_until_litellm_has_a_password_of_its_own_server_runs_are_refused(monkeypatch) -> None:
    """On this compose file the proxy signs in as its own role `litellm`, with
    LITELLM_DB_PASSWORD, or POSTGRES_PASSWORD while that is empty. The api's
    check refuses the fallback and passes a password of the role's own."""
    from src.factory import model_key

    def expand(value: str, own: str) -> str:
        return (value.replace("${LITELLM_DB_PASSWORD:-${POSTGRES_PASSWORD}}", own or "p" * 48)
                .replace("${POSTGRES_USER:-analyzer}", "analyzer")
                .replace("${POSTGRES_PASSWORD}", "p" * 48)
                .replace("${LITELLM_DB:-litellm}", "litellm"))

    monkeypatch.setenv("POSTGRES_USER", "analyzer")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p" * 48)
    template = SERVICES["litellm"]["environment"]["DATABASE_URL"]
    assert template.startswith("postgresql://litellm:")
    monkeypatch.setenv("LITELLM_DATABASE_URL", expand(template, ""))
    assert model_key.litellm_role_problem() == model_key.NO_LITELLM_ROLE
    monkeypatch.setenv("LITELLM_DATABASE_URL", expand(template, "l" * 48))
    assert model_key.litellm_role_problem() is None


def test_litellm_fetches_no_image_url() -> None:
    """The forwarder refuses media that is not inline; this is the second
    layer: LiteLLM would fetch it from a container next to postgres."""
    assert SERVICES["litellm"]["environment"]["MAX_IMAGE_URL_DOWNLOAD_SIZE_MB"] == "0"
