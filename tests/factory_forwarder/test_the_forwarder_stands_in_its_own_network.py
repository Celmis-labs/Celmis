"""Where the model forwarder stands in docker-compose.yml (design §5.3, §17.4).

Its own networks and nothing else: the engines' network and LiteLLM's, both
internal, no published port, no secret, off unless the ``factory`` profile
runs. LiteLLM is the only other service on its network. A compose file is code nothing else tests before
a deploy, so these read it.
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
        assert not _networks(name) & {"factory_engine_net", "factory_llm_net"}, name


def test_the_forwarder_is_on_the_engines_network_and_litellms_and_nothing_else() -> None:
    fwd = SERVICES["factory-forwarder"]
    assert _networks("factory-forwarder") == {"factory_engine_net", "factory_llm_net"}
    assert fwd["networks"]["factory_engine_net"]["aliases"] == ["factory-forwarder"]
    for net in ("factory_engine_net", "factory_llm_net"):
        assert NETWORKS[net]["internal"] is True, net
    assert "ports" not in fwd and "volumes" not in fwd


def test_litellm_is_the_forwarders_only_neighbour_on_its_network() -> None:
    on_llm_net = {name for name in SERVICES if "factory_llm_net" in _networks(name)}
    assert on_llm_net == {"factory-forwarder", "litellm"}
    # LiteLLM keeps `default`: postgres, the api, and the provider's internet.
    assert _networks("litellm") == {"default", "factory_llm_net"}
    # Nothing but the forwarder is on the engines' network in compose: the
    # engine containers join it at run time, by its name.
    assert {n for n in SERVICES if "factory_engine_net" in _networks(n)} == {"factory-forwarder"}
    # One per installation: compose only warns when a named network is
    # another project's, and joins it.
    assert NETWORKS["factory_engine_net"]["name"] == (
        "${CELMIS_FACTORY_ENGINE_NETWORK:-${COMPOSE_PROJECT_NAME}-factory-engines}")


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


def test_while_litellm_signs_in_as_the_main_role_server_runs_are_refused(monkeypatch) -> None:
    """On this compose file as it stands, the proxy's URL names POSTGRES_USER,
    so the api's check refuses; it passes once that URL names a role of the
    proxy's own with a password of its own."""
    from src.factory import model_key

    def expand(value: str) -> str:
        return (value.replace("${POSTGRES_USER:-analyzer}", "analyzer")
                .replace("${POSTGRES_PASSWORD}", "p" * 48)
                .replace("${LITELLM_DB:-litellm}", "litellm"))

    monkeypatch.setenv("POSTGRES_USER", "analyzer")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p" * 48)
    url = expand(SERVICES["litellm"]["environment"]["DATABASE_URL"])
    monkeypatch.setenv("LITELLM_DATABASE_URL", url)
    assert model_key.litellm_role_problem() == model_key.NO_LITELLM_ROLE
    monkeypatch.setenv("LITELLM_DATABASE_URL",
                       f"postgresql://litellm:{'l' * 48}@postgres:5432/litellm")
    assert model_key.litellm_role_problem() is None


def test_litellm_fetches_no_image_url() -> None:
    """The forwarder refuses media that is not inline; this is the second
    layer: LiteLLM would fetch it from a container next to postgres."""
    assert SERVICES["litellm"]["environment"]["MAX_IMAGE_URL_DOWNLOAD_SIZE_MB"] == "0"
