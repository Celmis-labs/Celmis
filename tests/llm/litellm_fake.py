"""A LiteLLM proxy's admin API, in memory, behind a real httpx client.

Not a test module (no ``test_`` prefix). Every request the code makes is built
by a real ``httpx.Client`` over an ``httpx.MockTransport``, so the fake sees
the method, path, headers and JSON body LiteLLM would. It answers the way the
pinned image (``ghcr.io/berriai/litellm-database:v1.96.0``) answered on a
stand: a custom ``key`` is kept, a ``key_alias`` is unique among live keys
(400), ``/key/delete`` by ``key_aliases`` answers 404 when none matches,
``/model/new`` appends.

:func:`install` patches ``src.http.build_client`` (the seam every outbound
call goes through) and sets the gateway's two environment variables; a
:class:`FakeStore` stands in for the credential store.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

import httpx

BASE = "http://litellm:4000"
HOST = "litellm"
MASTER = "sk-master-key-for-the-fake-proxy"
_REAL_CLIENT = httpx.Client
#: What a slow fake proxy adds to the gateway's clock (see :func:`install`).
_CLOCK = [0.0]


@dataclass
class Sent:
    method: str
    path: str
    headers: dict
    body: dict | None


@dataclass
class FakeLiteLLM:
    sent: list[Sent] = field(default_factory=list)
    teams: set[str] = field(default_factory=set)
    #: model id → {"model_name", "litellm_params", "model_info"}
    models: dict[str, dict] = field(default_factory=dict)
    #: key alias (or the key, when there is none) → the /key/generate body
    keys: dict[str, dict] = field(default_factory=dict)
    #: path → status every call to it answers (an error body echoing the request)
    status_for: dict[str, int] = field(default_factory=dict)
    #: path → the error body, as text, instead (``{request!r}`` is the request,
    #: as a Python repr: how some LiteLLM errors echo it)
    text_for: dict[str, str] = field(default_factory=dict)
    #: True: every call fails as if the proxy were not there
    down: bool = False
    #: Seconds every call takes (the clock is advanced, nothing sleeps).
    slow: float = 0.0
    #: key alias → what the proxy counted against the key (``spend``)
    spend: dict[str, float] = field(default_factory=dict)

    # ─── what the tests read ──────────────────────────────────────────

    def calls(self, path: str) -> list[Sent]:
        return [s for s in self.sent if s.path == path]

    def live_aliases(self) -> set[str]:
        return {a for a in self.keys if a.startswith("celmis-run-")}

    def deployment_names(self) -> list[str]:
        return [m["model_name"] for m in self.models.values()]

    def everything_sent(self) -> str:
        return json.dumps([s.__dict__ for s in self.sent], default=str)

    # ─── the proxy ────────────────────────────────────────────────────

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != HOST:
            raise httpx.ConnectError(f"no route to {request.url.host}", request=request)
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if self.slow:
            _CLOCK[0] += self.slow
        raw = request.content or b""
        body = json.loads(raw) if raw else None
        path = request.url.path
        self.sent.append(Sent(request.method, path, dict(request.headers), body))
        if request.headers.get("authorization") != f"Bearer {MASTER}":
            return httpx.Response(401, json={"error": {"message": "not the master key"}})
        status = self.status_for.get(path)
        if status and path in self.text_for:
            return httpx.Response(status, text=self.text_for[path].format(request=body))
        if status:
            return httpx.Response(status, json={"error": {"message": "boom", "request": body}})
        body = body or {}
        if path == "/team/new":
            if body["team_id"] in self.teams:
                return httpx.Response(400, json={"error": {"message": "Team id already exists"}})
            self.teams.add(body["team_id"])
            return httpx.Response(200, json={"team_id": body["team_id"]})
        if path == "/team/info":
            tid = request.url.params.get("team_id")
            return httpx.Response(200 if tid in self.teams else 404, json={})
        if path == "/model/info":
            # model_info as registered, with the id LiteLLM gives it.
            return httpx.Response(200, json={"data": [
                {"model_name": m["model_name"],
                 "model_info": {**(m.get("model_info") or {}), "id": mid}}
                for mid, m in self.models.items()]})
        if path == "/model/new":
            mid = str(uuid.uuid4())
            self.models[mid] = body
            return httpx.Response(200, json={"model_id": mid, "model_name": body["model_name"]})
        if path == "/model/delete":
            if self.models.pop(body.get("id"), None) is None:
                return httpx.Response(404, json={"error": {"message": "no such model"}})
            return httpx.Response(200, json={})
        if path == "/key/generate":
            alias = body.get("key_alias") or ""
            if alias and alias in self.keys:
                return httpx.Response(400, json={"error": {
                    "message": f"Key with alias '{alias}' already exists."}})
            if body.get("team_id") and body["team_id"] not in self.teams:
                return httpx.Response(400, json={"error": {"message": "team not found"}})
            key = body.get("key") or f"sk-generated-{uuid.uuid4().hex}"
            self.keys[alias or key] = {**body, "key": key}
            return httpx.Response(200, json={"key": key, "key_alias": alias,
                                             "expires": "2026-12-21T23:00:00Z"})
        if path == "/key/list":
            # ?key_alias=…&return_full_object=true: the key rows, with spend.
            alias = request.url.params.get("key_alias")
            rows = [{"key_alias": a, "spend": self.spend.get(a, 0.0),
                     "max_budget": row.get("max_budget")}
                    for a, row in self.keys.items() if alias is None or a == alias]
            return httpx.Response(200, json={"keys": rows, "total_count": len(rows)})
        if path == "/key/delete":
            gone = []
            for alias in body.get("key_aliases") or []:
                if self.keys.pop(alias, None) is not None:
                    gone.append(alias)
            for key in body.get("keys") or []:
                for name, row in list(self.keys.items()):
                    if row["key"] == key:
                        del self.keys[name]
                        gone.append(name)
            if not gone:
                return httpx.Response(404, json={"error": {"message": "No keys found"}})
            return httpx.Response(200, json={"deleted_keys": gone})
        return httpx.Response(404, json={"error": {"message": f"no route {path}"}})

    def build_client(self, **kw) -> httpx.Client:
        kw.pop("extra_allowed_hosts", None)
        kw.pop("pinned_addresses", None)
        kw.pop("ca_bundle", None)
        return _REAL_CLIENT(transport=httpx.MockTransport(self.handler), **kw)


@dataclass
class _Stored:
    secret: str
    metadata: dict


class FakeStore:
    """The credential store's load/save/delete, in memory."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, str], _Stored] = {}

    def save(self, provider, secret, *, metadata=None, user_id="default",
             account_label="default"):
        self.rows[(user_id, provider, account_label)] = _Stored(
            secret=secret, metadata=json.loads(json.dumps(metadata or {})))

    def load(self, provider, *, user_id="default", account_label="default",
             update_last_used=True):
        return self.rows.get((user_id, provider, account_label))

    def delete(self, provider, *, user_id="default", account_label="default"):
        return self.rows.pop((user_id, provider, account_label), None) is not None


def install(monkeypatch, *, store: FakeStore | None = None) -> tuple[FakeLiteLLM, FakeStore]:
    """The fake proxy and store in place of the real ones, the gateway on."""
    import time

    from src.llm import gateway

    fake, store = FakeLiteLLM(), store or FakeStore()
    _CLOCK[0] = 0.0
    monkeypatch.setattr(gateway, "_monotonic", lambda: time.monotonic() + _CLOCK[0])
    monkeypatch.setenv("LITELLM_PROXY_URL", BASE)
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER)
    monkeypatch.setattr("src.http.build_client", fake.build_client)
    monkeypatch.setattr("src.credentials.get_credential_store", lambda: store)
    gateway.reset_cache()
    return fake, store


def give_workspace_a_key(workspace_id: str, *, provider: str = "anthropic",
                         model: str = "claude-sonnet-4-5",
                         key: str = "sk-ant-api03-the-workspaces-own-key-0000") -> str:
    """The workspace's agent profile on ``provider``/``model`` and its own
    stored key for it."""
    from src.llm.profiles import set_profile, set_provider_key

    set_profile("agent", provider=provider, model=model, workspace_id=workspace_id)
    set_provider_key(provider, key, workspace_id)
    return key
