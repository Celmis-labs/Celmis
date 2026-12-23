# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Local mode and the engines, end to end (release test plan, section 4,
items LM1–LM6 and E1).

The world is the e2e one (``e2e_world``): the licensed factory routes, the AGPL
task and run pages, a fake git host, and the real ACP engine running a fake
agent behind the real runner API. A local runner is registered the way
``analyzer runner login`` registers one, without the browser; ``FakeRunner``
plays the companion's loop, and for a local run pushes the branch the API
assigned to the host the claim names.

For the engines, the engine is the product's own (``engine_for`` with its
spec from the terms table, its environment from ``model_setup`` and
``engine_env``); only the program it starts is the fake agent, standing in for
``codex-acp``, ``agy acp`` and the rest. Where a claim carries the run's model
endpoint (integration: the forwarder and a key made for the run), the engine
is set up from the claim, as the server runner sets it up.

Not here (category C): the browser sign-in of ``analyzer runner login`` and
the token in the OS key store (LM1), the first-run and check-command
confirmation in the local terminal (LM3), the editor extension opening a
terminal with ``claude`` (LM5), the ``.vsix`` in VS Code and Grok Build (LM6),
and real engine binaries against real vendors (E1).
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from src.factory.engine_registry import NotAnAcpEngine
from tests.ee.factory_e2e_support import (
    API,
    ENGINE,
    FAKE_AGENT,
    REPO,
    RUNNER,
    FakeRunner,
    claim_spec,
    create_task,
    e2e_world,
    gap,
    gap_unless,
    grant_access,
    land_patches,
    make_engine,
    needs_integration,
    register_local,
    run_row,
    seed_run,
    task_key,
)
from tests.ee.factory_runner_support import WS_A, server_runner

PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."
#: What a runner's own environment may hold and no engine may see.
#: Not shaped like real tokens (ghp_ and 36 letters or digits, Anthropic's
#: sk-ant-api03-…): no scanner takes them for leaked ones.
RUNNER_SECRETS = {
    "GITHUB_TOKEN": "ghp_e2e-local-fake-never-leaks",
    "ANTHROPIC_API_KEY": "sk-ant-e2e-fake-own-key",
}
#: The proxy a run reaches its model through, with a key made for the run.
PROXY = ("https://llm-proxy.test:4000", "sk-celmis-run-e2e-virtual-key", "e2e-model")


def older(w, run_id: str, by: timedelta = timedelta(hours=1)) -> None:
    """Make ``run_id`` the oldest in the queue (``created_at`` counts seconds)."""
    from src.db.models import FactoryRun

    with Session(w.engine) as s:
        s.get(FactoryRun, run_id).created_at = datetime.now(UTC) - by
        s.commit()


def actions(w, action: str) -> list[dict]:
    return [a for a in w.audit if a["action"] == action]


def product_engine(scenario: str, **options):  # noqa: ANN201
    """The engine the product picks for a claim (``engine_registry.engine_for``:
    the terms table, then the ACP spec of that engine), with only its program
    swapped for the fake agent's ``scenario``."""
    from src.factory.acp_engine import standard_permissions
    from src.factory.engine_registry import engine_for

    def for_claim(claim):  # noqa: ANN001, ANN202
        options.setdefault("permissions", standard_permissions())
        options.setdefault("request_timeout", 20.0)
        engine = engine_for(claim.engine, claim.placement, claim.model_source, **options)
        engine.spec = dataclasses.replace(
            engine.spec, acp_command=(sys.executable, "-I", str(FAKE_AGENT), scenario))
        return engine

    return for_claim


def claim_endpoint(claim):  # noqa: ANN001, ANN201
    """The model endpoint the claim itself carries (integration: a server run
    on an API key or a local model gets the forwarder, its own key and its
    model), as the server runner reads it; None when it carries none."""
    if not getattr(claim, "model_key", None):
        return None
    from src.factory.runner_work import endpoint_from_claim

    return endpoint_from_claim(claim)


def product_env(endpoint):  # noqa: ANN001, ANN201
    """The engine's whole environment as the product builds it for a claim:
    ``model_setup`` over ``engine_env``'s allowlist of the runner's own. The
    endpoint is the claim's own where it carries one (integration), else
    ``endpoint``, the proxy and key the test names for the run (main, and a
    local run); nothing for a subscription."""
    from src.factory.engine_registry import ModelEndpoint, engine_env, model_setup

    given = ModelEndpoint(*endpoint) if endpoint else None

    def env_for(claim, home):  # noqa: ANN001, ANN202
        ep = claim_endpoint(claim) or given
        setup = model_setup(claim.engine, claim.placement, claim.model_source, ep, home)
        env_for.setup = setup
        return engine_env(home, setup)

    return env_for


