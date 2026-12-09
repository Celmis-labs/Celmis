"""``GET /client-plugins/{client}.zip``: a package built for the address the client used.

Public content only: no sign-in, no token, nothing from the environment in the zip.
The skills are a fixture (the server's own ``builtin_skills`` is another change's).
"""

from __future__ import annotations

import io
import json
import os
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.client_plugins import builder
from src.client_plugins import router as plugins_router

SENTINEL_SECRET = "sentinel-secret-must-never-be-in-a-package-0123456789"

#: What the bundled proxy sends for https://celmis.example.com/backend/client-plugins/...
PROXIED = {"x-forwarded-host": "celmis.example.com", "x-forwarded-proto": "https",
           "x-forwarded-prefix": "/backend", "x-forwarded-for": "203.0.113.7"}


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    from src.config import get_settings
    from src.mcp_server import public_url

    for name in ("PUBLIC_BASE_URL", "CELMIS_PUBLIC_BASE_URL", "MCP_ALLOWED_HOSTS", "MCP_OAUTH_ISSUER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CELMIS_JWT_SECRET", SENTINEL_SECRET)
    skills = tmp_path / "skills"
    for name in ("celmis-search", "celmis-docs"):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Use it.\n---\n# {name}\n")
    monkeypatch.setattr(builder, "BUILTIN_SKILLS", skills)
    get_settings.cache_clear()
    public_url._PLAIN_HTTP_NOTED.clear()
    plugins_router._zip.cache_clear()
    yield
    get_settings.cache_clear()
    plugins_router._zip.cache_clear()


def _declare(monkeypatch, public: str = "https://celmis.example.com") -> None:
    from src.config import get_settings

    monkeypatch.setenv("PUBLIC_BASE_URL", public)
    get_settings.cache_clear()


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(plugins_router.router)
    return TestClient(app, base_url="http://api:8000")


def _files(response) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_each_client_gets_a_zip_naming_the_address_the_proxy_forwarded(client, monkeypatch) -> None:
    _declare(monkeypatch)
    for name in builder.CLIENTS:
        r = client.get(f"/client-plugins/{name}.zip", headers=PROXIED)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"] == "application/zip"
        assert r.headers["content-disposition"] == f'attachment; filename="celmis-code-{name}.zip"'
        files = _files(r)
        mcp = next(data for n, data in files.items() if n.endswith("/mcp.json"))
        url = json.loads(mcp)["mcpServers"]["celmis"]["url"]
        assert url == "https://celmis.example.com/backend/mcp/"


def test_codex_and_cursor_are_marketplace_folders_by_default_and_plugins_on_request(client, monkeypatch) -> None:
    _declare(monkeypatch)
    for name in ("codex", "cursor"):
        default = _files(client.get(f"/client-plugins/{name}.zip", headers=PROXIED))
        assert all(n.startswith("celmis-marketplace/") for n in default)
        assert any("/plugins/celmis-code/" in n for n in default)
        alone = _files(client.get(f"/client-plugins/{name}.zip?layout=plugin", headers=PROXIED))
        assert all(n.startswith("celmis-code/") for n in alone)
    flat = _files(client.get("/client-plugins/agent-plugins.zip", headers=PROXIED))
    assert "celmis-code/plugin.json" in flat and "celmis-code/mcp.json" in flat
    assert not any("hooks" in n or "agents" in n for n in flat)


def test_no_sign_in_is_needed_and_nothing_private_is_in_the_zip(client, monkeypatch) -> None:
    _declare(monkeypatch)
    for name in builder.CLIENTS:
        r = client.get(f"/client-plugins/{name}.zip", headers=PROXIED)  # no Authorization header
        assert r.status_code == 200
        assert "set-cookie" not in r.headers
        for member, data in _files(r).items():
            assert SENTINEL_SECRET.encode() not in data, member


def test_the_answer_can_be_cached_when_the_operator_declared_the_address(client, monkeypatch) -> None:
    _declare(monkeypatch)
    r = client.get("/client-plugins/codex.zip", headers=PROXIED)
    assert r.headers["cache-control"] == "public, max-age=300"
    assert "host" in r.headers["vary"].lower() and "x-forwarded-host" in r.headers["vary"].lower()
    tag = r.headers["etag"]
    assert tag.startswith('"') and tag.endswith('"')

    again = client.get("/client-plugins/codex.zip", headers={**PROXIED, "if-none-match": tag})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == tag
    weak = client.get("/client-plugins/codex.zip", headers={**PROXIED, "if-none-match": f"W/{tag}, \"x\""})
    assert weak.status_code == 304
    stale = client.get("/client-plugins/codex.zip", headers={**PROXIED, "if-none-match": '"other"'})
    assert stale.status_code == 200 and stale.content == r.content


def test_an_address_taken_from_the_request_alone_is_never_cached(client) -> None:
    r = client.get("/client-plugins/codex.zip", headers={"host": "localhost:8000"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    url = next(json.loads(d)["mcpServers"]["celmis"]["url"] for n, d in _files(r).items()
               if n.endswith("/mcp.json"))
    assert url == "http://localhost:8000/mcp/"


def test_a_server_whose_address_is_not_https_gets_a_plain_refusal_not_a_package(client) -> None:
    r = client.get("/client-plugins/codex.zip", headers={"host": "celmis.internal"})
    assert r.status_code == 409
    assert "https" in r.json()["detail"]


def test_a_server_without_its_builtin_skills_says_so(client, monkeypatch, tmp_path) -> None:
    _declare(monkeypatch)
    monkeypatch.setattr(builder, "BUILTIN_SKILLS", tmp_path / "absent")
    r = client.get("/client-plugins/codex.zip", headers=PROXIED)
    assert r.status_code == 409 and "skills" in r.json()["detail"]


@pytest.mark.parametrize("path, status", [
    ("/client-plugins/vim.zip", 404),
    ("/client-plugins/codex.zip?layout=tarball", 400),
    ("/client-plugins/..%2Fcodex.zip", 404),
    ("/client-plugins/codex.tar", 404),
])
def test_unknown_clients_and_layouts_are_refused(client, monkeypatch, path, status) -> None:
    _declare(monkeypatch)
    assert client.get(path, headers=PROXIED).status_code == status


def test_the_cache_is_bounded_whatever_the_callers_send(client) -> None:
    for n in range(80):
        client.get("/client-plugins/codex.zip", headers={"host": f"h{n}.localhost"})
    assert plugins_router._zip.cache_info().currsize <= 32


# ─── in the real application ──────────────────────────────────────────


@pytest.fixture(scope="module")
def real_app():
    os.environ.setdefault("CELMIS_JWT_SECRET", SENTINEL_SECRET)
    os.environ.setdefault("GEMINI_API_KEY", "test-key-12345678")
    from src.api.main import app

    return app


def test_the_route_is_mounted_and_answers_without_a_token_through_the_whole_stack(real_app, monkeypatch) -> None:
    _declare(monkeypatch)
    r = TestClient(real_app, base_url="http://api:8000").get("/client-plugins/cursor.zip",
                                                              headers=PROXIED)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"] == "application/zip"
    assert "celmis-marketplace/plugins/celmis-code/.cursor-plugin/plugin.json" in _files(r)
