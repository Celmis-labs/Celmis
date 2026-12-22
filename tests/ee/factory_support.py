# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The factory world (tests/factory/factory_world.py) with a licence mounted the way
production does it: ``mount_enterprise`` on the world's own app, so the routes under
test are the ones ``_router_for("factory")`` returns, behind ``_still_licensed``.

Not a test module. ``licensed_factory`` takes the features of a paid key, and
optionally a trial key (``trial=True``) for this installation.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable

from src.ee import installation, mount_enterprise
from src.ee import license as lic
from tests.ee.licensing import (
    mint_test_license,
    mint_test_trial,
    trust_test_key,
    trust_test_trial_key,
)
from tests.factory.factory_world import factory_world

API = "/api/factory"


def keys(features: Iterable[str] = (), *, trial: bool = False, limits=None) -> str:
    """The licence environment value: a paid key for ``features``, and/or a trial."""
    tokens = []
    if list(features):
        tokens.append(mint_test_license(list(features)))
    if trial:
        tokens.append(mint_test_trial(installation.installation_id(), limits=limits))
    return " ".join(tokens)


def relicense(world, features: Iterable[str] = (), *, trial: bool = False, limits=None) -> None:
    value = keys(features, trial=trial, limits=limits)
    mount_enterprise(world.app, env={lic.ENV_KEY: value} if value else {})


@contextlib.asynccontextmanager
async def licensed_factory(tmp_path, monkeypatch, features: Iterable[str] = ("factory",),
                           *, trial: bool = False, limits=None):
    trust_test_key(monkeypatch)
    trust_test_trial_key(monkeypatch)
    monkeypatch.delenv(lic.ENV_KEY, raising=False)
    monkeypatch.delenv(lic.ENV_FILE, raising=False)
    async with factory_world(tmp_path, monkeypatch) as w:
        relicense(w, features, trial=trial, limits=limits)
        yield w


def add_repo(world, slug: str = "github_aco-second", full_name: str = "aco/second") -> str:
    """A second repository of workspace A, registered by its admin."""
    from src.api.auto_review import RepoConfig, get_auto_review_store

    get_auto_review_store().upsert(RepoConfig(
        user_id=world.uid("admin_a"), repo_slug=slug, provider="github",
        full_name=full_name, url=f"https://github.com/{full_name}", workspace_id="wsid-a"))
    return slug