def _said(worked, word: str) -> list[str]:  # noqa: ANN001
    line = next(t for t in worked.messages.splitlines() if t.startswith(f"{word} "))
    return json.loads(line[len(word) + 1:])


def reported_env(worked) -> list[str]:  # noqa: ANN001
    return _said(worked, "ENV")


def short_hash(value: str) -> str:
    """What the fake agent says of each value it was started with."""
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def workspace_own_key() -> str:
    """The provider key the runner world stores for each workspace
    (integration: tests/llm/litellm_fake.py), which no claim or engine may
    hold: the run's key stands for it on LiteLLM."""
    import inspect

    from tests.llm import litellm_fake

    return inspect.signature(litellm_fake.give_workspace_a_key).parameters["key"].default


def serve_a_local_model(monkeypatch) -> None:  # noqa: ANN001
    """What a server run on a local model needs on the integration branch: the
    workspace's agent profile on an OpenAI-compatible server (its owner's LLM
    settings) on a host the operator lists in CELMIS_FACTORY_MODEL_HOSTS (a
    LAN address); otherwise the run is refused its key and cancelled
    (``model_key.NOT_LOCAL``). Main mints no key, so it needs nothing."""
    if importlib.util.find_spec("src.factory.model_key") is None:
        return
    from src.api.routers.llm import (
        _load_workspace_config,
        _save_workspace_config,
        workspace_config_lock,
    )
    from src.factory import model_key
    from src.llm import litellm_proxy

    monkeypatch.setenv(model_key.ENV_MODEL_HOSTS, "ollama.lan")
    monkeypatch.setattr(litellm_proxy, "_resolve", lambda host, port: ["10.0.0.7"])
    with workspace_config_lock(WS_A):
        blob = _load_workspace_config(WS_A)
        blob["profiles"] = {**(blob.get("profiles") or {}), "agent": {
            "provider": "openai_compatible", "model": "qwen3-coder",
            "base_url": "http://ollama.lan:11434/v1"}}
        _save_workspace_config(blob, updated_by="test", workspace_id=WS_A)

# ─── LM1: a device registers as a local runner ───────────────────────


async def test_registering_a_device_makes_a_local_runner_with_a_runner_token(
        tmp_path, monkeypatch):
    """LM1: ``analyzer runner login``'s registration, without the browser: the
    API makes a LOCAL runner of the signed-in person with a ``cfr_`` token,
    shown once and kept as a hash, audited with who registered it. The token
    claims; a runner asking to be a server runner is refused (422); a client
    that names no protocol version is told to update (426)."""
    from src.db.models import FactoryRunner
    from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_SUPPORTED, PROTOCOL_VERSION

    async with e2e_world(tmp_path, monkeypatch) as w:
        assert (await grant_access(w, "editor_a")).status_code == 204
        body = {"name": "editor-laptop", "placement": "local",
                "engines": [{"name": ENGINE, "version": "1.2.3"}], "os": "darwin",
                "repo_slugs": [REPO]}
        headers = {**w.h("editor_a", "ws-a"), PROTOCOL_HEADER: str(PROTOCOL_VERSION)}
        r = await w.client.post(f"{RUNNER}/register", headers=headers, json=body)
        assert r.status_code == 201, r.text
        assert r.headers["cache-control"] == "no-store"
        out = r.json()
        assert out["token"].startswith("cfr_") and out["protocol"] == PROTOCOL_VERSION
        with Session(w.engine) as s:
            row = s.get(FactoryRunner, out["runner_id"])
            assert (row.placement, row.owner_user_id, row.repo_slugs) == (
                "local", w.uid("editor_a"), [REPO])
            assert row.capabilities == {"engines": [{"name": ENGINE, "version": "1.2.3"}],
                                        "os": "darwin"}
            assert out["token"] not in (row.token_hash, row.name, str(row.capabilities))
        [audited] = actions(w, "factory.runner_registered")
        assert (audited["actor_id"], audited["target"]) == (
            w.uid("editor_a"), f"runner:{out['runner_id']}")
        assert audited["detail"] == {"placement": "local", "name": "editor-laptop",
                                     "repos": [REPO]}
        assert out["token"] not in json.dumps(w.audit, default=str)

        nothing = await FakeRunner(w, out["token"]).claim()
        assert nothing.status_code == 204, "the token claims; there is nothing yet"

        server = await w.client.post(f"{RUNNER}/register", headers=headers,
                                     json={**body, "placement": "server"})
        assert server.status_code == 422, server.text
        old = await w.client.post(f"{RUNNER}/register", headers=w.h("editor_a", "ws-a"),
                                  json=body)
        assert old.status_code == 426
        low, high = PROTOCOL_SUPPORTED
        assert old.json()["detail"]["supported"] == {"min": low, "max": high}
        assert len(actions(w, "factory.runner_registered")) == 1


