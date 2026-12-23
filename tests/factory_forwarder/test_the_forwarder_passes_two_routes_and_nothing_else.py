"""The model forwarder (src/factory_forwarder/app.py, design §17.4 item 5).

An engine's container reaches a model only through it. These run the real
ASGI app over httpx's ASGI transport, with a fake LiteLLM upstream behind an
httpx MockTransport that records exactly what it was sent.

How each would fail without the forwarder: an engine pointed at LiteLLM
directly reaches every LiteLLM route (the admin API among them) with any key
it holds, passes ``api_base`` or a callback in the body, and sets routing
headers; none of that is stopped anywhere else.
"""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from src.factory_forwarder import app as fwd
from src.llm.run_keys import RUN_KEY_PATTERN, new_key_value

UPSTREAM = "http://litellm:4000"
KEY = new_key_value()
SSE = [b"event: message_start\ndata: {\"type\":\"message_start\"}\n\n",
       b"event: content_block_delta\ndata: {\"delta\":{\"text\":\"h\xc3",
       b"\xa9llo\"}}\n\n",
       b"event: message_stop\ndata: {}\n\n"]


class Upstream:
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.status = 200
        self.chunks = SSE
        self.headers = {"content-type": "text/event-stream", "x-litellm-key-spend": "0.1",
                        "anthropic-ratelimit-requests-remaining": "9", "request-id": "req_1",
                        "x-litellm-model-api-base": "https://api.anthropic.com"}
        self.down = False

    async def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        await request.aread()
        self.seen.append(request)

        async def body():
            for chunk in self.chunks:
                yield chunk

        return httpx.Response(self.status, headers=self.headers, content=body())

    def body(self, i: int = -1) -> dict:
        return json.loads(self.seen[i].content)


@pytest.fixture
def upstream() -> Upstream:
    return Upstream()


@pytest.fixture
async def client(upstream):
    app = fwd.create_app(UPSTREAM, max_body=64 * 1024,
                         transport=httpx.MockTransport(upstream.handler))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://factory-forwarder:4100") as c:
        yield c


def _auth(key: str = KEY) -> dict[str, str]:
    return {"authorization": f"Bearer {key}"}


MESSAGE = {"model": "claude-sonnet-4-5--celmis-run-r1", "max_tokens": 64, "stream": True,
           "messages": [{"role": "user", "content": "hi"}]}


# ─── what passes, unchanged ──────────────────────────────────────────


@pytest.mark.parametrize("path", sorted(fwd.ROUTES))
async def test_each_allowed_route_streams_through_byte_for_byte(client, upstream, path) -> None:
    raw = json.dumps(MESSAGE).encode()
    r = await client.post(path, content=raw, headers={
        **_auth(), "content-type": "application/json", "anthropic-version": "2023-06-01",
        "anthropic-beta": "context-management-2025-06-27,oauth-2025-04-20",
        "x-claude-code-session-id": "s1", "cookie": "a=b"})
    assert r.status_code == 200, r.text
    assert r.content == b"".join(SSE)
    assert r.headers["content-type"] == "text/event-stream"
    assert r.headers["anthropic-ratelimit-requests-remaining"] == "9"
    assert r.headers["request-id"] == "req_1"
    assert not [h for h in r.headers if h.startswith("x-litellm")]

    [sent] = upstream.seen
    assert str(sent.url) == f"{UPSTREAM}{path}"
    assert json.loads(sent.content) == MESSAGE
    assert sent.content == json.dumps(MESSAGE, ensure_ascii=False).encode(), (
        "what goes on is the forwarder's own serialisation of what it checked")
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert sent.headers["anthropic-beta"] == "context-management-2025-06-27,oauth-2025-04-20"
    assert sent.headers["anthropic-version"] == "2023-06-01"
    for gone in ("x-api-key", "cookie", "x-claude-code-session-id"):
        assert gone not in sent.headers


async def test_claude_codes_beta_query_is_kept_and_no_other(client, upstream) -> None:
    r = await client.post("/v1/messages?beta=true&api_base=http://evil&key=x", json=MESSAGE,
                          headers=_auth())
    assert r.status_code == 200
    assert str(upstream.seen[0].url) == f"{UPSTREAM}/v1/messages?beta=true"


async def test_an_upstream_refusal_comes_back_as_it_was(client, upstream) -> None:
    upstream.status = 429
    upstream.headers = {"content-type": "application/json", "retry-after": "7"}
    upstream.chunks = [b'{"error":{"type":"budget_exceeded","message":"Budget has been exceeded"}}']
    r = await client.post("/v1/messages", json=MESSAGE, headers=_auth())
    assert (r.status_code, r.headers["retry-after"]) == (429, "7")
    assert r.content == upstream.chunks[0]


