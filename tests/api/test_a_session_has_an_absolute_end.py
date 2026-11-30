"""A sign-in ends a day later, however often the session is used.

The refresh credential of a password account (the master account among them)
slid: every renewal pushed its end another 24 hours, so a session in regular
use lived for ever, and so did a stolen credential. The renewal now stops at
24 hours after SIGN-IN (`issued_at`). Single sign-on credentials were already
fixed and stay so.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from src.api import web_session


@pytest.fixture
def engine(tmp_path, monkeypatch):
    import src.llm.budget as budget
    from src.db.models import OAuthRefreshToken
    from tests.api.rbac_world import _sqlite_booleans

    eng = create_engine(f"sqlite:///{tmp_path / 'sessions.db'}")
    event.listen(eng, "connect", _sqlite_booleans)
    OAuthRefreshToken.__table__.create(eng)
    monkeypatch.setattr(budget, "_ENGINE", eng)
    monkeypatch.delenv("CELMIS_WEB_SESSION_HOURS", raising=False)
    return eng


def _row(engine, raw):
    from sqlalchemy import select

    from src.db.models import OAuthRefreshToken

    with Session(engine) as s:
        return s.execute(select(OAuthRefreshToken).where(
            OAuthRefreshToken.token_hash == web_session._hash(raw))).scalar_one()


def _signed_in_at(engine, raw, when):
    """Pretend the sign-in happened `when`, with the idle end as it would then be."""
    from sqlalchemy import select

    from src.db.models import OAuthRefreshToken

    with Session(engine) as s:
        row = s.execute(select(OAuthRefreshToken).where(
            OAuthRefreshToken.token_hash == web_session._hash(raw))).scalar_one()
        row.issued_at = when
        row.expires_at = datetime.now(UTC) + timedelta(hours=24)  # as a slid one had
        s.commit()


def _aware(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def test_the_sign_in_time_is_stored(engine):
    before = datetime.now(UTC) - timedelta(seconds=2)
    raw = web_session.issue("u-1")
    assert _aware(_row(engine, raw).issued_at) >= before


def test_renewal_never_reaches_past_a_day_after_sign_in(engine):
    raw = web_session.issue("u-1")
    signed_in = datetime.now(UTC) - timedelta(hours=23)
    _signed_in_at(engine, raw, signed_in)
    assert web_session.redeem(raw) == "u-1"
    row = _row(engine, raw)
    assert _aware(row.expires_at) <= signed_in + timedelta(hours=24, seconds=1)
    # An hour of life left, not another day.
    assert _aware(row.expires_at) < datetime.now(UTC) + timedelta(hours=2)


def test_a_credential_a_day_after_sign_in_is_dead_even_if_it_was_used_a_minute_ago(engine):
    raw = web_session.issue("u-1")
    _signed_in_at(engine, raw, datetime.now(UTC) - timedelta(hours=24, minutes=1))
    assert web_session.redeem(raw) is None
    assert web_session.redeem_with_mode(raw) is None


def test_use_inside_the_day_still_slides_the_idle_end(engine, monkeypatch):
    monkeypatch.setenv("CELMIS_WEB_SESSION_HOURS", "4")
    raw = web_session.issue("u-1")
    from sqlalchemy import select

    from src.db.models import OAuthRefreshToken

    with Session(engine) as s:  # an idle end close to now, sign-in two hours ago
        row = s.execute(select(OAuthRefreshToken)).scalar_one()
        row.issued_at = datetime.now(UTC) - timedelta(hours=2)
        row.expires_at = datetime.now(UTC) + timedelta(minutes=10)
        s.commit()
    assert web_session.redeem(raw) == "u-1"
    assert _aware(_row(engine, raw).expires_at) > datetime.now(UTC) + timedelta(hours=3)


def test_a_longer_setting_cannot_lift_the_absolute_end(engine, monkeypatch):
    monkeypatch.setenv("CELMIS_WEB_SESSION_HOURS", "9999")
    raw = web_session.issue("u-1")
    row = _row(engine, raw)
    assert _aware(row.expires_at) - _aware(row.issued_at) <= timedelta(hours=24, seconds=1)


def test_a_single_sign_on_credential_stays_fixed(engine):
    raw = web_session.issue("u-1", sliding=False)
    before = _row(engine, raw).expires_at
    assert web_session.redeem_with_mode(raw) == ("u-1", False)
    assert _row(engine, raw).expires_at == before
