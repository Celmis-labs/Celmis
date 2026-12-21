"""Where each engine may use which model source (design §16.1). These are the
product's reading of the vendors' terms; changing one is a decision, so it
breaks a test."""

from __future__ import annotations

import pytest

from src.factory.engines import ENGINES, EngineNotAllowed, ModelSource, check
from src.factory.protocol import Placement


@pytest.mark.parametrize("engine", sorted(ENGINES))
def test_no_engine_uses_a_subscription_on_the_server(engine) -> None:
    with pytest.raises(EngineNotAllowed):
        check(engine, Placement.SERVER, ModelSource.SUBSCRIPTION)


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