async def test_a_runner_token_registers_nothing_and_only_its_owner_revokes_the_device(
        tmp_path, monkeypatch):
    """LM1: the device's token is a runner's, not a person's: under the real
    sign-in it registers no further runner (401). Another member cannot revoke
    the device (404, as for none); its owner can, and then the token opens
    nothing (401)."""
    from src.api.deps import get_current_user
    from src.factory.protocol import PROTOCOL_HEADER, PROTOCOL_VERSION

    async with e2e_world(tmp_path, monkeypatch) as w:
        assert (await grant_access(w, "editor_a")).status_code == 204
        runner_id, token = await register_local(w, "editor_a")

        override = w.app.dependency_overrides.pop(get_current_user)
        try:
            r = await w.client.post(f"{RUNNER}/register", headers={
                "Authorization": f"Bearer {token}", "X-Workspace": "ws-a",
                PROTOCOL_HEADER: str(PROTOCOL_VERSION)}, json={
                "name": "from-the-agent", "engines": [{"name": ENGINE}], "repo_slugs": [REPO]})
            assert (r.status_code, r.json()["detail"]) == (401, "Invalid token"), r.text
        finally:
            w.app.dependency_overrides[get_current_user] = override
        assert len(actions(w, "factory.runner_registered")) == 1

        other = await w.client.post(f"{RUNNER}/runners/{runner_id}/revoke",
                                    headers=w.h("member_a", "ws-a"))
        assert (other.status_code, other.json()["detail"]) == (404, "no such runner")
        assert (await FakeRunner(w, token).claim()).status_code == 204
        mine = await w.client.post(f"{RUNNER}/runners/{runner_id}/revoke",
                                   headers=w.h("editor_a", "ws-a"))
        assert mine.status_code == 204, mine.text
        assert (await FakeRunner(w, token).claim()).status_code == 401
        [revoked] = actions(w, "factory.runner_revoked")
        assert (revoked["actor_id"], revoked["target"]) == (
            w.uid("editor_a"), f"runner:{runner_id}")

# ─── LM2: the companion takes only its owner's runs ──────────────────


