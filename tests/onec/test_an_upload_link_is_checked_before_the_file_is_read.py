"""The ticket in the upload URL is the whole credential, so a request with a
dead one must cost one small lookup: its body is not parsed, its file is not
read and nothing looks inside it. It used to be parsed, read (up to 20 MB) and
sniffed for the 1C container, and only then was the ticket asked about."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from src.api.routers import onec_external
from src.onec import store
from tests.onec import acme


@pytest.fixture(autouse=True)
def _scratch_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "_root", lambda: tmp_path / "onec-external")


@pytest.fixture
def seen(monkeypatch) -> dict:
    """How often the body was parsed and the file looked into."""
    seen = {"forms": 0, "sniffed": 0}
    real_form, real_sniff = Request.form, onec_external.is_container

    def form(self, *a, **kw):
        seen["forms"] += 1
        return real_form(self, *a, **kw)

    def sniff(data):
        seen["sniffed"] += 1
        return real_sniff(data)

    monkeypatch.setattr(Request, "form", form)
    monkeypatch.setattr(onec_external, "is_container", sniff)
    return seen


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(onec_external.router)
    return TestClient(app)


def _post(client: TestClient, ticket: str, data: bytes):
    return client.post(f"/api/onec/external/{ticket}", files={"file": ("a.erf", data)})


@pytest.mark.parametrize("ticket", ["a" * 32, "short", "x" * 400])
def test_an_unknown_ticket_is_refused_before_the_body_is_parsed(client, seen, ticket):
    r = _post(client, ticket, acme.report_file())
    assert r.status_code == 404
    assert seen == {"forms": 0, "sniffed": 0}


def test_an_expired_ticket_is_refused_before_the_body_is_parsed(client, seen, monkeypatch):
    ticket = store.issue_ticket("u-1", "ws-1")
    monkeypatch.setattr(store, "TICKET_TTL", -1)
    assert not store.ticket_is_live(ticket)
    r = _post(client, ticket, acme.report_file())
    assert r.status_code == 404
    assert seen == {"forms": 0, "sniffed": 0}


def test_a_live_ticket_is_not_spent_by_asking_whether_it_is_live(client, seen):
    ticket = store.issue_ticket("u-1", "ws-1")
    assert store.ticket_is_live(ticket) and store.ticket_is_live(ticket)
    r = _post(client, ticket, acme.report_file())
    assert r.status_code == 201, r.text
    assert seen["forms"] == 1 and seen["sniffed"] == 1
    assert not store.ticket_is_live(ticket)  # spent by the upload


def test_a_live_ticket_with_no_file_field_keeps_the_link(client, seen):
    ticket = store.issue_ticket("u-1", "ws-1")
    r = client.post(f"/api/onec/external/{ticket}", files={"other": ("a.erf", b"x")})
    assert r.status_code == 422
    assert store.ticket_is_live(ticket)
