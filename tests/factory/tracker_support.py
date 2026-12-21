"""Shared pieces of the tracker adapter tests: recorded deliveries, a fake API.

The deliveries under tests/fixtures/trackers/ are synthetic: invented
organisations, people and ids, shaped like each vendor's documented payloads.
Each ``.http`` file is the headers, a blank line, and the raw body exactly as
signed, so the signature in the file verifies against the secret below.
"""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable

import httpx

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "trackers"

#: The secrets the recorded deliveries were signed with. Test values only.
LINEAR_SECRET = "linear-test-secret"
GITHUB_SECRET = "github-test-secret"
GITLAB_TOKEN = "gitlab-test-token"

#: Linear's ``webhookTimestamp`` in every recorded delivery, in seconds.
LINEAR_NOW = 1798000000.0


def delivery(vendor: str, name: str) -> tuple[dict[str, str], bytes]:
    raw = (FIXTURES / vendor / f"{name}.http").read_bytes()
    head, body = raw.split(b"\n\n", 1)
    headers = {}
    for line in head.decode("utf-8").splitlines():
        key, value = line.split(": ", 1)
        headers[key] = value
    return headers, body


def body_of(vendor: str, name: str) -> dict:
    return json.loads(delivery(vendor, name)[1])


class FakeAPI:
    """A MockTransport handler answering by (method, path) and recording calls.

    ``routes`` maps (METHOD, path) to a response or to a callable taking the
    request. Anything unrouted is a 599, so a missed route fails loudly.
    """

    def __init__(self, routes: dict[tuple[str, str], object] | None = None) -> None:
        self.routes: dict[tuple[str, str], object] = dict(routes or {})
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answer = self.routes.get((request.method, request.url.path))
        if callable(answer) and not isinstance(answer, httpx.Response):
            answer = answer(request)
        if isinstance(answer, httpx.Response):
            return answer
        if answer is None:
            return httpx.Response(599, json={"message": "unrouted in the test"})
        return httpx.Response(200, json=answer)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))


def refusing_client() -> httpx.Client:
    """A client whose every request fails the test: verify_webhook must not call."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"verify_webhook made a network call to {request.url}")

    return httpx.Client(transport=httpx.MockTransport(refuse))


def graphql_router(answers: dict[str, Callable[[dict], object] | object]) -> Callable:
    """Linear's single endpoint, answered by the operation name in the query."""

    def route(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        query = sent["query"]
        for operation, answer in answers.items():
            if f" {operation}(" in query or f" {operation} " in query:
                value = answer(sent["variables"]) if callable(answer) else answer
                if isinstance(value, httpx.Response):
                    return value
                return httpx.Response(200, json=value)
        return httpx.Response(599, json={"errors": [{"message": "unrouted"}]})

    return route