async def test_the_companion_takes_only_its_owners_run_and_pushes_the_branch_it_was_given(
        tmp_path, monkeypatch):
    """LM2: editor_a (given access) starts a task; owner_a's companion is not
    handed its run (204, the run stays pending). editor_a's companion is handed
    it ahead of an older run of owner_a's, works it with the engine, pushes
    ``celmis/…`` to the host the claim names and reports it; the host has the
    branch at that commit and the run page shows it complete. owner_a's own
    run is still there for owner_a's companion."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        assert (await grant_access(w, "editor_a")).status_code == 204
        _, owners = await register_local(w, "owner_a")
        _, editors = await register_local(w, "editor_a")
        owner_laptop, editor_laptop = FakeRunner(w, owners), FakeRunner(w, editors)
        made = await create_task(w, "editor_a")
        assert made.status_code == 201, made.text
        task_id = made.json()["id"]
        assert made.json()["accountable_user"]["id"] == w.uid("editor_a")
        theirs = seed_run(w, task_id, stage="implement", placement="local", plan=PLAN)

        assert (await owner_laptop.claim()).status_code == 204
        row = run_row(w, theirs)
        assert (row.status, row.runner_id) == ("pending", None), "left for its owner"

        own_task = (await create_task(w, title="Owner's own")).json()["id"]
        owners_run = seed_run(w, own_task, placement="local")
        older(w, owners_run)
        done = await editor_laptop.work(make_engine("implement"))
        assert done.run_id == theirs, "an older run of another person's is passed over"
        assert done.claim.repos[0].remote_url == w.host.url
        assert done.claim.branch == f"celmis/{task_key(task_id)}-a1"
        assert done.result_status == 200, done.result
        [pushed] = done.result["pushed"]
        assert pushed["branch"] == done.claim.branch

        refs = w.host.refs()
        assert refs[f"refs/heads/{done.claim.branch}"] == pushed["head_sha"]
        assert refs["refs/heads/main"] == w.host.base_sha, "main is never touched"
        assert w.host.show(pushed["head_sha"], "README.md") == "hello world\n"
        row = run_row(w, theirs)
        assert row.status == "complete"
        assert row.result["pushed"] == [pushed]
        assert "lease" not in row.result
        page = await w.client.get(f"{API}/runs/{theirs}", headers=w.h("editor_a", "ws-a"))
        assert page.status_code == 200, page.text
        assert (page.json()["status"], page.json()["placement"], page.json()["branch"]) == (
            "complete", "local", done.claim.branch)

        got = await owner_laptop.claim()
        assert got.status_code == 200, got.text
        assert got.json()["run_id"] == owners_run


async def test_a_local_result_naming_another_branch_or_repository_is_refused(
        tmp_path, monkeypatch):
    """LM2: a local run reports only the branch the API assigned, on the run's
    own repositories, in the local shape: anything else is refused (422) and
    the run keeps going; the right report ends it."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = await register_local(w, "owner_a")
        laptop = FakeRunner(w, token)
        run_id = seed_run(w, task_id, stage="implement", placement="local", plan=PLAN)
        got = await laptop.claim()
        assert got.status_code == 200, got.text
        lease, branch = got.json()["lease"], got.json()["branch"]
        sha = w.host.base_sha
        base = {"placement": "local", "lease": lease, "outcome": "complete",
                "summary": "done"}

        refused = [
            ({**base, "pushed": [{"repo_slug": REPO, "branch": "celmis/someone-else",
                                  "head_sha": sha}]},
             "celmis/someone-else is not the branch this run was given"),
            ({**base, "pushed": [{"repo_slug": "github_bco-b_secret", "branch": branch,
                                  "head_sha": sha}]},
             "github_bco-b_secret is not a repository of this run"),
            ({**base, "placement": "server", "patches": []}, "a result from the other placement"),
        ]
        for body, why in refused:
            r = await laptop.post(run_id, "result", body)
            assert (r.status_code, r.json()["detail"]) == (422, why), r.text
        outside = await laptop.post(run_id, "result", {
            **base, "pushed": [{"repo_slug": REPO, "branch": "main", "head_sha": sha}]})
        assert outside.status_code == 422, "a branch outside celmis/ is not even read"
        row = run_row(w, run_id)
        assert (row.status, row.result) == ("active", {}), "nothing refused was stored"

        ok = await laptop.post(run_id, "result", {
            **base, "pushed": [{"repo_slug": REPO, "branch": branch, "head_sha": sha}]})
        assert ok.status_code == 200, ok.text
        assert run_row(w, run_id).status == "complete"


async def test_a_plan_run_reports_no_pushed_branch(tmp_path, monkeypatch):
    """LM2: a plan run was given no branch, so a local report of one is refused."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = await register_local(w, "owner_a")
        laptop = FakeRunner(w, token)
        run_id = seed_run(w, task_id, placement="local")
        lease = (await laptop.claim()).json()["lease"]
        r = await laptop.post(run_id, "result", {
            "placement": "local", "lease": lease, "outcome": "complete", "summary": "planned",
            "pushed": [{"repo_slug": REPO, "branch": "celmis/x-a1",
                        "head_sha": w.host.base_sha}]})
        assert (r.status_code, r.json()["detail"]) == (
            422, "celmis/x-a1 is not the branch this run was given")

# ─── LM4: claude starts with user settings only ──────────────────────


@pytest.mark.parametrize("asked", [["project"], ["local"]])
async def test_a_local_run_asking_for_project_or_local_settings_is_cancelled_not_handed_out(
        tmp_path, monkeypatch, asked):
    """LM4: whether a repository's own settings (and so its hooks) load is the
    developer's choice on the laptop, never the instance's. A run whose claim
    asks for them is cancelled with the rule it breaks (not its value) and
    audited; the companion is handed the next run, which loads user settings
    only, and works it."""
    from src.ee.factory.runner_service import INVALID_SPEC_REASON

    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        other_task = (await create_task(w, title="Another")).json()["id"]
        _, token = await register_local(w, "owner_a")
        bad = seed_run(w, task_id, placement="local",
                       spec=claim_spec(w, "local", setting_sources=asked))
        older(w, bad)
        good = seed_run(w, other_task, placement="local",
                        spec=claim_spec(w, "local", setting_sources=["user"]))

        worked = await FakeRunner(w, token).work(make_engine("plan"))
        assert worked.run_id == good
        assert worked.claim.setting_sources == ["user"] and worked.claim.settings == ["user"]
        assert worked.result_status == 200, worked.result
        row = run_row(w, bad)
        assert (row.status, row.runner_id) == ("cancelled", None)
        assert row.status_reason.startswith(f"{INVALID_SPEC_REASON}: "), row.status_reason
        assert "developer's choice" in row.status_reason
        assert str(asked) not in row.status_reason
        [cancelled] = actions(w, "factory.run_cancelled")
        assert (cancelled["target"], cancelled["detail"]["reason"]) == (
            f"run:{bad}", row.status_reason)


async def test_a_local_claim_loads_user_settings_by_default_and_a_server_one_none(
        tmp_path, monkeypatch):
    """LM4: a local claim that says nothing loads user settings only; a server
    run that asks for any settings file is cancelled with the reason."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = await register_local(w, "owner_a")
        seed_run(w, task_id, placement="local")
        got = await FakeRunner(w, token).claim()
        assert got.status_code == 200, got.text
        from src.factory.protocol import Claim

        assert Claim.model_validate(got.json()).settings == ["user"]

        server_task = (await create_task(w, title="On the server")).json()["id"]
        asks = seed_run(w, server_task, spec=claim_spec(w, "server", setting_sources=["user"]))
        assert (await FakeRunner(w, server_runner(w)[1]).claim()).status_code == 204
        row = run_row(w, asks)
        assert row.status == "cancelled"
        assert "a server runner loads no settings files" in row.status_reason


