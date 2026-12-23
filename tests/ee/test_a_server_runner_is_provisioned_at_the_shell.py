# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A server runner is made at the host's shell, never over HTTP (design §17.4 item 3).

``analyzer factory add-server-runner --token-file PATH`` writes the token into
a new file only its owner reads, and nowhere else; the token is the one the
runner API takes. ``analyzer factory runner`` refuses to start in an
environment that holds the database's URL.
"""

from __future__ import annotations

import stat

import pytest
from typer.testing import CliRunner

from src.cli import app
from src.ee import license as lic
from tests.ee.factory_runner_support import claim, runner_world
from tests.ee.licensing import mint_test_license


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with runner_world(tmp_path, monkeypatch) as w:
        monkeypatch.setenv(lic.ENV_KEY, mint_test_license(["factory"]))
        yield w


async def test_the_token_goes_into_a_new_file_only_its_owner_reads(fw, tmp_path):
    target = tmp_path / "factory-runner.token"
    result = CliRunner().invoke(app, ["factory", "add-server-runner", "-w", "ws-a",
                                      "--token-file", str(target)])
    assert result.exit_code == 0, result.output
    token = target.read_text().strip()
    assert token.startswith("cfr_") and token not in result.stdout
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    r = await claim(fw, token, engines=("opencode",))
    assert r.status_code == 204, r.text

    # Never over an existing file.
    again = CliRunner().invoke(app, ["factory", "add-server-runner", "-w", "ws-a",
                                     "--token-file", str(target)])
    assert again.exit_code == 1
    assert target.read_text().strip() == token


async def test_the_runner_does_not_start_beside_the_database(fw, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    result = CliRunner().invoke(app, ["factory", "runner"])
    assert result.exit_code == 2
    assert "DATABASE_URL" in result.output


def test_the_runner_command_installs_the_product_git_before_the_process_starts(monkeypatch):
    """`analyzer factory runner` installs src.repos.safe_git's SafeGit (here a
    stand-in module: this build may not carry the product one) before
    src.factory.runner.main runs, so the process finds factory git wired."""
    import os
    import sys
    import types

    from src.factory import gitops, runner
    from tests.factory._safe_git_for_tests import HardenedSafeGit

    for name, value in list(os.environ.items()):
        if runner._why(name, value) is not None:
            monkeypatch.delenv(name)
    module = types.ModuleType("src.repos.safe_git")

    def install_factory_git(role: str = "runner") -> None:
        if not gitops.is_wired():
            gitops.set_safe_git(HardenedSafeGit(role=role))

    module.install_factory_git = install_factory_git
    monkeypatch.setitem(sys.modules, "src.repos.safe_git", module)
    seen: list[bool] = []
    monkeypatch.setattr(runner, "main",
                        lambda: seen.append(gitops.is_wired()
                                            and gitops.installed_role() == "runner"
                                            and gitops.get_safe_git().role == "runner") or 0)
    previous = gitops.set_safe_git(None)
    try:
        result = CliRunner().invoke(app, ["factory", "runner"])
    finally:
        gitops.set_safe_git(previous)
    assert result.exit_code == 0, result.output
    assert seen == [True]


async def test_no_runner_is_made_when_its_token_cannot_be_written(fw, tmp_path, monkeypatch):
    import errno
    import os

    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from src.db.models import FactoryRunner

    def full(_fd: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    target = tmp_path / "factory-runner.token"
    result = CliRunner().invoke(app, ["factory", "add-server-runner", "-w", "ws-a",
                                      "--token-file", str(target)])
    assert result.exit_code == 1, result.output
    assert "no runner was made" in result.output
    assert not target.exists()
    with Session(fw.engine) as s:
        assert s.scalar(select(func.count()).select_from(FactoryRunner)) == 0


async def test_a_token_file_that_appears_first_is_never_written_over(fw, tmp_path):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from src.db.models import FactoryRunner

    target = tmp_path / "factory-runner.token"
    target.write_text("someone else's\n")
    result = CliRunner().invoke(app, ["factory", "add-server-runner", "-w", "ws-a",
                                      "--token-file", str(target)])
    assert result.exit_code == 1
    assert target.read_text() == "someone else's\n"
    with Session(fw.engine) as s:
        assert s.scalar(select(func.count()).select_from(FactoryRunner)) == 0
