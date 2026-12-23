"""Where each engine may use which model source (design §16.1). These are the
product's reading of the vendors' terms; changing one is a decision, so it
breaks a test."""

from __future__ import annotations

import pytest

from src.factory.engines import (
    ENGINES,
    SERVER_NEVER_SUBSCRIPTION,
    EngineNotAllowed,
    Launch,
    ModelSource,
    check,
)
from src.factory.protocol import Placement


@pytest.mark.parametrize("engine", sorted(ENGINES))
def test_no_engine_uses_a_subscription_on_the_server(engine) -> None:
    """One reason for every engine, and not that engine's own note: the rule is
    Celmis's, whatever the vendor allows on a developer's machine."""
    with pytest.raises(EngineNotAllowed) as exc:
        check(engine, Placement.SERVER, ModelSource.SUBSCRIPTION)
    assert SERVER_NEVER_SUBSCRIPTION in str(exc.value)
    assert ENGINES[engine].terms_note not in str(exc.value)


@pytest.mark.parametrize("engine", sorted(ENGINES))
def test_every_engine_runs_on_an_api_key_everywhere(engine) -> None:
    for placement in Placement:
        check(engine, placement, ModelSource.API_KEY)


def test_a_subscription_only_where_the_vendor_allows_third_party_use() -> None:
    allowed = {name for name in ENGINES
               if ModelSource.SUBSCRIPTION in ENGINES[name].sources.get(Placement.LOCAL, ())}
    assert allowed == {"claude-code", "antigravity", "grok-build"}


@pytest.mark.parametrize("engine", ["codex", "gemini-cli", "opencode"])
def test_unconfirmed_or_absent_subscriptions_are_refused_with_the_reason(engine) -> None:
    with pytest.raises(EngineNotAllowed) as exc:
        check(engine, Placement.LOCAL, ModelSource.SUBSCRIPTION)
    assert ENGINES[engine].terms_note in str(exc.value)


def test_local_models_go_through_an_engine_without_a_vendor() -> None:
    assert {n for n, s in ENGINES.items()
            if any(ModelSource.LOCAL_MODEL in v for v in s.sources.values())} == {"opencode"}


def test_an_unknown_engine_is_refused() -> None:
    with pytest.raises(EngineNotAllowed):
        check("something-new", Placement.LOCAL, ModelSource.API_KEY)


@pytest.mark.parametrize("engine", sorted(set(ENGINES) - {"opencode"}))
@pytest.mark.parametrize("placement", list(Placement))
def test_a_refused_local_model_says_which_engine_runs_one(engine, placement) -> None:
    with pytest.raises(EngineNotAllowed) as exc:
        check(engine, placement, ModelSource.LOCAL_MODEL)
    assert "local model" in str(exc.value) and "OpenCode" in str(exc.value)


@pytest.mark.parametrize(("placement", "source"), [
    ("Server", "api_key"), ("cloud", "api_key"), ("local", "API_KEY"), ("local", "oauth")])
def test_an_unknown_placement_or_source_is_a_refusal_not_a_crash(placement, source) -> None:
    with pytest.raises(EngineNotAllowed, match="unknown"):
        check("opencode", placement, source)


def test_claude_code_runs_through_its_acp_adapter_on_the_server_and_the_cli_locally() -> None:
    from src.factory.engine_image import CLAUDE_CODE_ACP_COMMAND

    spec = ENGINES["claude-code"]
    assert spec.launch == {Placement.SERVER: Launch.ACP, Placement.LOCAL: Launch.CLAUDE_CLI}
    assert spec.acp_command == CLAUDE_CODE_ACP_COMMAND
    # On the server an API key only, never a subscription.
    assert spec.sources[Placement.SERVER] == frozenset({ModelSource.API_KEY})


def test_the_claude_note_says_what_anthropic_requires_of_the_sdk() -> None:
    note = ENGINES["claude-code"].terms_note
    assert "Agent SDK" in note and "API key" in note and "subscription" in note