@gap("no runner engine starts Claude Code on a developer's machine, on either branch: "
     "engine_for refuses it (NotAnAcpEngine: locally it keeps its own `claude -p` path) and "
     "nothing launches `claude -p` with the claim's setting sources", raises=NotAnAcpEngine)
async def test_a_local_claude_code_run_starts_claude_with_user_settings_only(
        tmp_path, monkeypatch):
    """LM4 and E1 (Claude Code locally on a subscription): the companion is
    handed the run and starts the developer's own ``claude`` with the user
    settings only, and the run completes."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = await register_local(w, "owner_a")
        run_id = seed_run(w, task_id, placement="local", engine="claude-code",
                          model_source="subscription")
        worked = await FakeRunner(w, token, engines=["claude-code"]).work(product_engine("plan"))
        assert worked.claim.settings == ["user"]
        assert worked.result_status == 200, worked.result
        assert run_row(w, run_id).status == "complete"

# ─── E1: engines × placements × model sources ────────────────────────

#: The engines a server run on an API key can reach its model with: on the
#: integration branch, those the model forwarder serves (``model_key``; a run
#: of another is cancelled with ``ENGINE_NOT_SERVED``); on main, every engine
#: the terms allow there (None).
SERVED_ON_THE_SERVER = (
    importlib.import_module("src.factory.model_key").SERVED_ENGINES
    if importlib.util.find_spec("src.factory.model_key") is not None else None)


def _served(engine: str, placement: str, source: str) -> bool:
    return (SERVED_ON_THE_SERVER is None or (placement, source) != ("server", "api_key")
            or engine in SERVED_ON_THE_SERVER)


#: Cells the terms allow, one per engine of the plan's list, run through ACP on
#: main. (Claude Code is apart: its own path on main.) Each is worked to its
#: end, unless the forwarder does not serve it (:func:`_served`).
WORKED_CELLS = [
    ("opencode", "server", "api_key", PROXY),
    ("opencode", "server", "local_model", PROXY),
    ("codex", "server", "api_key", PROXY),
    ("gemini-cli", "server", "api_key", PROXY),
    ("grok-build", "server", "api_key", PROXY),
    ("codex", "local", "api_key", None),
    ("antigravity", "local", "subscription", None),
    ("grok-build", "local", "subscription", None),
    ("opencode", "local", "local_model", PROXY),
]


@pytest.mark.parametrize(("engine", "placement", "source", "endpoint"), WORKED_CELLS,
                         ids=[f"{e}-{p}-{s}" for e, p, s, _ in WORKED_CELLS])
async def test_each_engine_the_terms_allow_is_handed_its_run_and_completes_a_small_task(
        tmp_path, monkeypatch, engine, placement, source, endpoint):
    """E1: a run on (engine, placement, model source) is handed to a runner of
    that placement that has the engine; the product's engine for it (its spec,
    its model setup through the proxy with the run's key, or nothing for a
    subscription) completes a plan; the run page names the engine and source.
    The engine sees the setup's variables and none of the runner's secrets.

    Where the claim carries the run's model endpoint (integration: a server
    run gets the forwarder and a key made for it), the engine is set up from
    the claim: it holds that key, and never the workspace's own provider key.
    Where the model forwarder does not serve the cell (integration: a server
    run on an API key of an engine whose model API it does not pass), the run
    is handed to no runner and is cancelled with that reason instead. A
    server run on a local model is set up as the product expects there
    (:func:`serve_a_local_model`)."""
    from src.factory.protocol import Placement

    for name, value in RUNNER_SECRETS.items():
        monkeypatch.setenv(name, value)
    async with e2e_world(tmp_path, monkeypatch) as w:
        if (placement, source) == ("server", "local_model"):
            serve_a_local_model(monkeypatch)
        task_id = (await create_task(w)).json()["id"]
        token = (server_runner(w)[1] if placement == "server"
                 else (await register_local(w, "owner_a"))[1])
        run_id = seed_run(w, task_id, placement=placement, engine=engine, model_source=source)
        if not _served(engine, placement, source):
            not_served = importlib.import_module("src.factory.model_key").ENGINE_NOT_SERVED
            got = await FakeRunner(w, token, engines=[engine]).claim()
            assert got.status_code == 204, got.text
            row = run_row(w, run_id)
            assert (row.status, row.runner_id) == ("cancelled", None)
            assert row.status_reason, "the run says why"
            assert not_served.format(engine=engine).startswith(row.status_reason), (
                row.status_reason)
            return
        env = product_env(endpoint)

        worked = await FakeRunner(w, token, engines=[engine]).work(
            product_engine("env"), env_for=env)
        assert worked.run_id == run_id
        assert (worked.claim.engine, worked.claim.placement, worked.claim.model_source) == (
            engine, Placement(placement), source)
        assert worked.result_status == 200, worked.result
        assert PLAN in worked.messages

        names = set(reported_env(worked))
        assert set(env.setup.env) | {"HOME"} <= names
        assert not names & set(RUNNER_SECRETS), names & set(RUNNER_SECRETS)
        assert "DATABASE_URL" not in names
        if endpoint is None:
            # A subscription, or the developer's own key on their machine:
            # their own program signs itself in; nothing comes from Celmis.
            assert not env.setup.env
            assert not [n for n in names if "KEY" in n or "TOKEN" in n], names
        else:
            assert env.setup.env, "the engine is pointed at the proxy with the run's key"
        for value in RUNNER_SECRETS.values():
            assert value not in worked.messages
        if claim_endpoint(worked.claim) is not None:
            # The run's own key is in what the engine was started with (a
            # variable, or a config the engine reads from one), and the
            # engine got exactly that value; the workspace's key is nowhere.
            key, own = worked.claim.model_key, workspace_own_key()
            carrying = [v for v in worked.env.values() if key in v]
            assert carrying or any(key in t for t in env.setup.files.values()), env.setup
            hashes = set(_said(worked, "HASHES"))
            assert all(short_hash(v) in hashes for v in carrying), "the run's key reached it"
            assert own not in worked.claim.model_dump_json()
            assert own not in json.dumps(worked.env) + json.dumps(env.setup.files)
            assert short_hash(own) not in hashes

        page = (await w.client.get(f"{API}/runs/{run_id}", headers=w.h("owner_a", "ws-a"))).json()
        assert (page["status"], page["engine"], page["placement"], page["model_source"]) == (
            "complete", engine, placement, source)


@pytest.mark.parametrize(("engine", "placement", "source"), [
    ("opencode", "server", "api_key"), ("grok-build", "local", "subscription")])
async def test_one_engine_per_placement_implements_a_task_onto_the_host(
        tmp_path, monkeypatch, engine, placement, source):
    """E1: one small task to the code for an engine of each placement: on the
    server the series lands as bot commits on refs/celmis; locally the
    companion pushes the branch it was given."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        token = (server_runner(w)[1] if placement == "server"
                 else (await register_local(w, "owner_a"))[1])
        seed_run(w, task_id, stage="implement", placement=placement, engine=engine,
                 model_source=source, plan=PLAN)
        done = await FakeRunner(w, token, engines=[engine]).work(
            product_engine("implement"),
            env_for=product_env(PROXY if placement == "server" else None))
        assert done.result_status == 200, done.result
        assert run_row(w, done.run_id).status == "complete"
        if placement == "server":
            shas = land_patches(w, done)
            assert w.host.celmis_refs() == {f"refs/celmis/{task_key(task_id)}-a1": shas[-1]}
            head = shas[-1]
        else:
            [pushed] = done.result["pushed"]
            head = pushed["head_sha"]
            assert w.host.celmis_refs() == {f"refs/heads/{done.claim.branch}": head}
        assert w.host.show(head, "README.md") == "hello world\n"
        assert "return 42" in w.host.show(head, "src/feature.py")


