"""Pull requests add changelog fragments, and the release collects them.

Every pull request used to add its line at the top of CHANGELOG.md's
[Unreleased] section, so each merge made every other open pull request
conflict there and re-run the whole suite. Fragments live in changelog.d/,
one file per pull request (changelog.d/README.md).
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from changelog_collect import collect, parse  # noqa: E402

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- old added

### Fixed

- old fixed

## [1.0.0] — 2026-01-01

### Added

- released
"""


def test_every_fragment_in_the_tree_is_well_formed():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "changelog_collect.py"), "--check"], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_a_fragment_lands_at_the_end_of_its_section_in_unreleased():
    text = collect(CHANGELOG, ["### Added\n\n- **New.** Thing.\n", "### Fixed\n\n- fixed thing\n"])
    unreleased = text.split("## [1.0.0]")[0]
    assert unreleased.index("- old added") < unreleased.index("- **New.** Thing.") < unreleased.index("### Fixed")
    assert unreleased.index("- old fixed") < unreleased.index("- fixed thing")
    assert text.split("## [1.0.0]")[1].count("- ") == 1, "a released section is never touched"


def test_a_missing_heading_is_added_to_unreleased():
    text = collect(CHANGELOG, ["### Security\n\n- closed a hole\n"])
    unreleased = text.split("## [1.0.0]")[0]
    assert "### Security\n\n- closed a hole" in unreleased


@pytest.mark.parametrize("bad", ["- no heading", "### Changed\n", "### Misc\n\n- x"])
def test_a_malformed_fragment_is_refused(bad):
    with pytest.raises(ValueError):
        parse(bad)
