# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The operator's switch: with ``CELMIS_FACTORY_ENABLED`` off (the default) the
factory does not exist on the server, whatever the licence says. No route of
the UI's API nor of the runner API is mounted; each answers 404.

Planned: the switch is on no branch yet (main and the integration branch
alike gate on the licence only), so the off case does not hold anywhere yet
(xfail, not strict: it starts passing the day the switch lands, and then the
marker goes).
"""

from __future__ import annotations

import pytest

from tests.ee.factory_e2e_support import API, RUNNER, e2e_world
from tests.ee.factory_runner_support import bearer, server_runner

ROUTES = (
    ("get", f"{API}/tasks"),
    ("post", f"{API}/tasks"),
    ("get", f"{API}/access"),
    ("post", f"{RUNNER}/register"),
    ("post", f"{RUNNER}/claim?wait=0"),
)


@pytest.mark.xfail(strict=False, reason="planned: the switch is on no branch yet")
@pytest.mark.parametrize("value", ["0", None], ids=["0", "unset"])
async def test_with_the_switch_off_no_factory_route_is_mounted(tmp_path, monkeypatch, value):
    """Off by default: unset is the same as ``0``. A licence that grants
    ``factory`` is mounted all the same, so only the switch can hide the routes."""
    async with e2e_world(tmp_path, monkeypatch, switch=value) as w:
        _, token = server_runner(w)
        for method, path in ROUTES:
            headers = (bearer(token) if path.startswith(RUNNER)
                       else w.h("owner_a", "ws-a"))
            r = await getattr(w.client, method)(path, headers=headers,
                                                **({"json": {}} if method == "post" else {}))
            assert r.status_code == 404, (method, path, r.status_code)


async def test_with_the_switch_on_the_licensed_routes_answer(tmp_path, monkeypatch):
    """The harness's own world sets the switch on (planned, read by no code
    yet): the licensed routes are there."""
    async with e2e_world(tmp_path, monkeypatch) as w:
        r = await w.client.get(f"{API}/tasks", headers=w.h("owner_a", "ws-a"))
        assert r.status_code == 200, r.text