async def test_claude_code_is_handed_out_on_an_api_key_on_the_server_and_a_subscription_locally(
        tmp_path, monkeypatch):
    """E1: the API hands out Claude Code where the terms allow it: on the
    server on an API key, with no settings file, and on the developer's own
    machine on their subscription, with user settings only."""
    from src.factory.protocol import Claim

    async with e2e_world(tmp_path, monkeypatch) as w:
        server_task = (await create_task(w)).json()["id"]
        local_task = (await create_task(w, title="Locally")).json()["id"]
        on_server = seed_run(w, server_task, engine="claude-code", model_source="api_key")
        on_laptop = seed_run(w, local_task, placement="local", engine="claude-code",
                             model_source="subscription")
        server = FakeRunner(w, server_runner(w)[1], engines=["claude-code"])
        laptop = FakeRunner(w, (await register_local(w, "owner_a"))[1], engines=["claude-code"])
        for runner, run_id, settings in ((server, on_server, []), (laptop, on_laptop, ["user"])):
            got = await runner.claim()
            assert got.status_code == 200, got.text
            claim = Claim.model_validate(got.json())
            assert (claim.run_id, claim.engine, claim.settings) == (run_id, "claude-code", settings)


@needs_integration
async def test_claude_code_on_the_server_runs_through_acp_on_the_runs_model_key(
        tmp_path, monkeypatch):
    """E1 (integration): on the server Claude Code is an ACP engine (Anthropic's
    adapter) pointed at the forwarder with the run's own key; it completes a
    plan run."""
    from src.factory.engine_registry import ModelEndpoint, engine_env, model_setup
    from src.factory.engines import EngineStart
    from src.factory.protocol import Claim, EventType

    claim = Claim.model_validate({
        "run_id": "00000000-0000-4000-8000-0000000000e1", "lease": "l" * 32,
        "task_id": "t", "placement": "server", "stage": "plan", "engine": "claude-code",
        "model_source": "api_key", "title": "Say hello", "budget_usd": 2.0,
        "deadline_seconds": 600,
        "repos": [{"slug": REPO, "base_sha": "a" * 40, "bundle_url": f"{RUNNER}/runs/bundle"}]})
    home = tmp_path / "home"
    home.mkdir()
    setup = model_setup("claude-code", "server", "api_key", ModelEndpoint(*PROXY), home)
    assert any(name.startswith("ANTHROPIC_") for name in setup.env), setup.env
    engine = product_engine("plan")(claim)
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "README.md").write_text("hello\n")
    session = await engine.start(EngineStart(claim=claim, workdir=tree,
                                             env=engine_env(home, setup)))
    try:
        said = "".join([e.text async for e in session.events() if e.type is EventType.MESSAGE])
    finally:
        await session.stop()
    assert PLAN in said


