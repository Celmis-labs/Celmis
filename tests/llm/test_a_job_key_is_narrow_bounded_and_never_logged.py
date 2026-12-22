"""A LiteLLM job key (src/llm/run_keys.py), against the in-memory proxy of
tests/llm/litellm_fake.py.

How each would fail on the code before it: the key had no
``max_parallel_requests`` or ``rpm_limit`` (requests side by side all pass
LiteLLM's budget check); every 4xx was a definite no (a rotated master key
cancelled every server run); a mint had no time bound, while its caller held
database rows locked; a provider key without the ``sk-`` prefix, echoed in a
Python repr, reached the log; ``revoke_workspace_key`` left every job
deployment of the workspace, each a copy of its provider key.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pytest

from src.llm import gateway, run_keys
from tests.llm import litellm_fake

#: A provider key with no ``sk-`` prefix (Mistral's, Together's are like this).
UNPREFIXED = "Zq7Hk2Lm9Np4Rs6Tv8Wx1Yb3Cd5Ef0Gh"


@pytest.fixture
def fake(monkeypatch):
    proxy, _store = litellm_fake.install(monkeypatch)
    return proxy


def _mint(alias: str = "celmis-run-r1", ws: str = "ws-1", key: str = UNPREFIXED, **over):
    args = {"workspace_id": ws, "name": f"m--{alias}", "alias": alias,
            "model": "mistral/mistral-large-latest", "upstream_key": key, "max_budget": 2.5,
            "seconds": 600, "metadata": {"celmis_run_id": alias[len("celmis-run-"):]},
            "now": datetime(2026, 12, 22, 3, 0, tzinfo=UTC)}
    return run_keys.mint(**{**args, **over})


def test_the_key_caps_requests_at_once_and_a_minute(fake) -> None:
    minted = _mint()
    [generated] = fake.calls("/key/generate")
    assert generated.body["max_parallel_requests"] == run_keys.MAX_PARALLEL_REQUESTS
    assert generated.body["rpm_limit"] == run_keys.RPM_LIMIT
    assert generated.body["metadata"]["celmis_minted_at"] == "2026-12-22T03:00:00+00:00"
    [deployment] = fake.calls("/model/new")
    assert deployment.body["model_info"]["celmis_minted_at"] == "2026-12-22T03:00:00+00:00"
    assert minted.model == "m--celmis-run-r1"


@pytest.mark.parametrize("status", sorted(run_keys.NOT_DEFINITE))
@pytest.mark.parametrize("path", ["/key/delete", "/model/new", "/key/generate"])
def test_an_answer_about_the_proxy_not_the_request_is_not_definite(fake, path, status) -> None:
    fake.status_for[path] = status
    with pytest.raises(run_keys.RunKeyError) as exc:
        _mint()
    assert exc.value.definite is False, (path, status)


@pytest.mark.parametrize("status", [400, 404, 422])
def test_a_refusal_of_the_request_itself_is_definite(fake, status) -> None:
    fake.status_for["/model/new"] = status
    with pytest.raises(run_keys.RunKeyError) as exc:
        _mint()
    assert exc.value.definite is True
    assert fake.deployment_names() == [] and fake.live_aliases() == set()


def test_a_slow_proxy_gets_a_bounded_time_not_one_timeout_per_call(fake, caplog) -> None:
    caplog.set_level(logging.WARNING)
    fake.slow = 4.0
    with pytest.raises(run_keys.RunKeyError) as exc:
        _mint()
    assert exc.value.definite is False
    spent = len(fake.sent) * fake.slow
    assert spent <= run_keys.MINT_SECONDS + run_keys.CLEANUP_SECONDS + 2 * fake.slow, spent
    assert "litellm_gateway_out_of_time" in caplog.text
    assert fake.calls("/key/generate") == []


def test_the_scope_ends_with_the_mint(fake) -> None:
    fake.slow = 4.0
    with pytest.raises(run_keys.RunKeyError):
        _mint()
    fake.slow = 0.0
    assert gateway._DEADLINE.get() is None and gateway._REDACT.get() == ()
    assert _mint(alias="celmis-run-r2").key


def test_a_provider_key_echoed_in_any_shape_is_never_logged(fake, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    fake.status_for["/model/new"] = 400
    fake.text_for["/model/new"] = "Invalid request {request!r}"
    with pytest.raises(run_keys.RunKeyError):
        _mint()
    assert "Invalid request" in caplog.text
    assert UNPREFIXED not in caplog.text

    fake.status_for.pop("/model/new")
    fake.status_for["/key/generate"] = 400
    fake.text_for["/key/generate"] = "bad key {request!r} / " + "{request}"
    with pytest.raises(run_keys.RunKeyError):
        _mint()
    assert not [line for line in caplog.text.splitlines() if "sk-celmis-run-" in line]
    assert UNPREFIXED not in caplog.text


@pytest.mark.parametrize("text", [
    "{'litellm_params': {'model': 'm', 'api_key': 'Zq7Hk2Lm9Np4Rs6Tv8Wx1Yb3Cd5Ef0Gh'}}",
    "api_key=Zq7Hk2Lm9Np4Rs6Tv8Wx1Yb3Cd5Ef0Gh&x=1",
    '{"api_key": "Zq7Hk2Lm9Np4Rs6Tv8Wx1Yb3Cd5Ef0Gh"}',
    "'secret': 'Zq7Hk2Lm9Np4Rs6Tv8Wx1Yb3Cd5Ef0Gh'",
])
def test_the_scrubber_knows_a_repr_and_a_form_as_well_as_json(text) -> None:
    assert UNPREFIXED not in gateway._safe(text)


def test_revoking_a_workspace_takes_its_job_deployments_and_no_other(fake) -> None:
    _mint(alias="celmis-run-a1", ws="ws-a")
    _mint(alias="celmis-run-b1", ws="ws-b")
    assert len(fake.deployment_names()) == 2
    gateway.revoke_workspace_key("ws-a")
    assert fake.deployment_names() == ["m--celmis-run-b1"]


def test_job_deployments_are_found_by_their_alias_prefix(fake) -> None:
    _mint(alias="celmis-run-a1", ws="ws-a")
    found = run_keys.job_deployments("celmis-run-")
    assert [(d.alias, d.info["celmis_workspace_id"]) for d in found] == [("celmis-run-a1",
                                                                         "ws-a")]
    assert run_keys.job_deployments("celmis-job-") == []
    fake.down = True
    assert run_keys.job_deployments("celmis-run-") is None
