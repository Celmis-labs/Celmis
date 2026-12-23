"""The model forwarder: the one door from an engine's container to a model
(design §17.3 item 1, §17.4 item 5).

An engine that runs on the server (a Software Factory run) holds a LiteLLM
virtual key minted for its run alone (src/factory/model_key.py): one model,
the run's budget, the run's deadline. It does not talk to LiteLLM. It talks to
this, on a network it shares with nothing but this, and this talks to
LiteLLM, on a network it shares with nothing but LiteLLM. LiteLLM's other
routes (its admin API, its pass-through endpoints, its UI) are not reachable
from an engine at all, and neither is anything else on the instance.

WHAT ANSWERS
    POST /v1/messages               Anthropic Messages (Claude Code); ``?beta=true``,
                                    which Claude Code adds, is the one query kept
    POST /v1/messages/count_tokens  Claude Code's token counts (optional for it:
                                    without the route it estimates; the gateway
                                    compatibility guide, code.claude.com/docs/en/
                                    llm-gateway-protocol, lists both)
    POST /v1/chat/completions       OpenAI chat completions (OpenCode, Grok Build)
Nothing else: any other path is 404 (a percent-encoded spelling of one of
these too), any other method on these 405. No
health route, no docs. ``GET /v1/models`` is 404 as well: Claude Code's model
discovery fails silently on it and keeps its configured model.

THE KEY
    The run's key comes as ``Authorization: Bearer`` or ``x-api-key`` (Claude
    Code sends one or both, the same value). Anything that is not the shape of
    a run key (``sk-celmis-run-`` and 43 url-safe characters) is 401 here and
    never reaches LiteLLM, so neither a workspace's long-lived virtual key nor
    the master key passes; LiteLLM does the real check (does the key exist,
    which model, how much is left). Upstream it goes as ``Authorization:
    Bearer <run key>`` and in no other header.

THE REQUEST
    Headers: only ``content-type``, ``accept``, ``anthropic-version`` and
    ``anthropic-beta`` (verbatim, as Claude Code requires) and ``user-agent``
    go on. A request carrying a header LiteLLM reads as routing or credentials
    (``x-litellm-*``, ``litellm-*``, ``api-key``, ``x-goog-api-key``,
    ``openai-organization``, ``openai-project``, …) is refused with 400.
    Body: a JSON object of at most :data:`DEFAULT_MAX_BODY` bytes (413 above),
    with no duplicate key and no NaN. Its top level keeps only the fields of
    its route's own format (:data:`ANTHROPIC_FIELDS`, :data:`OPENAI_FIELDS`):
    LiteLLM hands any other field to the provider as it is, and that is where
    xAI's ``search_parameters`` and OpenRouter's ``plugins`` live. Inside what
    is kept, every field LiteLLM reads as provider routing, credentials,
    callbacks, logging, pricing or retries is removed (:func:`strip`), in
    every nested object that is not conversation content; ``metadata`` keeps
    only Anthropic's ``user_id``. What goes on is always the forwarder's own
    serialisation of what it checked, never the bytes that came in.

    The agent has no web (design §9.4), and a fetch made for it by the
    provider, or by LiteLLM, would be one. So these are refused with 400
    (:func:`refuse_reaching_out`):
      - a tool of any shape but a client tool: an OpenAI ``function``, an
        Anthropic custom tool (``name`` + ``input_schema``), the client tool
        families ``bash_*``, ``text_editor_*``, ``computer_*``, ``memory_*``
        and the tool search tools (which search the request's own tool
        list). Web search, web fetch, code execution, MCP, a namespace, the
        advisor and Gemini's search tools (keyed by name, no type) are not;
      - a content block (in ``messages``, ``system``, a tool result) whose
        ``source`` is not ``base64`` or ``text``, an ``image_url``, a file or
        any other media field that is not an inline ``data:`` URI, a
        ``file_id``;
      - the fields that ask for one: ``mcp_servers``, ``web_search_options``,
        ``search_parameters``, ``plugins``, ``container``, and the ones that
        pick another model: ``models``, ``route``, ``specific_deployment``.

    Load: at most :data:`DEFAULT_MAX_IN_FLIGHT` requests at once and
    :data:`DEFAULT_MAX_IN_FLIGHT_PER_KEY` for one key (429 above, before the
    body is read), and at most :data:`DEFAULT_MAX_BODY_IN_FLIGHT` bytes of
    bodies being read and checked at once (503 above): parsing a body takes
    about six times its size, and one engine must not be able to have the
    forwarder killed for memory or hold every connection to LiteLLM.

THE RESPONSE
    Status and body exactly as LiteLLM sent them, streamed chunk by chunk
    (server-sent events included), with ``content-type`` and the rate-limit,
    retry and request-id headers; nothing of LiteLLM's own (``x-litellm-*``).

No header, no key and no body is ever logged: one line per request with the
route, the status, the byte counts and the names (never the values) of the
fields it removed. This module runs no program and no git.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

logger = logging.getLogger("factory_forwarder")

#: The Anthropic API's own request ceiling.
DEFAULT_MAX_BODY = 32 * 1024 * 1024
#: Seconds between two chunks of a streamed answer before the forwarder gives up.
DEFAULT_READ_TIMEOUT = 600.0
#: Requests at once, all keys together; also the connections to LiteLLM.
DEFAULT_MAX_IN_FLIGHT = 64
#: Requests at once for one run key (Claude Code's main loop, its background
#: model and a few subagents side by side). The run key has the same
#: ``max_parallel_requests`` on LiteLLM (src/llm/run_keys.py).
DEFAULT_MAX_IN_FLIGHT_PER_KEY = 8
#: Bytes of request bodies being read and checked at once. Parsing one takes
#: about six times its size (a 32 MiB body peaked near 174 MiB), so this
#: keeps the forwarder well inside its 512 MiB, with one body of the largest
#: size at a time and many ordinary ones beside it.
DEFAULT_MAX_BODY_IN_FLIGHT = 40 * 1024 * 1024

#: Same shape as src.llm.run_keys.RUN_KEY_PATTERN (a test keeps them equal);
#: written out here so the forwarder imports nothing of the API's.
RUN_KEY = re.compile(r"^sk-celmis-run-[A-Za-z0-9_-]{43}$")

#: path → the query parameters kept on it.
ROUTES: dict[str, frozenset[str]] = {
    "/v1/messages": frozenset({"beta"}),
    "/v1/messages/count_tokens": frozenset({"beta"}),
    "/v1/chat/completions": frozenset(),
}

FORWARDED_REQUEST_HEADERS = frozenset({"content-type", "accept", "anthropic-version",
                                       "anthropic-beta", "user-agent"})
#: Headers LiteLLM reads as routing, retries, logging or another credential.
REFUSED_HEADERS = frozenset({"api-key", "x-goog-api-key", "ocp-apim-subscription-key",
                             "openai-organization", "openai-project", "anthropic-api-key",
                             "x-api-base", "x-base-url"})
REFUSED_HEADER_PREFIXES = ("x-litellm-", "litellm-")
FORWARDED_RESPONSE_HEADERS = frozenset({"content-type", "content-encoding", "cache-control",
                                        "retry-after", "request-id", "x-request-id",
                                        "x-should-retry"})
FORWARDED_RESPONSE_PREFIXES = ("anthropic-", "x-ratelimit-")

#: Body fields LiteLLM (or one of its integrations) reads as provider routing,
#: credentials, callbacks, logging, pricing or retries. None is a field of the
#: Anthropic or OpenAI request formats.
STRIPPED_FIELDS = frozenset({
    "api_base", "base_url", "api_key", "api_version", "custom_llm_provider", "organization",
    "deployment_id", "azure_ad_token", "azure_ad_token_provider", "region_name", "model_list",
    "router", "user_config", "model_info", "fallbacks", "context_window_fallbacks",
    "content_policy_fallbacks", "callbacks", "success_callback", "failure_callback",
    "service_callback", "logger_fn", "tags", "extra_headers", "extra_body", "headers",
    "guardrails", "spend_logs_metadata", "proxy_server_request", "secret_fields", "no-log",
    "no_log", "turn_off_message_logging", "cache", "caching", "num_retries", "max_retries",
    "timeout", "stream_timeout", "api_type", "credentials", "credential_name",
})
STRIPPED_PREFIXES = ("litellm", "aws_", "azure_", "vertex_", "bedrock_", "watsonx_", "langfuse_",
                     "langsmith_", "lunary_", "helicone_", "arize_", "opik_", "braintrust_",
                     "datadog_", "posthog_", "openmeter_", "mlflow_", "gcs_", "s3_", "mock_",
                     "user_api_key")
STRIPPED_INFIXES = ("callback", "cost_per_")
#: Conversation content: never searched for fields to strip (a tool's input
#: may well have a property called ``api_key``); :func:`refuse_reaching_out`
#: reads it instead.
CONTENT_FIELDS = frozenset({"messages", "system", "tools", "tool_choice", "prompt", "input",
                            "contents", "response_format", "functions", "function_call",
                            "output_config", "output_format", "thinking", "context_management",
                            "safeguards", "stop", "stop_sequences", "prediction", "audio",
                            "modalities", "logit_bias"})

#: The top-level fields of the Anthropic Messages request (and count_tokens),
#: as LiteLLM's own request type lists them. ``container``, ``mcp_servers``
#: are refused (below), not kept.
ANTHROPIC_FIELDS = frozenset({
    "model", "messages", "max_tokens", "system", "metadata", "stop_sequences", "stream",
    "temperature", "top_p", "top_k", "tools", "tool_choice", "thinking", "context_management",
    "compaction", "output_format", "output_config", "speed", "cache_control", "reasoning_effort",
    "safeguards", "service_tier", "inference_geo",
})
#: The top-level fields of the OpenAI chat completions request.
OPENAI_FIELDS = frozenset({
    "model", "messages", "stream", "stream_options", "temperature", "top_p", "top_k", "n", "stop",
    "max_tokens", "max_completion_tokens", "presence_penalty", "frequency_penalty", "logit_bias",
    "logprobs", "top_logprobs", "user", "response_format", "seed", "tools", "tool_choice",
    "parallel_tool_calls", "functions", "function_call", "reasoning_effort", "thinking",
    "modalities", "prediction", "audio", "metadata", "store", "service_tier", "verbosity",
    "prompt_cache_key", "safety_identifier",
})
#: path → the top-level fields kept on it.
FIELDS: dict[str, frozenset[str]] = {
    "/v1/messages": ANTHROPIC_FIELDS,
    "/v1/messages/count_tokens": ANTHROPIC_FIELDS,
    "/v1/chat/completions": OPENAI_FIELDS,
}

#: Fields that have the provider (or LiteLLM) reach out, or pick another model.
REFUSED_FIELDS = frozenset({"mcp_servers", "web_search_options", "search_parameters", "plugins",
                            "container", "models", "route", "specific_deployment"})

#: Client tools: the engine runs them, the provider only names the call.
#: The tool search tools search the request's own tool list.
CLIENT_TOOL_PREFIXES = ("bash_", "text_editor_", "computer_", "memory_",
                        "tool_search_tool_regex_", "tool_search_tool_bm25_")
FUNCTION_TOOL_KEYS = frozenset({"type", "function", "cache_control", "defer_loading",
                                "eager_input_streaming"})
CUSTOM_TOOL_KEYS = frozenset({"type", "name", "description", "input_schema", "cache_control",
                              "strict", "defer_loading", "input_examples",
                              "eager_input_streaming", "custom", "function"})
CLIENT_TOOL_KEYS = frozenset({"type", "name", "cache_control", "defer_loading", "function",
                              "display_width_px", "display_height_px", "display_number",
                              "max_characters", "enable_zoom"})
LEGACY_FUNCTION_KEYS = frozenset({"name", "description", "parameters"})

#: Content-block media that comes inline, never from somewhere.
INLINE_SOURCES = frozenset({"base64", "text"})
#: Fields of a content block (or of its media object) that name where media
#: is: each must be an inline ``data:`` URI.
MEDIA_FIELDS = frozenset({"url", "image_url", "file_data", "file_url", "file_uri", "fileUri",
                          "uri", "video_url", "audio_url", "document_url", "input_image"})
#: Never inside a content block: a file the provider (or LiteLLM) looks up.
REFUSED_MEDIA_FIELDS = frozenset({"file_id", "fileId"})
#: Not searched for media: what the model wrote (a tool call's input, a
#: citation) is the conversation, not a request to fetch.
OPAQUE_FIELDS = frozenset({"input", "arguments", "text", "thinking", "signature", "data",
                           "citations", "partial_json", "tool_calls", "function_call"})


class Refusal(Exception):
    def __init__(self, status: int, message: str, kind: str = "invalid_request_error") -> None:
        super().__init__(message)
        self.status, self.message, self.kind = status, message, kind


def _error(status: int, message: str, kind: str = "invalid_request_error") -> JSONResponse:
    # The Anthropic error shape; OpenAI clients read ``error.message`` from it too.
    return JSONResponse({"type": "error", "error": {"type": kind, "message": message}},
                        status_code=status)


def _stripped(name: str) -> bool:
    low = name.lower()
    return (low in STRIPPED_FIELDS or low.startswith(STRIPPED_PREFIXES)
            or any(part in low for part in STRIPPED_INFIXES))


def strip(body: dict[str, Any], allowed: frozenset[str] | None = None,
          ) -> tuple[dict[str, Any], list[str]]:
    """``body`` without the fields LiteLLM would read as routing or logging
    configuration, and without any top-level field outside ``allowed`` (the
    route's own format; None keeps them), and the dotted names of those
    removed. Content fields are copied as they are."""
    removed: list[str] = []

    def walk(value: Any, where: str) -> Any:
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                name = f"{where}{key}"
                if not isinstance(key, str) or _stripped(key):
                    removed.append(name)
                    continue
                out[key] = walk(item, name + ".")
            return out
        if isinstance(value, list):
            return [walk(item, where) for item in value]
        return value

    out: dict[str, Any] = {}
    for key, value in body.items():
        if _stripped(key) or (allowed is not None and key not in allowed):
            removed.append(key)
        elif key in CONTENT_FIELDS:
            out[key] = value
        elif key == "metadata":
            if isinstance(value, dict):
                kept = {k: v for k, v in value.items() if k == "user_id" and isinstance(v, str)}
                removed.extend(f"metadata.{k}" for k in value if k not in kept)
                if kept:
                    out[key] = kept
            else:
                removed.append(key)
        else:
            out[key] = walk(value, key + ".")
    return out, removed


def _no_web(what: str) -> Refusal:
    return Refusal(400, f"{what} is not allowed through the Celmis model forwarder: the "
                        "agent has no web")


def _check_tool(tool: Any) -> None:
    if not isinstance(tool, dict):
        raise Refusal(400, "a tool is a JSON object")
    kind = tool.get("type")
    if kind == "function":
        keys, ok = FUNCTION_TOOL_KEYS, isinstance(tool.get("function"), dict)
    elif kind is None or kind == "custom":
        keys = CUSTOM_TOOL_KEYS
        ok = ((isinstance(tool.get("name"), str) and isinstance(tool.get("input_schema"), dict))
              or isinstance(tool.get("function"), dict) or isinstance(tool.get("custom"), dict))
    elif isinstance(kind, str) and kind.startswith(CLIENT_TOOL_PREFIXES):
        keys, ok = CLIENT_TOOL_KEYS, True
    else:
        raise _no_web(f"the tool type {str(kind)[:60]!r}")
    extra = sorted(str(k) for k in tool if k not in keys)
    if not ok or extra:
        # Gemini's search tools are keys of a tool ({"googleSearch": {}}).
        raise _no_web(f"a tool with {', '.join(extra)[:120] or 'no function'}")


def _inline(value: Any) -> bool:
    return isinstance(value, str) and value[:5].lower() == "data:"


def _check_block(block: Any, depth: int = 0) -> None:
    """One content block, or a list or a string of them, and what it nests."""
    if depth > 32:
        raise Refusal(400, "content nested too deep")
    if isinstance(block, list):
        for item in block:
            _check_block(item, depth + 1)
        return
    if not isinstance(block, dict):
        return
    for key, value in block.items():
        if key in OPAQUE_FIELDS:
            continue
        if key in REFUSED_MEDIA_FIELDS:
            raise _no_web(f"a content block's {key}")
        if key == "source" and isinstance(value, dict):
            if value.get("type") not in INLINE_SOURCES:
                raise _no_web(f"a {str(value.get('type'))[:40]!r} source")
            continue
        if key in MEDIA_FIELDS and isinstance(value, str):
            if not _inline(value):
                raise _no_web(f"a content block's {key} that is not a data: URI")
            continue
        if isinstance(value, (dict, list)):
            _check_block(value, depth + 1)


def refuse_reaching_out(body: Mapping[str, Any]) -> None:
    """A request that would have the provider, or LiteLLM, reach out for the
    agent: a field that asks for it, a tool that is not a client tool, media
    that is not inline."""
    for name in sorted(REFUSED_FIELDS):
        if name in body:
            raise Refusal(400, f"{name} is not allowed through the Celmis model forwarder")
    tools = body.get("tools")
    if tools is not None:
        if not isinstance(tools, list):
            raise Refusal(400, "tools is a list")
        for tool in tools:
            _check_tool(tool)
    functions = body.get("functions")
    if functions is not None:
        if not isinstance(functions, list):
            raise Refusal(400, "functions is a list")
        for fn in functions:
            if not isinstance(fn, dict) or set(fn) - LEGACY_FUNCTION_KEYS:
                raise _no_web("a function with fields other than name, description, parameters")
    for field_name in ("messages", "system"):
        # A message is a block too: its ``content`` is searched, its
        # ``tool_calls`` (what the model wrote) are not.
        _check_block(body.get(field_name))


def run_key(headers: Mapping[str, str]) -> str:
    """The run key the request carries, in either header, or Refusal(401)."""
    auth = headers.get("authorization")
    given = []
    if auth is not None:
        scheme, _, value = auth.partition(" ")
        if scheme.lower() != "bearer":
            raise Refusal(401, "a run key, as a bearer token", "authentication_error")
        given.append(value.strip())
    if headers.get("x-api-key") is not None:
        given.append(headers["x-api-key"].strip())
    if not given or len(set(given)) != 1 or not RUN_KEY.match(given[0]):
        raise Refusal(401, "this forwarder takes a Celmis run key and nothing else",
                      "authentication_error")
    return given[0]


def refuse_routing_headers(headers: Mapping[str, str]) -> None:
    for name in headers:
        low = name.lower()
        if low in REFUSED_HEADERS or low.startswith(REFUSED_HEADER_PREFIXES):
            raise Refusal(400, f"the header {low} is not allowed through the Celmis model "
                               "forwarder")


def _declared_length(request: Request, limit: int) -> int | None:
    declared = request.headers.get("content-length")
    if declared is None:
        return None
    try:
        size = int(declared)
    except ValueError:
        raise Refusal(400, "a malformed content-length") from None
    if size < 0:
        raise Refusal(400, "a malformed content-length")
    if size > limit:
        raise Refusal(413, f"a request body is at most {limit} bytes", "request_too_large")
    return size


async def read_body(request: Request, limit: int) -> bytes:
    _declared_length(request, limit)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise Refusal(413, f"a request body is at most {limit} bytes", "request_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _response_headers(headers: httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items()
            if k.lower() in FORWARDED_RESPONSE_HEADERS
            or k.lower().startswith(FORWARDED_RESPONSE_PREFIXES)}


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            # Two parsers may keep different ones; what is checked must be
            # what LiteLLM reads.
            raise Refusal(400, "a JSON object with a key twice")
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise Refusal(400, f"{name} is not JSON")


def parse(raw: bytes) -> dict[str, Any]:
    try:
        body = json.loads(raw, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except ValueError:
        raise Refusal(400, "the body is not JSON") from None
    except RecursionError:
        raise Refusal(400, "the body is nested too deep") from None
    if not isinstance(body, dict):
        raise Refusal(400, "the body is a JSON object")
    return body


class _Load:
    """What is in flight: requests, per key, and body bytes. One event loop,
    no await between a check and its count, so no lock."""

    def __init__(self, total: int, per_key: int, body_bytes: int) -> None:
        self.total, self.per_key, self.body_bytes = total, per_key, body_bytes
        self.requests = 0
        self.by_key: dict[str, int] = {}
        self.bytes = 0

    def enter(self, key: str) -> None:
        if self.by_key.get(key, 0) >= self.per_key:
            raise Refusal(429, f"at most {self.per_key} requests at once for one run",
                          "rate_limit_error")
        if self.requests >= self.total:
            raise Refusal(503, "the model forwarder is busy; try again", "overloaded_error")
        self.requests += 1
        self.by_key[key] = self.by_key.get(key, 0) + 1

    def leave(self, key: str) -> None:
        self.requests -= 1
        left = self.by_key.get(key, 1) - 1
        if left > 0:
            self.by_key[key] = left
        else:
            self.by_key.pop(key, None)

    def reserve(self, size: int) -> int:
        if self.bytes and self.bytes + size > self.body_bytes:
            raise Refusal(503, "the model forwarder is busy; try again", "overloaded_error")
        self.bytes += size
        return size

    def release(self, size: int) -> None:
        self.bytes -= size


class _Relayed(StreamingResponse):
    """A streamed answer that closes the upstream and frees its slot however
    it ends: sent in full, the client gone, or never started."""

    def __init__(self, content: AsyncIterator[bytes], done: Any, **kw: Any) -> None:
        super().__init__(content, **kw)
        self._done = done

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._done()


def create_app(upstream: str, *, max_body: int = DEFAULT_MAX_BODY,
               read_timeout: float = DEFAULT_READ_TIMEOUT,
               max_in_flight: int = DEFAULT_MAX_IN_FLIGHT,
               max_in_flight_per_key: int = DEFAULT_MAX_IN_FLIGHT_PER_KEY,
               max_body_in_flight: int = DEFAULT_MAX_BODY_IN_FLIGHT,
               transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    """The forwarder in front of the LiteLLM proxy at ``upstream``
    (``http://litellm:4000``). ``transport`` is for tests."""
    base = upstream.strip().rstrip("/")
    if not re.match(r"^https?://[^/?#@\s]+$", base):
        raise ValueError("the upstream is http(s)://host[:port], no path, no credentials")
    if min(max_body, max_in_flight, max_in_flight_per_key, max_body_in_flight) < 1:
        raise ValueError("every limit is above zero")
    load = _Load(max_in_flight, max_in_flight_per_key, max_body_in_flight)
    client = httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False,
        # Never more connections than requests in flight: a request never
        # waits for one, so no run waits behind another's streams.
        limits=httpx.Limits(max_connections=max_in_flight,
                            max_keepalive_connections=min(max_in_flight, 16)),
        timeout=httpx.Timeout(connect=10.0, read=read_timeout, write=60.0, pool=10.0))

    async def forward(request: Request) -> Response:
        started = time.monotonic()
        path = request.url.path
        raw_path = request.scope.get("raw_path")
        if path not in ROUTES or (raw_path is not None and raw_path != path.encode()):
            # Only the plain spelling: no percent-encoded variant of a route.
            return Response("Not Found", status_code=404, media_type="text/plain")
        try:
            refuse_routing_headers(request.headers)
            key = run_key(request.headers)
            load.enter(key)
        except Refusal as exc:
            logger.info("forwarder_refused route=%s status=%d", path, exc.status)
            return _error(exc.status, exc.message, exc.kind)
        handed_over = False
        try:
            response = await _forward(request, path, key, started)
            handed_over = isinstance(response, _Relayed)
            return response
        finally:
            if not handed_over:
                load.leave(key)

    async def _forward(request: Request, path: str, key: str, started: float) -> Response:
        removed: list[str] = []
        reserved = 0
        try:
            try:
                declared = _declared_length(request, max_body)
                reserved = load.reserve(declared if declared is not None else max_body)
                body = parse(await read_body(request, max_body))
                refuse_reaching_out(body)
                clean, removed = strip(body, FIELDS[path])
                del body
                sent = json.dumps(clean, ensure_ascii=False, allow_nan=False).encode()
                del clean
            except Refusal as exc:
                logger.info("forwarder_refused route=%s status=%d", path, exc.status)
                return _error(exc.status, exc.message, exc.kind)
            except ClientDisconnect:
                return Response(status_code=499)

            headers = {k: v for k, v in request.headers.items()
                       if k.lower() in FORWARDED_REQUEST_HEADERS}
            headers["authorization"] = f"Bearer {key}"
            headers["accept-encoding"] = "identity"
            kept = ROUTES[path]
            params = [(k, v) for k, v in request.query_params.multi_items() if k in kept]
            size_in = len(sent)
            upstream_request = client.build_request("POST", base + path, params=params,
                                                    content=sent, headers=headers)
            del sent
            try:
                answer = await client.send(upstream_request, stream=True)
            except httpx.HTTPError as exc:
                logger.warning("forwarder_upstream_unreachable route=%s err=%s", path,
                               type(exc).__name__)
                return _error(502, "the model proxy could not be reached", "api_error")
            finally:
                del upstream_request
        finally:
            # The body is on its way (or refused): its bytes no longer count.
            load.release(reserved)

        size_out = 0

        async def relay() -> AsyncIterator[bytes]:
            nonlocal size_out
            try:
                async for chunk in answer.aiter_raw():
                    size_out += len(chunk)
                    yield chunk
            except httpx.HTTPError as exc:
                logger.warning("forwarder_upstream_broke route=%s err=%s", path,
                               type(exc).__name__)

        async def done() -> None:
            await answer.aclose()
            load.leave(key)
            logger.info("forwarder_request route=%s status=%d in=%d out=%d ms=%d "
                        "stripped=%s", path, answer.status_code, size_in, size_out,
                        int((time.monotonic() - started) * 1000),
                        ",".join(sorted(removed)) or "-")

        return _Relayed(relay(), done, status_code=answer.status_code,
                        headers=_response_headers(answer.headers))

    @asynccontextmanager
    async def lifespan(_app: Starlette):  # noqa: ANN202
        try:
            yield
        finally:
            await client.aclose()

    app = Starlette(routes=[Route(p, forward, methods=["POST"]) for p in ROUTES],
                    lifespan=lifespan)
    app.router.redirect_slashes = False
    return app


__all__ = ["DEFAULT_MAX_BODY", "DEFAULT_MAX_BODY_IN_FLIGHT", "DEFAULT_MAX_IN_FLIGHT",
           "DEFAULT_MAX_IN_FLIGHT_PER_KEY", "FIELDS", "ROUTES", "RUN_KEY", "Refusal", "create_app",
           "parse", "refuse_reaching_out", "run_key", "strip"]