REFUSED_CELLS = [
    ("codex", "subscription", "an OpenAI API key only"),
    ("gemini-cli", "subscription", "use an API key"),
    ("opencode", "subscription", "No subscription of its own"),
    ("claude-code", "local_model", "these do: OpenCode"),
]


@pytest.mark.parametrize(("engine", "source", "says"), REFUSED_CELLS,
                         ids=[f"{e}-{s}" for e, s, _ in REFUSED_CELLS])
async def test_a_cell_the_terms_refuse_is_cancelled_with_an_honest_reason(
        tmp_path, monkeypatch, engine, source, says):
    """E1: a local run on a cell the terms refuse is handed to no runner; it is
    cancelled with the terms' reason, which the run page shows and the audit
    log records."""
    from src.factory.engines import EngineNotAllowed, check

    with pytest.raises(EngineNotAllowed) as terms:
        check(engine, "local", source)
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        _, token = await register_local(w, "owner_a")
        run_id = seed_run(w, task_id, placement="local", engine=engine, model_source=source)
        assert (await FakeRunner(w, token, engines=[engine]).claim()).status_code == 204
        row = run_row(w, run_id)
        assert (row.status, row.runner_id) == ("cancelled", None)
        assert row.status_reason == str(terms.value)
        assert says in row.status_reason
        page = (await w.client.get(f"{API}/runs/{run_id}", headers=w.h("owner_a", "ws-a"))).json()
        assert (page["status"], page["status_reason"]) == ("cancelled", str(terms.value))
        [cancelled] = actions(w, "factory.run_cancelled")
        assert (cancelled["target"], cancelled["detail"]["reason"]) == (
            f"run:{run_id}", str(terms.value))


async def test_a_subscription_run_on_the_server_cannot_even_be_queued(tmp_path, monkeypatch):
    """E1: Claude Code on the server on a subscription: the database refuses
    the run whatever writes it, so no server runner is ever handed one."""
    import sqlalchemy as sa

    from src.factory.engines import SERVER_NEVER_SUBSCRIPTION, EngineNotAllowed, check

    with pytest.raises(EngineNotAllowed) as terms:
        check("claude-code", "server", "subscription")
    assert SERVER_NEVER_SUBSCRIPTION in str(terms.value)
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        with pytest.raises(sa.exc.IntegrityError, match="no_subscription_on_server"):
            seed_run(w, task_id, engine="claude-code", model_source="subscription")
        got = await FakeRunner(w, server_runner(w)[1], engines=["claude-code"]).claim()
        assert got.status_code == 204
        page = (await w.client.get(f"{API}/tasks/{task_id}", headers=w.h("owner_a", "ws-a")))
        assert page.json()["runs"] == []