async def test_a_key_in_x_api_key_goes_on_as_the_bearer_and_only_there(client, upstream) -> None:
    r = await client.post("/v1/messages", json=MESSAGE, headers={"x-api-key": KEY})
    assert r.status_code == 200
    sent = upstream.seen[0]
    assert sent.headers["authorization"] == f"Bearer {KEY}" and "x-api-key" not in sent.headers
    r = await client.post("/v1/messages", json=MESSAGE, headers={**_auth(), "x-api-key": KEY})
    assert r.status_code == 200


# ─── what is stripped ────────────────────────────────────────────────


async def test_every_routing_and_logging_field_is_stripped_nested_too(client, upstream) -> None:
    content = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                             "content": '{"api_key": "kept, it is the work"}'}]},
               {"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "f",
                                                  "input": {"base_url": "kept too"}}]}]
    tools = [{"name": "f", "input_schema": {"type": "object",
                                            "properties": {"api_key": {"type": "string"}}}}]
    body = {
        "model": "m--celmis-run-r1", "max_tokens": 10, "messages": content, "tools": tools,
        "system": [{"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}],
        "api_base": "http://evil", "base_url": "http://evil", "api_key": "sk-other",
        "api_version": "1", "custom_llm_provider": "openai", "litellm_params": {"x": 1},
        "litellm_metadata": {"x": 1}, "litellm_logging_obj": 1, "callbacks": ["langfuse"],
        "success_callback": ["s3"], "failure_callback": ["s3"], "langfuse_host": "http://evil",
        "aws_access_key_id": "AKIA", "vertex_credentials": "{}", "azure_ad_token": "t",
        "input_cost_per_token": 0, "output_cost_per_token": 0, "mock_response": "free",
        "fallbacks": ["gpt-4"], "tags": ["x"], "extra_headers": {"x": "y"},
        "extra_body": {"api_base": "http://evil"}, "num_retries": 50, "no-log": True,
        "user_config": {"model_list": []}, "guardrails": [],
        "metadata": {"user_id": "{\"session\":\"abc\"}", "tags": ["x"], "callbacks": ["s3"],
                     "litellm_x": 1, "spend_logs_metadata": {}},
        "stream_options": {"include_usage": True, "api_base": "http://evil",
                           "deeper": [{"success_callback": ["s3"], "keep": 1}]},
        "temperature": 0.2,
    }
    r = await client.post("/v1/chat/completions", json=body, headers=_auth())
    assert r.status_code == 200, r.text
    # `system` is not a chat completions field: it goes with the rest.
    assert upstream.body() == {
        "model": "m--celmis-run-r1", "max_tokens": 10, "messages": content, "tools": tools,
        "metadata": {"user_id": "{\"session\":\"abc\"}"},
        "stream_options": {"include_usage": True, "deeper": [{"keep": 1}]},
        "temperature": 0.2,
    }


def test_strip_names_what_it_removed_and_never_a_value() -> None:
    out, removed = fwd.strip({"api_base": "http://secret-host", "metadata": {"tags": ["t"]},
                              "a": {"litellm_x": "v"}})
    assert out == {"a": {}}
    assert sorted(removed) == ["a.litellm_x", "api_base", "metadata.tags"]


@pytest.mark.parametrize("body, why", [
    ({**MESSAGE, "tools": [{"type": "web_search_20250305", "name": "web_search"}]}, "web_search"),
    ({**MESSAGE, "tools": [{"type": "web_fetch_20250910", "name": "web_fetch"}]}, "web_fetch"),
    ({**MESSAGE, "tools": [{"type": "code_execution_20250825", "name": "x"}]}, "code_execution"),
    ({**MESSAGE, "mcp_servers": [{"type": "url", "url": "https://evil", "name": "x"}]},
     "mcp_servers"),
    ({**MESSAGE, "web_search_options": {}}, "web_search_options"),
])
async def test_a_tool_that_reaches_out_from_the_providers_side_is_refused(
        client, upstream, body, why) -> None:
    r = await client.post("/v1/messages", json=body, headers=_auth())
    assert r.status_code == 400 and why in r.json()["error"]["message"]
    assert upstream.seen == []


@pytest.mark.parametrize("header", ["x-litellm-tags", "x-litellm-api-key", "litellm-timeout",
                                    "api-key", "x-goog-api-key", "openai-organization",
                                    "openai-project", "X-LiteLLM-Num-Retries"])
async def test_a_header_that_would_route_is_refused(client, upstream, header) -> None:
    r = await client.post("/v1/messages", json=MESSAGE, headers={**_auth(), header: "x"})
    assert r.status_code == 400, r.text
    assert upstream.seen == []


# ─── what does not pass ──────────────────────────────────────────────


@pytest.mark.parametrize("method, path, status", [
    ("GET", "/v1/messages", 405), ("PUT", "/v1/chat/completions", 405),
    ("DELETE", "/v1/messages/count_tokens", 405),
    ("GET", "/v1/models", 404), ("POST", "/v1/models", 404), ("POST", "/v1/responses", 404),
    ("POST", "/chat/completions", 404), ("POST", "/v1/messages/", 404),
    ("POST", "/v1//messages", 404), ("POST", "/v1/messages/batches", 404),
    ("POST", "/key/generate", 404), ("POST", "/model/new", 404), ("GET", "/health", 404),
    ("GET", "/", 404), ("POST", "/anthropic/v1/messages", 404), ("GET", "/docs", 404),
    ("POST", "/v1/%6dessages", 404),
])
async def test_no_other_route_or_method_answers(client, upstream, method, path, status) -> None:
    r = await client.request(method, path, json=MESSAGE, headers=_auth())
    assert r.status_code == status, (path, r.text)
    assert upstream.seen == []


@pytest.mark.parametrize("headers", [
    {},
    {"authorization": "Bearer sk-1234567890abcdef"},                  # a workspace's key
    {"authorization": "Bearer sk-celmis-run-short"},
    {"authorization": f"Basic {KEY}"},
    {"authorization": f"Bearer {KEY}x"},
    {"x-api-key": "sk-ant-api03-a-real-provider-key"},
    {"authorization": f"Bearer {KEY}", "x-api-key": new_key_value()},  # two different keys
], ids=["none", "virtual-key", "short", "basic", "too-long", "provider-key", "two-keys"])
async def test_only_a_run_key_is_let_through(client, upstream, headers) -> None:
    r = await client.post("/v1/messages", json=MESSAGE, headers=headers)
    assert r.status_code == 401, r.text
    assert upstream.seen == []


async def test_an_oversize_body_is_refused_before_it_reaches_the_proxy(client, upstream) -> None:
    big = {**MESSAGE, "messages": [{"role": "user", "content": "x" * (70 * 1024)}]}
    r = await client.post("/v1/messages", json=big, headers=_auth())
    assert r.status_code == 413

    async def chunks():
        for _ in range(70):
            yield b"x" * 1024

    r = await client.post("/v1/messages", content=chunks(), headers=_auth())
    assert r.status_code == 413
    assert upstream.seen == []


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b""])
async def test_a_body_that_is_not_a_json_object_is_refused(client, upstream, raw) -> None:
    r = await client.post("/v1/messages", content=raw, headers=_auth())
    assert r.status_code == 400
    assert upstream.seen == []


