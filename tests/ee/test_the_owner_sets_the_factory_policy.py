# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The workspace's owner reads and changes the factory policy over the API
(``GET``/``PUT /api/factory/policy``, src/ee/factory/switch_routes.py): the
autonomy, the language, the budgets and the gates, each checked as the
pipeline reads it, the pipeline taking the change at once, and the change in
the audit log. Nobody else changes it, and a bad value changes nothing."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from src.ee.factory import policy
from tests.ee.factory_pipeline_support import API, pipeline_world
from tests.ee.factory_runner_support import WS_A, grant


@pytest.fixture
async def w(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as world:
        yield world


def _policy(w) -> policy.Policy:  # noqa: ANN001
    with Session(w.engine) as s:
        return policy.for_workspace(s, WS_A)


async def test_the_owner_moves_the_workspace_to_l1_and_the_pipeline_takes_it(w):
    h = w.h("owner_a", "ws-a")
    r = await w.client.get(f"{API}/policy", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["policy"]["autonomy"] == "L0" and body["autonomy_levels"] == ["L0", "L1", "L2"]
    assert body["defaults"] == policy.DEFAULTS
    assert "engine" not in body["editable"] and "autonomy" in body["editable"]

    r = await w.client.put(f"{API}/policy", headers=h,
                           json={"autonomy": "L1", "language": "uk", "run_budget_usd": 2})
    assert r.status_code == 200, r.text
    assert (r.json()["policy"]["autonomy"], r.json()["policy"]["language"]) == ("L1", "uk")
    pol = _policy(w)
    assert (pol.autonomy, pol.language, pol.task_cost_limit_usd) == ("L1", "uk", 10.0)
    assert pol.diff_gate is False
    [set_] = [a for a in w.audit if a["action"] == "factory.policy_set"]
    assert set_["actor_id"] == w.uid("owner_a")
    assert set_["detail"]["changed"] == {"autonomy": "L1", "language": "uk",
                                         "run_budget_usd": 2}

    # The same values again change nothing and log nothing.
    await w.client.put(f"{API}/policy", headers=h, json={"autonomy": "L1"})
    assert len([a for a in w.audit if a["action"] == "factory.policy_set"]) == 1
    # null puts a key back at its default; the other keys stay.
    r = await w.client.put(f"{API}/policy", headers=h, json={"autonomy": None})
    assert r.status_code == 200, r.text
    assert (_policy(w).autonomy, _policy(w).language) == ("L0", "uk")


@pytest.mark.parametrize("body", [
    {},
    {"autonomy": "L3"},
    {"language": "Ukrainian"},
    {"run_budget_usd": 0},
    {"max_attempts": True},
    {"verify_commands": "pytest"},
    {"autonomy": "L2", "clarify": "sometimes"},   # one bad key refuses all
    {"no_such_key": 1},
    {"engine": "opencode"},
])
async def test_a_bad_change_is_refused_and_changes_nothing(w, body):
    before = _policy(w)
    r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"), json=body)
    assert r.status_code == 422, r.text
    assert _policy(w) == before
    assert not [a for a in w.audit if a["action"] == "factory.policy_set"]


async def test_the_engine_is_left_to_its_own_route(w):
    r = await w.client.put(f"{API}/policy", headers=w.h("owner_a", "ws-a"),
                           json={"model_source": "subscription"})
    assert r.status_code == 422 and "/api/factory/engine" in r.json()["detail"]


@pytest.mark.parametrize("who", ["admin_a", "editor_a"])
async def test_only_the_people_who_give_access_read_or_change_it(w, who):
    grant(w, who)
    r = await w.client.get(f"{API}/policy", headers=w.h(who, "ws-a"))
    assert r.status_code == 403, r.text
    r = await w.client.put(f"{API}/policy", headers=w.h(who, "ws-a"), json={"autonomy": "L2"})
    assert r.status_code == 403, r.text
    assert _policy(w).autonomy == "L0"