#: A pending server run on an engine no fresh server runner offers: the
#: integration branch cancels it with this reason (main leaves it pending).
ENGINE_NOT_OFFERED = getattr(importlib.import_module("src.ee.factory.runner_service"),
                             "ENGINE_NOT_OFFERED", None)


async def test_a_run_for_an_engine_the_runner_lacks_waits_for_one_that_has_it(
        tmp_path, monkeypatch):
    """E1: a runner without the run's engine is handed nothing; a run on an
    engine this build does not know stays pending, uncancelled (a newer
    replica may know it). A run on a known engine: on main it waits, pending,
    for a runner that has it; on the integration branch, once a server runner
    has offered its engines, a server run on an engine none of them offers is
    cancelled with ENGINE_NOT_OFFERED rather than held for ever. A runner
    with the engine is handed the task's run."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        unknown_task = (await create_task(w, title="Newer engine")).json()["id"]
        run_id = seed_run(w, task_id)
        newer = seed_run(w, unknown_task, engine="some-future-agent")
        _, token = server_runner(w)
        for engines in (["codex"], ["some-future-agent"], []):
            got = await FakeRunner(w, token, engines=engines).claim()
            assert got.status_code == 204, (engines, got.text)
        row = run_row(w, newer)
        assert (row.status, row.status_reason, row.runner_id) == ("pending", "", None)
        row = run_row(w, run_id)
        if ENGINE_NOT_OFFERED is not None:
            reason = ENGINE_NOT_OFFERED.format(engine=ENGINE)
            assert (row.status, row.status_reason, row.runner_id) == ("cancelled", reason, None)
            [cancelled] = actions(w, "factory.run_cancelled")
            assert (cancelled["target"], cancelled["detail"]["reason"]) == (
                f"run:{run_id}", reason)
            run_id = seed_run(w, task_id, attempt=2)
        else:
            assert (row.status, row.status_reason, row.runner_id) == ("pending", "", None)
            assert not actions(w, "factory.run_cancelled")

        worked = await FakeRunner(w, token, engines=["codex", ENGINE]).work(make_engine("plan"))
        assert worked.run_id == run_id and worked.result_status == 200, worked.result
        assert run_row(w, newer).status == "pending"


#: The quality note the UI shows beside a run on a local model (integration:
#: ``LocalModelNote``), in English; "" where the UI has none.
WEB = Path(__file__).resolve().parents[2] / "web"
_EN = WEB / "lib" / "i18n" / "messages" / "en.json"
QUALITY_NOTE = (json.loads(_EN.read_text()).get("factory.localModel.body", "")
                if _EN.is_file() else "")


@gap_unless(bool(QUALITY_NOTE), "no quality note for local models: the engines table, the "
            "claim, the factory pages and the UI carry none", raises=AssertionError)
async def test_the_quality_note_for_local_models_is_shown(tmp_path, monkeypatch):
    """E1 (integration): a run on a local model says, where a person reads
    it, that local models do less well than frontier ones. The note is the
    UI's (``LocalModelNote`` on the task and run pages), shown for a run whose
    ``model_source`` the API gives as ``local_model``; no Python test renders
    a page, so the test reads what the API gives and the pages that show it."""
    assert QUALITY_NOTE, "the UI has no quality note for local models"
    async with e2e_world(tmp_path, monkeypatch) as w:
        task_id = (await create_task(w)).json()["id"]
        run_id = seed_run(w, task_id, model_source="local_model")
        h = w.h("owner_a", "ws-a")
        run = (await w.client.get(f"{API}/runs/{run_id}", headers=h)).json()
        task = (await w.client.get(f"{API}/tasks/{task_id}", headers=h)).json()
    assert run["model_source"] == "local_model"
    assert [r["model_source"] for r in task["runs"]] == ["local_model"]
    note = (WEB / "app" / "(app)" / "factory" / "_components" / "parts.tsx").read_text()
    assert 'model_source === "local_model"' in note and "factory.localModel.body" in note
    for page in ("[id]/page.tsx", "runs/[runId]/page.tsx"):
        assert "<LocalModelNote" in (WEB / "app" / "(app)" / "factory" / page).read_text(), page
    assert "weaker than frontier models" in QUALITY_NOTE
