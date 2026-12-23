"""Every clone is a sibling of every other tenant's clone.

A repository could commit `package.json -> ../victim/package.json` (and the
same for a lock file or requirements.txt), and the dependency audit followed
the link: the victim's private package names and exact versions became
findings, an SBOM and an export of the linking repository's run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.deps import hygiene, locks, native, scanner

PRIVATE = "@victimcorp/internal-billing"


@pytest.fixture
def repos(tmp_path) -> Path:
    victim = tmp_path / "repos" / "victim-repo"
    victim.mkdir(parents=True)
    (victim / "package.json").write_text(json.dumps(
        {"name": "v", "dependencies": {PRIVATE: "4.2.1"}}))
    (victim / "package-lock.json").write_text(json.dumps({
        "name": "v", "lockfileVersion": 3,
        "packages": {"": {"dependencies": {PRIVATE: "4.2.1"}},
                     f"node_modules/{PRIVATE}": {"version": "4.2.1"}}}))
    (victim / "requirements.txt").write_text("secretpkg==9.9.9\n")
    attacker = tmp_path / "repos" / "attacker-repo"
    attacker.mkdir()
    for name in ("package.json", "package-lock.json", "requirements.txt"):
        (attacker / name).symlink_to(Path("..") / "victim-repo" / name)
    return attacker


def test_the_manifest_scan_does_not_follow_a_link(repos) -> None:
    names = {d.package for d in scanner.scan_repo(repos)}
    assert PRIVATE not in names and "secretpkg" not in names


def test_the_lock_scan_does_not_follow_a_link(repos) -> None:
    assert locks.lock_files(repos) == []
    assert not [e for e in locks.scan_locks(repos) if e.package == PRIVATE]


def test_no_native_tool_is_run_in_a_directory_that_links_out(repos) -> None:
    assert native._manifest_dirs(repos, "package.json") == []
    assert native._manifest_dirs(repos, "requirements.txt") == []


def test_a_real_manifest_beside_a_link_out_is_not_handed_to_a_tool(repos) -> None:
    (repos / "package.json").unlink()
    (repos / "package.json").write_text(json.dumps({"name": "a", "dependencies": {}}))
    assert native._manifest_dirs(repos, "package.json") == []


def test_hygiene_reads_no_linked_file(repos) -> None:
    assert hygiene._read(repos / "package.json") is None


def test_the_clones_own_files_are_still_read(tmp_path) -> None:
    own = tmp_path / "own"
    own.mkdir()
    (own / "requirements.txt").write_text("requests==2.32.0\n")
    assert {d.package for d in scanner.scan_repo(own)} == {"requests"}
    assert native._manifest_dirs(own, "requirements.txt") == [own]
