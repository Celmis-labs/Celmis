"""/api/ops/logs served the in-memory log buffer unredacted.

The redaction filter is attached to the handlers that exist when
`install_log_redaction` runs; the ring buffer's handler is added later in the
same startup, so it had none. Under plain uvicorn the root logger has no other
handler, and a token in a clone command, a chat webhook's `key=`/`token=` or
any traceback reached the buffer, and the endpoint, as written.
"""

from __future__ import annotations

import logging

import pytest

from src.ops import logbuf

TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
URL = f"https://x-access-token:{TOKEN}@github.com/acme/repo.git"


@pytest.fixture
def buffer(monkeypatch):
    from src.security.log_filter import install_log_redaction

    root = logging.getLogger()
    before = list(root.handlers)
    # Plain uvicorn: no handler of its own on the root logger, so no other
    # handler's filter masks the record before the buffer's handler sees it.
    for h in before:
        root.removeHandler(h)
    install_log_redaction()          # first, as the API's startup does
    monkeypatch.setattr(logbuf, "_installed", False)
    logbuf._buf.clear()
    logbuf.install()                 # then the buffer, as the API's startup does
    yield
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in before:
        root.addHandler(h)
    for name in logbuf._EXTRA_LOGGERS:
        lg = logging.getLogger(name)
        for h in list(lg.handlers):
            if isinstance(h, logbuf.RingBufferHandler):
                lg.removeHandler(h)
    logbuf._buf.clear()


def test_a_token_in_a_message_is_masked(buffer) -> None:
    logging.getLogger("src.repos.clone").warning("clone_failed err=fatal: unable to access '%s'",
                                                 URL)
    text = str(logbuf.tail(limit=10))
    assert "clone_failed" in text
    assert TOKEN not in text


def test_a_token_in_a_traceback_is_masked(buffer) -> None:
    try:
        raise RuntimeError(f"cmd: git clone {URL}")
    except RuntimeError:
        logging.getLogger("src.sync.worker").exception("sync_failed")
    text = str(logbuf.tail(limit=10))
    assert "sync_failed" in text and "RuntimeError" in text
    assert TOKEN not in text


def test_the_handler_masks_even_when_nothing_else_does() -> None:
    handler = logbuf.RingBufferHandler()
    handler.filters.clear()          # the order of installation no longer matters
    logbuf._buf.clear()
    handler.emit(logging.LogRecord("x", logging.WARNING, __file__, 1,
                                   "token %s", (TOKEN,), None))
    assert TOKEN not in str(logbuf.tail(limit=5))
    logbuf._buf.clear()