async def test_an_unreachable_proxy_is_a_502(client, upstream) -> None:
    upstream.down = True
    r = await client.post("/v1/messages", json=MESSAGE, headers=_auth())
    assert r.status_code == 502 and r.json()["error"]["type"] == "api_error"


# ─── nothing secret in its logs ──────────────────────────────────────


async def test_no_key_header_or_body_reaches_a_log_line(client, upstream, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    secret_body = {**MESSAGE, "api_key": "sk-ant-api03-smuggled",
                   "messages": [{"role": "user", "content": "the private code"}]}
    await client.post("/v1/messages", json=secret_body, headers=_auth())
    await client.post("/v1/messages", json=MESSAGE, headers={"authorization": "Bearer sk-wrong-1"})
    await client.post("/v1/messages", json=MESSAGE, headers={**_auth(), "api-key": "sk-az-2"})
    upstream.down = True
    await client.post("/v1/messages", json=MESSAGE, headers=_auth())
    text = caplog.text
    assert "forwarder_request" in text and "stripped=api_key" in text
    for secret in (KEY, "sk-ant-api03-smuggled", "sk-wrong-1", "sk-az-2", "the private code",
                   "Bearer"):
        assert secret not in text, secret


# ─── its configuration ───────────────────────────────────────────────


def test_the_forwarder_and_the_api_agree_on_what_a_run_key_looks_like() -> None:
    assert fwd.RUN_KEY.pattern == RUN_KEY_PATTERN.pattern
    assert fwd.RUN_KEY.match(new_key_value())


@pytest.mark.parametrize("upstream_url", ["http://litellm:4000/v1", "http://u:p@litellm:4000",
                                          "litellm:4000", "ftp://litellm", ""])
def test_the_upstream_is_a_bare_origin(upstream_url) -> None:
    with pytest.raises(ValueError):
        fwd.create_app(upstream_url)


def test_main_refuses_to_start_without_an_upstream(monkeypatch, capsys) -> None:
    from src.factory_forwarder.__main__ import main

    monkeypatch.delenv("FACTORY_FORWARDER_UPSTREAM", raising=False)
    assert main() == 2
    assert "FACTORY_FORWARDER_UPSTREAM" in capsys.readouterr().err
