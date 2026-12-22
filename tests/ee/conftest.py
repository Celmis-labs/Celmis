# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Every EE test runs against a throwaway licence store.

`mount_enterprise` reads the licence a global admin entered in the UI from
the encrypted credential store. Without this, a test that builds an app with
no licence in its environment would read the developer's own store — and a
real licence entered there would turn the "unlicensed" case enterprise.
"""

from __future__ import annotations

import pytest

from tests.ee.licensing import isolate_installation_db, isolate_license_store
from tests.ee.sharing_support import gw, nw  # noqa: F401 — the sharing world, licensed or not


@pytest.fixture(autouse=True)
def _throwaway_license_store(monkeypatch, tmp_path_factory):
    return isolate_license_store(monkeypatch, tmp_path_factory.mktemp("license-store"))


@pytest.fixture(autouse=True)
def _throwaway_installation_db(monkeypatch, tmp_path_factory):
    """The installation id and the trial ledger (src/ee/installation.py) in a
    throwaway database, never the developer's."""
    engine = isolate_installation_db(monkeypatch, tmp_path_factory.mktemp("installation-db"))
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _the_trial_clock_is_read_again():
    """The factory's trial check trusts a clock it found in order for a minute
    (src/ee/factory/entitlement.py); every test starts without that memory."""
    from src.ee.factory import entitlement

    entitlement.forget_clock()
    yield
    entitlement.forget_clock()
