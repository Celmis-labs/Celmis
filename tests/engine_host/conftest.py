"""engine-host against the fake Docker (tests/engine_host/fake_docker.py)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import uvicorn

from src.engine_host.app import create_app
from src.engine_host.config import EngineHostConfig
from src.engine_host.docker import DockerApi
from src.factory.engine_container import EngineHostClient
from tests.engine_host.fake_docker import FakeDocker

SECRET = "s" * 40
IMAGE = "celmis-engine:test"


@pytest.fixture
def cfg() -> EngineHostConfig:
    return EngineHostConfig(image=IMAGE, max_runs=3)


@pytest.fixture
def docker(tmp_path: Path) -> FakeDocker:
    root = tmp_path / "docker"
    root.mkdir()
    return FakeDocker(root=root)


@pytest.fixture
def app(cfg: EngineHostConfig, docker: FakeDocker):
    api = DockerApi(cfg, transport=docker.transport(), hijacker=docker.hijack)
    return create_app(cfg, api, SECRET, sweep_every=3600)


@pytest.fixture
async def http(app) -> AsyncIterator[httpx.AsyncClient]:
    """The app in-process, for the calls that do not stream."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://engine-host") as client:
        yield client


@dataclass
class Served:
    url: str
    client: EngineHostClient
    app: object


@pytest.fixture
async def served(app) -> AsyncIterator[Served]:
    """The app on a loopback port, for the runner's client and its streams."""
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                            lifespan="on", access_log=False)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(500):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started, "engine-host did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    client = EngineHostClient(url, SECRET)
    try:
        yield Served(url, client, app)
    finally:
        await client.aclose()
        server.should_exit = True
        await asyncio.wait_for(task, 30)


def auth(secret: str = SECRET) -> dict[str, str]:
    return {"authorization": f"Bearer {secret}"}
