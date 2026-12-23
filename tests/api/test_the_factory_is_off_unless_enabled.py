"""The Software Factory is off unless the operator turns it on.

``CELMIS_FACTORY_ENABLED`` (src/config.py ``factory_enabled``, default off) is
the operator's switch. Off, a licence that grants ``factory`` mounts nothing
of it: no route under ``/api/factory`` (the AGPL reads, the licensed acts, the
runner API and a run's data plane), no lease sweeper, no pipeline worker and
no result hook; a run still held from before is ended once at start-up. The capability then reads ``available: false`` and the client
hides the factory's pages, but the build is still complete: off is a choice,
not a missing module.

The app is the real one (``build_app``), with a licence that grants the
factory. It is not started (no lifespan); the start-up pieces the switch
gates are called the way ``_startup`` and ``mount_enterprise`` call them.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.routers import capabilities as caps

ROOT = Path(__file__).resolve().parents[2]
SECRET = "test-secret-long-enough-for-hs256-aaaaaaaaaaaa"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    os.environ.setdefault("CELMIS_JWT_SECRET", SECRET)
    os.environ.setdefault("GEMINI_API_KEY", "test-key-12345678")
    from src.api.main import build_app
    from src.config import get_settings
    from src.ee import license as lic
    from tests.ee.licensing import isolate_license_store, mint_test_license, trust_test_key

    mp = pytest.MonkeyPatch()
    isolate_license_store(mp, tmp_path_factory.mktemp("license-store"))
    mp.delenv(lic.ENV_FILE, raising=False)
    mp.setenv("CELMIS_FACTORY_ENABLED", "false")
    trust_test_key(mp)
    mp.setenv(lic.ENV_KEY, mint_test_license(["factory"]))
    get_settings.cache_clear()
    try:
        application = build_app()
    finally:
        mp.undo()
        get_settings.cache_clear()
    return application


def test_the_licence_grants_the_factory_but_nothing_of_it_is_mounted(app):
    from src.ee import runtime

    rt = runtime(app)
    assert rt.license is not None and rt.license.grants("factory")
    assert "factory" not in rt.mounted
    paths = sorted(getattr(r, "path", "") for r in app.routes)
    assert not [p for p in paths if p.startswith("/api/factory")]


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/factory/status"),
    ("GET", "/api/factory/tasks"),
    ("POST", "/api/factory/tasks"),
    ("POST", "/api/factory/runner/claim"),
    ("POST", "/api/factory/runner/heartbeat"),
    ("PUT", "/api/factory/runner/runs/a0000000-0000-4000-8000-000000000001/patches/r"),
    ("GET", "/api/factory/runner/runs/a0000000-0000-4000-8000-000000000001/bundles/r"),
])
def test_everything_under_api_factory_is_not_found(app, method, path):
    r = TestClient(app).request(method, path, headers={"Authorization": "Bearer cfr_x"})
    assert r.status_code == 404, (method, path, r.status_code)


def test_the_capability_is_off_and_the_build_still_complete(app):
    doc = caps.build_capabilities(app)
    assert doc.features["software_factory"].available is False
    assert doc.complete is True
    assert doc.degraded is False


def test_no_lease_sweeper_starts(monkeypatch):
    import threading

    from src.api import main
    from src.config import get_settings
    from src.factory import sweeper

    started: list[bool] = []
    wound_down = threading.Event()
    monkeypatch.setattr(sweeper, "start_lease_sweeper", lambda: started.append(True))
    monkeypatch.setattr(sweeper, "wind_down_once", lambda: wound_down.set() or [])
    monkeypatch.delenv("CELMIS_DISABLE_FACTORY_SWEEPER", raising=False)
    monkeypatch.setenv("CELMIS_FACTORY_ENABLED", "false")
    get_settings.cache_clear()
    try:
        assert main._start_factory_sweeper() is False
        assert started == []
        # Only the one-shot end of runs held from before the switch went off.
        assert wound_down.wait(5)
        wound_down.clear()
        monkeypatch.setenv("CELMIS_FACTORY_ENABLED", "true")
        get_settings.cache_clear()
        assert main._start_factory_sweeper() is True      # the switch, and only it
        assert started == [True]
        assert not wound_down.is_set()
    finally:
        get_settings.cache_clear()


async def test_no_pipeline_worker_and_no_result_hook(app, monkeypatch):
    from src.config import get_settings
    from src.ee.factory import pipeline, runner_service

    monkeypatch.setattr(runner_service, "_RESULT_HOOKS", [])
    monkeypatch.delenv("CELMIS_DISABLE_FACTORY_PIPELINE", raising=False)
    monkeypatch.setenv("CELMIS_FACTORY_ENABLED", "false")
    get_settings.cache_clear()
    try:
        # mount_enterprise hooks the worker's start only while the factory is on.
        assert not getattr(app.state, "celmis_factory_pipeline_hooked", False)
        pipeline.start_worker(app)
        await asyncio.sleep(0)
        assert not [t for t in asyncio.all_tasks() if t.get_name() == "factory-pipeline"]
        assert runner_service._RESULT_HOOKS == []
    finally:
        pipeline.stop_worker()
        get_settings.cache_clear()


def test_importing_the_factory_registers_no_result_hook():
    """What ``apply_license`` imports on every instance (the factory's
    entitlement), and its routes besides, leave the hooks empty: only the
    worker's start registers one. In a fresh interpreter, so nothing another
    test registered counts."""
    code = ("from src.ee.factory import entitlement, routes, runner_service\n"
            "assert entitlement and routes\n"
            "print(len(runner_service._RESULT_HOOKS))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CELMIS_FACTORY")}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "0"
